"""S2S-101: motor de integraciones de salida (consumidor de eventos, reglas por proyecto, vínculos y reintentos).

Suscribe un consumidor de servidor en `core/events.py` que nunca bloquea los cambios locales:
- `task.updated` → sincroniza el estado en el proveedor vinculado (`task_links`: Jira, Linear, GitLab, Basecamp) o avisa en Slack.
- `plan.approved`, `qa.reported` / `qa.blocked`, `handoff` → avisos opcionales en Slack y reglas por proyecto.
- Reintentos con registro de errores visible en el panel (`outbound_deliveries`), siempre saneado sin secretos (CA-05).
"""
from __future__ import annotations

import json
import logging
import queue
import threading
import time
from typing import Any

from app.core import events
from app.core.context import current_workspace_id
from app.db import now
from app.modules.integrations import providers
from app.modules.tasks.repository import row, rows, session

_log = logging.getLogger(__name__)

VALID_EVENTS = ("task.updated", "plan.approved", "qa.reported", "qa.blocked", "handoff")
VALID_PROVIDERS = ("jira", "linear", "gitlab", "slack", "basecamp")
DEFAULT_STATUS_MAP: dict[str, str] = {
    "pending": "To Do",
    "planning": "To Do",
    "in_progress": "In Progress",
    "testing": "In Review",
    "blocked": "Blocked",
    "done": "Done",
}

_queue: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue(maxsize=500)
_stop = threading.Event()
_worker: threading.Thread | None = None
_started = False


def _one(conn, sql: str, params: tuple = ()) -> dict[str, Any] | None:
    rec = conn.execute(sql, params).fetchone()
    return row(rec) if rec is not None else None


def _json_load(val: Any) -> dict[str, Any]:
    if isinstance(val, dict):
        return dict(val)
    if isinstance(val, str) and val.strip():
        try:
            parsed = json.loads(val)
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}
    return {}


# ───────────────────────── task_links CRUD ─────────────────────────

def list_links(task_id: int) -> list[dict[str, Any]]:
    ws = current_workspace_id()
    with session() as conn:
        return rows(conn.execute(
            "SELECT * FROM task_links WHERE workspace_id=? AND task_id=? ORDER BY id ASC",
            (ws, task_id),
        ))


def create_link(
    task_id: int,
    *,
    provider: str,
    external_id: str,
    external_key: str = "",
    url: str = "",
    title: str = "",
    external_status: str = "",
) -> dict[str, Any]:
    prov = (provider or "").strip().lower()
    ext_id = (external_id or "").strip()
    if not prov or not ext_id:
        raise ValueError("Indica proveedor e identificador externo")
    ws = current_workspace_id()
    ts = now()
    with session() as conn:
        task = _one(conn, "SELECT id, project_id FROM tasks WHERE id=? AND deleted_at IS NULL", (task_id,))
        if not task:
            raise ValueError(f"La tarea #{task_id} no existe")
        existing = _one(
            conn,
            "SELECT * FROM task_links WHERE workspace_id=? AND task_id=? AND provider=? AND external_id=?",
            (ws, task_id, prov, ext_id),
        )
        if existing:
            conn.execute(
                "UPDATE task_links SET external_key=?, url=?, title=?, external_status=?, updated_at=? WHERE id=?",
                (external_key or existing["external_key"], url or existing["url"], title or existing["title"],
                 external_status or existing["external_status"], ts, existing["id"]),
            )
            return _one(conn, "SELECT * FROM task_links WHERE id=?", (existing["id"],)) or existing
        cur = conn.execute(
            "INSERT INTO task_links(workspace_id, project_id, task_id, provider, external_id, external_key, url, title, "
            "external_status, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (ws, task["project_id"], task_id, prov, ext_id, external_key.strip(), url.strip(), title.strip(),
             external_status.strip(), ts, ts),
        )
        return _one(conn, "SELECT * FROM task_links WHERE id=?", (cur.lastrowid,)) or {}


def delete_link(link_id: int) -> bool:
    ws = current_workspace_id()
    with session() as conn:
        cur = conn.execute("DELETE FROM task_links WHERE workspace_id=? AND id=?", (ws, link_id))
        return cur.rowcount > 0


# ───────────────────────── outbound_rules CRUD ─────────────────────────

def _fmt_rule(r: dict[str, Any]) -> dict[str, Any]:
    return {**r, "enabled": bool(r.get("enabled", 1)), "config": _json_load(r.get("config"))}


def list_rules(project_id: str = "") -> list[dict[str, Any]]:
    ws = current_workspace_id()
    with session() as conn:
        if project_id:
            items = rows(conn.execute(
                "SELECT * FROM outbound_rules WHERE workspace_id=? AND project_id=? ORDER BY id ASC",
                (ws, project_id),
            ))
        else:
            items = rows(conn.execute(
                "SELECT * FROM outbound_rules WHERE workspace_id=? ORDER BY project_id, id ASC",
                (ws,),
            ))
    return [_fmt_rule(r) for r in items]


def create_rule(
    *,
    project_id: str,
    event: str,
    provider: str,
    enabled: bool = True,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ev = (event or "").strip()
    prov = (provider or "").strip().lower()
    if ev not in VALID_EVENTS:
        raise ValueError(f"Evento no soportado: {ev} (válidos: {', '.join(VALID_EVENTS)})")
    if prov not in VALID_PROVIDERS:
        raise ValueError(f"Proveedor no soportado: {prov} (válidos: {', '.join(VALID_PROVIDERS)})")
    ws = current_workspace_id()
    ts = now()
    cfg_json = json.dumps(config or {}, ensure_ascii=False)
    with session() as conn:
        cur = conn.execute(
            "INSERT INTO outbound_rules(workspace_id, project_id, event, provider, enabled, config, created_at, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (ws, project_id.strip(), ev, prov, 1 if enabled else 0, cfg_json, ts, ts),
        )
        created = _one(conn, "SELECT * FROM outbound_rules WHERE id=?", (cur.lastrowid,)) or {}
    return _fmt_rule(created)


def update_rule(rule_id: int, *, enabled: bool | None = None, config: dict[str, Any] | None = None) -> dict[str, Any] | None:
    ws = current_workspace_id()
    ts = now()
    with session() as conn:
        cur_row = _one(conn, "SELECT * FROM outbound_rules WHERE workspace_id=? AND id=?", (ws, rule_id))
        if not cur_row:
            return None
        new_en = (1 if enabled else 0) if enabled is not None else int(cur_row.get("enabled", 1))
        new_cfg = json.dumps(config, ensure_ascii=False) if config is not None else (
            cur_row["config"] if isinstance(cur_row["config"], str) else json.dumps(cur_row["config"] or {}, ensure_ascii=False)
        )
        conn.execute(
            "UPDATE outbound_rules SET enabled=?, config=?, updated_at=? WHERE id=?",
            (new_en, new_cfg, ts, rule_id),
        )
        updated = _one(conn, "SELECT * FROM outbound_rules WHERE id=?", (rule_id,)) or {}
    return _fmt_rule(updated)


def delete_rule(rule_id: int) -> bool:
    ws = current_workspace_id()
    with session() as conn:
        cur = conn.execute("DELETE FROM outbound_rules WHERE workspace_id=? AND id=?", (ws, rule_id))
        return cur.rowcount > 0


# ───────────────────────── deliveries log ─────────────────────────

def list_deliveries(project_id: str = "", limit: int = 50) -> list[dict[str, Any]]:
    ws = current_workspace_id()
    lim = max(1, min(int(limit or 50), 200))
    with session() as conn:
        if project_id:
            return rows(conn.execute(
                "SELECT * FROM outbound_deliveries WHERE workspace_id=? AND project_id=? ORDER BY id DESC LIMIT ?",
                (ws, project_id, lim),
            ))
        return rows(conn.execute(
            "SELECT * FROM outbound_deliveries WHERE workspace_id=? ORDER BY id DESC LIMIT ?",
            (ws, lim),
        ))


def _record_delivery(
    *,
    project_id: str,
    task_id: int | None,
    rule_id: int | None,
    event: str,
    provider: str,
    status: str,
    attempts: int,
    detail: str,
) -> dict[str, Any]:
    ws = current_workspace_id()
    ts = now()
    safe_detail = providers.sanitize_error(detail)
    with session() as conn:
        cur = conn.execute(
            "INSERT INTO outbound_deliveries(workspace_id, project_id, task_id, rule_id, event, provider, status, "
            "attempts, detail, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (ws, project_id, task_id, rule_id, event, provider, status, attempts, safe_detail, ts, ts),
        )
        return _one(conn, "SELECT * FROM outbound_deliveries WHERE id=?", (cur.lastrowid,)) or {}


# ───────────────────────── event dispatch & retries ─────────────────────────

def _derive_events(event: str, payload: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Traduce eventos internos de Spec2Ship a eventos de reglas de salida."""
    out: list[tuple[str, dict[str, Any]]] = []
    if event in VALID_EVENTS:
        out.append((event, payload))
    if event == "task.updated":
        if payload.get("status") == "blocked":
            out.append(("qa.blocked", payload))
    elif event == "qa.reported":
        verdict = str(payload.get("verdict") or "").lower()
        if verdict in ("rejected", "blocked", "fail", "failed"):
            out.append(("qa.blocked", payload))
    elif event == "message.created":
        kind = str(payload.get("kind") or "").lower()
        if kind == "approval":
            out.append(("plan.approved", payload))
        elif kind == "handoff":
            out.append(("handoff", payload))
    return out


def _slack_message(ev: str, payload: dict[str, Any]) -> str:
    code = payload.get("code") or (f"#{payload['task_id']}" if payload.get("task_id") else (f"#{payload['id']}" if payload.get("id") else ""))
    title = payload.get("title") or ""
    status = payload.get("status") or ""
    if ev == "plan.approved":
        return f"✅ *Plan aprobado* · {code} {title}".strip()
    if ev == "handoff":
        return f"🔁 *Relevo* · {code} {title} ({payload.get('recipient') or payload.get('agent') or ''})".strip()
    if ev == "qa.blocked":
        return f"⛔ *QA bloqueado* · {code} {title}".strip()
    if ev == "qa.reported":
        return f"🧪 *Reporte QA ({payload.get('verdict') or 'reportado'})* · {code} {title}".strip()
    return f"📌 *{code}* {title} → `{status}`".strip()


def _execute_rule(rule: dict[str, Any], ev: str, payload: dict[str, Any], *, max_attempts: int = 3, retry_delay: float = 0.0) -> list[dict[str, Any]]:
    prov = rule["provider"]
    cfg = rule.get("config") or {}
    project_id = rule["project_id"]
    task_id = payload.get("task_id") or (payload.get("id") if ev in ("task.updated", "qa.blocked", "qa.reported") else None)
    results: list[dict[str, Any]] = []

    if prov == "slack":
        msg = _slack_message(ev, payload)
        last_err = ""
        for attempt in range(1, max_attempts + 1):
            try:
                providers.update_issue_status("slack", str(task_id or project_id), ev, note=msg)
                results.append(_record_delivery(
                    project_id=project_id, task_id=task_id, rule_id=rule["id"],
                    event=ev, provider=prov, status="ok", attempts=attempt, detail=msg[:200],
                ))
                return results
            except Exception as exc:  # noqa: BLE001
                last_err = providers.sanitize_error(str(exc))
                if attempt < max_attempts and retry_delay > 0:
                    time.sleep(retry_delay * attempt)
        results.append(_record_delivery(
            project_id=project_id, task_id=task_id, rule_id=rule["id"],
            event=ev, provider=prov, status="failed", attempts=max_attempts, detail=last_err,
        ))
        return results

    # Proveedores con vínculo de tarea (`task_links`): Jira, Linear, GitLab, Basecamp
    if not task_id:
        return results
    links = [lk for lk in list_links(int(task_id)) if lk["provider"] == prov]
    if not links:
        return results
    local_status = str(payload.get("status") or "")
    status_map = {**DEFAULT_STATUS_MAP, **(cfg.get("status_map") or {})}
    target_status = status_map.get(local_status, local_status)
    if not target_status:
        return results
    target_ref = str(cfg.get("target") or "")

    for lk in links:
        last_err = ""
        ok = False
        attempts_used = 0
        for attempt in range(1, max_attempts + 1):
            attempts_used = attempt
            try:
                providers.update_issue_status(prov, lk["external_id"], target_status, target=target_ref)
                ok = True
                break
            except Exception as exc:  # noqa: BLE001
                last_err = providers.sanitize_error(str(exc))
                if attempt < max_attempts and retry_delay > 0:
                    time.sleep(retry_delay * attempt)
        if ok:
            with session() as conn:
                conn.execute("UPDATE task_links SET external_status=?, updated_at=? WHERE id=?",
                             (target_status, now(), lk["id"]))
            results.append(_record_delivery(
                project_id=project_id, task_id=int(task_id), rule_id=rule["id"],
                event=ev, provider=prov, status="ok", attempts=attempts_used,
                detail=f"{lk['external_id']} → {target_status}",
            ))
        else:
            results.append(_record_delivery(
                project_id=project_id, task_id=int(task_id), rule_id=rule["id"],
                event=ev, provider=prov, status="failed", attempts=attempts_used,
                detail=f"{lk['external_id']}: {last_err}",
            ))
    return results


def process_event(event: str, payload: dict[str, Any], *, max_attempts: int = 3, retry_delay: float = 0.0) -> list[dict[str, Any]]:
    """Procesa un evento de forma síncrona contra todas las reglas activas del proyecto."""
    project_id = str(payload.get("project_id") or "")
    if not project_id:
        return []
    derived = _derive_events(event, payload)
    if not derived:
        return []
    rules = [r for r in list_rules(project_id) if r["enabled"]]
    if not rules:
        return []
    deliveries: list[dict[str, Any]] = []
    for ev, data in derived:
        for rule in rules:
            if rule["event"] != ev:
                continue
            deliveries.extend(_execute_rule(rule, ev, data, max_attempts=max_attempts, retry_delay=retry_delay))
    return deliveries


def _on_event(event: str, payload: dict[str, Any]) -> None:
    if event not in ("task.updated", "plan.approved", "qa.reported", "qa.blocked", "handoff", "message.created"):
        return
    if not payload.get("project_id"):
        return
    try:
        _queue.put_nowait((event, dict(payload)))
    except queue.Full:
        _log.warning("Cola de integraciones de salida llena; se descarta evento %s", event)


def _worker_loop() -> None:
    while not _stop.is_set():
        try:
            ev, data = _queue.get(timeout=0.5)
        except queue.Empty:
            continue
        try:
            process_event(ev, data, max_attempts=3, retry_delay=0.5)
        except Exception:  # noqa: BLE001
            _log.exception("Fallo procesando evento de salida %s", ev)
        finally:
            _queue.task_done()


def start() -> None:
    global _worker, _started
    if _started:
        return
    _stop.clear()
    events.add_listener(_on_event)
    _worker = threading.Thread(target=_worker_loop, name="s2s-outbound", daemon=True)
    _worker.start()
    _started = True


def stop() -> None:
    global _started
    if not _started:
        return
    events.remove_listener(_on_event)
    _stop.set()
    if _worker and _worker.is_alive():
        _worker.join(timeout=2.0)
    _started = False
