"""#1177 Fase 4: Barrera de commit compartida multi-agente con aislamiento opcional por git worktree.

Precondiciones estrictas antes del commit:
  1. Todos los ciclos de revisión del lote (`batch_id`) están en `APPROVED`.
  2. Hay 0 reservas dinámicas de archivos activas en el proyecto.
  3. El comando de tests previo (`test_command`) termina con `exit_code == 0`.

Reglas de seguridad:
  - Nunca usa `--no-verify` ni `shell=True`; respeta estrictamente `git_guard` propagando `ORCH_AGENT`.
  - Si `require_human_confirmation=True`, pausa en `AWAITING_CONFIRMATION` hasta confirmación explícita del usuario.
  - Si fallan los tests o el commit, transiciona a `ESCALATED` conservando intacto el working tree / diff.
"""
from __future__ import annotations

import os
import subprocess
import threading
import uuid
from pathlib import Path
from typing import Any, Literal

from app.core.events import publish
from app.db import now
from app.modules.agents import review_cycle
from app.modules.agents.runner import emit_runner_event
from app.modules.tasks.file_locks import lock_manager
from app.modules.tasks.repository import row, session

BarrierState = Literal[
    "PENDING",
    "AWAITING_CONFIRMATION",
    "RUNNING_TESTS",
    "COMMITTED",
    "ESCALATED",
    "STOPPED",
]

_lock = threading.Lock()
_barriers: dict[str, dict[str, Any]] = {}


def reset_barriers() -> None:
    with _lock:
        _barriers.clear()


def _resolve_repo_path(project_id: str, override_path: str = "") -> Path:
    if override_path:
        p = Path(os.path.expanduser(override_path))
        if p.is_dir():
            return p
        raise ValueError(f"Ruta de repositorio inválida: {p}")
    with session() as conn:
        rec = conn.execute("SELECT path FROM projects WHERE id=?", (project_id,)).fetchone()
        raw = row(rec)["path"] if rec else ""
    if not raw:
        raise ValueError(f"Proyecto «{project_id}» no encontrado")
    p = Path(os.path.expanduser(raw))
    if not p.is_dir():
        raise ValueError(f"Carpeta del proyecto no encontrada: {p}")
    return p


def _notify_user(project_id: str, body: str, task_id: int | None = None) -> None:
    try:
        from app.modules.agents.service import create_message
        with session() as conn:
            msg = create_message(
                conn,
                body=body,
                sender="Spec2Ship",
                recipient="Usuario",
                task_id=task_id,
                project_id=project_id,
                kind="question",
            )
        publish("message.created", msg)
    except Exception:  # noqa: BLE001
        pass


def create_agent_worktree(repo_path: Path, agent: str, branch_name: str, worktree_dir: Path) -> dict[str, Any]:
    """Crea un git worktree aislado para un agente sin tocar el árbol principal."""
    worktree_dir.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(
        ["git", "-C", str(repo_path), "worktree", "add", "-b", branch_name, str(worktree_dir)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if res.returncode != 0:
        raise RuntimeError(f"No se pudo crear worktree para {agent}: {(res.stderr or res.stdout).strip()}")
    return {"agent": agent, "branch": branch_name, "path": str(worktree_dir)}


def remove_agent_worktree(repo_path: Path, worktree_dir: Path) -> None:
    subprocess.run(
        ["git", "-C", str(repo_path), "worktree", "remove", "--force", str(worktree_dir)],
        capture_output=True,
        text=True,
        timeout=30,
    )


def _check_preconditions(project_id: str, batch_id: str) -> list[str]:
    errors: list[str] = []
    if batch_id:
        ok, cycles = review_cycle.batch_all_approved(batch_id)
        if not cycles:
            errors.append(f"El lote «{batch_id}» no tiene ciclos de revisión registrados")
        elif not ok:
            pending = [f"{c['id']}({c['state']})" for c in cycles if c["state"] != "APPROVED"]
            errors.append(f"No todos los agentes están en APPROVED: {', '.join(pending)}")
    active_locks = lock_manager.active_count_sync(project_id)
    if active_locks > 0:
        errors.append(f"Hay {active_locks} reserva(s) de archivo activa(s); deben liberarse antes del commit")
    return errors


def _copy(rec: dict[str, Any]) -> dict[str, Any]:
    out = dict(rec)
    out["test_command"] = list(rec.get("test_command") or [])
    out["files"] = list(rec.get("files") or [])
    return out


def list_barriers(project_id: str = "") -> list[dict[str, Any]]:
    with _lock:
        items = [_copy(b) for b in _barriers.values()]
    if project_id:
        items = [b for b in items if b["project_id"] == project_id]
    items.sort(key=lambda b: b["updated_at"], reverse=True)
    return items


def get_barrier(barrier_id: str) -> dict[str, Any] | None:
    with _lock:
        b = _barriers.get(barrier_id)
        return _copy(b) if b else None


def create_barrier(
    *,
    project_id: str,
    batch_id: str = "",
    commit_message: str,
    agent: str = "Antigravity",
    task_id: int | None = None,
    test_command: list[str] | None = None,
    files: list[str] | None = None,
    require_human_confirmation: bool = False,
    repo_path: str = "",
) -> dict[str, Any]:
    if not (commit_message or "").strip():
        raise ValueError("Debes indicar un mensaje de commit")
    if "--no-verify" in commit_message:
        raise ValueError("No se permite --no-verify en la barrera de commit")
    bid = uuid.uuid4().hex[:12]
    rec: dict[str, Any] = {
        "id": bid,
        "project_id": project_id,
        "batch_id": batch_id,
        "task_id": task_id,
        "agent": agent or "Antigravity",
        "commit_message": commit_message.strip(),
        "test_command": [str(c) for c in (test_command or []) if str(c).strip()],
        "files": [str(f) for f in (files or []) if str(f).strip()],
        "require_human_confirmation": bool(require_human_confirmation),
        "human_confirmed": False,
        "repo_path": repo_path,
        "state": "PENDING",
        "commit_sha": "",
        "test_exit_code": None,
        "test_output": "",
        "error": "",
        "created_at": now(),
        "updated_at": now(),
    }
    with _lock:
        _barriers[bid] = rec
        snap = _copy(rec)
    emit_runner_event("barrier", {"action": "created", **snap})
    return snap


def execute_barrier(barrier_id: str, *, confirm: bool = False) -> dict[str, Any]:
    """Evalúa precondiciones, ejecuta tests previos y realiza el commit respetando git_guard."""
    with _lock:
        rec = _barriers.get(barrier_id)
        if not rec:
            raise KeyError(f"Barrera «{barrier_id}» no encontrada")
        if rec["state"] in ("COMMITTED", "STOPPED"):
            return _copy(rec)
        if confirm:
            rec["human_confirmed"] = True
        snap_in = _copy(rec)

    # 1. Validar precondiciones: todos APPROVED y 0 reservas activas
    pre_errors = _check_preconditions(snap_in["project_id"], snap_in["batch_id"])
    if pre_errors:
        raise ValueError("; ".join(pre_errors))

    # 2. Pausa humana opcional
    if snap_in["require_human_confirmation"] and not snap_in["human_confirmed"]:
        with _lock:
            rec = _barriers[barrier_id]
            rec["state"] = "AWAITING_CONFIRMATION"
            rec["updated_at"] = now()
            snap = _copy(rec)
        _notify_user(
            snap["project_id"],
            f"[Barrera de commit #{snap['id']}] Precondiciones listas (APPROVED, 0 locks). Confirma en Agentes › Ejecutor para ejecutar tests y commit.",
            task_id=snap["task_id"],
        )
        emit_runner_event("barrier", {"action": "awaiting_confirmation", **snap})
        return snap

    repo = _resolve_repo_path(snap_in["project_id"], snap_in["repo_path"])

    # 3. Ejecutar tests previos (exit 0 obligatorio)
    if snap_in["test_command"]:
        with _lock:
            rec = _barriers[barrier_id]
            rec["state"] = "RUNNING_TESTS"
            rec["updated_at"] = now()
            snap_rt = _copy(rec)
        emit_runner_event("barrier", {"action": "running_tests", **snap_rt})

        t_res = subprocess.run(
            snap_in["test_command"],
            cwd=str(repo),
            capture_output=True,
            text=True,
            timeout=300,
        )
        combined = ((t_res.stdout or "") + "\n" + (t_res.stderr or "")).strip()[-4000:]
        if t_res.returncode != 0:
            with _lock:
                rec = _barriers[barrier_id]
                rec["state"] = "ESCALATED"
                rec["test_exit_code"] = t_res.returncode
                rec["test_output"] = combined
                rec["error"] = f"Tests previos fallaron (exit {t_res.returncode}); diff conservado intacto."
                rec["updated_at"] = now()
                snap_err = _copy(rec)
            _notify_user(
                snap_err["project_id"],
                f"[Barrera de commit #{snap_err['id']} · ESCALATED] Los tests previos fallaron (exit {t_res.returncode}). El diff se conservó intacto.",
                task_id=snap_err["task_id"],
            )
            emit_runner_event("barrier", {"action": "escalated", **snap_err})
            return snap_err
        with _lock:
            _barriers[barrier_id]["test_exit_code"] = 0
            _barriers[barrier_id]["test_output"] = combined

    # 4. Stage + commit respetando git_guard (sin --no-verify y con ORCH_AGENT)
    env = {**os.environ, "ORCH_AGENT": snap_in["agent"], "X_ORCH_AGENT": snap_in["agent"]}
    add_cmd = ["git", "-C", str(repo), "add", "--", *snap_in["files"]] if snap_in["files"] else ["git", "-C", str(repo), "add", "-A"]
    add_res = subprocess.run(add_cmd, env=env, capture_output=True, text=True, timeout=30)
    if add_res.returncode != 0:
        with _lock:
            rec = _barriers[barrier_id]
            rec["state"] = "ESCALATED"
            rec["error"] = f"git add falló: {(add_res.stderr or add_res.stdout).strip()}"
            rec["updated_at"] = now()
            snap_err = _copy(rec)
        emit_runner_event("barrier", {"action": "escalated", **snap_err})
        return snap_err

    c_res = subprocess.run(
        ["git", "-C", str(repo), "commit", "-m", snap_in["commit_message"]],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if c_res.returncode != 0:
        with _lock:
            rec = _barriers[barrier_id]
            rec["state"] = "ESCALATED"
            rec["error"] = f"git commit rechazado (respetando git_guard): {(c_res.stderr or c_res.stdout).strip()}"
            rec["updated_at"] = now()
            snap_err = _copy(rec)
        _notify_user(
            snap_err["project_id"],
            f"[Barrera de commit #{snap_err['id']} · ESCALATED] Commit rechazado: {snap_err['error']}",
            task_id=snap_err["task_id"],
        )
        emit_runner_event("barrier", {"action": "escalated", **snap_err})
        return snap_err

    sha_res = subprocess.run(["git", "-C", str(repo), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=10)
    sha = sha_res.stdout.strip() if sha_res.returncode == 0 else ""

    with _lock:
        rec = _barriers[barrier_id]
        rec["state"] = "COMMITTED"
        rec["commit_sha"] = sha
        rec["error"] = ""
        rec["updated_at"] = now()
        snap_ok = _copy(rec)
    emit_runner_event("barrier", {"action": "committed", **snap_ok})
    return snap_ok


def stop_barrier(barrier_id: str) -> dict[str, Any]:
    with _lock:
        rec = _barriers.get(barrier_id)
        if not rec:
            raise KeyError(f"Barrera «{barrier_id}» no encontrada")
        rec["state"] = "STOPPED"
        rec["updated_at"] = now()
        snap = _copy(rec)
    emit_runner_event("barrier", {"action": "stopped", **snap})
    return snap
