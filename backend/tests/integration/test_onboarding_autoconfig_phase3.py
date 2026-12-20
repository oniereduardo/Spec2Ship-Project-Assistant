"""#1182 — Proyectos lógicos (Fase 3): Codex TOML, verificación/reparación MCP, importación de reglas y skills con paths."""
from __future__ import annotations

import json
import tomllib
from pathlib import Path

from app.core import config as core_config
from app.core import settings as core_settings
from app.modules.agents import autoconfig
from app.modules.integrations import mcps_service


def test_codex_toml_merge_backup_and_idempotency(client, tmp_path: Path, monkeypatch) -> None:
    """CA-01: Codex usa ~/.codex/config.toml, fusiona sin perder contenido previo, crea .bak y es idempotente."""
    codex_cfg = tmp_path / ".codex" / "config.toml"
    codex_cfg.parent.mkdir(parents=True, exist_ok=True)
    initial_toml = 'model = "gpt-5"\n\n[mcp_servers.other]\ncommand = "npx"\nargs = ["-y", "other-mcp"]\n'
    codex_cfg.write_text(initial_toml, encoding="utf-8")

    monkeypatch.setitem(mcps_service._AGENT_MCP_PATHS, "codex", [codex_cfg])
    prev_agents = list((core_settings.load() or {}).get("agents") or [])
    try:
        core_settings.update({
            "agents": [
                {"name": "Codex", "delivery": "codex", "enabled": True},
                {"name": "ManualBot", "delivery": "manual", "enabled": True},
            ],
        })

        mcps_service.ensure_memory_graph_mcp(mcps_service.BootstrapMemoryMcpIn(install_agents=False))
        res1 = mcps_service.install_mcp_to_agent(
            "spec2ship-memory-graph",
            mcps_service.InstallAgentMcpIn(agent="Codex", overwrite=True),
        )
        assert res1["installed"] is True
        assert codex_cfg.with_suffix(".toml.bak").is_file()

        parsed = tomllib.loads(codex_cfg.read_text(encoding="utf-8"))
        assert parsed["model"] == "gpt-5"
        assert "other" in parsed["mcp_servers"]
        assert "spec2ship-memory-graph" in parsed["mcp_servers"]
        assert "/api/mcp" in parsed["mcp_servers"]["spec2ship-memory-graph"]["url"]

        # Segunda ejecución idempotente
        before_txt = codex_cfg.read_text(encoding="utf-8")
        res2 = mcps_service.install_mcp_to_agent(
            "spec2ship-memory-graph",
            mcps_service.InstallAgentMcpIn(agent="Codex", overwrite=True),
        )
        assert res2["installed"] is True
        assert res2["updated"] is False
        assert codex_cfg.read_text(encoding="utf-8") == before_txt

        # Estado real: Codex ok, ManualBot devuelto como manual con snippet (no omitido)
        st = autoconfig.get_autoconfig_status()["agents"]
        by_name = {a["agent"]: a for a in st}
        assert by_name["Codex"]["mcp"]["status"] == "ok"
        assert by_name["ManualBot"]["mcp"]["status"] == "manual"
        assert by_name["ManualBot"]["mcp"].get("snippet")
    finally:
        core_settings.update({"agents": prev_agents})


def test_json_outdated_token_detected_and_repaired(client, tmp_path: Path, monkeypatch) -> None:
    """CA-01: un token desactualizado en JSON se detecta como outdated y se repara con refresh_local_mcp_headers()."""
    claude_cfg = tmp_path / ".claude.json"
    claude_cfg.write_text(
        json.dumps({
            "mcpServers": {
                "spec2ship-memory-graph": {
                    "url": "http://127.0.0.1:8000/api/mcp",
                    "headers": {"Authorization": "Bearer OLD_STALE_TOKEN", "X-Orchestrator-Client": "mcp"},
                }
            }
        }),
        encoding="utf-8",
    )
    monkeypatch.setitem(mcps_service._AGENT_MCP_PATHS, "claude", [claude_cfg])
    prev_agents = list((core_settings.load() or {}).get("agents") or [])
    try:
        core_settings.update({
            "agents": [{"name": "Claude Code", "delivery": "claude", "enabled": True}],
        })

        st_before = autoconfig.get_autoconfig_status()["agents"][0]["mcp"]
        assert st_before["status"] == "outdated"

        fixed = mcps_service.refresh_local_mcp_headers()
        assert len(fixed) >= 1
        assert claude_cfg.with_suffix(".json.bak").is_file()

        st_after = autoconfig.get_autoconfig_status()["agents"][0]["mcp"]
        assert st_after["status"] == "ok"
    finally:
        core_settings.update({"agents": prev_agents})


def test_rules_import_strips_spec2ship_block_dedups_and_never_touches_core_rules(client, tmp_path: Path) -> None:
    """CA-02: importación de reglas quita bloque Spec2Ship, detecta duplicados, nunca escribe en CORE_RULES_DIR y funciona con paths."""
    unreg_repo = tmp_path / "unregistered-repo"
    unreg_repo.mkdir()
    (unreg_repo / "AGENTS.md").write_text(
        "# Reglas del equipo\n\nUsar TypeScript estricto y nunca saltarse --no-verify.\n"
        "<!-- ai-orchestrator:start agent=\"Antigravity\" -->\nBloque inyectado por Spec2Ship\n<!-- ai-orchestrator:end agent=\"Antigravity\" -->\n",
        encoding="utf-8",
    )
    # También creamos una skill en el repo NO registrado para validar GET /api/skills/sources?paths=...
    sk_dir = unreg_repo / ".agents" / "skills" / "custom-unreg-skill"
    sk_dir.mkdir(parents=True)
    (sk_dir / "SKILL.md").write_text("---\nname: custom-unreg-skill\ndescription: Skill temporal\n---\n\n# Body\n", encoding="utf-8")

    # 1. Skills con paths sin registrar el repo en BD
    sk_res = client.get("/api/skills/sources", params={"paths": str(unreg_repo)})
    assert sk_res.status_code == 200, sk_res.text
    proj_sources = sk_res.json()["projects"]
    assert any(
        p.get("unregistered") and any(s["slug"] == "custom-unreg-skill" for s in p["skills"])
        for p in proj_sources
    )

    # 2. Reglas con paths sin registrar el repo en BD
    src_res = client.get("/api/rules/import-sources", params={"paths": str(unreg_repo)})
    assert src_res.status_code == 200, src_res.text
    repo_rules = src_res.json()["repo_rules"][0]["rules"]
    assert len(repo_rules) == 1
    rule_item = repo_rules[0]
    assert "Bloque inyectado por Spec2Ship" not in rule_item["preview"]
    assert "TypeScript estricto" in rule_item["preview"]
    assert len(rule_item["warnings"]) >= 1  # aviso no bloqueante por --no-verify

    # 3. Importar como regla global de usuario -> va a user-rules/, jamás a core-rules/
    core_dir = core_config.ORCH_ROOT / "core-rules"
    core_before = sorted(p.name for p in core_dir.glob("*.md")) if core_dir.is_dir() else []

    imp = client.post(
        "/api/rules/import-local",
        json={"items": [{"path": rule_item["path"], "scope": "global", "overwrite": True}]},
    )
    assert imp.status_code == 201, imp.text
    imported = imp.json()["imported"]
    assert len(imported) == 1
    target_path = Path(imported[0]["target"])
    assert target_path.is_file()
    assert target_path.parent == (core_config.ORCH_ROOT / "user-rules").resolve()
    assert "Bloque inyectado por Spec2Ship" not in target_path.read_text(encoding="utf-8")

    core_after = sorted(p.name for p in core_dir.glob("*.md")) if core_dir.is_dir() else []
    assert core_before == core_after

    # 4. Re-escaneo detecta duplicado por hash normalizado
    src_res2 = client.get("/api/rules/import-sources", params={"paths": str(unreg_repo)})
    assert src_res2.json()["repo_rules"][0]["rules"][0]["duplicate"] is True

    # 5. Visible en /api/docs (y por tanto en MCP list_docs/read_doc)
    docs = client.get("/api/docs").json()
    assert any(d["path"].startswith("user-rules/") for d in docs)


def test_manual_doc_creation_via_post_api_docs_file(client) -> None:
    """Creación manual de guías y reglas desde el panel (POST /api/docs/file)."""
    r_glob = client.post(
        "/api/docs/file",
        json={"title": "Guía de diseño UI", "scope": "global", "content": "Usar tipografía clara."},
    )
    assert r_glob.status_code == 201, r_glob.text
    assert r_glob.json()["path"] == "user-rules/guia-de-diseno-ui.md"

    r_proj = client.post(
        "/api/docs/file",
        json={"title": "Regla local Alpha", "scope": "project", "project_id": "alpha", "content": "Sin secretos."},
    )
    assert r_proj.status_code == 201, r_proj.text
    assert r_proj.json()["path"] == "projects/alpha/rules/regla-local-alpha.md"

