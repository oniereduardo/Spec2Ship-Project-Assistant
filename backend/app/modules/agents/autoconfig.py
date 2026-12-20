"""Fase 2/3: estado real y reaplicación de autoconfiguración por agente (instrucciones, hook, MCP)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from app.modules.agents import hooks as _hooks
from app.modules.agents import instructions as _inst
from app.modules.agents import service as _agents_service


def _norm_inst_status(raw: str) -> str:
    if raw == "installed":
        return "ok"
    if raw in ("outdated", "missing", "manual", "error"):
        return raw
    if raw == "none":
        return "manual"
    return "missing"


def _check_instructions(agent_name: str, delivery: str) -> dict[str, Any]:
    target_p = _inst.target(delivery)
    if not target_p or delivery in ("none", "manual"):
        return {"status": "manual", "path": "", "detail": "Sin archivo automático para esta entrega"}
    try:
        raw = _inst.status(delivery, agent_name)
        return {"status": _norm_inst_status(raw), "path": str(target_p), "detail": ""}
    except Exception as exc:
        return {"status": "error", "path": str(target_p), "detail": str(exc)}


def _check_hook(agent_name: str, delivery: str) -> dict[str, Any]:
    target_p = _hooks.target(delivery)
    if not target_p or delivery in ("none", "manual"):
        return {"status": "manual", "path": "", "detail": "Sin hook automático para esta entrega"}
    try:
        p = _hooks.plan(delivery, agent_name, install=True)
        if not p.get("supported", True):
            return {"status": "manual", "path": str(target_p), "detail": p.get("reason") or "Manual"}
        exists = bool(p.get("exists"))
        changed = bool(p.get("changed"))
        if exists and not changed:
            st = "ok"
        elif exists and changed:
            st = "outdated"
        else:
            st = "missing"
        return {"status": st, "path": str(p.get("path") or target_p), "detail": ""}
    except Exception as exc:
        return {"status": "error", "path": str(target_p), "detail": str(exc)}


def _manual_mcp_snippet(agent_name: str, family: str) -> str:
    import json as _json
    from app.modules.integrations import mcps_service

    port = os.environ.get("ORCH_PORT", "8000")
    server = {"id": "spec2ship-memory-graph", "name": "spec2ship-memory-graph", "type": "http", "url": f"http://127.0.0.1:{port}/api/mcp"}
    root_key, entry = mcps_service._format_agent_mcp_entry(family or "claude", server, agent_name=agent_name)
    if family == "codex":
        return mcps_service._render_toml_mcp_section("spec2ship-memory-graph", entry)
    return _json.dumps({root_key: {"spec2ship-memory-graph": entry}}, indent=2, ensure_ascii=False)


def _check_mcp(agent_name: str, delivery: str) -> dict[str, Any]:
    from app.core import settings as _settings
    from app.modules.integrations import mcps_service

    fam = mcps_service._agent_family(agent_name, delivery)
    if delivery in ("none", "manual"):
        return {
            "status": "manual",
            "path": "",
            "detail": "Configuración MCP manual",
            "snippet": _manual_mcp_snippet(agent_name, fam),
        }
    try:
        _ag, fam, target_p = mcps_service._resolve_agent_target(agent_name)
    except HTTPException as exc:
        return {
            "status": "manual",
            "path": "",
            "detail": str(exc.detail),
            "snippet": _manual_mcp_snippet(agent_name, fam),
        }
    except Exception as exc:
        return {"status": "error", "path": "", "detail": str(exc)}

    path_str = str(target_p)
    if not Path(target_p).is_file():
        return {"status": "missing", "path": path_str, "detail": "Archivo de configuración MCP no existe"}
    try:
        entries = mcps_service._parse_mcp_file(Path(target_p))
        hit = next(
            (
                e for e in entries
                if "spec2ship" in str(e.get("name") or "").lower()
                or mcps_service._is_local_orch_mcp_url(str(e.get("url") or ""))
            ),
            None,
        )
        if not hit:
            return {"status": "missing", "path": path_str, "detail": "Falta spec2ship-memory-graph"}
        url = str(hit.get("url") or "")
        port = os.environ.get("ORCH_PORT", "8000")
        expected_port = f":{port}/api/mcp"
        if url and expected_port not in url and "/api/mcp" in url:
            return {"status": "outdated", "path": path_str, "detail": f"URL apunta a {url}"}
        # Verificar token vigente si está configurado en settings
        token = str((_settings.load() or {}).get("token") or "").strip()
        if token and url:
            want_auth = f"Bearer {token}"
            hdrs = hit.get("headers") if isinstance(hit.get("headers"), dict) else {}
            if not hdrs:
                # Releer cabeceras crudas desde JSON si _parse_mcp_file las omitió
                try:
                    import json as _json
                    raw_d = _json.loads(Path(target_p).read_text(encoding="utf-8"))
                    kp = hit.get("key_path") or (hit.get("secret_source") or {}).get("key_path") or []
                    cur = raw_d
                    for k in kp:
                        cur = cur.get(k, {}) if isinstance(cur, dict) else {}
                    if not isinstance(cur, dict) or not cur.get("headers"):
                        for rk in ("mcpServers", "mcp"):
                            b = raw_d.get(rk)
                            if isinstance(b, dict) and isinstance(b.get(hit.get("name")), dict):
                                cur = b[hit["name"]]
                                break
                    if isinstance(cur, dict) and isinstance(cur.get("headers"), dict):
                        hdrs = cur["headers"]
                except Exception:
                    hdrs = {}
            if hdrs.get("Authorization") != want_auth:
                return {"status": "outdated", "path": path_str, "detail": "Token de autorización desactualizado"}
        return {"status": "ok", "path": path_str, "detail": ""}
    except Exception as exc:
        return {"status": "error", "path": path_str, "detail": str(exc)}


def get_autoconfig_status() -> dict[str, Any]:
    """Devuelve por cada agente configurado el estado de instrucciones, hook y MCP del orquestador."""
    cfg = _agents_service.get_agents_config()
    items = []
    for ag in cfg.get("agents", []):
        name = ag.get("name") or ""
        delivery = ag.get("delivery") or "none"
        items.append({
            "agent": name,
            "enabled": bool(ag.get("enabled", True)),
            "delivery": delivery,
            "instructions": _check_instructions(name, delivery),
            "hook": _check_hook(name, delivery),
            "mcp": _check_mcp(name, delivery),
        })
    return {"agents": items}


def reapply_autoconfig_piece(agent_name: str, piece: str) -> dict[str, Any]:
    """Reaplica una pieza concreta (`instructions`, `hook` o `mcp`) a un agente y devuelve su nuevo estado."""
    cfg = _agents_service.get_agents_config()
    ag = next((a for a in cfg.get("agents", []) if (a.get("name") or "").lower() == agent_name.lower()), None)
    if not ag:
        raise HTTPException(404, f"Agente '{agent_name}' no encontrado")
    name = ag["name"]
    delivery = ag.get("delivery") or "none"

    if piece == "instructions":
        if not _inst.target(delivery):
            raise HTTPException(400, f"{name} requiere configuración manual de instrucciones")
        _inst.apply(delivery, name, install=True, force=True)
        return {"agent": name, "piece": piece, "result": _check_instructions(name, delivery)}

    if piece == "hook":
        if not _hooks.target(delivery):
            raise HTTPException(400, f"{name} requiere configuración manual de hook")
        _hooks.apply(delivery, name, install=True)
        return {"agent": name, "piece": piece, "result": _check_hook(name, delivery)}

    if piece == "mcp":
        from app.modules.integrations import mcps_service
        mcps_service.ensure_memory_graph_mcp(mcps_service.BootstrapMemoryMcpIn(install_agents=False))
        mcps_service.install_mcp_to_agent(
            "spec2ship-memory-graph",
            mcps_service.InstallAgentMcpIn(agent=name, overwrite=True),
        )
        st = _check_mcp(name, delivery)
        if st.get("status") == "outdated":
            mcps_service.refresh_local_mcp_headers()
            st = _check_mcp(name, delivery)
        return {"agent": name, "piece": piece, "result": st}

    raise HTTPException(400, f"Pieza desconocida: {piece}")
