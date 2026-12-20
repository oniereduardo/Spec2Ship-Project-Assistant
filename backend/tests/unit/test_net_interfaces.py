"""S2S-126: listado de interfaces y atado de sockets por sistema (simulados; el atado real lo prueba el CI)."""
from __future__ import annotations

import socket
import sys
from types import SimpleNamespace

import pytest

from app.modules.integrations import net_interfaces as ni


def _addr(family: int, address: str) -> SimpleNamespace:
    return SimpleNamespace(family=family, address=address)


@pytest.fixture()
def fake_psutil(monkeypatch: pytest.MonkeyPatch) -> None:
    addrs = {
        "lo0": [_addr(socket.AF_INET, "127.0.0.1")],
        "en0": [_addr(socket.AF_INET, "192.168.1.20"), _addr(socket.AF_INET6, "fe80::1%en0"),
                _addr(socket.AF_INET6, "2001:db8::20")],
        "utun4": [_addr(socket.AF_INET, "10.2.0.2")],
        "utun0": [_addr(socket.AF_INET6, "fe80::2%utun0")],        # utun del sistema sin IP útil: se oculta
        "en5": [],                                                  # Ethernet sin cable
        "awdl0": [_addr(socket.AF_INET6, "fe80::3%awdl0")],
    }
    stats = {n: SimpleNamespace(isup=n != "en5") for n in addrs}
    monkeypatch.setitem(sys.modules, "psutil", SimpleNamespace(net_if_addrs=lambda: addrs, net_if_stats=lambda: stats))
    monkeypatch.setattr(ni, "_macos_ports", lambda: {"en0": "Wi-Fi", "en5": "USB 10/100/1000 LAN"})
    monkeypatch.setattr(ni.sys, "platform", "darwin")


def test_lists_usable_interfaces_with_kind_and_ips(fake_psutil: None) -> None:
    got = {i.id: i for i in ni.list_interfaces()}
    assert set(got) == {"en0", "utun4", "en5"}                  # sin loopback, awdl ni utun sin IP
    assert got["en0"].kind == "wifi" and got["en0"].label == "Wi-Fi (en0)"
    assert got["en0"].ipv4 == ["192.168.1.20"] and got["en0"].ipv6 == ["2001:db8::20"]  # sin link-local
    assert got["utun4"].kind == "vpn" and got["utun4"].label == "VPN (utun4)"
    assert got["en5"].up is False
    order = [i.id for i in ni.list_interfaces()]
    assert order[-1] == "en5"                                   # las inactivas al final


@pytest.mark.parametrize("iface, code", [("en5", "interface-down"), ("eth9", "interface-missing")])
def test_find_interface_fails_closed(fake_psutil: None, iface: str, code: str) -> None:
    with pytest.raises(ni.EgressError) as e:
        ni.find_interface(iface)
    assert e.value.code == code


@pytest.mark.parametrize("name, port, kind", [
    ("Wi-Fi", "", "wifi"), ("wlp2s0", "", "wifi"), ("Ethernet 2", "", "ethernet"), ("enp3s0", "", "ethernet"),
    ("PANGP Virtual Ethernet Adapter", "", "vpn"), ("wg0", "", "vpn"), ("tun0", "", "vpn"),
    ("Cisco AnyConnect Secure Mobility Client Connection", "", "vpn"), ("en7", "Thunderbolt Ethernet", "ethernet"),
    ("zz0", "", "other"),
])
def test_kind_heuristics(name: str, port: str, kind: str) -> None:
    assert ni._kind(name, port) == kind


class FakeSock:
    def __init__(self, deny_bindtodevice: bool = False) -> None:
        self.opts: list[tuple] = []
        self.bound: tuple | None = None
        self.deny = deny_bindtodevice

    def setsockopt(self, *args) -> None:
        if self.deny and args[1] == ni.SO_BINDTODEVICE:
            raise PermissionError(1, "Operation not permitted")
        self.opts.append(args)

    def bind(self, addr: tuple) -> None:
        self.bound = addr


IFACE = ni.NetInterface(id="en0", label="Wi-Fi", kind="wifi", up=True, ipv4=["192.168.1.20"], ipv6=["2001:db8::20"])


def test_bind_macos_uses_bound_if(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ni.sys, "platform", "darwin")
    monkeypatch.setattr(ni.socket, "if_nametoindex", lambda name: 7)
    s = FakeSock()
    assert ni.bind_socket(s, IFACE, socket.AF_INET, "1.2.3.4") == "bound-if"
    assert s.opts == [(socket.IPPROTO_IP, ni.IP_BOUND_IF, 7)] and s.bound is None
    s6 = FakeSock()
    ni.bind_socket(s6, IFACE, socket.AF_INET6, "2001:db8::1")
    assert s6.opts == [(socket.IPPROTO_IPV6, ni.IPV6_BOUND_IF, 7)]


def test_bind_linux_bindtodevice_or_checked_source_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ni.sys, "platform", "linux")
    s = FakeSock()
    assert ni.bind_socket(s, IFACE, socket.AF_INET, "1.2.3.4") == "bindtodevice"
    assert s.opts == [(socket.SOL_SOCKET, ni.SO_BINDTODEVICE, b"en0\0")]
    # Sin permiso: IP de origen, pero solo si el sistema la enruta por esa interfaz
    monkeypatch.setattr(ni, "_linux_route_dev", lambda dst, src: "en0")
    s = FakeSock(deny_bindtodevice=True)
    assert ni.bind_socket(s, IFACE, socket.AF_INET, "1.2.3.4") == "source-ip" and s.bound == ("192.168.1.20", 0)
    monkeypatch.setattr(ni, "_linux_route_dev", lambda dst, src: "tun0")
    with pytest.raises(ni.EgressError) as e:
        ni.bind_socket(FakeSock(deny_bindtodevice=True), IFACE, socket.AF_INET, "1.2.3.4")
    assert e.value.code == "interface-route" and "tun0" in e.value.detail


def test_bind_windows_uses_the_interface_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ni.sys, "platform", "win32")
    s = FakeSock()
    assert ni.bind_socket(s, IFACE, socket.AF_INET, "1.2.3.4") == "source-ip" and s.bound == ("192.168.1.20", 0)


def test_bind_without_ip_of_that_family(monkeypatch: pytest.MonkeyPatch) -> None:
    only4 = ni.NetInterface(id="utun4", label="VPN", kind="vpn", up=True, ipv4=["10.2.0.2"])
    with pytest.raises(ni.EgressError) as e:
        ni.bind_socket(FakeSock(), only4, socket.AF_INET6, "2001:db8::1")
    assert e.value.code == "interface-no-ip"


def test_connect_never_tries_another_route(monkeypatch: pytest.MonkeyPatch) -> None:
    """Si la conexión atada falla, error: nunca un socket sin atar ni otra interfaz."""
    monkeypatch.setattr(ni, "find_interface", lambda iid: IFACE)
    monkeypatch.setattr(ni.socket, "getaddrinfo",
                        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.2.3.4", 443))])
    created: list[object] = []

    class S(FakeSock):
        def __init__(self, *a) -> None:
            super().__init__()
            created.append(self)

        def settimeout(self, t: float) -> None:
            pass

        def connect(self, sa: tuple) -> None:
            raise OSError(65, "No route to host")

        def close(self) -> None:
            pass

    monkeypatch.setattr(ni.socket, "socket", S)
    monkeypatch.setattr(ni, "bind_socket", lambda sock, iface, fam, dst: "bound-if")
    with pytest.raises(ni.EgressError) as e:
        ni.connect("gitlab.example.com", 443, "en0")
    assert e.value.code == "connect" and "en0" in e.value.detail
    assert len(created) == 1


def test_connect_dns_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ni, "find_interface", lambda iid: IFACE)

    def gai(*a, **k):
        raise socket.gaierror(8, "nodename nor servname provided")
    monkeypatch.setattr(ni.socket, "getaddrinfo", gai)
    with pytest.raises(ni.EgressError) as e:
        ni.connect("no-existe.example", 443, "en0")
    assert e.value.code == "dns"


@pytest.fixture(autouse=True)
def _system_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Estas pruebas simulan getaddrinfo: la red simulada no tiene DNS propio (S2S-134), como sin DHCP."""
    from app.modules.integrations import iface_dns
    monkeypatch.setattr(iface_dns, "dns_servers", lambda iface: ([], []))
