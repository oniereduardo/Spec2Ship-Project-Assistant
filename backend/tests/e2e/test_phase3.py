"""Integraciones unificadas, GitHub, credenciales de Basecamp, plantilla del reporte, proyecto de las acciones y analizador detectado."""
import json
import subprocess
import sys

from app.modules.integrations import basecamp_router as bc_router
from app.modules.integrations import service as integrations
from app.modules.integrations import repo_service as repo
def test_integrations_lifecycle(client):
    items = {i["id"]: i for i in client.get("/api/integrations").json()["integrations"]}
    assert {"gitlab", "github", "basecamp", "jira", "linear", "bitbucket", "slack"}.issubset(set(items)) and items["jira"]["status"] == "off"
    assert client.put("/api/integrations/jira", json={"url": "https://x"}).status_code == 200
    assert client.delete("/api/integrations/jira").status_code == 200
    assert client.put("/api/integrations/gitlab", json={"url": "http://inseguro"}).status_code == 400
    r = client.put("/api/integrations/gitlab", json={"url": "https://127.0.0.1:9", "token": "glpat-PRUEBA"})
    assert r.status_code == 200 and "glpat-PRUEBA" not in r.text and r.json()["status"] == "ok"
    t = client.post("/api/integrations/gitlab/test").json()
    assert t["status"] == "error" and "No se pudo conectar" in t["last_test"]["detail"]
    off = client.delete("/api/integrations/gitlab").json()
    assert off["status"] == "off" and client.post("/api/integrations/gitlab/test").status_code == 400


def test_basecamp_credentials_and_test(client, tmp_path, monkeypatch):
    client.put("/api/integrations/basecamp", json={"account_id": 123, "client_id": "cid", "client_secret": "csec", "refresh_token": "rt"})
    try:
        item = next(i for i in client.get("/api/integrations").json()["integrations"] if i["id"] == "basecamp")
        assert item["configured"] and item["account_id"] == 123 and "csec" not in json.dumps(item)
        calls = []

        def fake_http(url, headers, data=None):
            calls.append(url)
            return {"access_token": "AT"} if "launchpad" in url else {"name": "Persona de prueba"}
        monkeypatch.setattr(integrations, "_http", fake_http)
        t = client.post("/api/integrations/basecamp/test").json()
        assert t["status"] == "ok" and t["last_test"]["detail"] == "Conectado como Persona de prueba"
        assert calls[1] == "https://3.basecampapi.com/123/my/profile.json"
        # la publicación la hace el backend con las credenciales guardadas (sin script ni argumentos con secretos)
        from app.modules.integrations import basecamp_client
        from tests.unit.test_basecamp_client import FakeBasecamp
        fake = FakeBasecamp()
        monkeypatch.setattr(basecamp_client.urllib.request, "urlopen", fake)
        body = {"project_id": 1, "todoset_id": 2, "listas": [{"nombre": "G", "tareas": [{"titulo": "t", "dias": 1}]}]}
        r = client.post("/api/basecamp/run", json=body)
        assert r.json()["ok"] and "csec" not in r.text
        token_req = fake.calls[0]
        assert "launchpad" in token_req[1] and "https://3.basecampapi.com/123/my/profile.json" == fake.calls[1][1]
    finally:
        client.delete("/api/integrations/basecamp")


def test_github_and_hosting(client, root, monkeypatch):
    from conftest import _git
    repo_dir = root / "repos" / "ghdemo"
    repo_dir.mkdir(parents=True)
    (repo_dir / "a.txt").write_text("x")
    _git(repo_dir, "init", "-q", "-b", "main"); _git(repo_dir, "add", "."); _git(repo_dir, "commit", "-q", "-m", "inicio")
    _git(repo_dir, "remote", "add", "origin", "git@github.com:acme/ghdemo.git")
    client.post("/api/projects", json={"id": "ghdemo", "name": "GH demo", "path": str(repo_dir)})
    assert client.get("/api/repo/ghdemo/github").json()["configured"] is False
    client.put("/api/integrations/github", json={"url": "https://api.github.com", "token": "ghp_x"})
    fake = {
        "/repos/acme/ghdemo": {"html_url": "https://github.com/acme/ghdemo", "default_branch": "main"},
        "/repos/acme/ghdemo/pulls?state=open&per_page=20&sort=updated&direction=desc": [
            {"number": 7, "title": "Login", "user": {"login": "ana"}, "head": {"ref": "feat"}, "base": {"ref": "main"},
             "draft": False, "updated_at": "2026-12-01T10:00:00Z", "html_url": "https://github.com/acme/ghdemo/pull/7"}],
        "/repos/acme/ghdemo/actions/runs?per_page=12": {"workflow_runs": [
            {"id": 1, "conclusion": "failure", "status": "completed", "head_branch": "feat", "head_sha": "abcdef123456",
             "name": "CI", "updated_at": "2026-12-01T10:05:00Z", "html_url": "https://github.com/acme/ghdemo/actions/runs/1"}]},
    }
    monkeypatch.setattr(repo, "_gh", lambda api, token, path, conn_id=None: fake[path])
    h = client.get("/api/repo/ghdemo/hosting?refresh=true").json()
    assert h["provider"] == "github" and h["merge_requests"][0]["iid"] == 7 and h["pipelines"][0]["status"] == "failed"
    assert client.get("/api/repo/ghdemo").json()["provider"] == "github"
    assert client.get("/api/repo/alpha").json()["provider"] == "gitlab"  # remoto gitlab.example.com
    client.delete("/api/integrations/github")


def test_report_template(client, root):
    client.patch("/api/settings", json={"report": {"title": "Informe de {mes}", "accent": "#2FB67C", "font": "serif", "density": "airy"}})
    r = client.post("/api/actions/monthly-report", json={"month": "2026-11", "project_id": "all"}).json()
    assert isinstance(r["projects"], list) and len(r["artifacts"]) >= 2
    name_a = next(p.replace("\\", "/").rsplit("/", 1)[-1] for p in r["artifacts"] if "/alpha/" in p.replace("\\", "/"))
    name_b = next(p.replace("\\", "/").rsplit("/", 1)[-1] for p in r["artifacts"] if "/beta/" in p.replace("\\", "/"))
    assert name_a.endswith("_doc_reporte-mensual-2026-11.md") and name_b.endswith("_doc_reporte-mensual-2026-11.md")
    art_a = client.get(f"/api/artifacts/alpha/{name_a}").json()
    art_b = client.get(f"/api/artifacts/beta/{name_b}").json()
    assert art_a["title"].startswith("Informe de noviembre 2026")
    assert art_b["title"].startswith("Informe de noviembre 2026")
    rep = client.get("/api/settings").json()["report"]
    assert rep["language"] == "es" and rep["accent"] == "#2FB67C" and rep["font"] == "serif" and "hours" not in rep

    # Switching report language to English and running for only 'alpha' updates only alpha, leaving beta intact
    client.patch("/api/settings", json={"report": {"language": "en", "title": "Reporte mensual · {mes}"}})
    r_one = client.post("/api/actions/monthly-report", json={"month": "2026-11", "project_id": "alpha"}).json()
    assert r_one["count"] == 1
    art_en = client.get(f"/api/artifacts/alpha/{name_a}").json()
    art_b_after = client.get(f"/api/artifacts/beta/{name_b}").json()
    assert art_en["title"].startswith("Monthly report · November 2026") and "## Summary" in art_en["content"]
    assert art_b_after["title"].startswith("Informe de noviembre 2026")
    client.patch("/api/settings", json={"report": {"language": "es", "title": "Reporte mensual · {mes}"}})


def test_custom_action_project_modes(client):
    base = {"command": sys.executable, "args": ["-c", "import sys;print(sys.argv[1])", "{PROJECT_ID}"]}
    client.post("/api/custom-actions", json={"name": "Fija", **base, "project_id": "beta"})
    client.post("/api/custom-actions", json={"name": "Pregunta", **base, "needs_project": True, "project_id": "beta"})
    acts = {a["id"]: a for a in client.get("/api/custom-actions").json()["actions"]}
    assert acts["fija"]["project_mode"] == "fixed" and acts["pregunta"]["project_mode"] == "ask"
    assert client.post("/api/custom-actions/fija/run", json={}).json()["stdout"].strip() == "beta"
    assert client.post("/api/custom-actions/pregunta/run", json={}).status_code == 400
    assert client.post("/api/custom-actions/pregunta/run", json={"project_id": "alpha"}).json()["stdout"].strip() == "alpha"
    client.delete("/api/custom-actions/fija"); client.delete("/api/custom-actions/pregunta")


def test_detected_analyzer(client, root):
    d = root / "repos" / "pyonly"
    d.mkdir(parents=True)
    (d / "requirements.txt").write_text("fastapi\n")
    client.post("/api/projects", json={"id": "pyonly", "name": "Py", "path": str(d)})
    assert client.get("/api/projects/pyonly").json()["detected_analyzer"] == "python"
    assert next(p for p in client.get("/api/projects").json() if p["id"] == "alpha")["detected_analyzer"] == "manual"


def test_system_reports_secret_store(client):
    s = client.get("/api/system").json()
    assert s["secrets_store"] == "file" and "config.json" in s["secrets_label"]


def test_integration_keys_status_never_expose_values(client):
    client.put("/api/integrations/github", json={"url": "https://api.github.com", "token": "ghp_VALOR_SECRETO"})
    gh = next(i for i in client.get("/api/integrations").json()["integrations"] if i["id"] == "github")
    assert gh["keys"] == [{"field": "token", "key": "github_token", "where": "file", "entry": None}]  # modo archivo en pruebas
    assert "ghp_VALOR_SECRETO" not in client.get("/api/integrations").text
    client.delete("/api/integrations/github")
    gh = next(i for i in client.get("/api/integrations").json()["integrations"] if i["id"] == "github")
    assert gh["keys"][0]["where"] is None


def test_removing_basecamp_clears_stored_credentials(client):
    client.put("/api/integrations/basecamp", json={
        "account_id": 99, "client_id": "cid", "client_secret": "csec", "refresh_token": "rtok",
    })
    item = lambda: next(i for i in client.get("/api/integrations").json()["integrations"] if i["id"] == "basecamp")  # noqa: E731
    assert item()["configured"] is True
    r = client.delete("/api/integrations/basecamp").json()
    assert r["status"] == "off" and r["configured"] is False
    assert item()["configured"] is False
    body = {"project_id": 1, "todoset_id": 2, "listas": [{"nombre": "G", "tareas": [{"titulo": "t", "dias": 1}]}]}
    assert client.post("/api/basecamp/run", json=body).status_code == 400
