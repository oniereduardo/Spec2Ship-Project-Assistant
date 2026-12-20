"""S2S-128: permisos del token de GitLab/GitHub con servidores falsos que responden como los reales.

Formatos tomados de las respuestas reales:
- GitLab 403: cuerpo `{"error":"insufficient_scope","error_description":…,"scope":"api read_api"}` y cabecera
  `WWW-Authenticate: Bearer realm="Protected by OAuth 2.0", error="insufficient_scope", …, scope="api read_api"`.
- GitLab `GET /api/v4/personal_access_tokens/self`: `{"scopes": [...], "active": true, …}`.
- GitHub: `X-OAuth-Scopes` (lo que tiene un token clásico), `X-Accepted-OAuth-Scopes` y
  `X-Accepted-GitHub-Permissions` (lo que pide la llamada; este último con tokens detallados).
"""
from __future__ import annotations

import email.message
import io
import json
import ssl
import tempfile
import threading
from pathlib import Path
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

pytest.importorskip("cryptography")
from tls_pki import make_ca, make_leaf  # noqa: E402  (tests/unit/tls_pki.py)

from app.modules.integrations import git_connections as gc, repo_service, tls_trust  # noqa: E402
from app.modules.integrations import token_scopes as ts  # noqa: E402

CA = make_ca("QA Git Root")

GL_SCOPES = {"glpat-ok": ["read_api"], "glpat-user": ["read_user"], "glpat-repo": ["read_repository"]}
GH_SCOPES = {"ghp_ok": "repo, read:org", "ghp_public": "read:user", "github_pat_fine": None}


def _insufficient(handler: BaseHTTPRequestHandler, scope: str) -> None:
    body = json.dumps({"error": "insufficient_scope", "error_description": "The request requires higher privileges "
                       "than provided by the access token.", "scope": scope}).encode()
    handler.send_response(403)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("WWW-Authenticate", 'Bearer realm="Protected by OAuth 2.0", error="insufficient_scope", '
                        f'error_description="The request requires higher privileges than provided by the access '
                        f'token.", scope="{scope}"')
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class FakeGit(BaseHTTPRequestHandler):
    def log_message(self, *a) -> None:
        pass

    def _json(self, data, status: int = 200, headers: dict | None = None) -> None:
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        if path.startswith("/api/v4/"):
            scopes = GL_SCOPES.get(self.headers.get("PRIVATE-TOKEN", ""), [])
            if path == "/api/v4/personal_access_tokens/self":
                return self._json({"id": 7, "name": "qa", "scopes": scopes, "active": True, "revoked": False})
            if path == "/api/v4/version":
                return self._json({"version": "16.11.2-ee"}) if set(scopes) & {"read_api", "read_user"} \
                    else _insufficient(self, "api read_api read_user")
            if path == "/api/v4/user":
                if set(scopes) & {"api", "read_api", "read_user"}:
                    return self._json({"username": "ana"})
                return _insufficient(self, "api read_api read_user")
            if set(scopes) & {"api", "read_api"}:
                return self._json([] if "merge_requests" in path or "pipelines" in path else {"web_url": "w"})
            return _insufficient(self, "api read_api")
        token = self.headers.get("Authorization", "").removeprefix("Bearer ")
        classic = GH_SCOPES.get(token)
        extra = {} if classic is None else {"X-OAuth-Scopes": classic}
        if path == "/user":
            return self._json({"login": "ana"}, headers=extra)
        if token == "github_pat_fine":
            return self._json({"message": "Resource not accessible by personal access token"}, 403,
                              {"X-Accepted-GitHub-Permissions": "pull_requests=read"})
        if classic is not None and "repo" not in classic:
            return self._json({"message": "Not Found"}, 403, {**extra, "X-Accepted-OAuth-Scopes": "repo"})
        return self._json([] if "pulls" in path else {"workflow_runs": []} if "runs" in path else {"html_url": "h"},
                          headers=extra)


@pytest.fixture(scope="module")
def fake() -> str:
    """GitLab/GitHub falso por HTTPS (las conexiones solo admiten https://), con un certificado de la CA de prueba."""
    leaf = make_leaf(CA)
    tmp = Path(tempfile.mkdtemp(prefix="s2s128-"))
    (tmp / "c.pem").write_text(leaf.pem + CA.pem)
    (tmp / "k.pem").write_bytes(leaf.key_pem())
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(tmp / "c.pem"), str(tmp / "k.pem"))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeGit)
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"https://localhost:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


@pytest.fixture()
def connection(client, fake):
    made: list[str] = []

    def make(provider: str, token: str) -> str:
        c = client.post("/api/integrations", json={"provider": provider, "name": f"{provider} QA", "url": fake,
                                                   "token": token}).json()
        made.append(c["id"])
        tls_trust.save(c["id"], CA.der)                                     # el servidor falso usa la CA de prueba
        return c["id"]
    yield make
    for iid in made:
        client.delete(f"/api/integrations/{iid}")


def _test(client, iid: str, **kw) -> dict:
    return client.post(f"/api/integrations/{iid}/test", **kw).json()["last_test"]


# ── GitLab ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_gitlab_token_with_read_api_has_no_warning(client, connection) -> None:
    last = _test(client, connection("gitlab", "glpat-ok"))
    assert last["ok"] is True and last["detail"] == "Conectado como ana" and "token" not in last


def test_gitlab_warns_about_read_api_even_when_the_test_passes(client, connection, fake) -> None:
    """CA-09: /user pasa con read_user, pero las merge requests fallarán: se avisa ya, con el enlace."""
    last = _test(client, connection("gitlab", "glpat-user"))
    assert last["ok"] is True
    assert last["token"]["missing"] == "read_api" and last["token"]["has"] == ["read_user"]
    assert last["token"]["create_url"] == \
        f"{fake}/-/profile/personal_access_tokens?name=Spec2Ship&scopes=read_api"            # GitLab 16 → /-/profile
    assert "read_api" in last["token"]["warning"]


def test_gitlab_403_names_the_missing_scope(client, connection, fake) -> None:
    """CA-08: un token con solo read_repository: el 403 insufficient_scope dice qué permiso falta."""
    last = _test(client, connection("gitlab", "glpat-repo"))
    assert last["ok"] is False and last["detail"] == "La clave no tiene permiso suficiente: le falta «read_api»"
    assert last["token"]["required"] == ["api", "read_api", "read_user"]
    assert last["token"]["create_url"].startswith(f"{fake}/-/user_settings/personal_access_tokens?")
    en = client.post(f"/api/integrations/{connection('gitlab', 'glpat-repo')}/egress/test",
                     headers={"X-Orchestrator-Lang": "en"}).json()
    assert en["api"]["detail"] == "The token does not have enough permissions: it lacks “read_api”"


def test_repository_view_names_the_missing_scope(client, connection, fake) -> None:
    """CA-08 en Repositorio: las merge requests piden read_api; el error lo nombra y enlaza a crear el token."""
    conn = gc.get(connection("gitlab", "glpat-user"))
    out = repo_service._gitlab_data("p-qa", conn, {"path": "grupo/app"}, True)
    assert out["error"] == "Al token de «gitlab QA» le falta el permiso «read_api»"
    assert out["token_missing"] == "read_api" and out["token_url"].startswith(f"{fake}/-/user_settings/")


# ── GitHub ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_github_classic_token_without_repo_is_warned(client, connection, fake) -> None:
    ok = _test(client, connection("github", "ghp_ok"))
    assert ok["ok"] is True and "token" not in ok
    last = _test(client, connection("github", "ghp_public"))
    assert last["ok"] is True and last["token"]["missing"] == "repo" and last["token"]["has"] == ["read:user"]
    assert last["token"]["create_url"] == f"{fake}/settings/tokens/new?description=Spec2Ship&scopes=repo"


def test_github_fine_grained_token_is_not_guessed(client, connection) -> None:
    """Un token detallado no dice sus permisos en /user: no se avisa a ciegas."""
    assert "token" not in _test(client, connection("github", "github_pat_fine"))


def test_github_repository_view_names_what_the_call_needs(client, connection) -> None:
    classic = gc.get(connection("github", "ghp_public"))
    out = repo_service._github_data("p-qa", classic, {"path": "ana/app"}, True)
    assert out["error"] == "Al token de «github QA» le falta el permiso «repo»" and out["token_missing"] == "repo"
    fine = gc.get(connection("github", "github_pat_fine"))
    out = repo_service._github_data("p-qa", fine, {"path": "ana/app"}, True)
    assert out["token_missing"] == "pull_requests=read"


# ── piezas ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _err(code: int, headers: dict, body: bytes = b"") -> urllib.error.HTTPError:
    msg = email.message.Message()
    for k, v in headers.items():
        msg[k] = v
    return urllib.error.HTTPError("https://x/api", code, "x", msg, io.BytesIO(body))


def test_gitlab_scope_from_header_only_and_other_403() -> None:
    hdr = {"WWW-Authenticate": 'Bearer realm="x", error="insufficient_scope", scope="api read_api"'}
    assert ts.gitlab_required_from_error(_err(403, hdr)) == ["api", "read_api"]
    assert ts.recommend(["api", "read_api"]) == "read_api"
    assert ts.gitlab_required_from_error(_err(403, {}, b'{"message":"403 Forbidden"}')) == []
    assert ts.required_from_error({"provider": "gitlab"}, _err(401, hdr)) == []


def test_token_urls() -> None:
    assert ts.gitlab_token_url("https://gitlab.corp/", "17.2.0") == \
        "https://gitlab.corp/-/user_settings/personal_access_tokens?name=Spec2Ship&scopes=read_api"
    assert ts.gitlab_token_url("https://gitlab.corp", "15.11.0").startswith("https://gitlab.corp/-/profile/")
    assert ts.gitlab_token_url("https://gitlab.corp", "").startswith("https://gitlab.corp/-/user_settings/")
    assert ts.github_token_url("https://api.github.com") == \
        "https://github.com/settings/tokens/new?description=Spec2Ship&scopes=repo"
    assert ts.github_token_url("https://ghe.corp/api/v3").startswith("https://ghe.corp/settings/tokens/new?")
    assert ts.github_scopes(email.message.Message()) is None
