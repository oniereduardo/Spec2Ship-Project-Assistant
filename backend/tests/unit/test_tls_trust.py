"""S2S-128: confianza TLS por conexión, con una CA y servidores HTTPS de prueba en 127.0.0.1 (sin Internet).

Los certificados se generan con `cryptography` (solo en las pruebas). La verificación nunca se desactiva: lo que se
prueba es que sin confianza falla, que con el certificado correcto pasa y que el nombre del servidor se sigue
comprobando.
"""
from __future__ import annotations

import datetime as dt
import json
import socket
import ssl
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("cryptography")
from cryptography.hazmat.primitives import hashes  # noqa: E402
from tls_pki import NOW, Cert, make_ca, make_leaf  # noqa: E402  (tests/unit/tls_pki.py)

from app.core import settings  # noqa: E402
from app.modules.integrations import egress, egress_gateway as gw, git_connections as gc  # noqa: E402
from app.modules.integrations import net_interfaces as ni, tls_trust  # noqa: E402


# ── servidores de prueba ────────────────────────────────────────────────────────────────────────────────────────

class TlsServer:
    """HTTPS de prueba que responde JSON con la línea de la petición. `chain`: lo que envía tras su certificado."""

    def __init__(self, tmp: Path, leaf: Cert, chain: list[Cert] = ()) -> None:
        crt, key = tmp / f"srv-{id(self)}.pem", tmp / f"srv-{id(self)}.key"
        crt.write_text(leaf.pem + "".join(c.pem for c in chain))
        key.write_bytes(leaf.key_pem())
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ctx.load_cert_chain(str(crt), str(key))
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

    def _handle(self, raw: socket.socket) -> None:
        try:
            c = self.ctx.wrap_socket(raw, server_side=True)
        except (ssl.SSLError, OSError):
            raw.close()
            return
        try:
            c.settimeout(5)
            buf = b""
            while b"\r\n\r\n" not in buf:
                d = c.recv(4096)
                if not d:
                    break
                buf += d
            body = json.dumps({"line": buf.split(b"\r\n")[0].decode(errors="replace")}).encode()
            c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n"
                      b"Connection: close\r\n\r\n" % len(body) + body)
        except (ssl.SSLError, OSError):
            pass
        finally:
            c.close()

    def close(self) -> None:
        self.sock.close()


@pytest.fixture(scope="module")
def pki() -> dict[str, Cert]:
    root = make_ca("Proxy QA Root")
    other = make_ca("Otra Root")
    return {"root": root, "leaf": make_leaf(root), "wrong_host": make_leaf(root, "otro.test"),
            "other_root": other, "other_leaf": make_leaf(other)}


@pytest.fixture()
def servers(tmp_path: Path, pki):
    made: list[TlsServer] = []

    def start(leaf: str = "leaf", chain: tuple[str, ...] = ("root",)) -> TlsServer:
        s = TlsServer(tmp_path, pki[leaf], [pki[c] for c in chain])
        made.append(s)
        return s
    yield start
    for s in made:
        s.close()


@pytest.fixture(autouse=True)
def _clean(client):
    gw._reset_for_tests()
    yield
    gw._reset_for_tests()
    for c in gc.all_connections():
        gc.clear_egress(c["id"])
        tls_trust.forget(c["id"])


def _get(conn_id: str, port: int, path: str = "/api/v4/user") -> str:
    with egress.open_url(conn_id, urllib.request.Request(f"https://localhost:{port}{path}"), timeout=10) as r:
        return json.loads(r.read())["line"]


def _untrusted(conn_id: str, port: int) -> None:
    with pytest.raises(urllib.error.URLError) as e:
        _get(conn_id, port)
    assert isinstance(e.value.reason, ssl.SSLCertVerificationError)


# ── certificados ────────────────────────────────────────────────────────────────────────────────────────────────

def test_cert_info_and_fingerprint(pki) -> None:
    root, leaf = pki["root"], pki["leaf"]
    info = tls_trust.cert_info(root.der)
    assert info["subject"] == info["issuer"] == "CN=Proxy QA Root, O=QA" and info["self_signed"] is True
    assert info["sha256"] == root.cert.fingerprint(hashes.SHA256()).hex(":").upper()
    assert info["not_after"][:10] == (NOW + dt.timedelta(days=30)).date().isoformat()
    leaf_info = tls_trust.cert_info(leaf.der)
    assert leaf_info["subject"] == "CN=localhost, O=QA" and leaf_info["self_signed"] is False
    assert tls_trust.same_fingerprint(info["sha256"], info["sha256"].replace(":", "").lower())
    assert not tls_trust.same_fingerprint(info["sha256"], leaf_info["sha256"])
    assert not tls_trust.same_fingerprint("", "")


def test_parse_certificates_pem_der_and_garbage(pki) -> None:
    root, leaf = pki["root"], pki["leaf"]
    assert tls_trust.parse_certificates(leaf.pem + root.pem) == [leaf.der, root.der]
    assert tls_trust.parse_certificates(root.der) == [root.der]
    assert tls_trust.parse_certificates(b"no es un certificado") == []
    assert tls_trust.parse_certificates("-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n") == []
    with pytest.raises(tls_trust.TrustInvalid):
        tls_trust.cert_info(b"\x30\x03\x02\x01\x00")


# ── conexiones HTTPS ────────────────────────────────────────────────────────────────────────────────────────────

def test_untrusted_server_fails_and_trusting_its_root_fixes_it(servers, pki) -> None:
    """CA-01/02: sin confianza falla (no se desactiva la verificación); con el raíz que propone, funciona."""
    srv = servers()
    _untrusted("gitlab", srv.port)
    status, reason = tls_trust.check("gitlab", "localhost", srv.port)
    assert status == "untrusted" and reason                                     # con el motivo
    chain = tls_trust.peer_chain("gitlab", "localhost", srv.port)
    assert chain == [pki["leaf"].der, pki["root"].der]
    assert tls_trust.proposed(chain) == pki["root"].der
    saved = tls_trust.save("gitlab", tls_trust.proposed(chain))
    assert saved["sha256"] == tls_trust.fingerprint(pki["root"].der) and "pem" not in saved
    assert _get("gitlab", srv.port) == "GET /api/v4/user HTTP/1.1"
    assert tls_trust.check("gitlab", "localhost", srv.port) == ("ok", "")
    stored = settings.load()["git_tls"]["gitlab"]
    assert set(stored) == {"pem", "sha256", "trusted_at"}                       # sin la clave privada ni nada más


def test_server_that_only_sends_its_certificate_can_be_trusted(servers, pki) -> None:
    """Un servidor que no envía su raíz: se confía en su certificado (cadena parcial) y el nombre se sigue verificando."""
    srv = servers(chain=())
    chain = tls_trust.peer_chain("gitlab", "localhost", srv.port)
    assert chain == [pki["leaf"].der]
    _untrusted("gitlab", srv.port)
    tls_trust.save("gitlab", chain[-1])
    assert _get("gitlab", srv.port) == "GET /api/v4/user HTTP/1.1"
    other = servers(leaf="wrong_host", chain=())                                # otro certificado del mismo raíz
    _untrusted("gitlab", other.port)


def test_trust_does_not_skip_the_host_name_check(servers) -> None:
    """CA-03: aunque el raíz sea de confianza, un certificado para otro nombre sigue fallando."""
    srv = servers()
    tls_trust.save("gitlab", tls_trust.peer_chain("gitlab", "localhost", srv.port)[-1])
    assert _get("gitlab", srv.port)
    wrong = servers(leaf="wrong_host")
    with pytest.raises(urllib.error.URLError) as e:
        _get("gitlab", wrong.port)
    assert isinstance(e.value.reason, ssl.SSLCertVerificationError)
    # Lo que lo rechaza es el nombre: el mismo contexto sin comprobar el nombre sí acepta ese servidor.
    ctx = tls_trust.context_for("gitlab")
    ctx.check_hostname = False
    with socket.create_connection(("localhost", wrong.port), timeout=10) as raw, \
            ctx.wrap_socket(raw, server_hostname="localhost"):
        pass
    if sys.platform != "win32":
        # En Windows, truststore relanza el error de la primera verificación («raíz no de confianza») aunque la
        # segunda, con el certificado de confianza, falle por el nombre: el texto no lo menciona.
        assert "otro.test" in str(e.value.reason) or "hostname" in str(e.value.reason).lower() \
            or "name" in str(e.value.reason).lower()


def test_trust_is_per_connection_and_a_new_certificate_fails_again(servers, pki) -> None:
    """CA-04: la confianza es de una conexión; si el servidor cambia de raíz, vuelve a fallar y propone el nuevo."""
    srv = servers()
    tls_trust.save("gitlab", pki["root"].der)
    assert _get("gitlab", srv.port) == "GET /api/v4/user HTTP/1.1"
    _untrusted("github", srv.port)                                              # GitHub no hereda la confianza
    rotated = servers(leaf="other_leaf", chain=("other_root",))
    _untrusted("gitlab", rotated.port)
    assert tls_trust.proposed(tls_trust.peer_chain("gitlab", "localhost", rotated.port)) == pki["other_root"].der


def test_trusted_server_through_the_route_gateway(servers, pki, monkeypatch: pytest.MonkeyPatch) -> None:
    """CA-05: con ruta por una red, la cadena se lee y el HTTPS se verifica por esa misma ruta (TLS de extremo a
    extremo por la pasarela)."""
    used: list[str] = []

    def fake_connect(host, port, iface_id, timeout=15.0):
        used.append(iface_id)
        return socket.create_connection((host, port)), {"interface": iface_id}
    monkeypatch.setattr(ni, "connect", fake_connect)
    gc.set_egress("gitlab", {"mode": "interface", "interface": "utun4"})
    srv = servers()
    _untrusted("gitlab", srv.port)
    chain = tls_trust.peer_chain("gitlab", "localhost", srv.port)
    assert chain[-1] == pki["root"].der
    tls_trust.save("gitlab", chain[-1])
    assert _get("gitlab", srv.port) == "GET /api/v4/user HTTP/1.1"
    assert used and set(used) == {"utun4"}                                      # nunca salió por otra red


def test_forget_and_removing_the_connection_clear_the_trust(client, servers, pki) -> None:
    """Dejar de confiar vuelve a fallar; borrar la conexión borra su certificado y su archivo para git."""
    srv = servers()
    tls_trust.save("gitlab", pki["root"].der)
    assert _get("gitlab", srv.port)
    tls_trust.forget("gitlab")
    _untrusted("gitlab", srv.port)
    assert tls_trust.trusted("gitlab") is None

    c = client.post("/api/integrations", json={"provider": "gitlab", "name": "GitLab QA",
                                               "url": "https://gitlab.qa.test"}).json()
    tls_trust.save(c["id"], pki["root"].der)
    bundle = tls_trust.git_ca_bundle(c["id"])
    assert bundle and bundle.is_file()
    client.delete(f"/api/integrations/{c['id']}")
    assert c["id"] not in (settings.load().get("git_tls") or {}) and not bundle.exists()
    with pytest.raises(KeyError):
        tls_trust.save("no-existe", pki["root"].der)


# ── git ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_git_env_points_git_to_a_bundle_with_the_trusted_certificate(pki, monkeypatch: pytest.MonkeyPatch) -> None:
    """Con «system» y sin confianza, el mismo entorno; con confianza, `http.sslCAInfo` a raíces del sistema + el suyo
    (y OpenSSL en Windows, cuyo schannel ignora sslCAInfo)."""
    monkeypatch.setattr(tls_trust, "system_roots_pem", lambda: "# raíces del sistema\n")
    monkeypatch.setattr(egress.sys, "platform", "linux")                         # en Windows añade sslBackend
    base = {"PATH": "/usr/bin", "GIT_CONFIG_PARAMETERS": "'core.quotepath=false'"}
    assert egress.git_env("gitlab", base) == base
    tls_trust.save("gitlab", pki["root"].der)
    env = egress.git_env("gitlab", base)
    bundle = tls_trust.git_ca_bundle("gitlab")
    assert env["GIT_CONFIG_PARAMETERS"] == f"'core.quotepath=false' 'http.sslCAInfo={bundle}'"
    text = bundle.read_text(encoding="utf-8")
    assert text.startswith("# raíces del sistema") and pki["root"].pem.strip() in text
    assert egress.git_env("github", base) == base                               # solo la conexión que confía
    monkeypatch.setattr(egress.sys, "platform", "win32")
    env = egress.git_env("gitlab", base)
    assert env["GIT_CONFIG_PARAMETERS"].endswith(f"'http.sslBackend=openssl' 'http.sslCAInfo={bundle}'")


def test_git_env_with_route_and_trust_keeps_the_proxy(pki, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tls_trust, "system_roots_pem", lambda: "")
    monkeypatch.setattr(egress.sys, "platform", "linux")                         # en Windows añade sslBackend
    gc.set_egress("gitlab", {"mode": "interface", "interface": "en0"})
    tls_trust.save("gitlab", pki["root"].der)
    env = egress.git_env("gitlab", {})
    url = gw.proxy_url("gitlab")
    assert env["GIT_CONFIG_PARAMETERS"] == f"'http.proxy={url}' 'http.sslCAInfo={tls_trust.git_ca_bundle('gitlab')}'"
    assert env["https_proxy"] == url


def test_a_new_trusted_certificate_gets_a_new_bundle(pki, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tls_trust, "system_roots_pem", lambda: "")
    tls_trust.save("gitlab", pki["root"].der)
    first = tls_trust.git_ca_bundle("gitlab")
    tls_trust.save("gitlab", pki["other_root"].der)
    second = tls_trust.git_ca_bundle("gitlab")
    assert first != second and not first.exists() and pki["other_root"].pem.strip() in second.read_text(encoding="utf-8")


def test_system_roots_pem_is_not_empty_on_this_machine() -> None:
    """git deja de usar sus certificados con sslCAInfo: el archivo debe llevar los raíz del sistema."""
    tls_trust._roots_cache.clear()
    pem = tls_trust.system_roots_pem()
    assert len(tls_trust.parse_certificates(pem)) >= 5


# ── API: «Probar ruta», confiar, importar y dejar de confiar ────────────────────────────────────────────────────

@pytest.fixture()
def conn_for(client):
    made: list[str] = []

    def make(port: int) -> str:
        c = client.post("/api/integrations", json={"provider": "gitlab", "name": "GitLab QA",
                                                   "url": f"https://localhost:{port}"}).json()
        made.append(c["id"])
        return c["id"]
    yield make
    for iid in made:
        client.delete(f"/api/integrations/{iid}")


def _item(client, iid: str) -> dict:
    return next(i for i in client.get("/api/integrations").json()["integrations"] if i["id"] == iid)


def test_route_test_shows_the_certificate_and_only_the_paired_panel_trusts_it(client, panel, servers, pki,
                                                                              conn_for) -> None:
    """CA-06/07: «Probar ruta» enseña la cadena y el certificado propuesto; confiar exige la huella que se vio y el
    navegador emparejado (un agente con el token Bearer no puede)."""
    srv = servers()
    iid = conn_for(srv.port)
    r = client.post(f"/api/integrations/{iid}/egress/test").json()
    assert r["ok"] is False and r["stage"] == "tls" and r["code"] == "tls-untrusted"
    assert "no es de confianza" in r["error"]
    assert [c["subject"] for c in r["tls"]["chain"]] == ["CN=localhost, O=QA", "CN=Proxy QA Root, O=QA"]
    sha = r["tls"]["proposed"]["sha256"]
    assert sha == tls_trust.fingerprint(pki["root"].der) and r["tls"]["proposed"]["self_signed"] is True
    assert "pem" not in json.dumps(r).lower()
    assert _item(client, iid)["last_test"]["ok"] is False                       # sin token: «off», con la prueba fallida

    assert client.post(f"/api/integrations/{iid}/tls/trust", json={"sha256": sha}).status_code == 403
    assert tls_trust.trusted(iid) is None
    other = tls_trust.fingerprint(pki["other_root"].der)
    assert client.post(f"/api/integrations/{iid}/tls/trust", json={"sha256": other}, headers=panel).status_code == 409
    t = client.post(f"/api/integrations/{iid}/tls/trust", json={"sha256": sha.replace(":", "").lower()}, headers=panel)
    assert t.status_code == 200 and t.json()["trusted"]["sha256"] == sha and t.json()["tls"]["ok"] is True

    r = client.post(f"/api/integrations/{iid}/egress/test").json()
    assert r["ok"] is True and r["stage"] == "route" and r["tls"]["ok"] is True
    assert r["tls"]["trusted"]["subject"] == "CN=Proxy QA Root, O=QA"
    assert _item(client, iid)["tls_trusted"]["sha256"] == sha

    assert client.delete(f"/api/integrations/{iid}/tls/trust").status_code == 403
    assert client.delete(f"/api/integrations/{iid}/tls/trust", headers=panel).json() == {"trusted": None}
    assert client.post(f"/api/integrations/{iid}/egress/test").json()["stage"] == "tls"
    assert _item(client, iid)["tls_trusted"] is None


def test_trusting_a_certificate_for_another_name_is_undone(client, panel, servers, pki, conn_for) -> None:
    """CA-03: si el certificado es para otro nombre, confiar no basta: se explica y no queda guardado."""
    srv = servers(leaf="wrong_host", chain=())
    iid = conn_for(srv.port)
    r = client.post(f"/api/integrations/{iid}/egress/test").json()
    sha = r["tls"]["proposed"]["sha256"]
    t = client.post(f"/api/integrations/{iid}/tls/trust", json={"sha256": sha}, headers=panel)
    assert t.status_code == 400 and t.json()["detail"].startswith("Confiar en ese certificado no basta")
    assert tls_trust.trusted(iid) is None


def test_import_certificate_file_pem_der_and_bundle(client, panel, servers, pki, conn_for) -> None:
    """CA-08: el raíz del proxy desde un archivo (PEM, DER o varios certificados: se toma el raíz)."""
    import base64

    srv = servers()
    iid = conn_for(srv.port)
    url = f"/api/integrations/{iid}/tls/import"
    assert client.post(url, json={"data": pki["root"].pem}).status_code == 403
    r = client.post(url, json={"data": pki["root"].pem}, headers=panel).json()
    assert r["trusted"]["subject"] == "CN=Proxy QA Root, O=QA" and r["tls"]["ok"] is True
    r = client.post(url, json={"data": base64.b64encode(pki["other_root"].der).decode()}, headers=panel).json()
    assert r["trusted"]["subject"] == "CN=Otra Root, O=QA" and r["tls"]["status"] == "untrusted"
    r = client.post(url, json={"data": pki["leaf"].pem + pki["root"].pem}, headers=panel).json()
    assert r["trusted"]["sha256"] == tls_trust.fingerprint(pki["root"].der) and r["tls"]["ok"] is True
    for bad in ("no es un certificado", base64.b64encode(b"nada").decode()):
        e = client.post(url, json={"data": bad}, headers=panel)
        assert e.status_code == 400 and "ningún certificado" in e.json()["detail"]


def test_tls_messages_follow_the_language(client, panel, servers, conn_for) -> None:
    srv = servers()
    iid = conn_for(srv.port)
    en = {"X-Orchestrator-Lang": "en"}
    r = client.post(f"/api/integrations/{iid}/egress/test", headers=en).json()
    assert r["error"].startswith("Connection “GitLab QA”: the server presents a certificate that is not trusted (")
    e = client.post(f"/api/integrations/{iid}/tls/trust", json={"sha256": "AB" * 32}, headers=en)
    assert e.json()["detail"] == "Trusting a certificate is only possible from a browser paired with the panel"


def test_api_error_explains_how_to_trust_the_certificate(client, servers, conn_for) -> None:
    """La llamada a la API con un certificado no aceptado nombra las dos salidas: el sistema o esta conexión."""
    from app.modules.integrations import service

    srv = servers()
    iid = conn_for(srv.port)
    with pytest.raises(urllib.error.URLError) as e:
        _get(iid, srv.port)
    reason = service.net_reason(e.value, "localhost")
    assert "instala su certificado raíz en el sistema o confía en él en esta conexión" in reason


# ── git real por HTTPS (protocolo «dumb» sobre un servidor HTTPS estático) ──────────────────────────────────────

@pytest.fixture()
def git_https(tmp_path: Path, pki):
    """Repositorio desnudo servido por HTTPS con el certificado de prueba (cadena: servidor + raíz)."""
    import functools
    import http.server
    import os
    import shutil
    import subprocess

    git = shutil.which("git")
    if not git:
        pytest.skip("git no disponible")
    env = {**os.environ, "GIT_AUTHOR_NAME": "QA", "GIT_AUTHOR_EMAIL": "qa@example.com", "GIT_COMMITTER_NAME": "QA",
           "GIT_COMMITTER_EMAIL": "qa@example.com"}
    srv_root, work = tmp_path / "srv", tmp_path / "work"
    bare = srv_root / "repo.git"
    run = lambda *a, cwd=None: subprocess.run([git, *a], cwd=cwd, env=env, check=True, capture_output=True)  # noqa: E731
    run("init", "-q", "--bare", str(bare))
    run("init", "-q", "-b", "main", str(work))
    (work / "README.md").write_text("hola\n")
    run("add", ".", cwd=work)
    run("commit", "-q", "-m", "inicio", cwd=work)
    run("push", "-q", str(bare), "main", cwd=work)
    run("--git-dir", str(bare), "update-server-info")

    crt, key = tmp_path / "git-srv.pem", tmp_path / "git-srv.key"
    crt.write_text(pki["leaf"].pem + pki["root"].pem)
    key.write_bytes(pki["leaf"].key_pem())
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(crt), str(key))

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a) -> None:  # noqa: D401
            pass

    class TlsHttpServer(http.server.ThreadingHTTPServer):
        """El saludo TLS en el hilo de cada conexión y con tiempo límite. Con el socket de escucha envuelto, el saludo
        iba dentro de accept(), en el único hilo que acepta: un cliente que no lo terminaba (git en Windows, CI)
        dejaba a los siguientes esperando hasta el timeout de 60 s de ls-remote."""
        daemon_threads = True

        def finish_request(self, request, client_address) -> None:
            request.settimeout(10)
            try:
                tls = ctx.wrap_socket(request, server_side=True)
            except OSError:
                return
            super().finish_request(tls, client_address)

    httpd = TlsHttpServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(srv_root)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield git, f"https://localhost:{httpd.server_address[1]}/repo.git"
    httpd.shutdown()
    httpd.server_close()


def _ls_remote(git: str, url: str, conn_id: str):
    import os
    import subprocess

    base = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_SSL", "GIT_CONFIG_PARAMETERS"))}
    env = egress.git_env(conn_id, {**base, "GIT_TERMINAL_PROMPT": "0"})
    return subprocess.run([git, "ls-remote", url], env=env, capture_output=True, text=True, timeout=60)


def test_git_over_https_works_only_with_the_trusted_certificate(git_https, pki) -> None:
    """CA-09: git real por HTTPS: sin confianza falla por el certificado; confiando en el raíz, funciona (en Windows,
    con OpenSSL y el archivo de raíces del sistema + el de confianza)."""
    git, url = git_https
    r = _ls_remote(git, url, "gitlab")
    assert r.returncode != 0 and ("certificate" in r.stderr.lower() or "ssl" in r.stderr.lower()), r.stderr
    tls_trust.save("gitlab", pki["root"].der)
    r = _ls_remote(git, url, "gitlab")
    assert r.returncode == 0, r.stderr
    assert "refs/heads/main" in r.stdout
    assert _ls_remote(git, url, "github").returncode != 0                      # solo la conexión que confía
    tls_trust.save("gitlab", pki["other_root"].der)                             # otro raíz: vuelve a fallar
    assert _ls_remote(git, url, "gitlab").returncode != 0


def test_git_over_https_through_the_route_gateway(git_https, pki, monkeypatch: pytest.MonkeyPatch) -> None:
    """CA-09 por la pasarela: git sale por la ruta (proxy local) y verifica el certificado de extremo a extremo."""
    git, url = git_https
    used: list[str] = []

    def fake_connect(host, port, iface_id, timeout=15.0):
        used.append(iface_id)
        return socket.create_connection((host, port)), {"interface": iface_id}
    monkeypatch.setattr(ni, "connect", fake_connect)
    gc.set_egress("gitlab", {"mode": "interface", "interface": "utun4"})
    assert _ls_remote(git, url, "gitlab").returncode != 0
    tls_trust.save("gitlab", pki["root"].der)
    r = _ls_remote(git, url, "gitlab")
    assert r.returncode == 0 and "refs/heads/main" in r.stdout, r.stderr
    assert used and set(used) == {"utun4"}
