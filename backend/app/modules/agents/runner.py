"""S2S-105: ejecutor de agentes sin interfaz (runner en segundo plano con timeout, parada y salida SSE en vivo).

Reglas de seguridad:
- Desactivado por defecto en todos los proyectos y agentes (CA-03).
- Nunca usa `shell=True`: ejecuta siempre `subprocess.Popen(argv, cwd=project_path)`.
- Límite de tiempo obligatorio (`timeout_s`, por defecto 300 s, máx. 1800 s) y parada inmediata (`stop_run`).
"""
from __future__ import annotations

import asyncio
import json
import os
import queue
import re
import select
import shutil
import signal
import struct
import subprocess
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any, AsyncIterator, Literal

try:
    import fcntl as _fcntl
    import pty as _pty
    import termios as _termios
except ImportError:  # Windows
    _fcntl = None
    _pty = None
    _termios = None

from app.core import events, settings
from app.db import now
from app.modules.agents import profiles
from app.modules.tasks.repository import row, session

DEFAULT_TIMEOUT_S = 300
MAX_TIMEOUT_S = 1800
MAX_OUTPUT_LINES = 400
MAX_RUNS_HISTORY = 50
DEFAULT_HEARTBEAT_S = 15.0
_ANSI_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\)|[@-Z\\-_])")

RunnerEventType = Literal["status", "log", "reservation", "review", "barrier", "error", "done"]

_lock = threading.Lock()
_runs: dict[str, dict[str, Any]] = {}
_procs: dict[str, subprocess.Popen] = {}
_order: deque[str] = deque(maxlen=MAX_RUNS_HISTORY)
_run_subscribers: dict[str, list[queue.Queue]] = {}
_reply_events: dict[int, threading.Event] = {}


def notify_reply_received(message_id: int) -> None:
    """Señala que un agente respondió vía herramienta MCP `reply_inbox` (permite cerrar puentes PTY al instante)."""
    with _lock:
        ev = _reply_events.get(int(message_id))
    if ev is not None:
        ev.set()


def emit_runner_event(event_type: RunnerEventType, payload: dict[str, Any], *, run_id: str | None = None) -> dict[str, Any]:
    """Emite un evento tipado del orquestador en el bus SSE global (`/api/events`) y en suscriptores del `run_id`."""
    data = {"type": event_type, "ts": now(), **payload}
    if run_id and "run_id" not in data:
        data["run_id"] = run_id
    events.publish(f"runner.{event_type}", data)
    rid = data.get("run_id")
    if rid:
        with _lock:
            subs = list(_run_subscribers.get(str(rid), []))
        for q in subs:
            try:
                q.put_nowait((event_type, data))
            except queue.Full:
                pass
    return data


# ───────────────────────── configuración y permisos (CA-03) ─────────────────────────

def _all_perms() -> dict[str, dict[str, dict[str, Any]]]:
    raw = settings.load().get("agent_runner_permissions") or {}
    return {k: dict(v) for k, v in raw.items() if isinstance(v, dict)} if isinstance(raw, dict) else {}


_PRIORITY_BIN_DIRS = (
    "~/.gemini/bin",
    "~/.local/bin",
    "/opt/homebrew/bin",
)

_FALLBACK_BIN_DIRS = (
    "/usr/local/bin",
)


def _augmented_path(base_path: str | None = None) -> str:
    base_parts = [p for p in (base_path if base_path is not None else os.environ.get("PATH", "")).split(os.pathsep) if p]
    parts: list[str] = []
    # Antepone directorios de CLI de usuario/Homebrew que falten para que no queden detrás de /usr/local/bin
    for d in _PRIORITY_BIN_DIRS:
        exp = os.path.expanduser(d)
        if exp not in base_parts and exp not in parts and os.path.isdir(exp):
            parts.append(exp)
    for p in base_parts:
        if p not in parts:
            parts.append(p)
    for d in _FALLBACK_BIN_DIRS:
        exp = os.path.expanduser(d)
        if exp not in parts and os.path.isdir(exp):
            parts.append(exp)
    return os.pathsep.join(parts)


def _is_antigravity_ide_shim(path: str) -> bool:
    """Detecta el symlink /usr/local/bin/agy -> Antigravity IDE.app/.../antigravity-ide (Electron, no acepta -p)."""
    try:
        real = os.path.realpath(path).lower()
    except OSError:
        real = path.lower()
    return "antigravity ide.app" in real or real.endswith("/antigravity-ide")


def _resolve_binary(binary: str, search_path: str) -> str | None:
    if not binary:
        return None
    if os.path.sep in binary or (os.path.altsep and os.path.altsep in binary):
        return shutil.which(binary, path=search_path)
    if binary != "agy":
        return shutil.which(binary, path=search_path)
    for directory in search_path.split(os.pathsep):
        if not directory:
            continue
        candidate = os.path.join(directory, binary)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            if _is_antigravity_ide_shim(candidate):
                continue
            return candidate
    return None


def get_runner_config(project_id: str = "") -> dict[str, Any]:
    perms = _all_perms()
    search_path = _augmented_path()
    defaults = {
        name: {"command": cmd, "binary": cmd[0], "available": bool(_resolve_binary(cmd[0], search_path))}
        for name, cmd in profiles.DEFAULT_RUNNER_COMMANDS.items()
    }
    if project_id:
        return {"project_id": project_id, "permissions": perms.get(project_id, {}), "defaults": defaults}
    return {"permissions": perms, "defaults": defaults}


def set_runner_permission(
    *,
    project_id: str,
    agent: str,
    enabled: bool,
    timeout_s: int | None = None,
    command: list[str] | None = None,
) -> dict[str, Any]:
    pid = (project_id or "").strip()
    ag = (agent or "").strip()
    if not pid or not ag:
        raise ValueError("Indica project_id y agent")
    perms = _all_perms()
    proj = dict(perms.get(pid) or {})
    cur = dict(proj.get(ag) or {})
    cur["enabled"] = bool(enabled)
    if timeout_s is not None:
        cur["timeout_s"] = max(5, min(int(timeout_s), MAX_TIMEOUT_S))
    else:
        cur.setdefault("timeout_s", DEFAULT_TIMEOUT_S)
    if command is not None:
        cleaned = [str(c) for c in command if str(c).strip()]
        if cleaned:
            cur["command"] = cleaned
        else:
            cur.pop("command", None)
    proj[ag] = cur
    perms[pid] = proj
    settings.update({"agent_runner_permissions": perms})
    events.publish("settings.updated", {"agent_runner_permissions": True, "project_id": pid, "agent": ag})
    return {"project_id": pid, "agent": ag, **cur}


def is_runner_enabled(project_id: str, agent: str) -> tuple[bool, dict[str, Any]]:
    """CA-03: desactivado por defecto para todo proyecto y agente si no se activó explícitamente."""
    cfg = (_all_perms().get(project_id) or {}).get(agent) or {}
    return bool(cfg.get("enabled", False)), cfg


# ───────────────────────── ejecuciones ─────────────────────────

def _snapshot(run_id: str, *, include_output: bool = True) -> dict[str, Any] | None:
    with _lock:
        r = _runs.get(run_id)
        if not r:
            return None
        out = {k: v for k, v in r.items() if k != "output"}
        if include_output:
            out["output"] = list(r["output"])
        else:
            out["output_lines"] = len(r["output"])
        return out


def list_runs(project_id: str = "") -> list[dict[str, Any]]:
    with _lock:
        ids = list(reversed(_order))
    items = []
    for rid in ids:
        snap = _snapshot(rid, include_output=False)
        if snap and (not project_id or snap["project_id"] == project_id):
            items.append(snap)
    return items


def get_run(run_id: str) -> dict[str, Any] | None:
    return _snapshot(run_id, include_output=True)


def active_runs_by_agent() -> dict[str, dict[str, Any]]:
    """Devuelve la ejecución activa (`running`/`stopping`) más reciente por agente."""
    active: dict[str, dict[str, Any]] = {}
    with _lock:
        for rid in reversed(_order):
            r = _runs.get(rid)
            if not r or r.get("status") not in ("running", "stopping"):
                continue
            ag = str(r.get("agent") or "").strip()
            if ag and ag not in active:
                active[ag] = {
                    "id": r["id"],
                    "project_id": r["project_id"],
                    "agent": ag,
                    "task_id": r["task_id"],
                    "trigger": r["trigger"],
                    "status": r["status"],
                    "started_at": r["started_at"],
                }
    return active


def _resolve_project_path(project_id: str) -> Path:
    with session() as conn:
        rec = conn.execute("SELECT path FROM projects WHERE id=?", (project_id,)).fetchone()
        p = row(rec)["path"] if rec else ""
    if not p:
        raise ValueError(f"Proyecto «{project_id}» no encontrado")
    path = Path(os.path.expanduser(p))
    if not path.is_dir():
        raise ValueError(f"La carpeta del proyecto no existe: {path}")
    return path


def _build_prompt(prompt: str, task_id: int | None, agent: str) -> str:
    base = (prompt or "").strip()
    if not task_id:
        return base or "Continúa con la siguiente tarea asignada usando `orch next`."
    try:
        from app.modules.memory_graph.task_context import deliver_task_context
        ctx = deliver_task_context(str(task_id), agent=agent, via="consulta", max_tokens=800)
        tk = ctx.get("task") or {}
        header = f"Tarea {tk.get('code') or '#' + str(task_id)}: {tk.get('title') or ''} (estado: {tk.get('status') or ''})"
        return f"{header}\n\n{base}".strip() if base else header
    except Exception:  # noqa: BLE001
        return base or f"Trabaja en la tarea #{task_id}."


def _opencode_selected_model(home: Path | None = None) -> str | None:
    """Lee (solo lectura) el modelo activo de la TUI de OpenCode cuando `opencode.json` no fija `model`."""
    base = home if home is not None else Path.home()
    cfg_path = base / ".config" / "opencode" / "opencode.json"
    try:
        if cfg_path.is_file():
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(cfg, dict) and str(cfg.get("model") or "").strip():
                return None
    except Exception:  # noqa: BLE001
        pass
    state_path = base / ".local" / "state" / "opencode" / "model.json"
    try:
        if not state_path.is_file():
            return None
        state = json.loads(state_path.read_text(encoding="utf-8"))
        recent = state.get("recent") if isinstance(state, dict) else None
        if isinstance(recent, list):
            for entry in recent:
                if not isinstance(entry, dict):
                    continue
                prov = str(entry.get("providerID") or "").strip()
                mid = str(entry.get("modelID") or "").strip()
                if prov and mid:
                    return f"{prov}/{mid}"
    except Exception:  # noqa: BLE001
        return None
    return None


def _inject_opencode_model(argv: list[str], home: Path | None = None) -> list[str]:
    """Si se invoca `opencode run` sin `--model`/`-m`, pasa el modelo seleccionado en la TUI."""
    if len(argv) < 2 or os.path.basename(argv[0]) != "opencode":
        return argv
    if any(a in ("-m", "--model") or a.startswith("--model=") for a in argv[1:]):
        return argv
    try:
        run_idx = argv.index("run", 1)
    except ValueError:
        return argv
    model = _opencode_selected_model(home=home)
    if not model:
        return argv
    return [*argv[: run_idx + 1], "--model", model, *argv[run_idx + 1 :]]


def _build_argv(template: list[str], prompt: str) -> list[str]:
    replaced = False
    argv: list[str] = []
    for part in template:
        if "{prompt}" in part:
            argv.append(part.replace("{prompt}", prompt))
            replaced = True
        else:
            argv.append(part)
    if not replaced and prompt:
        argv.append(prompt)
    return argv


def _terminate_proc(proc: subprocess.Popen) -> None:
    """Termina todo el grupo de procesos (`killpg`) para evitar subprocesos huérfanos (#1177 CA-01)."""
    if proc.poll() is not None:
        return
    if os.name == "posix":
        try:
            pgid = os.getpgid(proc.pid)
            os.killpg(pgid, signal.SIGTERM)
            proc.wait(timeout=2.0)
            return
        except ProcessLookupError:
            return
        except Exception:  # noqa: BLE001
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                proc.wait(timeout=1.0)
                return
            except Exception:  # noqa: BLE001
                pass
    try:
        proc.terminate()
        proc.wait(timeout=2.0)
    except Exception:  # noqa: BLE001
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass


def _stream_run(run_id: str, proc: subprocess.Popen, timeout_s: int) -> None:
    deadline = time.monotonic() + timeout_s
    timed_out = False

    def _watchdog() -> None:
        nonlocal timed_out
        while proc.poll() is None:
            if time.monotonic() >= deadline:
                timed_out = True
                _terminate_proc(proc)
                return
            time.sleep(0.2)

    wd = threading.Thread(target=_watchdog, daemon=True)
    wd.start()

    try:
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            line = raw_line.rstrip("\r\n")
            with _lock:
                r = _runs.get(run_id)
                if r is not None:
                    r["output"].append(line)
            events.publish("agent_run.output", {"run_id": run_id, "line": line})
            emit_runner_event("log", {"run_id": run_id, "line": line}, run_id=run_id)
    except Exception as exc:  # noqa: BLE001
        emit_runner_event("error", {"run_id": run_id, "message": str(exc)}, run_id=run_id)
    finally:
        rc = proc.wait()
        with _lock:
            _procs.pop(run_id, None)
            r = _runs.get(run_id)
            if r is not None:
                if r["status"] == "stopping":
                    r["status"] = "stopped"
                elif timed_out:
                    r["status"] = "timeout"
                elif rc == 0:
                    r["status"] = "completed"
                else:
                    r["status"] = "failed"
                r["exit_code"] = rc
                r["finished_at"] = now()
        snap = _snapshot(run_id, include_output=True)
        if snap:
            snap_meta = {k: v for k, v in snap.items() if k != "output"}
            events.publish("agent_run.updated", snap_meta)
            if snap_meta["status"] in ("failed", "timeout"):
                emit_runner_event(
                    "error",
                    {"run_id": run_id, "status": snap_meta["status"], "exit_code": rc},
                    run_id=run_id,
                )
            if snap_meta.get("post_reply"):
                _publish_chat_reply(snap)
            emit_runner_event("done", snap_meta, run_id=run_id)


_CLI_BANNER_RE = re.compile(r"^>\s+\S+\s+·\s+.+$")
_AGY_ERROR_RE = re.compile(r"AGY_ERROR:\s*(\{.*\})")


def _strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text or "")


def _parse_opencode_ndjson(lines: list[str]) -> str | None:
    """Extrae únicamente la respuesta de texto (o error) de eventos `opencode run --format json`."""
    parsed_events = 0
    texts: list[str] = []
    errors: list[str] = []
    for ln in lines:
        s = ln.strip()
        if not s.startswith("{") or not s.endswith("}"):
            continue
        try:
            ev = json.loads(s)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict) or "type" not in ev:
            continue
        ev_type = ev.get("type")
        if ev_type not in ("step_start", "step_finish", "text", "tool_use", "tool_result", "reasoning", "error"):
            continue
        parsed_events += 1
        if ev_type == "text":
            part = ev.get("part") if isinstance(ev.get("part"), dict) else {}
            txt = str(part.get("text") or ev.get("text") or "").strip()
            if txt:
                texts.append(txt)
        elif ev_type == "error":
            err = ev.get("error")
            if isinstance(err, dict):
                msg = str(err.get("message") or err.get("data", {}).get("message") or "").strip()
            else:
                msg = str(err or ev.get("message") or "").strip()
            if msg:
                errors.append(msg)
    if parsed_events == 0:
        return None
    if texts:
        return "\n\n".join(texts).strip()
    if errors:
        return "\n".join(errors).strip()
    return ""


def _clean_runner_reply_lines(raw_lines: list[str], *, mode: str = "pipe") -> str:
    # En modo PTY (TUI interactivo como Freebuff), nunca volcar el framebuffer ASCII crudo al chat.
    if mode == "pty":
        return ""
    cleaned = [_strip_ansi(ln) for ln in raw_lines]
    ndjson_text = _parse_opencode_ndjson(cleaned)
    if ndjson_text is not None:
        return ndjson_text
    # Formatear AGY_ERROR: {...} en un mensaje legible en lugar de volcar el JSON interno
    for ln in cleaned:
        m = _AGY_ERROR_RE.search(ln)
        if m:
            try:
                payload = json.loads(m.group(1))
                short = str(payload.get("short_error") or "").strip()
                if short:
                    return f"Error de conexión o ejecución en Antigravity: {short}"
            except json.JSONDecodeError:
                pass
    without_banners = [ln for ln in cleaned if not _CLI_BANNER_RE.match(ln.strip())]
    body = "\n".join(without_banners).strip()
    if body:
        return body
    return "\n".join(cleaned).strip()


def _publish_chat_reply(snap: dict[str, Any]) -> None:
    """Guarda la salida final del runner como respuesta del agente en el hilo del chat."""
    mode = str(snap.get("mode") or "pipe")
    body = _clean_runner_reply_lines(snap.get("output") or [], mode=mode)
    status = snap.get("status") or ""
    if not body:
        if status == "stopped":
            body = "Ejecución detenida por el usuario."
        elif status == "timeout":
            body = f"Tiempo límite agotado ({snap.get('timeout_s')} s) sin recibir respuesta."
        elif status == "failed":
            body = f"El agente terminó con error (exit {snap.get('exit_code')})."
        elif mode == "pty":
            body = f"{snap.get('agent') or 'El agente'} finalizó sin enviar respuesta."
        else:
            body = "Listo."
    elif status == "timeout":
        body += f"\n\n[Tiempo límite agotado ({snap.get('timeout_s')} s)]"
    try:
        from app.modules.agents.service import USER, create_message
        reply_to = snap.get("reply_to_message_id")
        with session() as conn:
            if reply_to:
                conn.execute(
                    "UPDATE messages SET read_at=COALESCE(read_at, ?), read_by=COALESCE(read_by, ?) WHERE id=?",
                    (now(), snap["agent"], reply_to),
                )
                # Si el agente ya respondió limpiamente vía `orch reply` o MCP `reply_inbox`, no duplicar con stdout crudo
                already = conn.execute(
                    "SELECT id FROM messages WHERE reply_to=? AND sender=? LIMIT 1",
                    (reply_to, snap["agent"]),
                ).fetchone()
                if already:
                    return
            msg = create_message(
                conn,
                body=body[:19500],
                sender=snap["agent"],
                recipient=USER,
                task_id=snap.get("task_id"),
                project_id=snap.get("project_id"),
                reply_to=reply_to,
                kind="answer",
            )
        events.publish("message.created", msg)
    except Exception:  # noqa: BLE001
        pass


def find_enabled_project_for_agent(agent: str, preferred_project: str | None = None) -> str | None:
    """Devuelve el proyecto donde `agent` tiene el ejecutor habilitado (priorizando `preferred_project`)."""
    ag = (agent or "").strip()
    if not ag:
        return None
    perms = _all_perms()
    if preferred_project and bool((perms.get(preferred_project) or {}).get(ag, {}).get("enabled", False)):
        return preferred_project
    for pid, proj_perms in perms.items():
        if isinstance(proj_perms, dict) and bool((proj_perms.get(ag) or {}).get("enabled", False)):
            return pid
    return None


def maybe_wake_agent_for_message(msg: dict[str, Any]) -> dict[str, Any] | None:
    """Despierta automáticamente el CLI headless del agente cuando el usuario le escribe en el chat."""
    if not msg or msg.get("sender") != "Usuario":
        return None
    agent = (msg.get("recipient") or "").strip()
    if not agent or agent in ("Usuario", "*"):
        return None
    pid = find_enabled_project_for_agent(agent, msg.get("project_id"))
    if not pid:
        return None
    enabled, cfg = is_runner_enabled(pid, agent)
    if not enabled:
        return None
    template = list(cfg.get("command") or profiles.default_runner_command(agent))
    if not template:
        return None
    try:
        return start_run(
            project_id=pid,
            agent=agent,
            prompt=str(msg.get("body") or ""),
            task_id=msg.get("task_id"),
            trigger="chat",
            reply_to_message_id=msg.get("id"),
            post_reply=True,
        )
    except Exception as exc:  # noqa: BLE001
        emit_runner_event("error", {"agent": agent, "project_id": pid, "message": str(exc)})
        return None


def _stream_pty_run(
    run_id: str,
    proc: subprocess.Popen,
    master_fd: int,
    prompt_text: str,
    timeout_s: int,
    reply_to_message_id: int | None,
) -> None:
    """Puente PTY + MCP para CLIs TUI interactivas (ej. Freebuff CLI).

    Inyecta el prompt en el pseudo-terminal y vigila si el agente responde limpiamente vía MCP `reply_inbox`.
    """
    deadline = time.monotonic() + timeout_s
    timed_out = False
    replied_via_mcp = False
    reply_ev: threading.Event | None = None
    if reply_to_message_id is not None:
        reply_ev = threading.Event()
        with _lock:
            _reply_events[int(reply_to_message_id)] = reply_ev

    prompt_sent = False
    takeover_sent = False
    first_output_m: float | None = None
    started_m = time.monotonic()
    buf = ""
    prompt_norm = prompt_text.strip()

    def _flush_lines(chunk_text: str) -> None:
        nonlocal buf, first_output_m, takeover_sent
        if first_output_m is None and chunk_text.strip():
            first_output_m = time.monotonic()
        # Freebuff CLI muestra «Enter: take over» si había otra sesión abierta: aceptar automáticamente
        if not takeover_sent and "enter: take over" in _strip_ansi(chunk_text).lower():
            try:
                os.write(master_fd, b"\r")
                takeover_sent = True
            except OSError:
                pass
        buf += chunk_text.replace("\r\n", "\n").replace("\r", "\n")
        while "\n" in buf:
            raw_ln, buf = buf.split("\n", 1)
            clean = _strip_ansi(raw_ln).strip()
            if not clean:
                continue
            # Evitar mostrar el eco de nuestro propio prompt inyectado en el PTY
            if prompt_norm and (clean == prompt_norm or prompt_norm in clean):
                continue
            with _lock:
                r = _runs.get(run_id)
                if r is not None:
                    r["output"].append(clean)
            events.publish("agent_run.output", {"run_id": run_id, "line": clean})
            emit_runner_event("log", {"run_id": run_id, "line": clean}, run_id=run_id)

    try:
        while True:
            if reply_ev is not None and reply_ev.is_set():
                replied_via_mcp = True
                _terminate_proc(proc)
                break
            if time.monotonic() >= deadline:
                timed_out = True
                _terminate_proc(proc)
                break

            # Esperar a que el TUI haya arrancado y montado su input (salida inicial + 1.2 s o máx. 4 s)
            now_m = time.monotonic()
            ready_to_send = (
                (first_output_m is not None and (now_m - first_output_m) >= 1.2)
                or (now_m - started_m) >= 4.0
            )
            if not prompt_sent and prompt_text and ready_to_send:
                try:
                    os.write(master_fd, prompt_text.encode("utf-8", errors="ignore"))
                    time.sleep(0.15)
                    os.write(master_fd, b"\r")
                except OSError:
                    pass
                prompt_sent = True

            rlist, _, _ = select.select([master_fd], [], [], 0.2)
            if master_fd in rlist:
                try:
                    data = os.read(master_fd, 4096)
                except OSError:
                    break
                if not data:
                    break
                _flush_lines(data.decode("utf-8", errors="replace"))
            elif proc.poll() is not None:
                break

        if buf.strip():
            _flush_lines("\n")
    except Exception as exc:  # noqa: BLE001
        emit_runner_event("error", {"run_id": run_id, "message": str(exc)}, run_id=run_id)
    finally:
        try:
            os.close(master_fd)
        except OSError:
            pass
        if reply_to_message_id is not None:
            with _lock:
                _reply_events.pop(int(reply_to_message_id), None)
        rc = proc.wait()
        with _lock:
            _procs.pop(run_id, None)
            r = _runs.get(run_id)
            if r is not None:
                if replied_via_mcp:
                    r["status"] = "completed"
                elif r["status"] == "stopping":
                    r["status"] = "stopped"
                elif timed_out:
                    r["status"] = "timeout"
                elif rc == 0:
                    r["status"] = "completed"
                else:
                    r["status"] = "failed"
                r["exit_code"] = 0 if replied_via_mcp else rc
                r["finished_at"] = now()
        snap = _snapshot(run_id, include_output=True)
        if snap:
            snap_meta = {k: v for k, v in snap.items() if k != "output"}
            events.publish("agent_run.updated", snap_meta)
            if snap_meta["status"] in ("failed", "timeout"):
                emit_runner_event(
                    "error",
                    {"run_id": run_id, "status": snap_meta["status"], "exit_code": snap_meta["exit_code"]},
                    run_id=run_id,
                )
            # Si ya respondió limpiamente vía MCP `reply_inbox`, no duplicar mensaje en el chat
            if snap_meta.get("post_reply") and not replied_via_mcp:
                _publish_chat_reply(snap)
            emit_runner_event("done", snap_meta, run_id=run_id)


def start_run(
    *,
    project_id: str,
    agent: str,
    prompt: str = "",
    task_id: int | None = None,
    trigger: str = "manual",
    timeout_s: int | None = None,
    reply_to_message_id: int | None = None,
    post_reply: bool = False,
    mode: str | None = None,
) -> dict[str, Any]:
    """Lanza el agente configurado en segundo plano en la carpeta del proyecto (requiere activación explícita)."""
    enabled, cfg = is_runner_enabled(project_id, agent)
    if not enabled:
        raise PermissionError(
            f"El ejecutor de agentes está desactivado para «{agent}» en el proyecto «{project_id}». "
            "Actívalo en Ajustes › Configurar agentes."
        )
    proj_path = _resolve_project_path(project_id)
    template = list(cfg.get("command") or profiles.default_runner_command(agent))
    if not template:
        raise ValueError(f"El agente «{agent}» no tiene un comando CLI no interactivo configurado")
    eff_timeout = max(1, min(int(timeout_s or cfg.get("timeout_s") or DEFAULT_TIMEOUT_S), MAX_TIMEOUT_S))
    eff_mode = (mode or cfg.get("mode") or profiles.runner_mode(agent)).strip().lower()
    use_pty = eff_mode == "pty" and _pty is not None and os.name == "posix"
    full_prompt = _build_prompt(prompt, task_id, agent)
    if use_pty:
        argv = [p for p in template if "{prompt}" not in p]
        pty_prompt = full_prompt
        if reply_to_message_id is not None:
            pty_prompt = (
                f"{full_prompt} "
                f"(Al terminar, responde al usuario usando la herramienta MCP reply_inbox con message_id={reply_to_message_id} y agent=\"{agent}\")"
            )
    else:
        argv = _inject_opencode_model(_build_argv(template, full_prompt))
        pty_prompt = ""

    run_id = uuid.uuid4().hex[:12]
    aug_path = _augmented_path()
    env = {
        **os.environ,
        "PATH": aug_path,
        "ORCH_AGENT": agent,
        "X_ORCH_AGENT": agent,
        "ORCH_PROJECT": project_id,
        "ORCH_RUN_ID": run_id,
        "NO_COLOR": "1",
    }
    if task_id:
        env["ORCH_TASK_ID"] = str(task_id)

    resolved_bin = _resolve_binary(argv[0], aug_path)
    exec_argv = [resolved_bin, *argv[1:]] if resolved_bin else argv

    master_fd: int | None = None
    try:
        if use_pty and _pty is not None:
            master_fd, slave_fd = _pty.openpty()
            try:
                # Dar tamaño real de terminal (40x120) y TERM para que TUIs (Ink/Freebuff) monten su input
                if _fcntl is not None and _termios is not None:
                    try:
                        _fcntl.ioctl(slave_fd, _termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
                    except OSError:
                        pass
                pty_env = {**env, "TERM": "xterm-256color", "COLUMNS": "120", "LINES": "40"}
                proc = subprocess.Popen(
                    exec_argv,
                    cwd=str(proj_path),
                    env=pty_env,
                    stdin=slave_fd,
                    stdout=slave_fd,
                    stderr=slave_fd,
                    close_fds=True,
                    start_new_session=True,
                )
            finally:
                os.close(slave_fd)
        else:
            proc = subprocess.Popen(
                exec_argv,
                cwd=str(proj_path),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                start_new_session=(os.name == "posix"),
            )
    except FileNotFoundError as exc:
        if master_fd is not None:
            try:
                os.close(master_fd)
            except OSError:
                pass
        raise RuntimeError(f"No se encontró el ejecutable «{argv[0]}» en este equipo") from exc

    rec = {
        "id": run_id,
        "project_id": project_id,
        "agent": agent,
        "task_id": task_id,
        "trigger": trigger,
        "command": argv[0],
        "mode": "pty" if use_pty else "pipe",
        "status": "running",
        "timeout_s": eff_timeout,
        "exit_code": None,
        "started_at": now(),
        "finished_at": "",
        "reply_to_message_id": reply_to_message_id,
        "post_reply": bool(post_reply),
        "output": deque(maxlen=MAX_OUTPUT_LINES),
    }
    with _lock:
        _runs[run_id] = rec
        _procs[run_id] = proc
        _order.append(run_id)

    snap = _snapshot(run_id, include_output=False)
    if snap:
        events.publish("agent_run.updated", snap)
        emit_runner_event("status", snap, run_id=run_id)
    if use_pty and master_fd is not None:
        threading.Thread(
            target=_stream_pty_run,
            args=(run_id, proc, master_fd, pty_prompt, eff_timeout, reply_to_message_id),
            name=f"agent-pty-{run_id}",
            daemon=True,
        ).start()
    else:
        threading.Thread(target=_stream_run, args=(run_id, proc, eff_timeout), name=f"agent-run-{run_id}", daemon=True).start()
    return _snapshot(run_id, include_output=True) or {}


def stop_run(run_id: str) -> dict[str, Any]:
    with _lock:
        r = _runs.get(run_id)
        proc = _procs.get(run_id)
        if not r:
            raise KeyError(f"Ejecución «{run_id}» no encontrada")
        if proc is not None and proc.poll() is None:
            r["status"] = "stopping"
    if proc is not None:
        _terminate_proc(proc)
    snap = _snapshot(run_id, include_output=True) or {}
    emit_runner_event("status", {k: v for k, v in snap.items() if k != "output"}, run_id=run_id)
    return snap


async def stream_run_events(
    run_id: str,
    *,
    heartbeat_s: float = DEFAULT_HEARTBEAT_S,
    stop_on_disconnect: bool = False,
) -> AsyncIterator[str]:
    """Generador SSE para `GET /api/agents/runner/{run_id}/stream` (#1177 CA-01).

    Emite eventos tipados (`status`, `log`, `reservation`, `review`, `barrier`, `error`, `done`)
    con heartbeat cada `heartbeat_s` s y limpieza garantizada (`killpg` vía `stop_run`) si `stop_on_disconnect=True`.
    """
    snap = _snapshot(run_id, include_output=True)
    if not snap:
        raise KeyError(f"Ejecución «{run_id}» no encontrada")

    sub_q: queue.Queue = queue.Queue(maxsize=500)
    with _lock:
        _run_subscribers.setdefault(run_id, []).append(sub_q)

    def _fmt(ev_type: str, data: dict[str, Any]) -> str:
        return f"event: {ev_type}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    finished_states = {"completed", "failed", "stopped", "timeout"}
    try:
        header = {k: v for k, v in snap.items() if k != "output"}
        yield _fmt("status", {"type": "status", "run_id": run_id, **header})
        for line in snap.get("output") or []:
            yield _fmt("log", {"type": "log", "run_id": run_id, "line": line})
        if snap.get("status") in finished_states:
            yield _fmt("done", {"type": "done", "run_id": run_id, **header})
            return

        last_hb = time.monotonic()
        hb_interval = max(0.05, float(heartbeat_s))
        while True:
            try:
                ev_type, data = await asyncio.to_thread(sub_q.get, True, min(0.5, hb_interval))
                yield _fmt(ev_type, data)
                last_hb = time.monotonic()
                if ev_type == "done":
                    return
            except queue.Empty:
                cur = _snapshot(run_id, include_output=False)
                if cur and cur.get("status") in finished_states:
                    yield _fmt("done", {"type": "done", "run_id": run_id, **cur})
                    return
                if time.monotonic() - last_hb >= hb_interval:
                    yield ": heartbeat\n\n"
                    last_hb = time.monotonic()
    except (asyncio.CancelledError, GeneratorExit):
        if stop_on_disconnect:
            try:
                stop_run(run_id)
            except KeyError:
                pass
        raise
    finally:
        with _lock:
            subs = _run_subscribers.get(run_id)
            if subs and sub_q in subs:
                subs.remove(sub_q)
            if subs == []:
                _run_subscribers.pop(run_id, None)
