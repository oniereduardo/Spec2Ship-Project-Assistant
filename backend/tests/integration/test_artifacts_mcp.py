"""Pruebas de integración: acceso a artefactos vía MCP (list/read/read_memory_node), búsqueda híbrida y CLI."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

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
    text = resp["result"]["content"][0]["text"]
    return json.loads(text)


def test_ca01_ca02_mcp_list_read_and_read_memory_node(client) -> None:
    """CA-01 & CA-02: list_artifacts, read_artifact y read_memory_node('artifact:...') funcionan por MCP."""
    r = client.post(
        "/api/artifacts",
        json={
            "project_id": "alpha",
            "title": "ADR Arquitectura Multi-Agente",
            "type": "spec",
            "tags": ["adr", "autoejecucion"],
            "content": "# ADR Arquitectura\n\nDecisiones clave sobre colas FIFO y worktrees.",
            "name": "adr-multi-agente.md",
            "overwrite": True,
        },
    )
    assert r.status_code == 201, r.text

    tools_resp = handle_mcp_jsonrpc({"jsonrpc": "2.0", "id": 0, "method": "tools/list", "params": {}})
    tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
    assert {"list_artifacts", "read_artifact", "read_memory_node"}.issubset(tool_names)

    listed = _call_mcp("list_artifacts", {"project_id": "alpha", "query": "Multi-Agente"})
    assert listed["total"] >= 1
    assert any(it["id"] == "artifact:alpha/adr-multi-agente.md" for it in listed["items"])

    read = _call_mcp("read_artifact", {"project_id": "alpha", "name": "adr-multi-agente.md"})
    assert read["id"] == "artifact:alpha/adr-multi-agente.md"
    assert "colas FIFO y worktrees" in read["content"]

    node = _call_mcp("read_memory_node", {"node_id": "artifact:alpha/adr-multi-agente.md"})
    assert node["node_kind"] == "artifact"
    assert node["label"] == "ADR Arquitectura Multi-Agente"
    assert "colas FIFO y worktrees" in node["content"]


def test_ca03_hybrid_search_finds_artifact_without_polluting_visual_graph(client) -> None:
    """CA-03: search_memory_graph encuentra artefactos sin añadir nodos a graph_nodes / topology."""
    r = client.post(
        "/api/artifacts",
        json={
            "project_id": "alpha",
            "title": "Guía de despliegue Kubernetes Canary",
            "type": "informe",
            "tags": ["k8s", "canary"],
            "content": "# Canary\n\nRollout progresivo 10% -> 50% -> 100%.",
            "name": "guia-k8s-canary.md",
            "overwrite": True,
        },
    )
    assert r.status_code == 201, r.text

    res = hybrid_search_graph("despliegue Kubernetes Canary", project_id="alpha", limit=10)
    expected_id = "artifact:alpha/guia-k8s-canary.md"
    ids = [it["id"] for it in res["items"]]
    assert expected_id in ids, f"Esperaba {expected_id} en {ids}"
    hit = next(it for it in res["items"] if it["id"] == expected_id)
    assert hit["node_kind"] == "artifact"

    topo = client.get("/api/graph/topology")
    assert topo.status_code == 200
    assert all(n.get("node_kind") != "artifact" for n in (topo.json().get("nodes") or []))


def test_ca04_cli_orch_artifact_show_registered() -> None:
    """CA-04: bin/orch expone el subcomando `artifact show`."""
    orch_bin = Path(__file__).resolve().parents[3] / "bin" / "orch"
    proc = subprocess.run([sys.executable, str(orch_bin), "artifact", "show", "--help"], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    assert "name" in proc.stdout and "--general" in proc.stdout
