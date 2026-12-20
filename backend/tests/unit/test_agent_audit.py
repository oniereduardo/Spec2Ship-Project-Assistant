"""S2S-089: pruebas unitarias e integración del módulo de auditoría de accesos de agentes."""
from __future__ import annotations

from app.core import events
from app.modules.audit import service as audit_service
from app.modules.memory_graph import mcp_server

AGENT_HDR = {"X-Orchestrator-Client": "orch-cli", "X-Orchestrator-Agent": "Antigravity"}
PANEL_HDR = {"X-Orchestrator-Client": "mission-control"}


def test_sanitize_path_masks_sensitive_query_params() -> None:
    out = audit_service.sanitize_path("/api/tasks", "project_id=alpha&token=supersecret123&api_key=xyz999")
    assert "project_id=alpha" in out
    assert "supersecret123" not in out
    assert "xyz999" not in out
    assert "REDACTED" in out


def test_middleware_records_only_agent_requests_and_exports_markdown(client) -> None:
    # 1. Petición de panel NO se registra
    before_count = client.get("/api/graph/agent-activity").json()["count"]
    r_panel = client.get("/api/tasks", params={"project_id": "alpha"}, headers=PANEL_HDR)
    assert r_panel.status_code == 200
    assert client.get("/api/graph/agent-activity").json()["count"] == before_count

    # 2. Petición de agente SÍ se registra, saneando parámetros sensibles
    r_agent = client.get("/api/tasks", params={"project_id": "alpha", "token": "SECRET-TOK-99"}, headers=AGENT_HDR)
    assert r_agent.status_code == 200

    res = client.get("/api/graph/agent-activity", params={"agent": "Antigravity", "project_id": "alpha"}).json()
    assert res["count"] >= 1
    latest = res["items"][0]
    assert latest["agent"] == "Antigravity"
    assert latest["method"] == "GET"
    assert latest["ok"] is True
    assert "SECRET-TOK-99" not in latest["path"]
    assert "REDACTED" in latest["path"]

    # 3. Exportar auditoría como artefacto Markdown
    exp = client.post("/api/graph/agent-activity/export", json={"project_id": "alpha", "agent": "Antigravity"})
    assert exp.status_code == 201, exp.text
    body = exp.json()
    assert body["count"] >= 1
    assert body["artifact"]["type"] == "audit"


def test_mcp_stdio_call_is_audited(client) -> None:
    tok = events.set_caller("mcp", "Antigravity")
    try:
        resp = mcp_server.handle_mcp_jsonrpc(
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
             "params": {"name": "search_memory_graph", "arguments": {"query": "alpha", "project_id": "alpha"}}},
            audit_stdio=True,
        )
        assert "result" in resp
    finally:
        events.reset_caller(tok)

    res = client.get("/api/graph/agent-activity", params={"agent": "Antigravity", "q": "search_memory_graph"}).json()
    assert res["count"] >= 1
    assert res["items"][0]["client"] == "mcp-stdio"
    assert res["items"][0]["method"] == "MCP"
