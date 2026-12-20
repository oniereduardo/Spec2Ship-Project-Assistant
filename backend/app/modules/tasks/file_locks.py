"""S2S-108: reservas de archivos para que varios agentes trabajen a la vez sin pisarse.

Una tarea en implementación (`in_progress` o `testing`) reserva sus archivos: los de su plan (sección 2 y alcance
técnico), los que ya tiene vinculados (`files`, relevos y `orch files claim`) y los de sus commits. Un agente no modifica
un archivo reservado por la tarea de otro agente: lo comprueba con `orch files check` (GLOBAL_MULTI_AGENT_COORDINATION_
STANDARD, core-rules/06). La reserva se libera sola cuando la tarea sale de implementación.
"""
from __future__ import annotations

import asyncio
import fnmatch
import posixpath
import re
import subprocess
import time
from collections import deque
from pathlib import Path
from typing import Any, Iterable, Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field

from app.core.events import publish
from app.modules.projects.service import get_project_or_404

from .repository import row, rows, session

ACTIVE = ("in_progress", "testing")
DEFAULT_LOCK_TTL_S = 150.0
MIN_LOCK_TTL_S = 120.0
MAX_LOCK_TTL_S = 180.0
_TOKEN = re.compile(r"`([A-Za-z0-9_.\-/*]+)`")
_SECTION2 = re.compile(r"##\s*2\.\s*Alcance[^\n]*\n(.*?)(?=\n##\s*\d+\.|\Z)", re.S | re.I)


class FilesCheckIn(BaseModel):
    project_id: str
    agent: str = ""
    files: list[str] = Field(default_factory=list, max_length=2000)


class FilesClaimIn(BaseModel):
    files: list[str] = Field(..., min_length=1, max_length=500)
    agent: str = ""


def normalize(path: str, root: str = "") -> str:
    """Ruta relativa a la raíz del proyecto, con `/` (en Windows también)."""
    p = (path or "").strip().strip("`").replace("\\", "/")
    if root:
        r = root.replace("\\", "/").rstrip("/") + "/"
        if p.startswith(r):
            p = p[len(r):]
    while p.startswith("./"):
        p = p[2:]
    return p


def _path_like(tok: str) -> bool:
    if tok.startswith(("/", "~", "http")) or ".." in tok:
        return False
    return "/" in tok or bool(re.search(r"\.[A-Za-z]{1,5}$", tok) and not re.fullmatch(r"[\d.]+", tok))


def _plan_paths(plan: str) -> list[str]:
    m = _SECTION2.search(plan or "")
    return [tok for tok in _TOKEN.findall(m.group(1))] if m else []


def task_paths(conn, t: dict, root: str = "", with_commits: bool = True) -> list[str]:
    """Archivos que reserva una tarea (aunque no esté en implementación: sirve para avisar en `claim`)."""
    found: list[str] = list(t.get("files") or [])
    found += [s.get("path", "") for s in (t.get("technical_scope") or []) if isinstance(s, dict)]
    found += _plan_paths(t.get("plan") or "")
    for lg in rows(conn.execute("SELECT data FROM task_logs WHERE task_id=? AND kind IN ('handoff','status','note')",
                                (t["id"],))):
        data = lg.get("data") or {}
        if isinstance(data, dict):
            found += [f for f in (data.get("files") or []) if isinstance(f, str)]
    if with_commits and t.get("code"):
        found += _commit_files(t["id"])
    out = list(dict.fromkeys(p for p in (normalize(p, root) for p in found if p) if p and _path_like(p)))
    return _resolve_bare_names(out, root)


_REPO_FILES: dict[str, tuple[float, dict[str, list[str]]]] = {}


def _repo_files_by_name(root: str) -> dict[str, list[str]]:
    """Archivos versionados del repositorio por nombre (`git ls-files`), en caché 30 s. Vacío si no es un repo git."""
    hit = _REPO_FILES.get(root)
    if hit and time.monotonic() - hit[0] < 30:
        return hit[1]
    by_name: dict[str, list[str]] = {}
    try:
        res = subprocess.run(["git", "-C", root, "ls-files", "--full-name"], capture_output=True, text=True, timeout=10)
        top = subprocess.run(["git", "-C", root, "rev-parse", "--show-prefix"], capture_output=True, text=True, timeout=10)
        prefix = top.stdout.strip() if top.returncode == 0 else ""
        if res.returncode == 0:
            for f in res.stdout.splitlines():
                if prefix and not f.startswith(prefix):
                    continue  # el proyecto es una subcarpeta del repositorio: solo sus archivos
                rel = f[len(prefix):]
                by_name.setdefault(rel.rsplit("/", 1)[-1], []).append(rel)
    except (OSError, subprocess.SubprocessError):
        pass
    _REPO_FILES[root] = (time.monotonic(), by_name)
    return by_name


def _resolve_bare_names(paths: list[str], root: str) -> list[str]:
    """Un nombre suelto sin carpeta (`router.py`) no es una ruta: se descarta si ya hay una ruta reservada que acaba en
    él, se queda si existe en la raíz del proyecto (`README.md`) y, si en el repositorio hay un único archivo con ese
    nombre, se cambia por su ruta. Si hay varios o ninguno, se descarta: no se sabe a cuál se refiere (S2S-111)."""
    full = [p for p in paths if "/" in p]
    out: list[str] = []
    for p in paths:
        if "/" in p or any(ch in p for ch in "*?["):
            out.append(p)
            continue
        if any(f.endswith("/" + p) for f in full):
            continue
        if not root:
            out.append(p)
            continue
        if (Path(root) / p).is_file():
            out.append(p)
            continue
        matches = _repo_files_by_name(root).get(p, [])
        if len(matches) == 1:
            out.append(matches[0])
    return list(dict.fromkeys(out))


def _commit_files(task_id: int) -> list[str]:
    from .service import list_task_commits
    try:
        return list(list_task_commits(task_id, limit=50).get("files") or [])
    except Exception:  # noqa: BLE001 — sin git o sin repo: solo cuentan las demás fuentes
        return []


def matches(path: str, lock: str) -> bool:
    """`path` está cubierto por la reserva `lock` (archivo igual, carpeta que lo contiene o patrón glob)."""
    if path == lock:
        return True
    if any(c in lock for c in "*?["):
        return fnmatch.fnmatch(path, lock)
    base = lock.rstrip("/")
    return path.startswith(base + "/") or lock.startswith(path.rstrip("/") + "/")


def locks(conn, project_id: str, root: str = "", exclude_agent: str = "", exclude_task: Optional[int] = None) -> list[dict]:
    out: list[dict] = []
    for t in rows(conn.execute(
            "SELECT * FROM tasks WHERE project_id=? AND parent_id IS NULL AND deleted_at IS NULL AND status IN (?,?) "
            "ORDER BY id", (project_id, *ACTIVE))):
        if (exclude_agent and t["agent"] == exclude_agent) or t["id"] == exclude_task:
            continue
        for p in task_paths(conn, t, root):
            out.append({"path": p, "task_id": t["id"], "code": t["code"], "title": t["title"], "agent": t["agent"],
                        "status": t["status"]})
    return out


def conflicts(paths: Iterable[str], held: list[dict]) -> list[dict]:
    out = []
    for p in paths:
        for lk in held:
            if matches(p, lk["path"]):
                out.append({"path": p, "lock": lk["path"], **{k: lk[k] for k in ("task_id", "code", "title", "agent", "status")}})
    return out


def describe(found: list[dict]) -> list[str]:
    by_task: dict[Any, list[str]] = {}
    for c in found:
        by_task.setdefault((c["code"] or f"#{c['task_id']}", c["agent"] or "sin agente", c["status"]), []).append(c["path"])
    return [f"{', '.join(sorted(set(ps)))} reservado por {ref} ({agent}, {status})" for (ref, agent, status), ps in by_task.items()]


# ---------------------------------------------------------------- endpoints
def list_file_locks(project_id: str, exclude_agent: str = ""):
    with session() as conn:
        p = get_project_or_404(conn, project_id)
        return {"project_id": project_id, "locks": locks(conn, project_id, p["path"], exclude_agent=exclude_agent)}


def check_files(body: FilesCheckIn):
    """Conflictos de `files` con las reservas de tareas en implementación de **otros** agentes (CA-05)."""
    with session() as conn:
        p = get_project_or_404(conn, body.project_id)
        wanted = [normalize(f, p["path"]) for f in body.files if f.strip()]
        found = conflicts(wanted, locks(conn, body.project_id, p["path"], exclude_agent=body.agent))
    return {"ok": not found, "conflicts": found, "messages": describe(found)}


def claim_files(task_id: int, body: FilesClaimIn):
    """Reserva archivos para una tarea (se suman a `files`). Avisa si otro agente ya los reserva."""
    from .service import _patch, get_task_or_404
    with session() as conn:
        t = get_task_or_404(conn, task_id)
        p = get_project_or_404(conn, t["project_id"])
        new = [normalize(f, p["path"]) for f in body.files if f.strip()]
        found = conflicts(new, locks(conn, t["project_id"], p["path"], exclude_agent=t["agent"], exclude_task=task_id))
        t = _patch(conn, task_id, {"files": list(dict.fromkeys([*(t.get("files") or []), *new]))},
                   note=f"Archivos reservados: {', '.join(new)}", agent=body.agent or t["agent"])
    publish("task.updated", t)
    return {**t, "warnings": describe(found)} if found else t


def claim_warnings(conn, t: dict, agent: str) -> list[str]:
    """Al empezar una tarea: archivos de su plan que ya reserva la tarea de otro agente."""
    p = row(conn.execute("SELECT path FROM projects WHERE id=?", (t["project_id"],)).fetchone()) or {}
    root = p.get("path", "")
    mine = task_paths(conn, t, root, with_commits=False)
    return describe(conflicts(mine, locks(conn, t["project_id"], root, exclude_agent=agent, exclude_task=t["id"])))


# ───────────────────────── #1177 Fase 2: Cola FIFO + TTL anti-deadlock ─────────────────────────

def safe_posix_path(path: str, root: str = "") -> str:
    """Normaliza una ruta a POSIX relativo y rechaza cualquier intento de escape (`..` o absoluta externa)."""
    raw = (path or "").strip().strip("`")
    if not raw or "\x00" in raw:
        raise ValueError("Ruta vacía o inválida")
    p = raw.replace("\\", "/")
    if root:
        r = root.replace("\\", "/").rstrip("/") + "/"
        if p.startswith(r):
            p = p[len(r):]
    if p.startswith(("/", "~")) or re.match(r"^[A-Za-z]:/", p):
        raise ValueError(f"Ruta absoluta o fuera del proyecto no permitida: {path}")
    # Verificar segmentos '..' antes y después de normpath para bloquear escapes
    parts = [seg for seg in p.split("/") if seg not in ("", ".")]
    if any(seg == ".." for seg in parts):
        raise ValueError(f"Escape de directorio ('..') no permitido: {path}")
    norm = posixpath.normpath("/".join(parts))
    if not norm or norm in (".", "..") or norm.startswith("../") or norm.startswith("/"):
        raise ValueError(f"Ruta fuera del proyecto no permitida: {path}")
    return norm


def _emit_reservation(payload: dict[str, Any]) -> None:
    try:
        from app.modules.agents.runner import emit_runner_event
        emit_runner_event("reservation", payload, run_id=payload.get("run_id"))
    except Exception:  # noqa: BLE001
        publish("runner.reservation", payload)


def _notify_inbox(project_id: str, agent: str, body: str, task_id: int | None = None) -> None:
    if not agent or agent in ("Usuario", "*"):
        return
    try:
        from app.modules.agents.service import create_message
        with session() as conn:
            msg = create_message(
                conn,
                body=body,
                sender="Spec2Ship",
                recipient=agent,
                task_id=task_id,
                project_id=project_id,
                kind="comment",
            )
        publish("message.created", msg)
    except Exception:  # noqa: BLE001
        pass


class _DynamicLockManager:
    """Gestor atómico en memoria de reservas por ruta con cola FIFO y TTL renovable (#1177 CA-02)."""

    def __init__(self) -> None:
        self._locks: dict[tuple[str, str], dict[str, Any]] = {}
        self._queues: dict[tuple[str, str], deque[dict[str, Any]]] = {}
        self._async_locks: dict[int, asyncio.Lock] = {}

    def _get_lock(self) -> asyncio.Lock:
        loop_id = id(asyncio.get_running_loop())
        lk = self._async_locks.get(loop_id)
        if lk is None:
            lk = asyncio.Lock()
            self._async_locks[loop_id] = lk
        return lk

    def reset(self) -> None:
        self._locks.clear()
        self._queues.clear()

    def _promote_locked(self, key: tuple[str, str], *, reason: str, prev_agent: str) -> dict[str, Any] | None:
        project_id, norm_path = key
        q = self._queues.get(key)
        if not q:
            self._queues.pop(key, None)
            return None
        nxt = q.popleft()
        if not q:
            self._queues.pop(key, None)
        now_m = time.monotonic()
        ttl = float(nxt.get("ttl_s") or DEFAULT_LOCK_TTL_S)
        entry = {
            "project_id": project_id,
            "path": norm_path,
            "agent": nxt["agent"],
            "task_id": nxt.get("task_id"),
            "run_id": nxt.get("run_id"),
            "acquired_at": now_m,
            "expires_at": now_m + ttl,
            "ttl_s": ttl,
        }
        self._locks[key] = entry
        note = (
            f"Ruta `{norm_path}` liberada por {prev_agent} ({reason}): ahora tienes la reserva activa "
            f"(TTL {int(ttl)} s)."
        )
        _notify_inbox(project_id, entry["agent"], note, task_id=entry.get("task_id"))
        _emit_reservation({
            "action": "promoted",
            "reason": reason,
            "project_id": project_id,
            "path": norm_path,
            "agent": entry["agent"],
            "previous_agent": prev_agent,
            "task_id": entry.get("task_id"),
            "run_id": entry.get("run_id"),
            "ttl_s": ttl,
            "queue_length": len(self._queues.get(key) or ()),
        })
        return entry

    def _sweep_locked(self, now_m: float | None = None) -> list[dict[str, Any]]:
        now_m = time.monotonic() if now_m is None else now_m
        expired: list[dict[str, Any]] = []
        for key in list(self._locks.keys()):
            entry = self._locks.get(key)
            if not entry or entry["expires_at"] > now_m:
                continue
            self._locks.pop(key, None)
            project_id, norm_path = key
            prev_agent = entry["agent"]
            _emit_reservation({
                "action": "expired",
                "project_id": project_id,
                "path": norm_path,
                "agent": prev_agent,
                "task_id": entry.get("task_id"),
                "run_id": entry.get("run_id"),
            })
            promoted = self._promote_locked(key, reason="TTL expirado", prev_agent=prev_agent)
            expired.append({
                "project_id": project_id,
                "path": norm_path,
                "expired_agent": prev_agent,
                "promoted_agent": promoted["agent"] if promoted else None,
            })
        return expired

    async def acquire(
        self,
        *,
        project_id: str,
        path: str,
        agent: str,
        task_id: int | None = None,
        run_id: str | None = None,
        ttl_s: float = DEFAULT_LOCK_TTL_S,
        enforce_ttl_bounds: bool = True,
        root: str = "",
    ) -> dict[str, Any]:
        norm = safe_posix_path(path, root)
        ag = (agent or "").strip()
        if not ag:
            raise ValueError("Debes indicar el agente solicitante")
        eff_ttl = float(ttl_s)
        if enforce_ttl_bounds:
            eff_ttl = max(MIN_LOCK_TTL_S, min(eff_ttl, MAX_LOCK_TTL_S))
        else:
            eff_ttl = max(0.05, min(eff_ttl, MAX_LOCK_TTL_S))
        key = (project_id, norm)

        async with self._get_lock():
            self._sweep_locked()
            cur = self._locks.get(key)
            now_m = time.monotonic()
            if cur is None:
                entry = {
                    "project_id": project_id,
                    "path": norm,
                    "agent": ag,
                    "task_id": task_id,
                    "run_id": run_id,
                    "acquired_at": now_m,
                    "expires_at": now_m + eff_ttl,
                    "ttl_s": eff_ttl,
                }
                self._locks[key] = entry
                _emit_reservation({
                    "action": "acquired",
                    "project_id": project_id,
                    "path": norm,
                    "agent": ag,
                    "task_id": task_id,
                    "run_id": run_id,
                    "ttl_s": eff_ttl,
                })
                return {
                    "status": "acquired",
                    "path": norm,
                    "agent": ag,
                    "ttl_s": eff_ttl,
                    "remaining_s": round(eff_ttl, 2),
                    "position": 0,
                }
            if cur["agent"] == ag:
                cur["expires_at"] = now_m + eff_ttl
                cur["ttl_s"] = eff_ttl
                if task_id is not None:
                    cur["task_id"] = task_id
                _emit_reservation({
                    "action": "renewed",
                    "project_id": project_id,
                    "path": norm,
                    "agent": ag,
                    "task_id": cur.get("task_id"),
                    "run_id": cur.get("run_id"),
                    "ttl_s": eff_ttl,
                })
                return {
                    "status": "renewed",
                    "path": norm,
                    "agent": ag,
                    "ttl_s": eff_ttl,
                    "remaining_s": round(eff_ttl, 2),
                    "position": 0,
                }

            q = self._queues.setdefault(key, deque())
            pos = next((idx + 1 for idx, item in enumerate(q) if item["agent"] == ag), None)
            if pos is None:
                q.append({
                    "agent": ag,
                    "task_id": task_id,
                    "run_id": run_id,
                    "ttl_s": eff_ttl,
                    "queued_at": now_m,
                })
                pos = len(q)
            _emit_reservation({
                "action": "queued",
                "project_id": project_id,
                "path": norm,
                "agent": ag,
                "holder": cur["agent"],
                "position": pos,
                "queue_length": len(q),
                "task_id": task_id,
                "run_id": run_id,
            })
            return {
                "status": "queued",
                "path": norm,
                "agent": ag,
                "holder": cur["agent"],
                "position": pos,
                "queue_length": len(q),
                "holder_remaining_s": round(max(0.0, cur["expires_at"] - now_m), 2),
            }

    async def renew(
        self,
        *,
        project_id: str,
        path: str,
        agent: str,
        ttl_s: float = DEFAULT_LOCK_TTL_S,
        enforce_ttl_bounds: bool = True,
        root: str = "",
    ) -> dict[str, Any]:
        norm = safe_posix_path(path, root)
        eff_ttl = max(MIN_LOCK_TTL_S, min(float(ttl_s), MAX_LOCK_TTL_S)) if enforce_ttl_bounds else max(0.05, float(ttl_s))
        key = (project_id, norm)
        async with self._get_lock():
            self._sweep_locked()
            cur = self._locks.get(key)
            if not cur or cur["agent"] != agent:
                raise HTTPException(409, f"El agente «{agent}» no posee la reserva activa de `{norm}`")
            now_m = time.monotonic()
            cur["expires_at"] = now_m + eff_ttl
            cur["ttl_s"] = eff_ttl
            _emit_reservation({
                "action": "renewed",
                "project_id": project_id,
                "path": norm,
                "agent": agent,
                "ttl_s": eff_ttl,
            })
            return {"status": "renewed", "path": norm, "agent": agent, "ttl_s": eff_ttl}

    async def release(
        self,
        *,
        project_id: str,
        path: str,
        agent: str,
        root: str = "",
    ) -> dict[str, Any]:
        norm = safe_posix_path(path, root)
        key = (project_id, norm)
        async with self._get_lock():
            self._sweep_locked()
            cur = self._locks.get(key)
            if cur and cur["agent"] == agent:
                self._locks.pop(key, None)
                _emit_reservation({
                    "action": "released",
                    "project_id": project_id,
                    "path": norm,
                    "agent": agent,
                    "task_id": cur.get("task_id"),
                })
                promoted = self._promote_locked(key, reason="liberación explícita", prev_agent=agent)
                return {
                    "status": "released",
                    "path": norm,
                    "agent": agent,
                    "promoted_agent": promoted["agent"] if promoted else None,
                }
            # Si el agente estaba en cola, retirarlo de la cola FIFO
            q = self._queues.get(key)
            if q:
                before = len(q)
                kept = deque(item for item in q if item["agent"] != agent)
                if len(kept) != before:
                    if kept:
                        self._queues[key] = kept
                    else:
                        self._queues.pop(key, None)
                    return {"status": "dequeued", "path": norm, "agent": agent, "promoted_agent": None}
            return {"status": "noop", "path": norm, "agent": agent, "promoted_agent": None}

    async def sweep_expired(self) -> list[dict[str, Any]]:
        async with self._get_lock():
            return self._sweep_locked()

    async def snapshot(self, project_id: str = "") -> dict[str, Any]:
        async with self._get_lock():
            self._sweep_locked()
            now_m = time.monotonic()
            active = []
            for (pid, norm), entry in sorted(self._locks.items()):
                if project_id and pid != project_id:
                    continue
                q = self._queues.get((pid, norm)) or deque()
                active.append({
                    "project_id": pid,
                    "path": norm,
                    "agent": entry["agent"],
                    "task_id": entry.get("task_id"),
                    "run_id": entry.get("run_id"),
                    "ttl_s": entry["ttl_s"],
                    "remaining_s": round(max(0.0, entry["expires_at"] - now_m), 2),
                    "queue": [
                        {"agent": it["agent"], "task_id": it.get("task_id"), "position": idx + 1}
                        for idx, it in enumerate(q)
                    ],
                })
            return {"project_id": project_id, "active_count": len(active), "locks": active}

    def active_count_sync(self, project_id: str = "") -> int:
        now_m = time.monotonic()
        self._sweep_locked(now_m)
        return sum(1 for (pid, _), e in self._locks.items() if (not project_id or pid == project_id) and e["expires_at"] > now_m)


lock_manager = _DynamicLockManager()


class LockAcquireIn(BaseModel):
    project_id: str
    path: str
    agent: str
    task_id: Optional[int] = None
    run_id: Optional[str] = None
    ttl_s: float = DEFAULT_LOCK_TTL_S


class LockReleaseIn(BaseModel):
    project_id: str
    path: str
    agent: str


async def acquire_file_lock(body: LockAcquireIn):
    with session() as conn:
        p = get_project_or_404(conn, body.project_id)
        root = p["path"]
    try:
        return await lock_manager.acquire(
            project_id=body.project_id,
            path=body.path,
            agent=body.agent,
            task_id=body.task_id,
            run_id=body.run_id,
            ttl_s=body.ttl_s,
            root=root,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


async def renew_file_lock(body: LockAcquireIn):
    with session() as conn:
        p = get_project_or_404(conn, body.project_id)
        root = p["path"]
    try:
        return await lock_manager.renew(
            project_id=body.project_id,
            path=body.path,
            agent=body.agent,
            ttl_s=body.ttl_s,
            root=root,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


async def release_file_lock(body: LockReleaseIn):
    with session() as conn:
        p = get_project_or_404(conn, body.project_id)
        root = p["path"]
    try:
        return await lock_manager.release(
            project_id=body.project_id,
            path=body.path,
            agent=body.agent,
            root=root,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


async def file_locks_queue(project_id: str = ""):
    return await lock_manager.snapshot(project_id)
