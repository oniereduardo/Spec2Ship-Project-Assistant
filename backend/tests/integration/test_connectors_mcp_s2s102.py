"""S2S-102: pruebas de integración de conectores como herramientas MCP y contexto (sin red)."""
from __future__ import annotations

import pytest

from app.core import events, settings
from app.modules.integrations import connector_access, providers
from app.modules.memory_graph import mcp_server
from app.modules.memory_graph.task_context import get_task_context

PANEL = {"X-Orchestrator-Client": "mission-control"}


def _make_task(client, title: str = "Tarea MCP conector") -> dict:
    r = client.post("/api/tasks", json={"project_id": "alpha", "title": title, "agent": "Antigravity"}, headers=PANEL)
    assert r.status_code == 201, r.text
    return r.json()


def test_ca01_mcp_read_linked_issue_and_search_project_issues(client, monkeypatch: pytest.MonkeyPatch) -> None:
    """CA-01: herramientas MCP de solo lectura leen la issue vinculada y buscan issues del proyecto."""
    t = _make_task(client, "Integrar lectura Jira")
    client.post(f"/api/integrations/tasks/{t['id']}/links", json={
        "provider": "jira",
        "external_id": "ENG-102",
        "title": "Revisar pagos",
    })

    monkeypatch.setattr(providers, "read_issue", lambda iid, ext_id, target="": {
        "provider": iid,
        "external_id": ext_id,
        "title": "Revisar pagos",
        "status": "In Progress",
        "description": "Detalle del ticket",
        "url": f"https://demo.atlassian.net/browse/{ext_id}",
        "comments": [{"author": "Ana", "body": "Falta validar timeout", "created_at": "2026-12-20T00:00:00Z"}],
    })
    monkeypatch.setattr(providers, "search_issues", lambda iid, query="", limit=10, target="": [
        {"external_id": "ENG-102", "title": "Revisar pagos", "status": "In Progress"},
        {"external_id": "ENG-103", "title": "Reintentos webhook", "status": "To Do"},
    ])

    # tools/list expone las nuevas herramientas
    listed = mcp_server.handle_mcp_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    names = {tool["name"] for tool in listed["result"]["tools"]}
    assert {"read_linked_issue", "search_project_issues", "request_external_write"} <= names

    # read_linked_issue
    tok = events.set_caller("mcp", "Antigravity")
    try:
        res_read = mcp_server.read_linked_issue(task=str(t["id"]))
        assert res_read["provider"] == "jira"
        assert res_read["external_id"] == "ENG-102"
        assert res_read["status"] == "In Progress"
        assert res_read["comments"][0]["body"] == "Falta validar timeout"

        res_search = mcp_server.search_project_issues(project_id="alpha", provider="jira", query="pagos", limit=5)
        assert res_search["count"] == 2
        assert res_search["items"][0]["external_id"] == "ENG-102"
    finally:
        events.reset_caller(tok)


def test_ca02_task_context_includes_linked_issue_within_token_budget(client, monkeypatch: pytest.MonkeyPatch) -> None:
    """CA-02: get_task_context incluye resumen corto de la issue vinculada respetando max_tokens."""
    t = _make_task(client, "Contexto con issue vinculada")
    client.post(f"/api/integrations/tasks/{t['id']}/links", json={
        "provider": "jira",
        "external_id": "ENG-200",
        "title": "Checkout 3DS",
        "external_status": "In Review",
    })
    monkeypatch.setattr(providers, "read_issue", lambda iid, ext_id, target="": {
        "provider": iid,
        "external_id": ext_id,
        "title": "Checkout 3DS",
        "status": "In Review",
        "comments": [{"author": "Luis", "body": "Confirmado en staging", "created_at": "2026-12-20T01:00:00Z"}],
    })

    ctx = get_task_context(task=str(t["id"]), project_id="alpha", max_tokens=1200)
    assert "linked_issues" in ctx and len(ctx["linked_issues"]) == 1
    li = ctx["linked_issues"][0]
    assert li["external_id"] == "ENG-200"
    assert li["status"] == "In Review"
    assert any("Confirmado en staging" in c for c in li.get("recent_comments", []))
    assert ctx["estimated_tokens"] <= 1250


def test_ca03_connector_permissions_block_unauthorized_agent(client, monkeypatch: pytest.MonkeyPatch) -> None:
    """CA-03: un agente sin permiso para el conector en el proyecto recibe PermissionError."""
    prev = settings.load().get("connector_permissions")
    try:
        r = client.put("/api/mcps/connector-permissions", json={
            "project_id": "alpha",
            "provider": "jira",
            "agents": ["Claude Code"],
        })
        assert r.status_code == 200

        t = _make_task(client, "Restringida a Claude")
        client.post(f"/api/integrations/tasks/{t['id']}/links", json={"provider": "jira", "external_id": "ENG-300"})

        tok = events.set_caller("mcp", "Antigravity")
        try:
            with pytest.raises(PermissionError, match="no tiene permiso"):
                mcp_server.read_linked_issue(task=str(t["id"]))
            with pytest.raises(PermissionError, match="no tiene permiso"):
                mcp_server.search_project_issues(project_id="alpha", provider="jira", query="x")
        finally:
            events.reset_caller(tok)
    finally:
        settings.update({"connector_permissions": prev or {}})


def test_ca04_external_write_requires_panel_confirmation(client, monkeypatch: pytest.MonkeyPatch) -> None:
    """CA-04: una escritura externa pedida por un agente queda pendiente hasta aprobarse en el panel."""
    published: list[tuple[str, str]] = []

    def fake_publish(iid: str, title: str, body: str = "", target: str = ""):
        published.append((iid, title))
        return {"provider": iid, "id": "ENG-500", "ok": True}

    monkeypatch.setattr(providers, "publish_item", fake_publish)

    tok = events.set_caller("mcp", "Antigravity")
    try:
        req = mcp_server.request_external_write_tool(
            project_id="alpha", provider="jira", action="publish", title="Nuevo bug", body="Detalle", target="ENG",
        )
    finally:
        events.reset_caller(tok)

    assert req["status"] == "pending_confirmation"
    assert published == []  # NUNCA escribe sin confirmación en el panel

    pending = client.get("/api/mcps/external-writes", params={"status": "pending"}).json()["writes"]
    assert any(w["id"] == req["write_id"] for w in pending)

    # Al aprobar en el panel, se ejecuta la escritura
    approved = client.post(f"/api/mcps/external-writes/{req['write_id']}/resolve", json={"approved": True})
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert published == [("jira", "Nuevo bug")]
