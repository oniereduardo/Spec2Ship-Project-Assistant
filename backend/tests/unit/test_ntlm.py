"""S2S-127: NTLMv2 ante el proxy de una conexión.

- MD4 con los vectores del RFC 1320 y NTLMv2 con los de MS-NLMP §4.2.4.
- Proxy NTLM de prueba en 127.0.0.1: desafío tipo 2 (con o sin marca de tiempo), comprueba la respuesta tipo 3 con su
  propio cálculo (NTProofStr y, si hay marca de tiempo, el MIC) y exige que los tres pasos vayan por el mismo socket.
"""
from __future__ import annotations

import base64
import hmac
import socket
import struct
import sys
from pathlib import Path

import pytest

from app.modules.integrations import egress, egress_gateway as gw, git_connections as gc, ntlm

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_egress_gateway import _get, _origin, _read_head, _serve  # noqa: E402

PW = "Contraseña-NTLM:1"
SERVER_CHALLENGE = bytes.fromhex("0123456789abcdef")


# ── vectores oficiales ──────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(("data", "digest"), [
    (b"", "31d6cfe0d16ae931b73c59d7e0c089c0"),
    (b"a", "bde52cb31de33e46245e05fbdbd6fb24"),
    (b"abc", "a448017aaf21d8525fc10ae87aa6729d"),
    (b"message digest", "d9130a8164549fe818874806e1c7014b"),
    (b"abcdefghijklmnopqrstuvwxyz", "d79e1c308aa5bbcdeea8ed63df412da9"),
    (b"1234567890" * 8, "e33b4ddc9c38f2199c3e7b164fcc0536"),
])
def test_md4_rfc1320(data: bytes, digest: str) -> None:
    assert ntlm.md4(data).hex() == digest


def test_ntlmv2_matches_ms_nlmp_4_2_4() -> None:
    """CA-07: User/Domain/Password, desafío 0123456789abcdef, cliente aa×8, hora 0 (MS-NLMP §4.2.4)."""
    key = ntlm.ntowf_v2("Password", "User", "Domain")
    assert key.hex() == "0c868a403bfd7a93a3001ef22ef02e3f"
    av = bytes.fromhex("02000c0044006f006d00610069006e00" "01000c0053006500720076006500720000000000")
    nt, lm, session = ntlm.ntlmv2_response(key, SERVER_CHALLENGE, b"\xaa" * 8, b"\x00" * 8, av)
    assert nt[:16].hex() == "68cd0ab851e51c96aabc927bebef6a1c"          # NTProofStr
    assert lm.hex() == "86c35097ac9cec102554764a57cccc19aaaaaaaaaaaaaaaa"
    assert session.hex() == "8de40ccadbc14a82f15cb0ad0de95ca3"          # SessionBaseKey


@pytest.mark.parametrize(("user", "expected"), [
    ("BANCO\\ana", ("ana", "BANCO")),
    ("ana@banco.local", ("ana", "banco.local")),
    ("ana", ("ana", "")),
])
def test_user_with_domain(user: str, expected: tuple[str, str]) -> None:
    assert ntlm.split_user(user) == expected


def test_never_ntlmv1_and_no_password_in_the_messages() -> None:
    neg = ntlm.negotiate_message()
    assert neg.startswith(b"NTLMSSP\x00\x01\x00\x00\x00")
    chal = ntlm.Challenge(_challenge(timestamp=False))
    auth = ntlm.authenticate_message(neg, chal, "BANCO\\ana", PW, workstation="PC")
    nt_len = struct.unpack("<H", auth[20:22])[0]
    assert nt_len > 24                                                   # NTLMv2 (NTLMv1 mide 24)
    assert PW.encode("utf-16-le") not in auth and PW.encode() not in auth


# ── proxy NTLM de prueba ────────────────────────────────────────────────────────────────────────────────────────

def _av(pairs: list[tuple[int, bytes]]) -> bytes:
    return b"".join(struct.pack("<HH", k, len(v)) + v for k, v in pairs) + b"\x00\x00\x00\x00"


def _challenge(timestamp: bool) -> bytes:
    pairs = [(2, "BANCO".encode("utf-16-le")), (1, "PROXY".encode("utf-16-le"))]
    if timestamp:
        pairs.append((7, struct.pack("<Q", 133_000_000_000_000_000)))
    info = _av(pairs)
    target = "BANCO".encode("utf-16-le")
    flags = ntlm.NEGOTIATE_FLAGS | 0x00800000 | 0x00010000 | 0x40000000  # TARGET_INFO, TARGET_TYPE_DOMAIN, KEY_EXCH
    head = (b"NTLMSSP\x00" + struct.pack("<I", 2) + struct.pack("<HHI", len(target), len(target), 56)
            + struct.pack("<I", flags) + SERVER_CHALLENGE + b"\x00" * 8
            + struct.pack("<HHI", len(info), len(info), 56 + len(target)) + b"\x00" * 8)
    return head + target + info


def _field(msg: bytes, at: int) -> bytes:
    length, _, offset = struct.unpack("<HHI", msg[at:at + 8])
    return msg[offset:offset + length]


def verify_type3(neg: bytes, chal: bytes, auth: bytes, password: str) -> bool:
    """Cálculo propio del proxy: NTProofStr (MS-NLMP §3.3.2) y, si el desafío lleva hora, el MIC."""
    if auth[:12] != b"NTLMSSP\x00\x03\x00\x00\x00":
        return False
    nt = _field(auth, 20)
    user = _field(auth, 36).decode("utf-16-le")
    domain = _field(auth, 28).decode("utf-16-le")
    key = hmac.new(ntlm.md4(password.encode("utf-16-le")), (user.upper() + domain).encode("utf-16-le"), "md5").digest()
    proof, temp = nt[:16], nt[16:]
    if not hmac.compare_digest(proof, hmac.new(key, SERVER_CHALLENGE + temp, "md5").digest()):
        return False
    if b"\x07\x00\x08\x00" in chal[56:]:  # hora en el desafío → MIC obligatorio y LM a ceros
        session = hmac.new(key, proof, "md5").digest()
        mic = auth[72:88]
        zeroed = auth[:72] + b"\x00" * 16 + auth[88:]
        if _field(auth, 12) != b"\x00" * 24:
            return False
        return hmac.compare_digest(mic, hmac.new(session, neg + chal + zeroed, "md5").digest())
    return True


class NtlmProxy:
    """mode: ok | close (cierra tras el desafío) | negotiate (solo ofrece Negotiate) | chunked (407 con cuerpo
    chunked). `timestamp`: el desafío lleva MsvAvTimestamp (el cliente debe enviar MIC)."""

    def __init__(self, mode: str = "ok", timestamp: bool = True, user: str = "BANCO\\ana", password: str = PW) -> None:
        self.mode, self.timestamp, self.password = mode, timestamp, password
        self.expected_user, self.expected_domain = ntlm.split_user(user)
        self.connections = 0
        self.steps: list[str] = []
        self.port, self.sock = _serve(self.handle)

    def _send_407(self, c: socket.socket, header: str, close: bool) -> None:
        body = b"<html>Autenticacion requerida</html>"
        if self.mode == "chunked" and not close:
            enc = b"%x\r\n%s\r\n0\r\n\r\n" % (len(body), body)
            framing = "Transfer-Encoding: chunked\r\n"
        else:
            enc, framing = body, f"Content-Length: {len(body)}\r\n"
        conn = "Connection: close\r\n" if close else "Proxy-Connection: keep-alive\r\n"
        c.sendall(f"HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: {header}\r\n{framing}{conn}\r\n"
                  .encode() + enc)

    def handle(self, c: socket.socket, addr) -> None:
        self.connections += 1
        line, headers = _read_head(c)
        hdr = headers.get("proxy-authorization", "")
        if self.mode == "negotiate":
            self.steps.append("negotiate-only")
            self._send_407(c, "Negotiate", close=True)
            c.close()
            return
        if not hdr.startswith("NTLM "):
            self.steps.append("sin-ntlm")
            self._send_407(c, "NTLM", close=True)
            c.close()
            return
        neg = base64.b64decode(hdr[5:])
        self.steps.append("tipo1")
        chal = _challenge(self.timestamp)
        self._send_407(c, "NTLM " + base64.b64encode(chal).decode(), close=self.mode == "close")
        if self.mode == "close":
            c.close()
            return
        line, headers = _read_head(c)  # mismo socket
        hdr = headers.get("proxy-authorization", "")
        auth = base64.b64decode(hdr[5:]) if hdr.startswith("NTLM ") else b""
        ok = bool(auth) and verify_type3(neg, chal, auth, self.password) \
            and _field(auth, 36).decode("utf-16-le") == self.expected_user \
            and _field(auth, 28).decode("utf-16-le") == self.expected_domain
        self.steps.append("tipo3-ok" if ok else "tipo3-mal")
        if not ok:
            c.sendall(b"HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: NTLM\r\n"
                      b"Content-Length: 0\r\nConnection: close\r\n\r\n")
            c.close()
            return
        host, port = line.split(" ")[1].rsplit(":", 1)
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


def _route(proxy: NtlmProxy, user: str = "BANCO\\ana", password: str = PW) -> None:
    gc.set_egress("gitlab", {"mode": "proxy", "proxy": {"host": "127.0.0.1", "port": proxy.port, "auth": "ntlm",
                                                        "user": user}}, password=password)


@pytest.mark.parametrize(("mode", "timestamp", "user"), [
    ("ok", True, "BANCO\\ana"),          # con hora en el desafío: MIC
    ("ok", False, "ana@BANCO"),          # sin hora: LMv2
    ("chunked", True, "BANCO\\ana"),     # 407 con cuerpo chunked
])
def test_ntlm_proxy_three_steps_on_one_socket(origin: int, mode: str, timestamp: bool, user: str) -> None:
    """CA-01: tipo 1, desafío y tipo 3 por el mismo socket; el destino nunca ve credenciales."""
    proxy = NtlmProxy(mode, timestamp, user=user)
    _route(proxy, user=user)
    out = _get("gitlab", f"http://127.0.0.1:{origin}/api/v4/user")
    assert out["line"] == "GET /api/v4/user HTTP/1.1" and out["proxy_auth"] == ""
    assert proxy.steps == ["tipo1", "tipo3-ok"] and proxy.connections == 1
    proxy.sock.close()


def test_wrong_ntlm_password_fails_closed(origin: int) -> None:
    """CA-03: «el proxy rechaza el usuario o la contraseña», sin reintentos ni otra salida."""
    proxy = NtlmProxy()
    _route(proxy, password="otra")
    with pytest.raises(egress.EgressRouteError) as e:
        _get("gitlab", f"http://127.0.0.1:{origin}/x")
    assert e.value.code == "proxy-auth" and "rechaza el usuario o la contraseña" in e.value.message
    assert proxy.steps == ["tipo1", "tipo3-mal"] and proxy.connections == 1
    assert "otra" not in e.value.message
    proxy.sock.close()


def test_proxy_that_only_offers_negotiate(origin: int) -> None:
    """CA-04: dice qué métodos ofrece el proxy."""
    proxy = NtlmProxy("negotiate")
    _route(proxy)
    with pytest.raises(egress.EgressRouteError) as e:
        _get("gitlab", f"http://127.0.0.1:{origin}/x")
    assert e.value.code == "proxy-auth-method"
    assert e.value.message.endswith("el proxy pide otro método de autenticación (ofrece: Negotiate)")
    from app.shared.errors_i18n import to_en
    assert to_en(e.value.message).endswith("the proxy requires another authentication method (it offers: Negotiate)")
    proxy.sock.close()


def test_proxy_that_closes_the_connection_after_the_challenge(origin: int) -> None:
    """CA-05: el error lo dice tal cual."""
    proxy = NtlmProxy("close")
    _route(proxy)
    with pytest.raises(egress.EgressRouteError) as e:
        _get("gitlab", f"http://127.0.0.1:{origin}/x")
    assert e.value.code == "proxy-ntlm-closed"
    assert e.value.message.endswith("el proxy cortó la conexión durante la autenticación NTLM")
    proxy.sock.close()


def test_ntlm_route_is_saved_and_validated(client) -> None:
    """CA-06: la contraseña va al llavero, no a la configuración; el usuario necesita nombre tras el dominio."""
    gc.set_egress("gitlab", {"mode": "proxy", "proxy": {"host": "proxy.banco", "port": 8080, "auth": "ntlm",
                                                        "user": "BANCO\\ana"}}, password=PW)
    route = gc.egress("gitlab")
    assert route["proxy"]["auth"] == "ntlm" and route["proxy"]["user"] == "BANCO\\ana"
    assert PW not in str(route) and gc.proxy_password("gitlab") == PW
    item = next(i for i in client.get("/api/integrations").json()["integrations"] if i["id"] == "gitlab")
    assert item["egress"]["proxy"]["auth"] == "ntlm" and PW not in str(item)
    for bad in ("BANCO\\", "@banco", "ana@"):
        with pytest.raises(gc.EgressInvalid) as e:
            gc.set_egress("gitlab", {"mode": "proxy", "proxy": {"host": "proxy.banco", "port": 8080, "auth": "ntlm",
                                                                "user": bad}}, password=PW)
        assert e.value.field == "proxy.user"
