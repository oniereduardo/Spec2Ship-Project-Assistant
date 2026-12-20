"""S2S-102: permisos por proyecto y agente para conectores, y cola de confirmación para escrituras externas."""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from app.core import events, settings
from app.core.config import ORCH_ROOT
from app.db import now
from app.modules.integrations import providers

CONNECTOR_PROVIDERS = ("jira", "linear", "gitlab", "bitbucket", "basecamp", "slack")


def _writes_file() -> Path:
    return ORCH_ROOT / "pending_external_writes.json"


# ───────────────────────── permisos por proyecto y agente (CA-03) ─────────────────────────

def list_connector_permissions(project_id: str = "") -> dict[str, dict[str, list[str]]]:
    raw = settings.load().get("connector_permissions") or {}
    if not isinstance(raw, dict):
        return {}
    if project_id:
        val = raw.get(project_id)
        return {project_id: dict(val)} if isinstance(val, dict) else {project_id: {}}
    return {k: dict(v) for k, v in raw.items() if isinstance(v, dict)}


def set_connector_permissions(project_id: str, provider: str, agents: list[str] | None) -> dict[str, Any]:
    pid = (project_id or "").strip()
    prov = (provider or "").strip().lower()
    if not pid:
        raise ValueError("Indica project_id")
    if prov not in CONNECTOR_PROVIDERS:
        raise ValueError(f"Conector no soportado: {prov}")
    all_perms = list_connector_permissions()
    proj_map = dict(all_perms.get(pid) or {})
    if agents is None:
        proj_map.pop(prov, None)
    else:
        proj_map[prov] = sorted({a.strip() for a in agents if a and a.strip()})
    all_perms[pid] = proj_map
    settings.update({"connector_permissions": all_perms})
    events.publish("settings.updated", {"connector_permissions": True, "project_id": pid, "provider": prov})
    return {"project_id": pid, "provider": prov, "agents": proj_map.get(prov)}


def is_connector_allowed(project_id: str, provider: str, agent: str) -> tuple[bool, str]:
    """Comprueba si `agent` tiene permiso para usar `provider` en `project_id`.

    Si no existe restricción configurada para `(project_id, provider)`, se permite por defecto.
    Si existe una lista configurada (incluso vacía), solo los agentes listados tienen permiso.
    """
    if not agent:
        return True, ""
    prov = (provider or "").strip().lower()
    all_perms = list_connector_permissions(project_id)
    proj_map = all_perms.get(project_id) or {}
    if prov not in proj_map:
        return True, ""
    allowed = proj_map[prov]
    if agent in allowed:
        return True, ""
    return False, f"El agente «{agent}» no tiene permiso para usar el conector «{prov}» en el proyecto «{project_id}»"


# ───────────────────────── cola de escrituras externas con confirmación (CA-04) ─────────────────────────

def _load_writes() -> list[dict[str, Any]]:
    f = _writes_file()
    if not f.exists():
        return []
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save_writes(items: list[dict[str, Any]]) -> None:
    f = _writes_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(items[-200:], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def request_external_write(
    *,
    project_id: str,
    provider: str,
    action: str,
    agent: str,
    payload: dict[str, Any],
    task_id: int | None = None,
) -> dict[str, Any]:
    prov = (provider or "").strip().lower()
    if prov not in CONNECTOR_PROVIDERS:
        raise ValueError(f"Conector no soportado: {prov}")
    ok, reason = is_connector_allowed(project_id, prov, agent)
    if not ok:
        raise PermissionError(reason)
    rec = {
        "id": uuid.uuid4().hex[:12],
        "status": "pending",
        "project_id": project_id,
        "provider": prov,
        "action": (action or "publish").strip(),
        "agent": agent or "mcp",
        "task_id": task_id,
        "payload": dict(payload or {}),
        "result": None,
        "error": "",
        "created_at": now(),
        "resolved_at": "",
        "resolved_by": "",
    }
    items = _load_writes()
    items.append(rec)
    _save_writes(items)
    events.publish("external_write.requested", rec)
    return rec


def list_external_writes(status: str = "") -> list[dict[str, Any]]:
    items = _load_writes()
    if status:
        items = [it for it in items if it.get("status") == status]
    return list(reversed(items))


def resolve_external_write(write_id: str, *, approved: bool, actor: str = "Usuario") -> dict[str, Any]:
    items = _load_writes()
    target = next((it for it in items if it.get("id") == write_id), None)
    if not target:
        raise KeyError(f"Solicitud «{write_id}» no encontrada")
    if target.get("status") != "pending":
        return target
    target["resolved_at"] = now()
    target["resolved_by"] = actor
    if not approved:
        target["status"] = "rejected"
        _save_writes(items)
        events.publish("external_write.resolved", target)
        return target

    prov = target["provider"]
    action = target["action"]
    pl = target.get("payload") or {}
    try:
        if action == "update_status":
            res = providers.update_issue_status(
                prov,
                str(pl.get("external_id") or ""),
                str(pl.get("target_status") or ""),
                note=str(pl.get("body") or ""),
                target=str(pl.get("target") or ""),
            )
        else:
            res = providers.publish_item(
                prov,
                str(pl.get("title") or ""),
                str(pl.get("body") or ""),
                str(pl.get("target") or ""),
            )
        target["status"] = "approved"
        target["result"] = res
    except Exception as exc:  # noqa: BLE001
        target["status"] = "failed"
        target["error"] = providers.sanitize_error(str(exc))
    _save_writes(items)
    events.publish("external_write.resolved", target)
    return target
