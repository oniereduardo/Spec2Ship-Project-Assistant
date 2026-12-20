"""S2S-135: con OpenVPN en Windows («block-outside-dns») el DNS fuera del túnel está bloqueado. Se detecta y se dice,
y cada conexión con «red concreta» puede fijar la IP de su servidor: el socket va a esa IP y el TLS sigue verificando
el nombre. Prueba real: TCP 10.50.0.204:443 por la Wi-Fi abre en 47 ms; TCP 10.12.0.3:53 da WSAEACCES 10013."""
from __future__ import annotations

import socket
import ssl
import urllib.error

import pytest

from app.modules.integrations import egress_gateway as gw, git_connections as gc, iface_dns
from app.modules.integrations import net_interfaces as ni

IFACES = [ni.NetInterface("Wi-Fi 2", "Wi-Fi 2", "wifi", True, ["10.12.180.113"]),
          ni.NetInterface("en0", "Wi-Fi", "wifi", True, ["192.168.1.20"], ["fd00::20"])]


@pytest.fixture(autouse=True)
def machine(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(ni, "list_interfaces", lambda include_down=True: list(IFACES))
    monkeypatch.setattr(iface_dns, "DNS_TIMEOUT", 0.6)
    iface_dns._reset_for_tests()
    gw._reset_for_tests()
    yield
    for c in gc.all_connections():
        gc.clear_egress(c["id"])
    gw._reset_for_tests()


# ── detección: el cortafuegos de la VPN bloquea el DNS ──────────────────────────────────────────────────────────

def _silent_udp_server() -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    return s


def test_vpn_firewall_blocking_dns_is_told_apart_from_a_silent_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """CA-01: UDP sin respuesta y TCP al 53 rechazado por el propio equipo (10013) → dns-blocked, no «no responde»."""
    udp = _silent_udp_server()
    monkeypatch.setattr(iface_dns, "DNS_PORT", udp.getsockname()[1])

    def wfp(sock: socket.socket, fam: int, dst: str) -> None:   # como el filtro WFP: el TCP al 53 no sale
        if sock.type == socket.SOCK_STREAM:
            raise PermissionError(13, "Intento de acceso a un socket no permitido por sus permisos de acceso")
    with pytest.raises(iface_dns.DnsError) as e:
        iface_dns.resolve("gitlab.xutil.cu", "Wi-Fi 2", [socket.AF_INET], wfp, servers=["127.0.0.1"])
    assert e.value.code == "dns-blocked" and e.value.detail == "DNS 127.0.0.1, Wi-Fi 2"

    def udp_refused(sock: socket.socket, fam: int, dst: str) -> None:  # si el UDP ya lo dice, sin esperar
        raise PermissionError(13, "denegado")
    with pytest.raises(iface_dns.DnsError) as e:
        iface_dns.resolve("gitlab.xutil.cu", "Wi-Fi 2", [socket.AF_INET], udp_refused, servers=["127.0.0.1"])
    assert e.value.code == "dns-blocked"
    udp.close()


def test_silent_dns_without_firewall_is_still_a_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    udp = _silent_udp_server()
    tcp = socket.socket()
    tcp.bind(("127.0.0.1", udp.getsockname()[1]))
    tcp.listen()                                                 # el 53 por TCP abre: no hay cortafuegos
    monkeypatch.setattr(iface_dns, "DNS_PORT", udp.getsockname()[1])
    with pytest.raises(iface_dns.DnsError) as e:
        iface_dns.resolve("gitlab.xutil.cu", "Wi-Fi 2", [socket.AF_INET], lambda *a: None, servers=["127.0.0.1"])
    assert e.value.code == "dns-timeout"
    udp.close()
    tcp.close()


def test_blocked_dns_message_and_translation() -> None:
    from app.modules.integrations.egress import EgressRouteError
    from app.shared.errors_i18n import to_en
    gc.set_egress("gitlab", {"mode": "interface", "interface": "Wi-Fi 2"})
    msg = EgressRouteError("gitlab", "dns-blocked", "DNS 10.12.0.3/10.12.0.4, Wi-Fi 2").message
    assert msg.endswith("salida por la red Wi-Fi 2: la VPN bloquea las consultas DNS fuera de su túnel: indica la IP "
                        "del servidor en esta conexión (DNS 10.12.0.3/10.12.0.4, Wi-Fi 2)")
    assert to_en(msg).endswith("route network Wi-Fi 2: the VPN blocks DNS queries outside its tunnel: enter the "
                               "server IP in this connection (DNS 10.12.0.3/10.12.0.4, Wi-Fi 2)")


# ── IP fija del servidor ────────────────────────────────────────────────────────────────────────────────────────

def test_server_ip_is_saved_normalized_and_validated(client) -> None:
    """CA-05: solo una IP literal; si no es válida, 422 en su campo y no se guarda nada."""
    r = client.put("/api/integrations/gitlab", json={"egress": {"mode": "interface", "interface": "Wi-Fi 2",
                                                                "server_ip": " 10.50.0.204 "}})
    assert r.status_code == 200, r.text
    assert r.json()["egress"] == {"mode": "interface", "interface": "Wi-Fi 2", "server_ip": "10.50.0.204"}
    gc.set_egress("gitlab", {"mode": "interface", "interface": "en0", "server_ip": "[FD00::0204]"})
    assert gc.egress("gitlab")["server_ip"] == "fd00::204"
    for bad in ("gitlab.xutil.cu", "10.50.0.204:443", "10.50.0.999", "https://10.50.0.204"):
        r = client.put("/api/integrations/gitlab", json={"egress": {"mode": "interface", "interface": "Wi-Fi 2",
                                                                    "server_ip": bad}})
        assert r.status_code == 422 and r.json()["detail"][0]["field"] == "server_ip", bad
    assert gc.egress("gitlab")["server_ip"] == "fd00::204"
    gc.set_egress("gitlab", {"mode": "interface", "interface": "en0", "server_ip": ""})
    assert gc.egress("gitlab") == {"mode": "interface", "interface": "en0"}     # sin IP fija, como antes (CA-04)


def test_connect_with_server_ip_never_asks_the_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    lo = ni.NetInterface("Wi-Fi 2", "Wi-Fi 2", "wifi", True, ["127.0.0.1"])
    monkeypatch.setattr(ni, "find_interface", lambda iid: lo)
    monkeypatch.setattr(ni, "bind_socket", lambda *a: "source-ip")
    monkeypatch.setattr(iface_dns, "resolve", lambda *a, **k: pytest.fail("con IP fija no se pregunta al DNS"))
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: pytest.fail("tampoco al del sistema"))
    sock, info = ni.connect("gitlab.xutil.cu", srv.getsockname()[1], "Wi-Fi 2", timeout=3, server_ip="127.0.0.1")
    sock.close()
    srv.close()
    assert (info["remote_ip"], info["server_ip"], info["dns"]) == ("127.0.0.1", "127.0.0.1", [])
    with pytest.raises(ni.EgressError) as e:                     # IPv6 fija y la red solo tiene IPv4
        ni.connect("gitlab.xutil.cu", 443, "Wi-Fi 2", timeout=1, server_ip="fd00::204")
    assert e.value.code == "interface-family"


def test_server_ip_only_applies_to_the_connection_server(client, monkeypatch: pytest.MonkeyPatch) -> None:
    c = client.post("/api/integrations", json={"provider": "gitlab", "name": "Gitlab XETID",
                                               "url": "https://gitlab.xutil.cu"}).json()
    try:
        gc.set_egress(c["id"], {"mode": "interface", "interface": "Wi-Fi 2", "server_ip": "10.50.0.204"})
        seen = []

        def fake_connect(host, port, iface_id, timeout=15.0, **kw):
            seen.append((host, kw.get("server_ip")))
            raise ni.EgressError("connect", "fin")
        monkeypatch.setattr(ni, "connect", fake_connect)
        for host in ("gitlab.xutil.cu", "GitLab.Xutil.cu.", "ssh.xutil.cu"):
            with pytest.raises(ni.EgressError):
                gw.dial_info(c["id"], host, 443)
        assert seen == [("gitlab.xutil.cu", "10.50.0.204"), ("GitLab.Xutil.cu.", "10.50.0.204"),
                        ("ssh.xutil.cu", None)]
    finally:
        client.delete(f"/api/integrations/{c['id']}")


def test_route_test_offers_the_server_ip_and_reports_it(client, monkeypatch: pytest.MonkeyPatch) -> None:
    c = client.post("/api/integrations", json={"provider": "gitlab", "name": "Gitlab XETID",
                                               "url": "https://gitlab.xutil.cu"}).json()
    try:
        def blocked(host, port, iface_id, timeout=15.0, **kw):
            if kw.get("server_ip"):
                srv = socket.socket()
                srv.bind(("127.0.0.1", 0))
                srv.listen()
                s = socket.create_connection(srv.getsockname())
                srv.close()
                return s, {"interface": iface_id, "label": "Wi-Fi 2", "local_ip": "10.12.180.113",
                           "remote_ip": kw["server_ip"], "method": "source-ip", "dns": [],
                           "server_ip": kw["server_ip"]}
            raise ni.EgressError("dns-blocked", "DNS 10.12.0.3/10.12.0.4, Wi-Fi 2")
        monkeypatch.setattr(ni, "connect", blocked)
        monkeypatch.setattr("app.modules.integrations.tls_trust.check", lambda *a, **k: ("ok", ""))
        client.put(f"/api/integrations/{c['id']}", json={"egress": {"mode": "interface", "interface": "Wi-Fi 2"}})
        r = client.post(f"/api/integrations/{c['id']}/egress/test").json()
        assert r["ok"] is False and r["code"] == "dns-blocked" and "bloquea las consultas DNS" in r["error"]
        assert r["fix"] == {"kind": "server-ip", "interface": "Wi-Fi 2"}
        client.put(f"/api/integrations/{c['id']}", json={"egress": {"mode": "interface", "interface": "Wi-Fi 2",
                                                                    "server_ip": "10.50.0.204"}})
        r = client.post(f"/api/integrations/{c['id']}/egress/test").json()
        assert r["ok"] is True and r["server_ip"] == "10.50.0.204" and r["remote_ip"] == "10.50.0.204"
    finally:
        client.delete(f"/api/integrations/{c['id']}")


# ── el TLS sigue verificando el nombre con la IP fija (CA-02/CA-03) ─────────────────────────────────────────────

def test_server_ip_keeps_verifying_the_certificate_name(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    pytest.importorskip("cryptography")
    from test_tls_trust import TlsServer, _get  # noqa: PLC0415  (tests/unit)
    from tls_pki import make_ca, make_leaf  # noqa: PLC0415
    from app.modules.integrations import tls_trust

    root = make_ca("VPN QA Root")
    good, wrong = TlsServer(tmp_path, make_leaf(root), [root]), TlsServer(tmp_path, make_leaf(root, "otro.test"), [root])
    used = []

    def fake_connect(host, port, iface_id, timeout=15.0, **kw):
        used.append((host, kw.get("server_ip")))
        return socket.create_connection((kw["server_ip"], port)), {"interface": iface_id}
    monkeypatch.setattr(ni, "connect", fake_connect)
    try:
        gc.set_egress("gitlab", {"mode": "interface", "interface": "Wi-Fi 2", "server_ip": "127.0.0.1"})
        tls_trust.save("gitlab", root.der)
        monkeypatch.setattr(gc, "get", lambda cid, _g=gc.get: {**(_g(cid) or {}), "url": "https://localhost"})
        assert _get("gitlab", good.port) == "GET /api/v4/user HTTP/1.1"
        with pytest.raises(urllib.error.URLError) as e:          # certificado de otro nombre: falla igual
            _get("gitlab", wrong.port)
        assert isinstance(e.value.reason, ssl.SSLCertVerificationError)
        assert used and all(u == ("localhost", "127.0.0.1") for u in used)
    finally:
        tls_trust.forget("gitlab")
        good.close()
        wrong.close()
