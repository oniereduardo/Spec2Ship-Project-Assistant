"""S2S-089: servicio de auditoría de accesos de agentes (lecturas y modificaciones, sin cuerpos ni secretos)."""
from __future__ import annotations

import json
import logging
import re
import urllib.parse
from typing import Any

from app.core import events
from app.db import now
from app.modules.tasks.repository import row, rows, session

_log = logging.getLogger(__name__)
_SECRET_PARAM_RE = re.compile(r"(token|secret|password|pass|api[_-]?key|auth|cookie|credential|key)", re.I)
_SECRET_VALUE_RE = re.compile(r"(?i)(Bearer|Basic)\s+[A-Za-z0-9._+/=-]{6,}")
_READ_METHODS = {"GET", "HEAD", "OPTIONS"}


def sanitize_path(path: str, query_string: str = "") -> str:
    """Sanea rutas y query strings enmascarando parámetros sensibles; nunca incluye cuerpos ni secretos."""
    clean_path = (path or "").strip()[:300]
    if not query_string:
        return clean_path
    pairs = urllib.parse.parse_qsl(query_string, keep_blank_values=True)
    safe_pairs = [
        (k, "[REDACTED]" if _SECRET_PARAM_RE.search(k) else _SECRET_VALUE_RE.sub(r"\1 [REDACTED]", v)[:80])
        for k, v in pairs[:20]
    ]
    qs = urllib.parse.urlencode(safe_pairs)
    return f"{clean_path}?{qs}"[:400] if qs else clean_path


def sanitize_text(text: str) -> str:
    return _SECRET_VALUE_RE.sub(r"\1 [REDACTED]", str(text or "")).strip()[:240]


def infer_action(method: str, path: str) -> str:
    m = (method or "GET").upper()
    kind = "read" if m in _READ_METHODS else "write"
    parts = [p for p in (path or "").split("?")[0].split("/") if p and p != "api"]
    area = parts[0] if parts else "api"
    return f"{kind}:{area}"


def record_access(
    *,
    agent: str,
    client: str = "",
    action: str = "",
    method: str = "GET",
    path: str = "",
    status: int = 200,
    ok: bool | None = None,
    duration_ms: int = 0,
    project_id: str = "",
    task_id: int | None = None,
    summary: str = "",
    data: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Inserta un registro de acceso de agente y publica `agent.access`. Tolerante a fallos."""
    ag = (agent or "").strip()
    if not ag:
        return None
    is_ok = (200 <= int(status) < 400) if ok is None else bool(ok)
    act = (action or infer_action(method, path)).strip()[:120]
    safe_path = sanitize_path(path)
    safe_summary = sanitize_text(summary or f"{method.upper()} {safe_path}")
    safe_data = {
        k: (v if isinstance(v, (int, float, bool)) else sanitize_text(str(v)))
        for k, v in (data or {}).items()
        if not _SECRET_PARAM_RE.search(k)
    }
    ts = now()
    try:
        with session() as conn:
            cur = conn.execute(
                "INSERT INTO agent_access_logs(project_id, task_id, agent, client, action, method, path, status, ok, "
                "duration_ms, summary, data, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    (project_id or "").strip()[:120],
                    int(task_id) if task_id is not None else None,
                    ag[:120],
                    (client or "").strip()[:60],
                    act,
                    (method or "GET").upper()[:16],
                    safe_path,
                    int(status),
                    1 if is_ok else 0,
                    max(0, int(duration_ms)),
                    safe_summary,
                    json.dumps(safe_data, ensure_ascii=False),
                    ts,
                ),
            )
            rec = conn.execute("SELECT * FROM agent_access_logs WHERE id=?", (cur.lastrowid,)).fetchone()
            out = _fmt(row(rec)) if rec is not None else None
        if out:
            events.publish("agent.access", out)
        return out
    except Exception:  # noqa: BLE001 — nunca rompe la respuesta del agente
        _log.debug("No se pudo registrar acceso de agente", exc_info=True)
        return None


def _fmt(r: dict[str, Any]) -> dict[str, Any]:
    raw_data = r.get("data")
    if isinstance(raw_data, str):
        try:
            raw_data = json.loads(raw_data)
        except ValueError:
            raw_data = {}
    return {
        **r,
        "ok": bool(r.get("ok", 1)),
        "data": raw_data if isinstance(raw_data, dict) else {},
        "mode": "read" if str(r.get("method") or "").upper() in _READ_METHODS or str(r.get("action") or "").startswith("read:") else "write",
    }


def list_access(
    *,
    project_id: str = "",
    task_id: int | None = None,
    agent: str = "",
    action: str = "",
    ok: bool | None = None,
    q: str = "",
    limit: int = 80,
    before: int | None = None,
) -> dict[str, Any]:
    where: list[str] = []
    args: list[Any] = []
    if project_id:
        where.append("project_id=?")
        args.append(project_id.strip())
    if task_id is not None:
        where.append("task_id=?")
        args.append(int(task_id))
    if agent:
        where.append("agent=?")
        args.append(agent.strip())
    if action:
        where.append("action LIKE ?")
        args.append(f"%{action.strip()}%")
    if ok is not None:
        where.append("ok=?")
        args.append(1 if ok else 0)
    if q and q.strip():
        like = f"%{q.strip()}%"
        where.append("(path LIKE ? OR summary LIKE ? OR action LIKE ? OR agent LIKE ?)")
        args.extend([like, like, like, like])
    if before is not None:
        where.append("id < ?")
        args.append(int(before))
    lim = max(1, min(int(limit or 80), 200))
    sql = (
        "SELECT * FROM agent_access_logs"
        + (" WHERE " + " AND ".join(where) if where else "")
        + " ORDER BY id DESC LIMIT ?"
    )
    args.append(lim)
    with session() as conn:
        items = [_fmt(r) for r in rows(conn.execute(sql, args))]
    next_before = items[-1]["id"] if len(items) == lim else None
    return {"items": items, "count": len(items), "next_before": next_before}


def export_audit_artifact(
    *,
    project_id: str = "",
    task_id: int | None = None,
    agent: str = "",
    action: str = "",
    ok: bool | None = None,
    q: str = "",
    limit: int = 150,
    title: str = "",
) -> dict[str, Any]:
    """Genera y guarda la auditoría de accesos de agentes como artefacto Markdown (`type: audit`)."""
    from app.modules.artifacts import service as art_service

    res = list_access(
        project_id=project_id, task_id=task_id, agent=agent, action=action, ok=ok, q=q, limit=limit
    )
    items = res["items"]
    target_pid = (project_id or "").strip()
    if not target_pid:
        with session() as conn:
            first_proj = conn.execute("SELECT id FROM projects ORDER BY id LIMIT 1").fetchone()
            target_pid = (first_proj["id"] if hasattr(first_proj, "keys") else first_proj[0]) if first_proj else "spec2ship"

    ts = now()
    doc_title = (title or "").strip() or f"Auditoría de accesos de agentes ({ts[:10]})"
    ok_count = sum(1 for it in items if it["ok"])
    err_count = len(items) - ok_count
    lines = [
        f"# {doc_title}",
        "",
        f"- **Generado:** `{ts}`",
        f"- **Proyecto:** `{project_id or 'todos'}`",
        f"- **Registros:** {len(items)} ({ok_count} OK · {err_count} errores)",
        "",
        "| Hora | Agente | Tipo | Acción | Método | Ruta / Resumen | Estado | ms |",
        "|---|---|---|---|---|---|---:|---:|",
    ]
    for it in items:
        hhmmss = str(it.get("created_at") or "")[11:19] or "—"
        st = f"✓ {it['status']}" if it["ok"] else f"✕ {it['status']}"
        path_cell = str(it.get("path") or it.get("summary") or "").replace("|", "\\|")
        lines.append(
            f"| `{hhmmss}` | {it['agent']} | `{it['mode']}` | `{it['action']}` | `{it['method']}` | `{path_cell}` | {st} | {it['duration_ms']} |"
        )
    if not items:
        lines.append("| — | — | — | — | — | Sin registros para los filtros seleccionados | — | 0 |")
    md = "\n".join(lines) + "\n"

    slug_ts = re.sub(r"[^0-9]", "", ts[:19])
    fname = f"audit_agent_access_{slug_ts}.md"
    saved = art_service.upsert(
        target_pid,
        fname,
        doc_title,
        "audit",
        md,
        tags=["audit", "agent-access"],
        author="Spec2Ship",
    )
    return {"artifact": saved, "count": len(items), "project_id": target_pid}
