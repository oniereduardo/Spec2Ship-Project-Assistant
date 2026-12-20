"""Varias conexiones de GitLab/GitHub y la conexión de cada proyecto (sin red: servidores simulados)."""
import io
import json
import subprocess
import urllib.parse

import pytest

REPOS = {  # proyecto → remoto
    "gl-com": "https://gitlab.com/equipo/app.git",
    "gl-corp": "git@gitlab.corp.test:banco/tpv.git",
    "gh-one": "https://github.com/one/r1.git",
    "gh-two": "https://github.com/two/r2.git",
    "gl-none": "https://gitlab.nadie.test/x/y.git",
}


class FakeHosts:
    """Responde como GitLab y GitHub; guarda (host, ruta, token) de cada petición."""

    def __init__(self):
        self.calls: list[tuple[str, str, str]] = []

    def __call__(self, req, timeout=None, context=None):  # S2S-128: open_url pasa el contexto TLS de la conexión
        u = urllib.parse.urlparse(req.full_url)
        h = {k.lower(): v for k, v in req.header_items()}
        tok = h.get("private-token") or h.get("authorization", "").removeprefix("Bearer ")
        self.calls.append((u.hostname, u.path, tok))
        if u.path.endswith("/user"):
            data = {"username": "ana", "login": "ana"}
        elif "/merge_requests" in u.path or "/pipelines" in u.path or "/pulls" in u.path:
            data = []
        elif "/actions/runs" in u.path:
            data = {"workflow_runs": []}
        else:
            data = {"web_url": f"https://{u.hostname}/p", "html_url": f"https://{u.hostname}/p", "default_branch": "main"}
        r = io.BytesIO(json.dumps(data).encode())
        r.__enter__ = lambda *_: r
        r.__exit__ = lambda *_: False
        return r

    def tokens_for(self, host):
        return {t for h, _, t in self.calls if h == host}


@pytest.fixture()
def setup(client, tmp_path, monkeypatch):
    import urllib.request
    fake = FakeHosts()
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    for pid, remote in REPOS.items():
        d = tmp_path / pid
        d.mkdir()
        subprocess.run(["git", "init", "-q", str(d)], check=True)
        subprocess.run(["git", "-C", str(d), "remote", "add", "origin", remote], check=True)
        assert client.post("/api/projects", json={"id": pid, "name": pid, "path": str(d)}).status_code == 201
    client.put("/api/integrations/gitlab", json={"url": "https://gitlab.com", "token": "TOK-GL-COM"})
    client.put("/api/integrations/github", json={"url": "https://api.github.com", "token": "TOK-GH-ONE"})
    corp = client.post("/api/integrations", json={"provider": "gitlab", "name": "GitLab del banco",
                                                  "url": "https://gitlab.corp.test", "token": "TOK-GL-CORP"})
    two = client.post("/api/integrations", json={"provider": "github", "name": "GitHub cuenta 2",
                                                 "url": "https://api.github.com", "token": "TOK-GH-TWO"})
    assert corp.status_code == 201 and two.status_code == 201
    yield fake, corp.json(), two.json()
    for pid in REPOS:
        client.delete(f"/api/projects/{pid}")
    for c in client.get("/api/integrations").json()["integrations"]:
        if c.get("provider") and not c.get("primary"):
            client.delete(f"/api/integrations/{c['id']}")
    client.patch("/api/settings", json={"gitlab_token": "", "github_token": "", "gitlab_url": "https://gitlab.com"})


def test_each_project_uses_the_connection_of_its_server(client, setup):
    fake, corp, _ = setup
    assert corp["id"] == "gitlab-gitlab-corp-test" and corp["configured"] and corp["host"] == "gitlab.corp.test"
    com = client.get("/api/repo/gl-com/hosting").json()
    bank = client.get("/api/repo/gl-corp/hosting").json()
    assert com["provider"] == bank["provider"] == "gitlab"
    assert com["connection"]["id"] == "gitlab" and bank["connection"]["id"] == corp["id"]
    assert com["repo_connection"] == "" and not bank.get("error")
    # Cada token solo viaja a su servidor
    assert fake.tokens_for("gitlab.com") == {"TOK-GL-COM"} and fake.tokens_for("gitlab.corp.test") == {"TOK-GL-CORP"}
    assert any(p.endswith("/projects/banco%2Ftpv") for h, p, _ in fake.calls if h == "gitlab.corp.test")


def test_two_accounts_on_the_same_server_by_choosing_the_connection(client, setup):
    fake, _, two = setup
    assert client.get("/api/repo/gh-two/hosting").json()["connection"]["id"] == "github"  # automática: la principal
    p = client.patch("/api/projects/gh-two", json={"repo_connection": two["id"]})
    assert p.status_code == 200 and p.json()["repo_connection"] == two["id"]
    fake.calls.clear()
    out = client.get("/api/repo/gh-two/hosting?refresh=true").json()
    assert out["connection"]["id"] == two["id"] and out["repo_connection"] == two["id"] and out["remote"] == "two/r2"
    assert fake.tokens_for("api.github.com") == {"TOK-GH-TWO"}
    client.get("/api/repo/gh-one/hosting?refresh=true")
    assert "TOK-GH-ONE" in fake.tokens_for("api.github.com")
    assert client.patch("/api/projects/gh-two", json={"repo_connection": "no-existe"}).status_code == 400


def test_server_without_connection_says_which_one_is_missing(client, setup):
    fake, *_ = setup
    out = client.get("/api/repo/gl-none/hosting").json()
    assert out["configured"] is False and out["provider"] == "gitlab" and out["missing_host"] == "gitlab.nadie.test"
    assert not fake.tokens_for("gitlab.nadie.test")


def test_listing_shows_projects_per_connection_and_never_tokens(client, setup):
    _, corp, two = setup
    client.patch("/api/projects/gh-two", json={"repo_connection": two["id"]})
    items = {i["id"]: i for i in client.get("/api/integrations").json()["integrations"]}
    assert [i for i in items if i.startswith(("gitlab", "github"))] == ["gitlab", corp["id"], "github", two["id"]]
    assert {p["id"] for p in items[corp["id"]]["projects"]} == {"gl-corp"}
    assert {(p["id"], p["auto"]) for p in items[two["id"]]["projects"]} == {("gh-two", False)}
    assert client.post(f"/api/integrations/{corp['id']}/test").json()["last_test"]["ok"]
    raw = json.dumps(client.get("/api/settings").json()) + json.dumps(items)
    assert "TOK-" not in raw and client.get("/api/settings").json()["git_connections"]


def test_removing_a_connection_returns_its_projects_to_automatic(client, setup):
    _, _, two = setup
    client.patch("/api/projects/gh-two", json={"repo_connection": two["id"]})
    r = client.delete(f"/api/integrations/{two['id']}").json()
    assert r["deleted"] and r["projects_released"] == ["gh-two"]
    assert client.get("/api/projects/gh-two").json()["repo_connection"] == ""
    assert two["id"] not in {i["id"] for i in client.get("/api/integrations").json()["integrations"]}
    from app.core import settings
    assert not settings.load().get(f"conn_{two['id']}_token")  # su token se borró
    assert settings.load().get("conn_gitlab-gitlab-corp-test_token")  # el de las demás sigue
