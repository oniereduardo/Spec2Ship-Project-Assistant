"""#1181 — Proyectos lógicos (Fase 2): estado de autoconfiguración por agente y vista previa de metodología."""
from __future__ import annotations

from pathlib import Path

from app.core.config import PROJECTS_DIR


def test_autoconfig_status_returns_three_pieces_per_agent(client) -> None:
    """GET /api/agents/autoconfig/status devuelve instructions, hook y mcp por agente."""
    r = client.get("/api/agents/autoconfig/status")
    assert r.status_code == 200, r.text
    agents = r.json().get("agents")
    assert isinstance(agents, list)
    valid = {"ok", "outdated", "missing", "manual", "error"}
    for ag in agents:
        assert "agent" in ag
        for piece in ("instructions", "hook", "mcp"):
            assert piece in ag
            assert ag[piece]["status"] in valid
            assert "path" in ag[piece]


def test_methodology_preview_and_regenerate_rules_for_linked_repos(client) -> None:
    """Cambiar metodología de un proyecto lógico muestra archivos afectados y regenera 00-methodology.md."""
    lp = client.post(
        "/api/logical-projects",
        json={"id": "suite-f2", "name": "Suite F2", "project_type": "web_app", "methodology_key": "spec_driven"},
    )
    assert lp.status_code == 201, lp.text
    assert client.put("/api/projects/alpha/link", json={"logical_project_id": "suite-f2", "layer_kind": "frontend"}).status_code == 200

    prev = client.get("/api/logical-projects/suite-f2/methodology-preview", params={"methodology_key": "rup"})
    assert prev.status_code == 200, prev.text
    data = prev.json()
    assert data["to_methodology"] == "rup"
    assert any(f["project_id"] == "alpha" and f["path"].endswith("00-methodology.md") for f in data["files"])

    upd = client.patch("/api/logical-projects/suite-f2", json={"methodology_key": "rup", "regenerate_rules": True})
    assert upd.status_code == 200, upd.text
    rule_file = PROJECTS_DIR / "alpha" / "rules" / "00-methodology.md"
    assert rule_file.is_file()
    txt = rule_file.read_text(encoding="utf-8")
    assert "RUP" in txt and "Suite F2" in txt
