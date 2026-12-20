"""Pruebas de integración: acceso a guías, reglas y skills vía MCP, búsqueda híbrida y CLI."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from app.core import config as core_config
from app.modules.memory_graph.hybrid_search import hybrid_search_graph
from app.modules.memory_graph.mcp_server import handle_mcp_jsonrpc


def _call_mcp(tool_name: str, arguments: dict) -> dict:
    resp = handle_mcp_jsonrpc({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool_name, "arguments": arguments},
    })
    assert "error" not in resp, resp
    return json.loads(resp["result"]["content"][0]["text"])


def test_ca01_ca02_ca03_docs_and_skills_mcp_and_hybrid_search(client) -> None:
    """CA-01/CA-02/CA-03: list/read/read_memory_node y hybrid_search para guías, reglas y skills."""
    rules_dir = core_config.ORCH_ROOT / "core-rules"
    rules_dir.mkdir(parents=True, exist_ok=True)
    rule_file = rules_dir / "99-guia-observabilidad.md"
    rule_file.write_text("# Guía de Observabilidad OTel\n\nUsar trazas distribuidas con OpenTelemetry.\n", encoding="utf-8")

    skill_dir = core_config.ORCH_ROOT / "skills" / "otel-tracing-skill"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: otel-tracing-skill\ndescription: Instrumentación OpenTelemetry para microservicios\n---\n\n# OTel Skill\n\nConfigura spans y métricas.\n",
        encoding="utf-8",
    )

    tools_resp = handle_mcp_jsonrpc({"jsonrpc": "2.0", "id": 0, "method": "tools/list", "params": {}})
    tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
    assert {"list_docs", "read_doc", "list_skills", "read_skill"}.issubset(tool_names)

    # CA-01: guías y reglas
    docs = _call_mcp("list_docs", {"scope": "global", "query": "Observabilidad"})
    assert docs["total"] >= 1
    assert any(d["path"] == "core-rules/99-guia-observabilidad.md" for d in docs["items"])

    read_d = _call_mcp("read_doc", {"path": "core-rules/99-guia-observabilidad.md"})
    assert "OpenTelemetry" in read_d["content"]

    node_d = _call_mcp("read_memory_node", {"node_id": "doc:core-rules/99-guia-observabilidad.md"})
    assert node_d["node_kind"] == "business_rule"
    assert "OpenTelemetry" in node_d["content"]

    # CA-02: skills (por id exacto y por nombre amigable)
    skills = _call_mcp("list_skills", {"query": "otel-tracing"})
    assert skills["total"] >= 1
    sk_item = next(s for s in skills["items"] if s["name"] == "otel-tracing-skill")

    read_by_id = _call_mcp("read_skill", {"skill_id": sk_item["skill_id"]})
    assert "Configura spans y métricas" in read_by_id["content"]

    read_by_name = _call_mcp("read_skill", {"skill_id": "otel-tracing-skill"})
    assert read_by_name["name"] == "otel-tracing-skill"

    node_s = _call_mcp("read_memory_node", {"node_id": "skill:otel-tracing-skill"})
    assert node_s["node_kind"] == "capability"
    assert "Configura spans y métricas" in node_s["content"]

    # CA-03: búsqueda híbrida encuentra tanto la guía como la skill aunque no estén en graph_nodes
    res_doc = hybrid_search_graph("Guía de Observabilidad OTel", limit=10)
    assert any(it["id"] == "doc:core-rules/99-guia-observabilidad.md" for it in res_doc["items"]), res_doc["items"]

    res_sk = hybrid_search_graph("otel-tracing-skill OpenTelemetry microservicios", limit=10)
    assert any(it["id"] == f"skill:{sk_item['skill_id']}" for it in res_sk["items"]), res_sk["items"]


def test_ca04_cli_orch_docs_and_skills_registered() -> None:
    """CA-04: bin/orch expone `docs list|show` y `skills list|show`."""
    orch_bin = Path(__file__).resolve().parents[3] / "bin" / "orch"
    for args in (
        ["docs", "list", "--help"],
        ["docs", "show", "--help"],
        ["skills", "list", "--help"],
        ["skills", "show", "--help"],
    ):
        proc = subprocess.run([sys.executable, str(orch_bin), *args], capture_output=True, text=True, check=False)
        assert proc.returncode == 0, f"{args}: {proc.stderr}"
