"""S2S-126: interfaces de red del equipo y sockets atados a una de ellas, sin privilegios de administrador.

Cada socket se ata a la interfaz elegida para esa conexión, sin tocar la tabla de rutas del sistema. Así dos
conexiones pueden salir por redes distintas a la vez, aunque vayan al mismo servidor:

- macOS: `IP_BOUND_IF` / `IPV6_BOUND_IF` con el índice de la interfaz.
- Linux: `SO_BINDTODEVICE` (sin privilegios desde el kernel 5.7). Si el sistema no lo permite, se ata a la IP de la
  interfaz y se comprueba con `ip route get` que el sistema la enruta por ella; si no, error (nunca otra salida).
- Windows: `bind` a la IP de la interfaz. Windows envía con el modelo «strong host»: solo por la interfaz de esa IP.

Solo usa la biblioteca estándar y `psutil`, para que el CI pueda comprobar el atado sin el resto del backend.
"""
from __future__ import annotations

import ipaddress
import re
import socket
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Any

# macOS (netinet/in.h, netinet6/in6.h): no están en el módulo socket
IP_BOUND_IF = 25
IPV6_BOUND_IF = 125
SO_BINDTODEVICE = getattr(socket, "SO_BINDTODEVICE", 25)

_VPN = re.compile(r"^(utun|ppp|tun|tap|wg|ipsec|gpd|zt|tailscale|nordlynx|proton)|vpn|pangp|anyconnect|cisco|fortinet|"
                  r"forti|globalprotect|wireguard|openvpn|tap-windows|wintun|juniper|pulse|zscaler|checkpoint", re.I)
_WIFI = re.compile(r"wi-?fi|wlan|wlp|wireless|airport", re.I)
_ETHERNET = re.compile(r"^(eth|enp|eno|ens|enx|em)\d|ethernet|thunderbolt", re.I)
_SKIP = re.compile(r"^(lo\d*|loopback.*|awdl\d+|llw\d+|anpi\d+|ap\d+|nan\d+|bridge\d+|gif\d+|stf\d+|docker\d*|veth.*|"
                   r"br-.*|virbr\d*|vmnet\d*|isatap.*|teredo.*)$", re.I)


class EgressError(Exception):
    """Fallo de una ruta de salida. `code` es estable (lo traduce el panel); `detail` nunca lleva secretos."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


@dataclass
class NetInterface:
    id: str                       # nombre del sistema (en0, eth0) o, en Windows, el nombre del adaptador («Wi-Fi»)
    label: str                    # nombre legible («Wi-Fi», «Ethernet», «VPN (utun4)»)
    kind: str                     # wifi · ethernet · vpn · other
    up: bool
    ipv4: list[str] = field(default_factory=list)
    ipv6: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "label": self.label, "kind": self.kind, "up": self.up, "ipv4": self.ipv4,
                "ipv6": self.ipv6}


# ── listado ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _macos_ports() -> dict[str, str]:
    """Dispositivo → nombre del puerto de hardware («en0» → «Wi-Fi»)."""
    try:
        out = subprocess.run(["networksetup", "-listallhardwareports"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    ports: dict[str, str] = {}
    name = ""
    for line in out.splitlines():
        if line.startswith("Hardware Port:"):
            name = line.split(":", 1)[1].strip()
        elif line.startswith("Device:") and name:
            ports[line.split(":", 1)[1].strip()] = name
    return ports


def _kind(name: str, port: str) -> str:
    text = f"{name} {port}"
    if _VPN.search(name) or _VPN.search(port):
        return "vpn"
    if _WIFI.search(text):
        return "wifi"
    if _ETHERNET.search(text) or (port and "ethernet" in port.lower()):
        return "ethernet"
    return "other"


def _usable_v6(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr.split("%", 1)[0])
    except ValueError:
        return False
    return not (ip.is_link_local or ip.is_loopback)


def list_interfaces(include_down: bool = True) -> list[NetInterface]:
    """Interfaces por las que se puede salir: sin loopback ni virtuales internas. Primero las activas con IP."""
    import psutil

    addrs = psutil.net_if_addrs()
    stats = psutil.net_if_stats()
    ports = _macos_ports() if sys.platform == "darwin" else {}
    result: list[NetInterface] = []
    for name, items in addrs.items():
        if _SKIP.match(name) and not _VPN.search(name):
            continue
        v4 = [a.address for a in items if a.family == socket.AF_INET and not a.address.startswith("127.")]
        v6 = [a.address.split("%", 1)[0] for a in items if a.family == socket.AF_INET6 and _usable_v6(a.address)]
        st = stats.get(name)
        up = bool(st and st.isup)
        kind = _kind(name, ports.get(name, ""))
        if not v4 and not v6 and (kind == "vpn" or not include_down):
            continue  # utun sin IP (servicios del sistema en macOS) o inactivas si no se piden
        port = ports.get(name, "")
        label = port or name
        if kind == "vpn" and "vpn" not in label.lower():
            label = f"VPN ({name})"
        elif port and port != name and f"({name})" not in port:
            label = f"{port} ({name})"
        result.append(NetInterface(id=name, label=label, kind=kind, up=up, ipv4=v4, ipv6=v6))
    result.sort(key=lambda i: (not (i.up and (i.ipv4 or i.ipv6)), {"vpn": 2, "other": 3}.get(i.kind, 1), i.label))
    return result


def find_interface(iface_id: str) -> NetInterface:
    for i in list_interfaces():
        if i.id == iface_id:
            if not i.up:
                raise EgressError("interface-down", iface_id)
            if not (i.ipv4 or i.ipv6):
                raise EgressError("interface-no-ip", iface_id)
            return i
    raise EgressError("interface-missing", iface_id)


# ── atado del socket ────────────────────────────────────────────────────────────────────────────────────────────

def _linux_route_dev(dst: str, src: str) -> str:
    try:
        out = subprocess.run(["ip", "route", "get", dst, "from", src], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    m = re.search(r"\bdev\s+(\S+)", out)
    return m.group(1) if m else ""


def bind_socket(sock: socket.socket, iface: NetInterface, family: int, dst_ip: str) -> str:
    """Ata el socket a la interfaz. Devuelve el método usado (bound-if, bindtodevice, source-ip)."""
    ips = iface.ipv4 if family == socket.AF_INET else iface.ipv6
    if not ips:
        raise EgressError("interface-no-ip", f"{iface.id} (IPv{4 if family == socket.AF_INET else 6})")
    if sys.platform == "darwin":
        idx = socket.if_nametoindex(iface.id)
        if family == socket.AF_INET:
            sock.setsockopt(socket.IPPROTO_IP, IP_BOUND_IF, idx)
        else:
            sock.setsockopt(socket.IPPROTO_IPV6, IPV6_BOUND_IF, idx)
        return "bound-if"
    if sys.platform.startswith("linux"):
        try:
            sock.setsockopt(socket.SOL_SOCKET, SO_BINDTODEVICE, iface.id.encode() + b"\0")
            return "bindtodevice"
        except PermissionError:
            sock.bind((ips[0], 0))
            dev = _linux_route_dev(dst_ip, ips[0])
            if dev != iface.id:
                raise EgressError("interface-route", f"{iface.id}: el sistema enruta {dst_ip} por {dev or '?'}")
            return "source-ip"
    sock.bind((ips[0], 0))  # Windows: modelo «strong host»
    return "source-ip"


def _addresses(host: str, port: int, iface: NetInterface, families: list[int]) -> tuple[list[tuple], list[str]]:
    """Direcciones de host con el DNS de la red de la interfaz, preguntando por ella (S2S-134). Si la red no tiene DNS
    conocido, las del sistema. Devuelve (candidatos para connect, servidores DNS usados)."""
    from app.modules.integrations import iface_dns

    def bind(s: socket.socket, fam: int, dst: str) -> None:
        bind_socket(s, iface, fam, dst)

    try:
        found = iface_dns.resolve(host, iface.id, families, bind)
    except iface_dns.DnsError as e:
        code = {"dns-unreachable": "interface-no-route"}.get(e.code, e.code)
        raise EgressError(code, e.detail) from None
    if found is not None:
        servers = [] if all(ip == host.strip("[]") for _f, ip in found) else iface_dns.dns_servers(iface.id)[0]
        return [(fam, socket.SOCK_STREAM, 0, "", (ip, port) if fam == socket.AF_INET else (ip, port, 0, 0))
                for fam, ip in found], servers
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise EgressError("dns", f"{host}: {e.strerror or e}") from None
    return [i for i in infos if i[0] in families], []


def connect(host: str, port: int, iface_id: str, timeout: float = 15.0,
            server_ip: str | None = None) -> tuple[socket.socket, dict[str, Any]]:
    """Conexión TCP a host:port que sale solo por la interfaz `iface_id`. Nunca prueba otra salida. Con `server_ip`
    (S2S-135) se conecta a esa IP sin preguntar al DNS; el nombre sigue siendo `host` para TLS."""
    iface = find_interface(iface_id)
    families = [f for f, ips in ((socket.AF_INET, iface.ipv4), (socket.AF_INET6, iface.ipv6)) if ips]
    if server_ip:
        fam = socket.AF_INET6 if ":" in server_ip else socket.AF_INET
        candidates = [(fam, socket.SOCK_STREAM, 0, "", (server_ip, port) if fam == socket.AF_INET
                       else (server_ip, port, 0, 0))] if fam in families else []
        dns: list[str] = []
    else:
        candidates, dns = _addresses(host, port, iface, families)
    if not candidates:
        raise EgressError("interface-family", f"{host} no tiene direcciones de la familia de {iface.id}")
    last: Exception | None = None
    unreachable = 0
    for fam, stype, proto, _, sa in candidates:
        sock = socket.socket(fam, stype, proto)
        try:
            method = bind_socket(sock, iface, fam, sa[0])
            sock.settimeout(timeout)
            sock.connect(sa)
            local = sock.getsockname()[0]
            return sock, {"interface": iface.id, "label": iface.label, "local_ip": local, "remote_ip": sa[0],
                          "method": method, "dns": dns, **({"server_ip": server_ip} if server_ip else {})}
        except EgressError:
            sock.close()
            raise
        except OSError as e:
            sock.close()
            last = e
            unreachable += getattr(e, "errno", None) in (51, 101, 10051)  # ENETUNREACH: macOS, Linux, Windows
    if unreachable == len(candidates):
        # Atado a la interfaz no hay camino fuera de su subred: una VPN de túnel completo se lleva el tráfico
        raise EgressError("interface-no-route", f"{host}:{port} por {iface.id}")
    raise EgressError("connect", f"{host}:{port} por {iface.id}: {getattr(last, 'strerror', None) or last}")
