"""S2S-083: salida de red, proxy (incluyendo HTTP plano con rechazo de CONNECT) y confianza TLS en API Managers."""
from __future__ import annotations

import base64
import hashlib
import json
import re
import socket
import ssl
import threading
import urllib.parse
from pathlib import Path

import pytest

from app.core import config as core_config, secrets, settings
from app.modules.integrations import egress, egress_gateway as gw, egress_routes as er, egress_store as es
from app.modules.integrations import net_interfaces as ni, tls_trust

IFACES = [
    ni.NetInterface("en0", "Wi-Fi", "wifi", True, ["10.12.180.143"]),
    ni.NetInterface("utun4", "VPN (utun4)", "vpn", True, ["10.98.0.7"]),
]

MINI_SPEC = {
    "openapi": "3.0.3",
    "info": {"title": "Egress Demo API", "version": "1.0.0"},
    "paths": {
        "/health": {"get": {"tags": ["Infra"], "summary": "Salud", "responses": {"200": {"description": "OK"}}}},
    },
}


class _PlainHttpOrigin:
    """Servidor HTTP local que devuelve MINI_SPEC en /spec y eco JSON en /health."""

    def __init__(self) -> None:
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.port = self.sock.getsockname()[1]
        self.hits: list[str] = []
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self) -> None:
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(c,), daemon=True).start()

    def _handle(self, c: socket.socket) -> None:
        try:
            c.settimeout(5)
            buf = b""
            while b"\r\n\r\n" not in buf:
                d = c.recv(4096)
                if not d:
                    return
                buf += d
            first = buf.split(b"\r\n", 1)[0].decode("iso-8859-1", errors="replace")
            self.hits.append(first)
            path = first.split(" ")[1] if len(first.split(" ")) > 1 else "/"
            body = json.dumps(MINI_SPEC if path == "/spec" else {"ok": True, "path": path}).encode()
            c.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n"
                b"Connection: close\r\n\r\n" % len(body) + body
            )
        except OSError:
            pass
        finally:
            c.close()

    def close(self) -> None:
        self.sock.close()


class _StrictSquidHttpProxy:
    """Proxy tipo Squid: rechaza CONNECT a puertos != 443 con 403 ERR_ACCESS_DENIED y reenvía HTTP plano."""

    def __init__(self, auth: str = "none", user: str = "ana", password: str = "pw-corp") -> None:
        self.auth, self.user, self.password = auth, user, password
        self.nonce = "nonce-s2s-083"
        self.requests: list[tuple[str, str]] = []
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self) -> None:
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(c,), daemon=True).start()

    def _check_auth(self, method: str, target: str, hdr: str) -> bool:
        if self.auth == "none":
            return True
        if self.auth == "basic":
            want = "Basic " + base64.b64encode(f"{self.user}:{self.password}".encode()).decode()
            return hdr.strip() == want
        if self.auth == "digest":
            if not hdr.lower().startswith("digest "):
                return False
            ha1 = hashlib.md5(f"{self.user}:corp:{self.password}".encode()).hexdigest()
            ha2 = hashlib.md5(f"{method}:{target}".encode()).hexdigest()
            resp = hashlib.md5(f"{ha1}:{self.nonce}:{ha2}".encode()).hexdigest()
            return f'response="{resp}"' in hdr
        return False

    def _handle(self, c: socket.socket) -> None:
        try:
            c.settimeout(5)
            buf = b""
            while b"\r\n\r\n" not in buf:
                d = c.recv(4096)
                if not d:
                    return
                buf += d
            head, _, rest = buf.partition(b"\r\n\r\n")
            lines = head.decode("iso-8859-1").split("\r\n")
            method, target, version = lines[0].split(" ", 2)
            hdrs = {}
            for ln in lines[1:]:
                k, _, v = ln.partition(":")
                if k:
                    hdrs[k.strip().lower()] = v.strip()
            pauth = hdrs.get("proxy-authorization", "")
            self.requests.append((lines[0], pauth))
            if method.upper() == "CONNECT":
                c.sendall(
                    b"HTTP/1.1 403 Forbidden\r\nX-Squid-Error: ERR_ACCESS_DENIED 0\r\n"
                    b"Content-Length: 0\r\nConnection: close\r\n\r\n"
                )
                return
            if not self._check_auth(method, target, pauth):
                chal = 'Basic realm="corp"' if self.auth == "basic" else f'Digest realm="corp", nonce="{self.nonce}", algorithm=MD5'
                c.sendall(
                    f"HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: {chal}\r\n"
                    f"Content-Length: 0\r\nConnection: close\r\n\r\n".encode("iso-8859-1")
                )
                return
            u = urllib.parse.urlsplit(target)
            up = socket.create_connection((u.hostname, u.port or 80), timeout=5)
            path = urllib.parse.urlunsplit(("", "", u.path or "/", u.query, ""))
            with up:
                up.sendall(f"{method} {path} {version}\r\nHost: {u.netloc}\r\nConnection: close\r\n\r\n".encode() + rest)
                while True:
                    chunk = up.recv(65536)
                    if not chunk:
                        break
                    c.sendall(chunk)
        except OSError:
            pass
        finally:
            c.close()

    def close(self) -> None:
        self.sock.close()


@pytest.fixture()
def proj(client, tmp_path: Path):
    repo = tmp_path / "apim-egress-proj"
    repo.mkdir()
    pid = "apim-egress-proj"
    assert client.post("/api/projects", json={"id": pid, "name": "APIM Egress Proj", "path": str(repo)}).status_code == 201
    yield pid
    for m in client.get("/api/api-managers", params={"project_id": pid}).json().get("managers", []):
        client.delete(f"/api/api-managers/{m['id']}")
    client.delete(f"/api/projects/{pid}")


@pytest.fixture(autouse=True)
def _clean_gateway(monkeypatch: pytest.MonkeyPatch):
    gw._reset_for_tests()
    monkeypatch.setattr(ni, "list_interfaces", lambda include_down=True: list(IFACES))
    yield
    gw._reset_for_tests()


def test_apim_egress_persistence_validation_secrets_and_cleanup(client, proj: str) -> None:
    """CA-01 / CA-06: validación 422 por campo, secreto solo en llavero, wanted_interfaces y limpieza al borrar."""
    bad = client.post("/api/api-managers", json={
        "project_id": proj,
        "name": "Bad Proxy APIM",
        "platform": "swagger_url",
        "spec_url": "https://api.corp.local/v3/api-docs",
        "egress": {"mode": "proxy", "proxy": {"host": "http://bad", "port": 8080, "auth": "none"}},
    })
    assert bad.status_code == 422
    assert bad.json()["detail"][0]["field"] == "proxy.host"

    created = client.post("/api/api-managers", json={
        "project_id": proj,
        "name": "Corp Gateway",
        "platform": "swagger_url",
        "spec_url": "https://api.corp.local/v3/api-docs",
        "egress": {
            "mode": "proxy",
            "proxy": {"host": "proxy.corp.local", "port": 3128, "auth": "digest", "user": "ana", "via_interface": "en0"},
        },
        "proxy_password": "secret-proxy-password",
    })
    assert created.status_code == 201, created.text
    mgr = created.json()
    mid = mgr["id"]
    assert mgr["egress"] == {
        "mode": "proxy",
        "proxy": {
            "host": "proxy.corp.local",
            "port": 3128,
            "auth": "digest",
            "user": "ana",
            "via_interface": "en0",
            "has_password": True,
        },
    }
    assert "secret-proxy-password" not in json.dumps(mgr)
    assert "secret-proxy-password" not in (core_config.ORCH_ROOT / "api_managers.json").read_text(encoding="utf-8")
    assert settings.is_secret(es.apim_proxy_password_key(mid))
    assert secrets.get(es.apim_proxy_password_key(mid)) == "secret-proxy-password"
    assert "en0" in er.wanted_interfaces()

    # Al borrar el API Manager se limpia la contraseña del proxy y desaparece de wanted_interfaces
    assert client.delete(f"/api/api-managers/{mid}").status_code == 200
    assert secrets.get(es.apim_proxy_password_key(mid)) == ""
    assert "en0" not in er.wanted_interfaces()


@pytest.mark.parametrize("auth", ["none", "basic", "digest"])
def test_apim_http_url_through_strict_proxy_falls_back_to_http_forward(client, proj: str, auth: str) -> None:
    """CA-02 / CA-03: URL http:// por proxy que rechaza CONNECT con 403 usa reenvío HTTP estándar en test y probe."""
    origin = _PlainHttpOrigin()
    proxy = _StrictSquidHttpProxy(auth=auth)
    try:
        r = client.post("/api/api-managers", json={
            "project_id": proj,
            "name": f"HTTP APIM {auth}",
            "platform": "swagger_url",
            "spec_url": f"http://127.0.0.1:{origin.port}/spec",
            "base_url": f"http://127.0.0.1:{origin.port}",
            "egress": {
                "mode": "proxy",
                "proxy": {
                    "host": "127.0.0.1",
                    "port": proxy.port,
                    "auth": auth,
                    "user": "ana" if auth != "none" else "",
                    "via_interface": "",
                },
            },
            **({"proxy_password": "pw-corp"} if auth != "none" else {}),
        })
        assert r.status_code == 201, r.text
        mid = r.json()["id"]

        tested = client.post(f"/api/api-managers/{mid}/test", json={}).json()
        assert tested["ok"] is True and tested["endpoints_count"] == 1
        assert any(line.startswith("CONNECT ") for line, _ in proxy.requests)
        assert any(line.startswith(f"GET http://127.0.0.1:{origin.port}/spec ") for line, _ in proxy.requests)

        probed = client.post(f"/api/api-managers/{mid}/probe-endpoint", json={"method": "GET", "path": "/health"}).json()
        assert probed["ok"] is True and probed["status_code"] == 200
        assert probed["response_json"]["ok"] is True
    finally:
        proxy.close()
        origin.close()


def test_apim_egress_fails_closed_when_proxy_unreachable(client, proj: str) -> None:
    """CA-02: si la ruta falla, test y probe fallan cerrados nombrando el API Manager y la ruta."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    dead_port = s.getsockname()[1]
    s.close()

    r = client.post("/api/api-managers", json={
        "project_id": proj,
        "name": "WSO2 Interno",
        "platform": "swagger_url",
        "spec_url": "https://api.interno.test/v3/api-docs",
        "base_url": "https://api.interno.test",
        "egress": {"mode": "proxy", "proxy": {"host": "127.0.0.1", "port": dead_port, "auth": "none"}},
    })
    assert r.status_code == 201
    mid = r.json()["id"]

    t = client.post(f"/api/api-managers/{mid}/test", json={}).json()
    assert t["ok"] is False and "WSO2 Interno" in t["error"] and str(dead_port) in t["error"]

    p = client.post(f"/api/api-managers/{mid}/probe-endpoint", json={"method": "GET", "path": "/health"}).json()
    assert p["ok"] is False and "WSO2 Interno" in (p["error"] or "")


def test_apim_tls_trust_and_egress_test_require_paired_panel(client, panel, proj: str, tmp_path: Path) -> None:
    """CA-04 / CA-05 / CA-06: Probar ruta detecta certificado no confiable, solo navegador emparejado confía y borrado limpia."""
    pytest.importorskip("cryptography")
    from tests.unit.tls_pki import make_ca, make_leaf

    root = make_ca("APIM QA Root")
    leaf = make_leaf(root)
    crt, key = tmp_path / "apim.pem", tmp_path / "apim.key"
    crt.write_text(leaf.pem + root.pem, encoding="utf-8")
    key.write_bytes(leaf.key_pem())
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(crt), str(key))

    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(16)
    port = srv.getsockname()[1]

    def loop():
        while True:
            try:
                raw, _ = srv.accept()
            except OSError:
                return
            try:
                c = ctx.wrap_socket(raw, server_side=True)
            except (ssl.SSLError, OSError):
                raw.close()
                continue
            try:
                c.settimeout(5)
                buf = b""
                while b"\r\n\r\n" not in buf:
                    d = c.recv(4096)
                    if not d:
                        break
                    buf += d
                body = json.dumps(MINI_SPEC).encode()
                c.sendall(
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n"
                    b"Connection: close\r\n\r\n" % len(body) + body
                )
            except (ssl.SSLError, OSError):
                pass
            finally:
                c.close()

    threading.Thread(target=loop, daemon=True).start()
    try:
        r = client.post("/api/api-managers", json={
            "project_id": proj,
            "name": "TLS APIM",
            "platform": "swagger_url",
            "spec_url": f"https://localhost:{port}/spec",
            "verify_tls": True,
        })
        assert r.status_code == 201
        mid = r.json()["id"]

        res = client.post(f"/api/api-managers/{mid}/egress/test").json()
        assert res["ok"] is False and res["stage"] == "tls" and res["code"] == "tls-untrusted"
        sha = res["tls"]["proposed"]["sha256"]

        # Sin sesión de navegador emparejado → 403
        denied = client.post(f"/api/api-managers/{mid}/tls/trust", json={"sha256": sha})
        assert denied.status_code == 403

        # Con sesión emparejada → confía y la siguiente prueba de ruta pasa completa (stage=api)
        ok_trust = client.post(f"/api/api-managers/{mid}/tls/trust", json={"sha256": sha}, headers=panel)
        assert ok_trust.status_code == 200 and ok_trust.json()["trusted"]["sha256"] == sha

        res2 = client.post(f"/api/api-managers/{mid}/egress/test").json()
        assert res2["ok"] is True and res2["stage"] == "api" and res2["api"]["ok"] is True

        # Revocar confianza y verificar limpieza al borrar
        untrust = client.delete(f"/api/api-managers/{mid}/tls/trust", headers=panel)
        assert untrust.status_code == 200 and untrust.json()["trusted"] is None

        client.post(f"/api/api-managers/{mid}/tls/trust", json={"sha256": sha}, headers=panel)
        assert tls_trust.trusted(es.apim_route_id(mid)) is not None
        client.delete(f"/api/api-managers/{mid}")
        assert tls_trust.trusted(es.apim_route_id(mid)) is None
    finally:
        srv.close()


def test_wso2_does_not_substitute_private_api_with_public_anonymous_api(monkeypatch: pytest.MonkeyPatch) -> None:
    """Si el API Manager devuelve 401 y no hay DCR, falla pidiendo DCR en lugar de descargar una API pública ajena."""
    from app.modules.integrations import openapi_sync as oas

    def fake_req(url: str, *, method="GET", headers=None, data=None, verify=True, route_id=None):
        hdrs = headers or {}
        if "/apis/private-id/swagger" in url:
            return (401 if hdrs.get("Authorization") else 404), b"{}"
        if "/api/am/devportal/v3/apis?limit=50" in url:
            if hdrs.get("Authorization"):
                return 401, b"{}"
            return 200, json.dumps({"list": [{"id": "public-id", "name": "Public API"}]}).encode()
        if "/apis/public-id/swagger" in url:
            return 200, json.dumps(MINI_SPEC).encode()
        return 401, b"{}"

    monkeypatch.setattr(oas, "_request", fake_req)
    monkeypatch.setattr(oas, "_wso2_devportal_sso", lambda *a, **kw: "")
    monkeypatch.setattr(oas, "secret", lambda cid, field: {"username": "u", "password": "p"}.get(field, ""))
    cfg = {
        "source": {"kind": "wso2", "verify_tls": False},
        "wso2": {"am_url": "https://am.demo.test", "api_id": "private-id", "environment": "Default"},
    }
    log: list[str] = []
    with pytest.raises(oas.OpenApiError, match="DCR"):
        oas._fetch_wso2(cfg, "cid-test", False, log, route_id="apim:cid-test")


def test_wso2_devportal_sso_captures_split_cookie_token(monkeypatch: pytest.MonkeyPatch) -> None:
    """Flujo SSO DevPortal: sigue configs → commonauth, reconstruye P1+P2 desde cookies y descarga el Swagger privado."""
    import http.cookiejar
    import io
    from app.modules.integrations import egress as eg
    from app.modules.integrations import openapi_sync as oas

    class _FakeResp(io.BytesIO):
        def __init__(self, body: bytes, url: str):
            super().__init__(body)
            self._url = url

        def geturl(self) -> str:
            return self._url

    def fake_open_url(conn_id, req, timeout=10, context=None, cookie_jar=None):
        url = req.full_url
        if url.endswith("/devportal/services/configs"):
            html = (
                b'<form action="https://is.demo.test/commonauth" method="post">'
                b'<input type="text" name="usernameUserInput" value="">'
                b'<input type="hidden" name="username" value="">'
                b'<input type="password" name="password" value="">'
                b'<input type="hidden" name="sessionDataKey" value="sdk-123">'
                b"</form>"
            )
            return _FakeResp(html, "https://is.demo.test/authenticationendpoint/login.do")
        if url == "https://is.demo.test/commonauth":
            body = (req.data or b"").decode("utf-8")
            assert "username=novabank" in body and "password=secret-pw" in body and "sessionDataKey=sdk-123" in body
            assert isinstance(cookie_jar, http.cookiejar.CookieJar)
            for name, val in (("WSO2_AM_TOKEN_1_Default", "part1-abc"), ("AM_ACC_TOKEN_DEFAULT_P2", "-part2-xyz")):
                cookie_jar.set_cookie(http.cookiejar.Cookie(
                    0, name, val, None, False, "am.demo.test", False, False,
                    "/devportal/", True, True, None, True, None, None, {},
                ))
            return _FakeResp(b"<html>ok</html>", "https://am.demo.test/devportal/apis")
        raise AssertionError(f"URL inesperada en SSO: {url}")

    seen_auth: list[str] = []

    def fake_req(url: str, *, method="GET", headers=None, data=None, verify=True, route_id=None):
        auth = (headers or {}).get("Authorization", "")
        if "/apis/private-id/swagger" in url:
            seen_auth.append(auth)
            if auth == "Bearer part1-abc-part2-xyz":
                return 200, json.dumps(MINI_SPEC).encode()
            return 401, b"{}"
        return 401, b"{}"

    monkeypatch.setattr(eg, "open_url", fake_open_url)
    monkeypatch.setattr(oas, "_request", fake_req)
    monkeypatch.setattr(
        oas, "secret",
        lambda cid, field: {"am_username": "novabank", "am_password": "secret-pw"}.get(field, ""),
    )
    cfg = {
        "source": {"kind": "wso2", "verify_tls": False},
        "wso2": {"am_url": "https://am.demo.test", "api_id": "private-id", "environment": "Default"},
    }
    log: list[str] = []
    spec = oas._fetch_wso2(cfg, "cid-sso", False, log, route_id="apim:cid-sso")
    assert spec == MINI_SPEC
    assert "Bearer part1-abc-part2-xyz" in seen_auth
    assert any("SSO DevPortal: ok" in line for line in log)
    assert all("part1-abc" not in line and "part2-xyz" not in line for line in log)
