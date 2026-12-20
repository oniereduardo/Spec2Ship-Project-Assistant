"""S2S-134: el nombre se pregunta al DNS de la red elegida, por esa red. Prueba real: con la VPN de túnel completo,
`gitlab.xutil.cu` solo lo conoce el DNS de la Wi-Fi (10.10.1.2) y el DNS del sistema era el de la VPN."""
from __future__ import annotations

import socket
import struct
import threading

import pytest

from app.modules.integrations import iface_dns
from app.modules.integrations import net_interfaces as ni

# Salidas reales (macOS con la VPN activa, Linux con systemd-resolved y con NetworkManager)
MAC_PACKET = """op = BOOTREPLY
yiaddr = 10.12.180.143
options:
Options count is 8
dhcp_message_type (uint8): ACK 0x5
router (ip_mult): {10.12.180.1}
domain_name_server (ip_mult): {10.10.1.2, 10.10.1.3}
domain_name (string): xetid.cu
end (none):
"""
SCUTIL = """DNS configuration

resolver #1
  search domain[0] : xetid.cu
  nameserver[0] : 10.98.0.1
  if_index : 22 (utun4)
  flags    : Request A records
  reach    : 0x00000003 (Reachable,Transient Connection)

DNS configuration (for scoped queries)

resolver #1
  search domain[0] : xetid.cu
  nameserver[0] : 10.10.1.2
  if_index : 11 (en0)
  flags    : Scoped, Request A records

resolver #2
  nameserver[0] : 10.98.0.1
  if_index : 22 (utun4)
  flags    : Scoped, Request A records
"""


def test_dns_servers_of_each_platform_are_parsed() -> None:
    assert iface_dns.parse_macos_packet(MAC_PACKET) == (["10.10.1.2", "10.10.1.3"], ["xetid.cu"])
    assert iface_dns.parse_macos_packet("") == ([], [])
    assert iface_dns.parse_scutil_scoped(SCUTIL, "en0") == (["10.10.1.2"], ["xetid.cu"])
    assert iface_dns.parse_scutil_scoped(SCUTIL, "utun4") == (["10.98.0.1"], [])
    assert iface_dns.parse_scutil_scoped(SCUTIL, "en7") == ([], [])
    assert iface_dns.parse_resolvectl("Link 2 (eth0): 168.63.129.16 fe80::1%eth0 127.0.0.53") == \
        ["168.63.129.16", "fe80::1"]
    assert iface_dns.parse_nmcli("IP4.DNS[1]:10.0.0.2\nIP4.DNS[2]:10.0.0.3\nIP6.DNS[1]:\nIP4.DOMAIN[1]:corp.lan\n") == \
        (["10.0.0.2", "10.0.0.3"], ["corp.lan"])


# ── DNS falso en 127.0.0.1 ──────────────────────────────────────────────────────────────────────────────────────

def _name(data: bytes, i: int) -> tuple[str, int]:
    parts = []
    while data[i]:
        parts.append(data[i + 1:i + 1 + data[i]].decode())
        i += data[i] + 1
    return ".".join(parts), i + 1


def _answer(query: bytes, zone: dict[str, object], tc: bool = False) -> bytes:
    tid = query[:2]
    name, i = _name(query, 12)
    qtype = struct.unpack(">H", query[i:i + 2])[0]
    question = query[12:i + 4]
    value = zone.get(name)
    flags = 0x8180 | (0x0200 if tc else 0)
    if value is None:
        return tid + struct.pack(">HHHHH", flags | 3, 1, 0, 0, 0) + question         # NXDOMAIN
    answers = b""
    count = 0
    if isinstance(value, str) and value.startswith("cname:"):                     # CNAME + A del destino
        target = value[6:]
        rdata = b"".join(bytes([len(p)]) + p.encode() for p in target.split(".")) + b"\0"
        answers += b"\xc0\x0c" + struct.pack(">HHIH", 5, 1, 60, len(rdata)) + rdata
        count += 1
        value = zone[target]
    if not tc:
        for ip in value if isinstance(value, list) else [value]:
            fam = socket.AF_INET6 if ":" in ip else socket.AF_INET
            if (qtype == 1) != (fam == socket.AF_INET):
                continue
            raw = socket.inet_pton(fam, ip)
            answers += b"\xc0\x0c" + struct.pack(">HHIH", qtype, 1, 60, len(raw)) + raw
            count += 1
    return tid + struct.pack(">HHHHH", flags, 1, count, 0, 0) + question + answers


class FakeDns:
    def __init__(self, zone: dict[str, object], truncate: bool = False, silent: bool = False, drop: int = 0) -> None:
        self.zone, self.truncate, self.silent, self.drop = zone, truncate, silent, drop
        self.queries: list[str] = []
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.bind(("127.0.0.1", 0))
        self.port = self.udp.getsockname()[1]
        self.tcp = socket.socket()
        self.tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.tcp.bind(("127.0.0.1", self.port))
        self.tcp.listen()
        threading.Thread(target=self._udp, daemon=True).start()
        threading.Thread(target=self._tcp, daemon=True).start()

    def _udp(self) -> None:
        while True:
            try:
                q, addr = self.udp.recvfrom(512)
            except OSError:
                return
            self.queries.append("udp:" + _name(q, 12)[0])
            if self.drop:                                      # pierde consultas UDP, como el DNS de la oficina
                self.drop -= 1
                continue
            if not self.silent:
                self.udp.sendto(_answer(q, self.zone, tc=self.truncate), addr)

    def _tcp(self) -> None:
        while True:
            try:
                c, _ = self.tcp.accept()
            except OSError:
                return
            size = struct.unpack(">H", c.recv(2))[0]
            q = c.recv(size)
            self.queries.append("tcp:" + _name(q, 12)[0])
            a = _answer(q, self.zone)
            c.sendall(struct.pack(">H", len(a)) + a)
            c.close()

    def close(self) -> None:
        self.udp.close()
        self.tcp.close()


@pytest.fixture()
def dns(monkeypatch: pytest.MonkeyPatch):
    servers: list[FakeDns] = []

    def make(zone, **kw) -> FakeDns:
        d = FakeDns(zone, **kw)
        monkeypatch.setattr(iface_dns, "DNS_PORT", d.port)
        servers.append(d)
        return d
    monkeypatch.setattr(iface_dns, "DNS_TIMEOUT", 1.0)
    iface_dns._reset_for_tests()
    yield make
    for d in servers:
        d.close()


BOUND: list[tuple[int, str]] = []


def _bind(sock: socket.socket, fam: int, dst: str) -> None:  # en las pruebas, «atar» = anotar el destino
    BOUND.append((fam, dst))


V4 = [socket.AF_INET]


def test_resolves_with_the_network_dns_through_the_network(dns) -> None:
    """CA-01: A y AAAA según la familia de la interfaz; la consulta sale por la interfaz (se ata el socket)."""
    dns({"gitlab.xutil.cu": ["10.50.0.204", "fd00::204"]})
    BOUND.clear()
    got = iface_dns.resolve("gitlab.xutil.cu", "en0", V4, _bind, servers=["127.0.0.1"])
    assert got == [(socket.AF_INET, "10.50.0.204")]
    assert BOUND == [(socket.AF_INET, "127.0.0.1")]
    both = iface_dns.resolve("gitlab.xutil.cu", "en0", [socket.AF_INET, socket.AF_INET6], _bind, servers=["127.0.0.1"])
    assert both == [(socket.AF_INET, "10.50.0.204"), (socket.AF_INET6, "fd00::204")]


def test_cname_truncation_search_domain_and_literals(dns) -> None:
    d = dns({"git.xetid.cu": "cname:gitlab.xetid.cu", "gitlab.xetid.cu": "10.50.0.9", "big.cu": "10.0.0.7"})
    assert iface_dns.resolve("git.xetid.cu", "en0", V4, _bind, servers=["127.0.0.1"]) == [(socket.AF_INET, "10.50.0.9")]
    # nombre corto: con el dominio de búsqueda de la red
    assert iface_dns.resolve("gitlab", "en0", V4, _bind, servers=["127.0.0.1"], search=["xetid.cu"]) == \
        [(socket.AF_INET, "10.50.0.9")]
    assert iface_dns.resolve("10.1.2.3", "en0", V4, _bind, servers=["127.0.0.1"]) == [(socket.AF_INET, "10.1.2.3")]
    d.truncate = True                                          # respuesta truncada por UDP → se repite por TCP
    d.queries.clear()
    assert iface_dns.resolve("big.cu", "en0", V4, _bind, servers=["127.0.0.1"]) == [(socket.AF_INET, "10.0.0.7")]
    assert d.queries == ["udp:big.cu", "tcp:big.cu"]


def test_lost_udp_queries_are_retried_and_good_answers_cached(dns) -> None:
    """Prueba real: el DNS de la Wi-Fi (10.10.1.2) pierde 1 de cada 8 consultas; el sistema reintenta y nosotros también.
    La API, justo después de «Probar ruta», usa la misma respuesta."""
    d = dns({"gitlab.xutil.cu": "10.50.0.204"}, drop=2)
    assert iface_dns.resolve("gitlab.xutil.cu", "en0", V4, _bind, servers=["127.0.0.1"]) == \
        [(socket.AF_INET, "10.50.0.204")]
    assert d.queries == ["udp:gitlab.xutil.cu"] * 3
    assert iface_dns.resolve("GitLab.xutil.cu", "en0", V4, _bind, servers=["127.0.0.1"]) == \
        [(socket.AF_INET, "10.50.0.204")]
    assert len(d.queries) == 3                                 # de la caché, sin preguntar otra vez


def test_unknown_name_never_falls_back_to_another_dns(dns, monkeypatch: pytest.MonkeyPatch) -> None:
    """CA-04: la red no conoce el nombre → error con el nombre y su DNS; nunca el DNS del sistema."""
    dns({})
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: pytest.fail("no debe usar el DNS del sistema"))
    with pytest.raises(iface_dns.DnsError) as e:
        iface_dns.resolve("gitlab.xutil.cu", "en0", V4, _bind, servers=["127.0.0.1"])
    assert e.value.code == "dns-name" and e.value.detail == "gitlab.xutil.cu, DNS 127.0.0.1"


def test_silent_or_unreachable_dns(dns) -> None:
    dns({}, silent=True)
    with pytest.raises(iface_dns.DnsError) as e:
        iface_dns.resolve("a.cu", "en0", V4, _bind, servers=["127.0.0.1"])
    assert e.value.code == "dns-timeout"

    def unreachable(sock, fam, dst):                       # VPN de túnel completo: atado a en0 no hay camino
        raise OSError(51, "Network is unreachable")
    with pytest.raises(iface_dns.DnsError) as e:
        iface_dns.resolve("a.cu", "en0", V4, unreachable, servers=["10.10.1.2"])
    assert e.value.code == "dns-unreachable" and e.value.detail == "DNS 10.10.1.2, en0"


def test_network_without_known_dns_uses_the_system(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(iface_dns, "_discover", lambda iface: ([], []))
    iface_dns._reset_for_tests()
    assert iface_dns.resolve("example.com", "utun4", V4, _bind) is None


# ── connect: DNS de la red y «sin ruta propia» ──────────────────────────────────────────────────────────────────

IFACE = ni.NetInterface(id="en0", label="Wi-Fi (en0)", kind="wifi", up=True, ipv4=["127.0.0.1"])


def test_connect_uses_the_network_dns_and_reports_it(dns, monkeypatch: pytest.MonkeyPatch) -> None:
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    port = srv.getsockname()[1]
    dns({"gitlab.xutil.cu": "127.0.0.1"})
    monkeypatch.setattr(ni, "find_interface", lambda iid: IFACE)
    monkeypatch.setattr(ni, "bind_socket", lambda sock, iface, fam, dst: "bound-if")
    monkeypatch.setattr(iface_dns, "_discover", lambda iface: (["127.0.0.1"], []))
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: pytest.fail("no debe usar el DNS del sistema"))
    sock, info = ni.connect("gitlab.xutil.cu", port, "en0", timeout=3)
    sock.close()
    srv.close()
    assert info["remote_ip"] == "127.0.0.1" and info["dns"] == ["127.0.0.1"]


@pytest.mark.parametrize("where", ["dns", "connect"])
def test_full_tunnel_vpn_is_reported_as_missing_route(monkeypatch: pytest.MonkeyPatch, where: str) -> None:
    """Prueba real: con la VPN activa, atado a en0 da ENETUNREACH (al DNS de la red o al servidor)."""
    monkeypatch.setattr(ni, "find_interface", lambda iid: IFACE)
    if where == "dns":
        monkeypatch.setattr(iface_dns, "_discover", lambda iface: (["10.10.1.2"], []))
        monkeypatch.setattr(ni, "bind_socket", lambda *a: (_ for _ in ()).throw(OSError(51, "Network is unreachable")))
    else:
        monkeypatch.setattr(iface_dns, "_discover", lambda iface: ([], []))
        monkeypatch.setattr(ni.socket, "getaddrinfo",
                            lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("190.92.114.107", 443))])

        class S:
            def __init__(self, *a) -> None:
                pass

            def settimeout(self, t) -> None:
                pass

            def connect(self, sa) -> None:
                raise OSError(51, "Network is unreachable")

            def close(self) -> None:
                pass
        monkeypatch.setattr(ni.socket, "socket", S)
        monkeypatch.setattr(ni, "bind_socket", lambda *a: "bound-if")
    iface_dns._reset_for_tests()
    with pytest.raises(ni.EgressError) as e:
        ni.connect("gitlab.xutil.cu", 443, "en0", timeout=1)
    assert e.value.code == "interface-no-route"


def test_route_error_messages_are_translated() -> None:
    from app.modules.integrations.egress import MESSAGES
    from app.shared.errors_i18n import to_en
    msg = (f"Conexión «Gitlab XETID», salida por la red en0: {MESSAGES['dns-name']} (gitlab.xutil.cu, DNS 10.10.1.2)")
    assert to_en(msg) == ("Connection “Gitlab XETID”, route network en0: that network does not know the server: its "
                          "DNS cannot find it (gitlab.xutil.cu, DNS 10.10.1.2)")
    assert "VPN" in to_en(MESSAGES["interface-no-route"])
