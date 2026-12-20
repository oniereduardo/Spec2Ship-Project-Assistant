"""S2S-134: resolver nombres con el DNS de la red elegida, preguntando por esa misma red.

Con «red concreta» la conexión TCP ya sale por la interfaz elegida, pero el nombre se resolvía con el DNS del sistema.
Con una VPN de túnel completo ese DNS es el de la VPN, que no conoce los nombres internos de la otra red
(`gitlab.xutil.cu` solo existe en el DNS de la Wi-Fi). Aquí se averiguan los servidores DNS de la interfaz y se les
pregunta con un socket atado a ella.

- macOS: `ipconfig getpacket <if>` (lo que dio el DHCP; con la VPN, `scutil --dns` ya muestra el DNS de la VPN también
  para la interfaz) y, si no hay DHCP, el resolvedor con ámbito de esa interfaz en `scutil --dns`.
- Linux: `resolvectl dns <if>` (systemd-resolved) y, si no, `nmcli device show <if>` (NetworkManager).
- Windows: `Get-DnsClientServerAddress` de la interfaz.

Si la red no tiene DNS conocido, se usa el del sistema (como antes). Si su DNS no conoce el nombre, error: nunca se
pregunta a otro DNS, igual que nunca se prueba otra salida.

Solo biblioteca estándar (como net_interfaces), para que el CI lo pruebe sin el resto del backend.
"""
from __future__ import annotations

import ipaddress
import random
import re
import socket
import struct
import subprocess
import sys
import time
from typing import Any, Callable

DNS_PORT = 53
DNS_TIMEOUT = 5.0          # por servidor y consulta, repartido en tres envíos UDP (20 %, 30 % y 50 %)
RETRY_SHARES = (0.2, 0.3, 0.5)   # un DNS de oficina pierde a veces una consulta UDP: se repite, como el sistema
CACHE_SECONDS = 30.0       # servidores DNS de una interfaz (cambian al cambiar de red) y respuestas buenas
QTYPE = {socket.AF_INET: 1, socket.AF_INET6: 28}
ENETUNREACH = {51, 101, 10051}
BLOCKED = {13, 10013}      # EACCES / WSAEACCES: un cortafuegos lo impide (OpenVPN «block-outside-dns» en Windows)   # macOS, Linux, Windows

_cache: dict[str, tuple[float, tuple[list[str], list[str]]]] = {}
_answers: dict[tuple, tuple[float, list[tuple[int, str]]]] = {}


class DnsError(Exception):
    """`code`: dns-name (la red no conoce el nombre), dns-timeout (su DNS no responde), dns-unreachable (no se llega a
    su DNS por esa red: suele ser una VPN de túnel completo)."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


# ── servidores DNS de una interfaz ──────────────────────────────────────────────────────────────────────────────

def _run(cmd: list[str], timeout: float = 5) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _valid_ips(items) -> list[str]:
    out: list[str] = []
    for raw in items:
        ip = raw.strip().split("%", 1)[0]
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if not addr.is_loopback and not addr.is_unspecified and ip not in out:
            out.append(ip)
    return out


def parse_macos_packet(text: str) -> tuple[list[str], list[str]]:
    """`ipconfig getpacket en0`: domain_name_server (ip_mult): {10.10.1.2, 10.10.1.3} · domain_name (string): x.cu"""
    m = re.search(r"domain_name_server \(ip_mult\): \{([^}]*)\}", text)
    servers = _valid_ips(m.group(1).split(",")) if m else []
    d = re.search(r"domain_name \(string\): (\S+)", text)
    return servers, [d.group(1)] if d else []


def parse_scutil_scoped(text: str, iface: str) -> tuple[list[str], list[str]]:
    """El resolvedor «for scoped queries» de esa interfaz en `scutil --dns`."""
    scoped = text.split("for scoped queries", 1)[-1] if "for scoped queries" in text else ""
    for block in re.split(r"\n(?=resolver #\d+)", scoped):
        if re.search(rf"if_index\s*:\s*\d+\s*\({re.escape(iface)}\)", block):
            servers = _valid_ips(re.findall(r"nameserver\[\d+\]\s*:\s*(\S+)", block))
            search = re.findall(r"search domain\[\d+\]\s*:\s*(\S+)", block)
            return servers, search
    return [], []


def parse_resolvectl(text: str) -> list[str]:
    """`resolvectl dns eth0` → «Link 2 (eth0): 168.63.129.16 10.0.0.2»"""
    return _valid_ips(text.split(":", 1)[1].split()) if ":" in text else []


def parse_nmcli(text: str) -> tuple[list[str], list[str]]:
    """`nmcli -t -f IP4.DNS,IP6.DNS,IP4.DOMAIN device show eth0` → IP4.DNS[1]:10.0.0.2 …"""
    servers = _valid_ips(v for k, _, v in (ln.partition(":") for ln in text.splitlines()) if ".DNS[" in k)
    search = [v for k, _, v in (ln.partition(":") for ln in text.splitlines()) if ".DOMAIN[" in k and v]
    return servers, search


def _discover(iface: str) -> tuple[list[str], list[str]]:
    if sys.platform == "darwin":
        servers, search = parse_macos_packet(_run(["ipconfig", "getpacket", iface]))
        if not servers:
            servers, search = parse_scutil_scoped(_run(["scutil", "--dns"]), iface)
        return servers, search
    if sys.platform.startswith("linux"):
        servers = parse_resolvectl(_run(["resolvectl", "dns", iface]))
        search: list[str] = []
        if servers:
            dom = _run(["resolvectl", "domain", iface])
            search = [d for d in (dom.split(":", 1)[1].split() if ":" in dom else []) if not d.startswith("~")]
        else:
            servers, search = parse_nmcli(_run(["nmcli", "-t", "-f", "IP4.DNS,IP6.DNS,IP4.DOMAIN", "device", "show",
                                                iface]))
        return servers, search
    if sys.platform == "win32":
        name = iface.replace("'", "''")
        out = _run(["powershell", "-NoProfile", "-Command",
                    f"(Get-DnsClientServerAddress -InterfaceAlias '{name}' -ErrorAction SilentlyContinue)"
                    ".ServerAddresses -join ' '; (Get-DnsClient -InterfaceAlias '{name}' -ErrorAction "
                    "SilentlyContinue).ConnectionSpecificSuffix"], timeout=10)
        lines = out.splitlines() + ["", ""]
        return _valid_ips(lines[0].split()), [s for s in lines[1].split() if s]
    return [], []


def dns_servers(iface: str) -> tuple[list[str], list[str]]:
    """(servidores DNS, dominios de búsqueda) de la interfaz; vacío si no se conocen. Con caché de 30 s."""
    hit = _cache.get(iface)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    found = _discover(iface)
    _cache[iface] = (time.monotonic(), found)
    return found


# ── cliente DNS mínimo (A/AAAA) ─────────────────────────────────────────────────────────────────────────────────

def _encode_name(name: str) -> bytes:
    out = b""
    for label in name.rstrip(".").split("."):
        raw = label.encode("idna")
        if not raw or len(raw) > 63:
            raise DnsError("dns-name", f"nombre no válido: {name}")
        out += bytes([len(raw)]) + raw
    return out + b"\0"


def build_query(name: str, qtype: int, tid: int | None = None) -> tuple[int, bytes]:
    tid = random.randint(0, 0xFFFF) if tid is None else tid
    return tid, struct.pack(">HHHHHH", tid, 0x0100, 1, 0, 0, 0) + _encode_name(name) + struct.pack(">HH", qtype, 1)


class _BadReply(Exception):
    """Respuesta que no corresponde a la consulta (se ignora y se espera la buena)."""


def _skip_name(data: bytes, i: int) -> int:
    while True:
        n = data[i]
        if n == 0:
            return i + 1
        if n & 0xC0 == 0xC0:
            return i + 2
        i += n + 1


def parse_response(data: bytes, tid: int, qtype: int) -> tuple[int, bool, list[str]]:
    """(rcode, truncada, direcciones del tipo pedido). Sigue CNAME: devuelve todas las A/AAAA de la respuesta."""
    if len(data) < 12:
        raise _BadReply("corta")
    rid, flags, qd, an = struct.unpack(">HHHH", data[:8])
    if rid != tid:
        raise _BadReply("de otra consulta")
    i = 12
    for _ in range(qd):
        i = _skip_name(data, i) + 4
    ips: list[str] = []
    for _ in range(an):
        i = _skip_name(data, i)
        rtype, _cls, _ttl, length = struct.unpack(">HHIH", data[i:i + 10])
        i += 10
        rdata = data[i:i + length]
        if rtype == qtype == 1 and length == 4:
            ips.append(socket.inet_ntop(socket.AF_INET, rdata))
        elif rtype == qtype == 28 and length == 16:
            ips.append(socket.inet_ntop(socket.AF_INET6, rdata))
        i += length
    return flags & 0x000F, bool(flags & 0x0200), ips


def _family_of(ip: str) -> int:
    return socket.AF_INET6 if ":" in ip else socket.AF_INET


def _ask(server: str, name: str, qtype: int, bind: Callable[[socket.socket, int, str], Any]) -> tuple[int, list[str]]:
    """Una consulta a un servidor, con el socket atado a la interfaz. UDP y, si llega truncada, TCP."""
    fam = _family_of(server)
    tid, query = build_query(name, qtype)
    s = socket.socket(fam, socket.SOCK_DGRAM)
    try:
        bind(s, fam, server)
        reply = None
        for share in RETRY_SHARES:           # mismo id en cada reenvío: vale la respuesta a cualquiera de ellos
            s.sendto(query, (server, DNS_PORT))
            deadline = time.monotonic() + DNS_TIMEOUT * share
            while reply is None and (left := deadline - time.monotonic()) > 0:
                s.settimeout(left)
                try:
                    data, _ = s.recvfrom(4096)
                except socket.timeout:
                    break
                try:
                    reply = parse_response(data, tid, qtype)
                except (_BadReply, struct.error, IndexError):
                    continue                     # otra respuesta (o rota): seguir esperando la nuestra
            if reply is not None:
                break
        if reply is None:
            raise socket.timeout()
        rcode, truncated, ips = reply
    finally:
        s.close()
    if truncated:
        t = socket.socket(fam, socket.SOCK_STREAM)
        try:
            bind(t, fam, server)
            t.settimeout(DNS_TIMEOUT)
            t.connect((server, DNS_PORT))
            t.sendall(struct.pack(">H", len(query)) + query)
            size = struct.unpack(">H", _recv_exact(t, 2))[0]
            rcode, _trunc, ips = parse_response(_recv_exact(t, size), tid, qtype)
        finally:
            t.close()
    return rcode, ips


def _recv_exact(s: socket.socket, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = s.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("el DNS cerró la conexión")
        buf += chunk
    return buf


def resolve(host: str, iface: str, families: list[int], bind: Callable[[socket.socket, int, str], Any],
            servers: list[str] | None = None, search: list[str] | None = None) -> list[tuple[int, str]] | None:
    """Direcciones de `host` según el DNS de la interfaz: [(familia, ip)]. None si la red no tiene DNS conocido (el
    llamador usa entonces el del sistema). `bind(sock, familia, destino)` ata el socket a la interfaz."""
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
        return [(_family_of(str(ip)), str(ip))]
    except ValueError:
        pass
    if servers is None:
        servers, search = dns_servers(iface)
    if not servers:
        return None
    key = (iface, tuple(servers), host.lower(), tuple(families))
    hit = _answers.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return list(hit[1])
    names = [host] if "." in host.rstrip(".") else [f"{host}.{d}" for d in (search or [])] + [host]
    unreachable = timeouts = blocked = 0
    not_found = False
    for name in names:
        found: list[tuple[int, str]] = []
        for fam in families:
            for server in servers:
                try:
                    rcode, ips = _ask(server, name, QTYPE[fam], bind)
                except OSError as e:
                    err = getattr(e, "winerror", None) or getattr(e, "errno", None)
                    if err in ENETUNREACH:
                        unreachable += 1
                    elif err in BLOCKED:
                        blocked += 1
                    else:
                        timeouts += 1
                    continue
                except (_BadReply, struct.error, IndexError, UnicodeError):  # respuesta rota: el siguiente servidor
                    timeouts += 1
                    continue
                if rcode == 3:      # NXDOMAIN: ese servidor no lo conoce; los demás de la red tampoco deberían
                    not_found = True
                    break
                if rcode == 0:
                    found += [(fam, ip) for ip in ips]
                    break
                timeouts += 1       # SERVFAIL/REFUSED: probar el siguiente servidor de la red
        if found:
            _answers[key] = (time.monotonic(), found)
            return found
    who = "/".join(servers)
    if not_found or (not unreachable and not timeouts and not blocked):
        raise DnsError("dns-name", f"{host}, DNS {who}")
    if unreachable and not timeouts and not blocked:
        raise DnsError("dns-unreachable", f"DNS {who}, {iface}")
    if blocked or _tcp_blocked(servers[0], bind):
        raise DnsError("dns-blocked", f"DNS {who}, {iface}")
    raise DnsError("dns-timeout", f"DNS {who}, {iface}")


def _tcp_blocked(server: str, bind: Callable[[socket.socket, int, str], Any]) -> bool:
    """S2S-135: el UDP no tuvo respuesta. Si una conexión TCP al 53 por la misma red la rechaza el propio equipo
    (EACCES), lo bloquea un cortafuegos local, no es que el DNS no responda. Con OpenVPN en Windows
    (`block-outside-dns`) el UDP se pierde en silencio y el TCP da 10013 al instante."""
    fam = _family_of(server)
    t = socket.socket(fam, socket.SOCK_STREAM)
    try:
        bind(t, fam, server)
        t.settimeout(min(2.0, DNS_TIMEOUT * 0.4))
        t.connect((server, DNS_PORT))
    except OSError as e:
        return (getattr(e, "winerror", None) or getattr(e, "errno", None)) in BLOCKED
    finally:
        t.close()
    return False


def _reset_for_tests() -> None:
    _cache.clear()
    _answers.clear()
