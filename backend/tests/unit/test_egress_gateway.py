"""S2S-126: pasarela de salida local con un destino y un proxy de prueba en 127.0.0.1 (sin Internet ni privilegios).

El proxy de prueba pide Basic o Digest (MD5 / SHA-256) y verifica el Digest con su propio cálculo (RFC 7616), no con
el de la pasarela. HTTPS se prueba de extremo a extremo con una CA de prueba (tls_pki, con cryptography) y la verificación activada.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import socket
import ssl
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from app.modules.integrations import egress, egress_gateway as gw, git_connections as gc
from app.modules.integrations import net_interfaces as ni

PW = "pw:con@raros"


def _localhost_tls(tmp_path: Path) -> tuple[ssl.SSLContext, str]:
    """Contexto de servidor con un certificado para «localhost» firmado por una CA de prueba, y el archivo de esa CA.
    Con cryptography (como las pruebas TLS de S2S-128), no con el openssl de la línea de órdenes: en Windows el que
    hay es el de Git (MSYS), que convierte «-subj /CN=…» en una ruta."""
    pytest.importorskip("cryptography")
    from tls_pki import make_ca, make_leaf  # tests/unit/tls_pki.py

    ca = make_ca("S2S-126 CA de prueba")
    leaf = make_leaf(ca)
    crt, key, ca_file = tmp_path / "c.pem", tmp_path / "k.pem", tmp_path / "ca.pem"
    crt.write_text(leaf.pem + ca.pem, encoding="utf-8")
    key.write_bytes(leaf.key_pem())
    ca_file.write_text(ca.pem, encoding="utf-8")
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(str(crt), str(key))
    return ctx, str(ca_file)


# ── servidores de prueba ────────────────────────────────────────────────────────────────────────────────────────

def _serve(handler, ssl_ctx: ssl.SSLContext | None = None) -> tuple[int, socket.socket]:
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(16)

    def loop() -> None:
        while True:
            try:
                c, addr = srv.accept()
            except OSError:
                return
            if ssl_ctx is not None:
                try:
                    c = ssl_ctx.wrap_socket(c, server_side=True)
                except (ssl.SSLError, OSError):
                    c.close()
                    continue
            threading.Thread(target=handler, args=(c, addr), daemon=True).start()
    threading.Thread(target=loop, daemon=True).start()
    return srv.getsockname()[1], srv


def _read_head(c: socket.socket) -> tuple[str, dict[str, str]]:
    buf = b""
    while b"\r\n\r\n" not in buf:
        d = c.recv(4096)
        if not d:
            break
        buf += d
    lines = buf.split(b"\r\n\r\n")[0].decode().split("\r\n")
    return lines[0], {k.strip().lower(): v.strip() for k, _, v in (ln.partition(":") for ln in lines[1:]) if k}


def _origin(c: socket.socket, addr) -> None:
    line, headers = _read_head(c)
    body = json.dumps({"line": line, "host": headers.get("host", ""), "auth": headers.get("authorization", ""),
                       "proxy_auth": headers.get("proxy-authorization", "")}).encode()
    c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\nConnection: close\r\n\r\n"
              % len(body) + body)
    c.close()


class FakeProxy:
    """Proxy CONNECT de prueba: auth none | basic | digest (algoritmo MD5 o SHA-256)."""

    def __init__(self, auth: str = "none", algorithm: str = "MD5", user: str = "ana", password: str = PW) -> None:
        self.auth, self.algorithm, self.user, self.password = auth, algorithm, user, password
        self.requests: list[tuple[str, str]] = []   # (línea, Proxy-Authorization)
        self.deny: str = ""                          # p. ej. "403 Forbidden\r\nX-Squid-Error: ERR_ACCESS_DENIED 0"
        self.port, self.sock = _serve(self.handle)

    def _ok(self, method: str, uri: str, header: str) -> bool:
        if self.auth == "none":
            return True
        if self.auth == "basic":
            return header == "Basic " + base64.b64encode(f"{self.user}:{self.password}".encode()).decode()
        if not header.startswith("Digest "):
            return False
        p = dict((k, v.strip('"')) for k, v in re.findall(r'(\w+)=("[^"]*"|[^,\s]+)', header))
        h = (lambda t: hashlib.sha256(t.encode()).hexdigest()) if self.algorithm == "SHA-256" else \
            (lambda t: hashlib.md5(t.encode()).hexdigest())
        ha1, ha2 = h(f"{self.user}:spec2ship-test:{self.password}"), h(f"{method}:{uri}")
        expected = h(f"{ha1}:nonce-42:{p.get('nc')}:{p.get('cnonce')}:auth:{ha2}")
        return p.get("username") == self.user and p.get("uri") == uri and p.get("response") == expected

    def handle(self, c: socket.socket, addr) -> None:
        line, headers = _read_head(c)
        hdr = headers.get("proxy-authorization", "")
        self.requests.append((line, hdr))
        method, target, _ = line.split(" ")
        if not self._ok(method, target, hdr):
            chal = 'Basic realm="spec2ship-test"' if self.auth == "basic" else \
                f'Digest realm="spec2ship-test", nonce="nonce-42", qop="auth", algorithm={self.algorithm}'
            c.sendall(f"HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: {chal}\r\n"
                      "Content-Length: 0\r\nConnection: close\r\n\r\n".encode())
            c.close()
            return
        if self.deny:                                # destino rechazado tras autenticar (como Squid)
            c.sendall(f"HTTP/1.1 {self.deny}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
            c.close()
            return
        host, port = target.rsplit(":", 1)
        up = socket.create_connection((host, int(port)))
        c.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        gw._relay(c, up)
        c.close()
        up.close()


@pytest.fixture()
def origin() -> int:
    port, srv = _serve(_origin)
    yield port
    srv.close()


@pytest.fixture(autouse=True)
def _clean(client):
    gw._reset_for_tests()
    yield
    gw._reset_for_tests()
    for c in gc.all_connections():
        gc.clear_egress(c["id"])


def _get(conn_id: str, url: str, **kw) -> dict:
    with egress.open_url(conn_id, urllib.request.Request(url), timeout=10, **kw) as r:
        return json.loads(r.read())


def _proxy_route(proxy: FakeProxy, auth: str = "none", password: str | None = None) -> None:
    gc.set_egress("gitlab", {"mode": "proxy", "proxy": {"host": "127.0.0.1", "port": proxy.port, "auth": auth,
                                                        "user": "ana" if auth != "none" else ""}}, password=password)


# ── pruebas ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_system_route_does_not_use_the_gateway(origin: int) -> None:
    """CA-01: sin ruta, urlopen directo y la pasarela ni arranca."""
    out = _get("gitlab", f"http://127.0.0.1:{origin}/api/v4/user")
    assert out["line"] == "GET /api/v4/user HTTP/1.1" and out["proxy_auth"] == ""
    assert gw.running_port() is None


@pytest.mark.parametrize("auth, algorithm", [("none", "MD5"), ("basic", "MD5"), ("digest", "MD5"), ("digest", "SHA-256")])
def test_proxy_route_authenticates_and_tunnels(origin: int, auth: str, algorithm: str) -> None:
    """CA-05: el tráfico pasa por el proxy y la pasarela responde a su desafío; el destino nunca ve credenciales."""
    proxy = FakeProxy(auth, algorithm)
    _proxy_route(proxy, auth, PW if auth != "none" else None)
    out = _get("gitlab", f"http://127.0.0.1:{origin}/api/v4/projects")
    assert out["line"] == "GET /api/v4/projects HTTP/1.1" and out["proxy_auth"] == ""
    assert all(line.startswith(f"CONNECT 127.0.0.1:{origin} ") for line, _ in proxy.requests)
    if auth == "digest":
        assert len(proxy.requests) == 2 and proxy.requests[0][1] == ""   # desafío y respuesta
        assert proxy.requests[1][1].startswith("Digest ") and PW not in proxy.requests[1][1]
    proxy.sock.close()


def test_wrong_proxy_password_is_a_proxy_error_not_a_token_error(origin: int) -> None:
    """CA-07: credenciales incorrectas → «el proxy rechaza…», con código propio."""
    proxy = FakeProxy("digest")
    _proxy_route(proxy, "digest", "otra")
    with pytest.raises(egress.EgressRouteError) as e:
        _get("gitlab", f"http://127.0.0.1:{origin}/x")
    assert e.value.code == "proxy-auth" and "rechaza el usuario o la contraseña" in e.value.message
    assert "otra" not in e.value.message and "otra" not in e.value.detail
    proxy.sock.close()


def test_proxy_that_wants_auth_when_none_is_configured(origin: int) -> None:
    proxy = FakeProxy("basic")
    _proxy_route(proxy)
    with pytest.raises(egress.EgressRouteError) as e:
        _get("gitlab", f"http://127.0.0.1:{origin}/x")
    assert e.value.code == "proxy-auth-required"
    proxy.sock.close()


def test_unreachable_proxy_fails_closed(origin: int) -> None:
    """CA-04: proxy caído → error de la ruta; nunca conexión directa."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    dead = s.getsockname()[1]
    s.close()
    gc.set_egress("gitlab", {"mode": "proxy", "proxy": {"host": "127.0.0.1", "port": dead}})
    with pytest.raises(egress.EgressRouteError) as e:
        _get("gitlab", f"http://127.0.0.1:{origin}/x")
    assert e.value.code == "proxy-unreachable" and f"127.0.0.1:{dead}" in e.value.message


def test_interface_route_uses_that_interface(origin: int, monkeypatch: pytest.MonkeyPatch) -> None:
    """CA-03: cada socket se abre con net_interfaces.connect y esa red (el atado real lo prueba el CI)."""
    used: list[str] = []

    def fake_connect(host, port, iface_id, timeout=15.0):
        used.append(iface_id)
        return socket.create_connection((host, port)), {"interface": iface_id}
    monkeypatch.setattr(ni, "connect", fake_connect)
    gc.set_egress("gitlab", {"mode": "interface", "interface": "utun4"})
    assert _get("gitlab", f"http://127.0.0.1:{origin}/x")["line"] == "GET /x HTTP/1.1"
    assert used == ["utun4"]

    def missing(host, port, iface_id, timeout=15.0):
        raise ni.EgressError("interface-missing", iface_id)
    monkeypatch.setattr(ni, "connect", missing)
    with pytest.raises(egress.EgressRouteError) as e:
        _get("gitlab", f"http://127.0.0.1:{origin}/x")
    assert e.value.code == "interface-missing" and "utun4" in e.value.message


def test_two_connections_use_their_own_routes_at_once(origin: int, monkeypatch: pytest.MonkeyPatch) -> None:
    """CA-02: GitLab por una red y GitHub por un proxy, al mismo destino y a la vez."""
    used: list[str] = []

    def fake_connect(host, port, iface_id, timeout=15.0):
        used.append(iface_id)
        return socket.create_connection((host, port)), {}
    monkeypatch.setattr(ni, "connect", fake_connect)
    proxy = FakeProxy("basic")
    gc.set_egress("gitlab", {"mode": "interface", "interface": "en0"})
    gc.set_egress("github", {"mode": "proxy", "proxy": {"host": "127.0.0.1", "port": proxy.port, "auth": "basic",
                                                        "user": "ana"}}, password=PW)
    results: dict[str, dict] = {}
    threads = [threading.Thread(target=lambda c=c: results.__setitem__(c, _get(c, f"http://127.0.0.1:{origin}/{c}")))
               for c in ("gitlab", "github")]
    [t.start() for t in threads]
    [t.join(10) for t in threads]
    assert results["gitlab"]["line"] == "GET /gitlab HTTP/1.1" and results["github"]["line"] == "GET /github HTTP/1.1"
    assert used == ["en0"]                                           # solo GitLab salió por la red
    assert [ln for ln, _ in proxy.requests] == [f"CONNECT 127.0.0.1:{origin} HTTP/1.1"]   # solo GitHub por el proxy
    proxy.sock.close()


def test_gateway_rejects_wrong_token_without_going_out(origin: int) -> None:
    """CA-11: sin el token de una conexión, 407 y ninguna conexión saliente; solo escucha en loopback."""
    gc.set_egress("gitlab", {"mode": "proxy", "proxy": {"host": "127.0.0.1", "port": 9}})
    port = gw.start()
    assert gw._server.server_address[0] == "127.0.0.1"
    for auth in ("", "Basic " + base64.b64encode(b"s2s:token-falso").decode()):
        s = socket.create_connection(("127.0.0.1", port))
        s.sendall(f"CONNECT 127.0.0.1:{origin} HTTP/1.1\r\nProxy-Authorization: {auth}\r\n\r\n".encode())
        assert s.recv(200).startswith(b"HTTP/1.1 407")
        s.close()
    assert gw.last_error("gitlab") is None                            # no intentó salir


def test_https_end_to_end_through_the_gateway(tmp_path: Path) -> None:
    """HTTPS por CONNECT con una CA de prueba y verificación activada: la pasarela no ve ni altera el TLS."""
    server_ctx, ca_file = _localhost_tls(tmp_path)
    port, srv = _serve(_origin, ssl_ctx=server_ctx)
    proxy = FakeProxy("digest", "SHA-256")
    _proxy_route(proxy, "digest", PW)
    client_ctx = ssl.create_default_context(cafile=ca_file)
    out = _get("gitlab", f"https://localhost:{port}/api/v4/user", context=client_ctx)
    assert out["line"] == "GET /api/v4/user HTTP/1.1"
    assert out["host"] == f"localhost:{port}"                         # el del servidor, no el de la pasarela
    assert proxy.requests[-1][0] == f"CONNECT localhost:{port} HTTP/1.1"
    # Sin la CA de prueba, la verificación falla: no hay intercepción ni verificación desactivada
    with pytest.raises((urllib.error.URLError, ssl.SSLError)):
        _get("gitlab", f"https://localhost:{port}/x", context=ssl.create_default_context())
    srv.close()
    proxy.sock.close()


def test_digest_header_matches_rfc7616_example() -> None:
    """Ejemplo de la RFC 7616 §3.9.1 (SHA-256)."""
    params = {"realm": "http-auth@example.org", "qop": "auth, auth-int", "algorithm": "SHA-256",
              "nonce": "7ypf/xlj9XXwfDPEoM4URrv/xwf94BcCAzFZH4GiTo0v", "opaque": "FQhe/qaU925kfnzjCev0ciny7QMkPqMAFRtzCUYo5tdS"}
    hdr = gw.digest_header(params, "Mufasa", "Circle of Life", "GET", "/dir/index.html",
                           cnonce="f2/wE4q74E6zIJEtWaHKaf5wv/H5QzzpXusqGemxURZJ")
    assert 'response="753927fa0e85d155564e2e272a28d1802ca10daf4496794697cf8db5856cb6c1"' in hdr
    assert 'opaque="FQhe/qaU925kfnzjCev0ciny7QMkPqMAFRtzCUYo5tdS"' in hdr and "nc=00000001" in hdr


def test_git_env_routes_git_without_the_token_in_argv() -> None:
    """El entorno de git apunta a la pasarela (también por GIT_CONFIG_PARAMETERS); con «system», sin cambios."""
    base = {"PATH": "/usr/bin", "NO_PROXY": "*", "GIT_CONFIG_PARAMETERS": "'core.quotepath=false'"}
    assert egress.git_env("gitlab", base) == base
    gc.set_egress("gitlab", {"mode": "interface", "interface": "en0"})
    env = egress.git_env("gitlab", base)
    tok = gw.token_for("gitlab")
    assert env["https_proxy"] == env["HTTP_PROXY"] == f"http://s2s:{tok}@127.0.0.1:{gw.running_port()}"
    assert "NO_PROXY" not in env
    assert env["GIT_CONFIG_PARAMETERS"] == f"'core.quotepath=false' 'http.proxy=http://s2s:{tok}@127.0.0.1:{gw.running_port()}'"
    assert base["NO_PROXY"] == "*"                                   # el entorno original no se toca


def _strict_origin(expected_host: str):
    """Como el nginx de la prueba real: a un Host que no es el suyo le cierra la conexión sin responder (444)."""
    def handle(c: socket.socket, addr) -> None:
        line, headers = _read_head(c)
        if headers.get("host", "") != expected_host:
            c.close()
            return
        body = json.dumps({"line": line, "host": headers["host"]}).encode()
        c.sendall(b"HTTP/1.1 401 Unauthorized\r\nContent-Type: application/json\r\nContent-Length: %d\r\n"
                  b"Connection: close\r\n\r\n" % len(body) + body)
        c.close()
    return handle


@pytest.mark.parametrize("mode", ["proxy", "interface"])
@pytest.mark.parametrize("scheme", ["https", "http"])
def test_server_gets_its_own_host_through_the_gateway(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str,
                                                      scheme: str) -> None:
    """Prueba real S2S-126: por la pasarela el servidor recibía «Host: 127.0.0.1:<puerto de la pasarela>» y un nginx
    estricto cortaba sin responder («el servidor o el proxy cortaron la conexión»), en cualquier red y proxy."""
    ctx = ca_file = None
    if scheme == "https":
        ctx, ca_file = _localhost_tls(tmp_path)
    port_holder: dict[str, int] = {}
    port, srv = _serve(lambda c, a: _strict_origin(f"localhost:{port_holder['port']}")(c, a), ssl_ctx=ctx)
    port_holder["port"] = port
    proxy = None
    if mode == "proxy":
        proxy = FakeProxy("basic")
        _proxy_route(proxy, "basic", PW)
    else:
        monkeypatch.setattr(ni, "connect", lambda host, p, iface, timeout=15.0: (socket.create_connection((host, p)), {}))
        gc.set_egress("gitlab", {"mode": "interface", "interface": "en0"})
    kw = {"context": ssl.create_default_context(cafile=ca_file)} if scheme == "https" else {}
    with pytest.raises(urllib.error.HTTPError) as e:                   # 401: el servidor respondió (no cortó)
        _get("gitlab", f"{scheme}://localhost:{port}/api/v4/version", **kw)
    assert e.value.code == 401
    assert json.loads(e.value.read())["host"] == f"localhost:{port}"
    srv.close()
    if proxy:
        proxy.sock.close()


@pytest.mark.parametrize("deny, expected", [
    ("403 Forbidden\r\nX-Squid-Error: ERR_ACCESS_DENIED 0",
     "el proxy no permite conectar con ese servidor (respondió 403, ERR_ACCESS_DENIED): pide que lo autoricen"),
    ("403 Forbidden", "el proxy no permite conectar con ese servidor (respondió 403)"),
    ("503 Service Unavailable\r\nX-Squid-Error: ERR_DNS_FAIL 0",
     "el proxy no encuentra ese servidor (respondió 503, ERR_DNS_FAIL): su nombre no se resuelve desde el proxy"),
    ("503 Service Unavailable\r\nX-Squid-Error: ERR_CONNECT_FAIL 110",
     "el proxy no llega a ese servidor (respondió 503, ERR_CONNECT_FAIL): puede que solo sea accesible desde otra red"),
    ("504 Gateway Timeout", "el proxy no llega a ese servidor (respondió 504)"),
    ("418 I'm a teapot", "el proxy no abrió la conexión con el servidor (respondió 418)"),
])
def test_proxy_refusal_says_what_the_proxy_answered(deny: str, expected: str) -> None:
    """Prueba real S2S-126 («Gitlab XETID»): «el proxy no abrió la conexión» no decía si el destino está prohibido o
    el proxy no lo alcanza. Ahora el mensaje lleva su respuesta (y el motivo de Squid) y qué hacer."""
    from app.shared.errors_i18n import to_en
    proxy = FakeProxy("basic")
    proxy.deny = deny
    _proxy_route(proxy, "basic", PW)
    with pytest.raises(egress.EgressRouteError) as e:
        _get("gitlab", "https://gitlab.xutil.test/api/v4/version")
    assert e.value.code == "proxy-connect"
    assert expected in e.value.message, e.value.message
    assert e.value.message.startswith("Conexión «") and "salida por el proxy 127.0.0.1:" in e.value.message
    assert to_en(e.value.message) != e.value.message and "respondió" not in to_en(e.value.message)
    proxy.sock.close()
