"""Fase 2: entrega automática instalable, acciones propias, analizadores JS/Python, secretos y reglas de partida."""
import json
import sys

import pytest

from app.core import secrets
from app.modules.agents import hooks
# ---------------------------------------------------------------- hooks
@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    return tmp_path


def test_claude_hook_merges_and_uninstalls(home):
    f = home / ".claude" / "settings.json"
    f.parent.mkdir()
    f.write_text(json.dumps({"model": "opus", "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "echo mío"}]}]}}))
    assert hooks.plan("claude-hook", "Claude Code")["changes"] and json.loads(f.read_text())["model"] == "opus"  # plan no toca
    hooks.apply("claude-hook", "Claude Code")
    data = json.loads(f.read_text())
    assert data["model"] == "opus"
    cmds = [h["command"] for g in data["hooks"]["SessionStart"] for h in g["hooks"]]
    assert "echo mío" in cmds and any("inbox --hook" in c for c in cmds)
    assert (home / ".claude" / "settings.json.orch-bak").exists()
    assert hooks.apply("claude-hook", "Claude Code")["changes"] is False  # idempotente
    hooks.apply("claude-hook", "Claude Code", install=False)
    data = json.loads(f.read_text())
    assert [h["command"] for g in data["hooks"]["SessionStart"] for h in g["hooks"]] == ["echo mío"]
    assert "UserPromptSubmit" not in data["hooks"]


def test_antigravity_and_opencode_hooks(home):
    hooks.apply("antigravity-hook", "Mi Agente")
    cfg = json.loads((home / ".gemini" / "config" / "hooks.json").read_text())
    cmd = cfg["ai-orchestrator-inbox"]["PreInvocation"][0]["command"]
    assert "ORCH_AGENT='Mi Agente'" in cmd or '--agent "Mi Agente"' in cmd
    hooks.apply("opencode-plugin", "OpenCode")
    plugin = (home / ".config" / "opencode" / "plugins" / "orch-inbox.js").read_text()
    assert '"OpenCode"' in plugin and "--hook=plain" in plugin
    hooks.apply("opencode-plugin", "OpenCode", install=False)
    assert not (home / ".config" / "opencode" / "plugins" / "orch-inbox.js").exists()
    with pytest.raises(ValueError):
        hooks.plan("manual", "X")


def test_opencode_plugin_matches_installed_version(monkeypatch):
    """OpenCode 2.x exige `export default { id, setup }`; 1.x, funciones exportadas."""
    v2 = hooks.opencode_plugin("OpenCode", 2)
    assert "export default {" in v2 and 'id: "spec2ship.orch-inbox"' in v2 and "setup(api)" in v2
    assert 'api.session.hook("context"' in v2 and "location?.directory" in v2 and "experimental.chat" not in v2
    assert "ctx.system.push(" in v2 and "api.session.synthetic(" not in v2  # no crear sintéticos que cuelgan `opencode run`
    v1 = hooks.opencode_plugin("OpenCode", 1)
    assert "experimental.chat.system.transform" in v1 and "export default OrchInboxPlugin" in v1
    monkeypatch.setattr(hooks.shutil, "which", lambda _: None)
    assert hooks.opencode_major() == 2  # sin OpenCode instalado se asume la versión actual

    class Done:
        stdout = "opencode v1.4.2\n"
    monkeypatch.setattr(hooks.shutil, "which", lambda _: "/usr/bin/opencode")
    monkeypatch.setattr("subprocess.run", lambda *a, **k: Done())
    assert hooks.opencode_major() == 1


def test_hook_endpoints(client, home):
    client.post("/api/agents/config", json={"name": "Gemini", "delivery": "antigravity-hook"})
    prev = client.get("/api/agents/config/Gemini/hook").json()
    assert prev["changes"] and "ai-orchestrator-inbox" in prev["content"]
    assert client.post("/api/agents/config/Gemini/hook", json={"action": "install"}).status_code == 400  # sin confirmar
    r = client.post("/api/agents/config/Gemini/hook", json={"action": "install", "confirm": True}).json()
    assert r["installed"] is True
    client.post("/api/agents/config", json={"name": "Manual", "delivery": "manual"})
    assert client.get("/api/agents/config/Manual/hook").status_code == 400
    client.delete("/api/agents/config/Gemini"); client.delete("/api/agents/config/Manual")


# ---------------------------------------------------------------- acciones propias
def test_custom_actions(client, panel):
    assert client.post("/api/custom-actions", json={"name": "Malo", "command": "rm -rf"}).status_code == 400
    a = client.post("/api/custom-actions", json={"name": "Contar archivos", "command": sys.executable,
                                                  "args": ["-c", "import os,sys;print(len(os.listdir(sys.argv[1])))", "{PROJECT_ROOT}"],
                                                  "save_artifact": True}).json()
    assert a["id"] == "contar-archivos" and a["available"] and a["requires_project"]
    assert client.post("/api/custom-actions/contar-archivos/run", json={}).status_code == 400  # falta proyecto
    r = client.post("/api/custom-actions/contar-archivos/run", json={"project_id": "alpha"}).json()
    assert r["ok"] and r["stdout"].strip().isdigit() and r["artifact"].endswith("accion-contar-archivos.md")
    client.post("/api/custom-actions", json={"name": "Externa", "command": sys.executable, "args": ["-c", "print(1)"], "external": True})
    assert client.post("/api/custom-actions/externa/run", json={}, headers=panel).status_code == 409
    assert client.post("/api/custom-actions/externa/run", json={"confirm": True}, headers=panel).json()["ok"]
    assert client.put("/api/custom-actions/externa", json={"command": "bash -c x"}).status_code == 400
    assert client.delete("/api/custom-actions/externa").status_code == 200
    assert client.delete("/api/custom-actions/contar-archivos").status_code == 200


# ---------------------------------------------------------------- analizadores
def test_js_and_python_analyzers(client, root):
    web = root / "repos" / "web"
    for mod, src in {"auth": "import { api } from '../api/client'\n", "api": "export const api = 1\n",
                     "cart": "import x from '@/features/auth/x'\n"}.items():
        (web / "src" / "features" / mod).mkdir(parents=True)
        (web / "src" / "features" / mod / "index.ts").write_text(src)
    (web / "src" / "features" / "cart" / "cart.test.ts").write_text("test('x', () => {})\n")
    (web / "package.json").write_text("{}")
    py = root / "repos" / "pyapp"
    for mod, src in {"billing": "from pyapp.users import models\n", "users": "from ..billing import x\n"}.items():
        (py / "pyapp" / mod).mkdir(parents=True)
        (py / "pyapp" / mod / "__init__.py").write_text(src)
    (py / "pyapp" / "__init__.py").write_text("")
    (py / "pyproject.toml").write_text("[project]\nname='pyapp'\n")
    for pid, path in (("web", web), ("pyapp", py)):
        assert client.post("/api/projects", json={"id": pid, "name": pid, "path": str(path)}).status_code in (200, 201)
    s = client.post("/api/graph/sync", json={}).json()
    summary = s["synced"]
    assert summary["web"]["analyzer"] == "js" and summary["pyapp"]["analyzer"] == "python"
    g = client.get("/api/graph").json()
    labels = {n["id"]: n for n in g["nodes"]}
    assert labels["web:feature:cart"]["status"] == "tested" and labels["web:feature:api"]["status"] == "implemented"
    deps = {(e["source"], e["target"]) for e in g["edges"] if e["type"] == "depends_on"}
    assert ("web:feature:auth", "web:feature:api") in deps and ("web:feature:cart", "web:feature:auth") in deps
    assert ("pyapp:feature:billing", "pyapp:feature:users") in deps and ("pyapp:feature:users", "pyapp:feature:billing") in deps
    client.patch("/api/projects/web", json={"analyzer": "manual"})
    client.post("/api/graph/sync", json={})
    assert not any(n["id"].startswith("web:feature:") for n in client.get("/api/graph").json()["nodes"])


# ---------------------------------------------------------------- secretos
def test_secrets_file_mode(client):
    assert secrets.store() == "file"
    client.patch("/api/settings", json={"gitlab_token": "glpat-archivo"})
    assert secrets.get("gitlab_token") == "glpat-archivo" and client.get("/api/settings").json()["secrets_store"] == "file"
    client.patch("/api/settings", json={"gitlab_token": ""})


def test_secrets_keyring_mode(monkeypatch):
    from app.core import settings
    vault = {}

    class Fake:
        def get_password(self, s, k): return vault.get((s, k))
        def set_password(self, s, k, v): vault[(s, k)] = v
        def delete_password(self, s, k): vault.pop((s, k))

    monkeypatch.setattr(secrets, "_keyring", lambda: Fake())
    settings.update({"gitlab_token": "glpat-viejo"})
    assert secrets.migrate() == ["gitlab_token"]
    assert vault[("ai-orchestrator", "gitlab_token")] == "glpat-viejo" and settings.load()["gitlab_token"] == ""
    assert secrets.get("gitlab_token") == "glpat-viejo"
    secrets.put("gitlab_token", "")
    assert vault == {}


# ---------------------------------------------------------------- reglas de partida
def test_rule_packs(client, root):
    packs = {p["id"]: p for p in client.get("/api/onboarding/rule-packs").json()["packs"]}
    assert set(packs) == {"neutral", "flutter", "web", "python", "empty"} and packs["empty"]["files"] == []
    assert any(f["name"] == "20-flutter.md" for f in packs["flutter"]["files"])
    r = client.post("/api/onboarding/rule-packs/apply", json={"pack": "web", "project_id": "alpha"}).json()
    assert "projects/alpha/rules/20-web.md" in r["created"]
    again = client.post("/api/onboarding/rule-packs/apply", json={"pack": "web", "project_id": "alpha"}).json()
    assert again["created"] == [] and len(again["skipped"]) == 3
    g = client.post("/api/onboarding/rule-packs/apply", json={"pack": "neutral"}).json()
    assert "core-rules/00-protocolo-agentes.md" in g["created"]
    assert (root / "core-rules" / "00-orchestrator-protocol.md").exists()  # lo existente no se toca
    assert client.post("/api/onboarding/rule-packs/apply", json={"pack": "nada"}).status_code == 404
