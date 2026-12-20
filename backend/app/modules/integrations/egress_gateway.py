"""S2S-126: pasarela de salida local. Saca el tráfico de cada conexión GitLab/GitHub por su ruta.

Es un proxy HTTP que solo escucha en 127.0.0.1, en un puerto aleatorio. Cada conexión tiene su token, que cambia en
cada arranque del backend. El cliente (urllib del backend, o git con `http(s)_proxy` en su entorno) lo presenta en
`Proxy-Authorization: Basic s2s:<token>`, y con él la pasarela sabe qué conexión es y qué ruta aplicar:

- «interface»: el socket hacia el servidor se ata a esa red (net_interfaces.connect).
- «proxy»: `CONNECT` al proxy de la conexión (opcionalmente alcanzado por una red concreta). La pasarela responde ella
  misma al desafío Basic, Digest (RFC 7617/7616, MD5 y SHA-256) o NTLMv2 (S2S-127, en un único socket): la contraseña
  nunca sale del backend.

Admite `CONNECT host:puerto` (HTTPS y SSH: el TLS sigue siendo de extremo a extremo, la pasarela no lo intercepta) y
peticiones HTTP en forma absoluta (servidores `http://`). Si la ruta falla responde 502 con la cabecera
`X-S2S-Egress-Error: <código>` y nunca prueba otra salida. Un token incorrecto recibe 407 sin salir a la red.
Los registros nunca llevan tokens, contraseñas ni cabeceras de autenticación.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
import secrets as pysecrets
import select
import socket
import socketserver
import threading
import time
import urllib.parse
from typing import Any

from app.modules.integrations import egress_store as es
from app.modules.integrations import net_interfaces as ni
from app.modules.integrations import ntlm
from app.modules.integrations.net_interfaces import EgressError

log = logging.getLogger("spec2ship.egress")

HEADER_LIMIT = 32 * 1024
HEADER_TIMEOUT = 30.0
CONNECT_TIMEOUT = 15.0
IDLE_TIMEOUT = 300.0
MAX_CLIENTS = 64
USER = "s2s"

_lock = threading.Lock()
_tokens: dict[str, str] = {}          # token → conn_id
_by_conn: dict[str, str] = {}         # conn_id → token
_last_error: dict[str, dict[str, Any]] = {}   # conn_id → último fallo de su ruta (para explicar el error de git)
_server: "_Server | None" = None
_slots = threading.BoundedSemaphore(MAX_CLIENTS)


# ── tokens ──────────────────────────────────────────────────────────────────────────────────────────────────────

def token_for(conn_id: str) -> str:
    """Token de la conexión para este arranque del backend."""
    with _lock:
        tok = _by_conn.get(conn_id)
        if not tok:
            tok = pysecrets.token_urlsafe(32)
            _by_conn[conn_id] = tok
            _tokens[tok] = conn_id
        return tok


def _conn_for(proxy_auth: str) -> str | None:
    m = re.match(r"(?i)^\s*basic\s+([A-Za-z0-9+/=]+)\s*$", proxy_auth or "")
    if not m:
        return None
    try:
        user, _, tok = base64.b64decode(m.group(1)).decode("utf-8", "replace").partition(":")
    except ValueError:
        return None
    if user != USER:
        return None
    with _lock:
        for known, conn_id in _tokens.items():
            if hmac.compare_digest(known.encode(), tok.encode()):
                return conn_id
    return None


def last_error(conn_id: str) -> dict[str, Any] | None:
    return _last_error.get(conn_id)


def _remember(conn_id: str, err: EgressError, host: str) -> None:
    _last_error[conn_id] = {"code": err.code, "detail": err.detail, "host": host, "at": time.time()}


# ── autenticación con el proxy de la conexión ───────────────────────────────────────────────────────────────────

_PARAM = re.compile(r'([A-Za-z0-9_-]+)\s*=\s*("(?:[^"\\]|\\.)*"|[^\s,]+)')


def parse_challenges(values: list[str]) -> list[tuple[str, dict[str, str]]]:
    """Desafíos de `Proxy-Authenticate` → [(esquema, parámetros)]. Admite varios en una misma cabecera."""
    out: list[tuple[str, dict[str, str]]] = []
    for value in values:
        for m in re.finditer(r"(?i)\b(basic|digest|negotiate|ntlm|bearer)\b((?:\s*,?\s*[A-Za-z0-9_-]+\s*=\s*(?:\"(?:[^\"\\]|\\.)*\"|[^\s,]+))*)", value):
            params = {k.lower(): (v[1:-1].replace('\\"', '"') if v.startswith('"') else v)
                      for k, v in _PARAM.findall(m.group(2))}
            out.append((m.group(1).lower(), params))
    return out


def _h(algorithm: str, text: str) -> str:
    fn = hashlib.sha256 if algorithm.upper().startswith("SHA-256") else hashlib.md5
    return fn(text.encode("utf-8")).hexdigest()


def digest_header(params: dict[str, str], user: str, password: str, method: str, uri: str,
                  cnonce: str | None = None, nc: int = 1) -> str:
    """Cabecera `Digest …` (RFC 7616) para un desafío del proxy."""
    algorithm = params.get("algorithm", "MD5")
    realm, nonce = params.get("realm", ""), params.get("nonce", "")
    qops = [q.strip() for q in params.get("qop", "").split(",") if q.strip()]
    cnonce = cnonce or pysecrets.token_hex(8)
    ha1 = _h(algorithm, f"{user}:{realm}:{password}")
    if algorithm.lower().endswith("-sess"):
        ha1 = _h(algorithm, f"{ha1}:{nonce}:{cnonce}")
    ha2 = _h(algorithm, f"{method}:{uri}")
    ncv = f"{nc:08x}"
    if "auth" in qops:
        response = _h(algorithm, f"{ha1}:{nonce}:{ncv}:{cnonce}:auth:{ha2}")
        extra = f', qop=auth, nc={ncv}, cnonce="{cnonce}"'
    else:
        response = _h(algorithm, f"{ha1}:{nonce}:{ha2}")
        extra = ""
    hdr = (f'Digest username="{user}", realm="{realm}", nonce="{nonce}", uri="{uri}", algorithm={algorithm}, '
           f'response="{response}"{extra}')
    if params.get("opaque"):
        hdr += f', opaque="{params["opaque"]}"'
    return hdr


def _pick_digest(challenges: list[tuple[str, dict[str, str]]]) -> dict[str, str] | None:
    digests = [p for s, p in challenges if s == "digest"]
    for p in digests:
        if p.get("algorithm", "MD5").upper().startswith("SHA-256"):
            return p
    return digests[0] if digests else None


def _basic(user: str, password: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{password}".encode("utf-8")).decode()


# ── E/S ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def _read_head(sock: socket.socket, timeout: float) -> tuple[bytes, bytes]:
    """(cabecera hasta la línea en blanco, lo que llegó después)."""
    sock.settimeout(timeout)
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            raise ConnectionError("conexión cerrada antes de la cabecera")
        buf += chunk
        if len(buf) > HEADER_LIMIT:
            raise ConnectionError("cabecera demasiado grande")
    head, _, rest = buf.partition(b"\r\n\r\n")
    return head, rest


def _parse_head(head: bytes) -> tuple[str, list[tuple[str, str]]]:
    lines = head.decode("iso-8859-1").split("\r\n")
    headers = []
    for line in lines[1:]:
        k, _, v = line.partition(":")
        if k:
            headers.append((k.strip(), v.strip()))
    return lines[0], headers


def _get(headers: list[tuple[str, str]], name: str) -> list[str]:
    return [v for k, v in headers if k.lower() == name.lower()]


def _relay(a: socket.socket, b: socket.socket) -> None:
    """Copia en los dos sentidos hasta que ambos cierran o pasan IDLE_TIMEOUT sin datos."""
    socks = [a, b]
    open_ = {a: True, b: True}
    for s in socks:
        s.settimeout(None)
    last = time.monotonic()
    while any(open_.values()):
        readable, _, _ = select.select([s for s in socks if open_[s]], [], [], 5.0)
        if not readable:
            if time.monotonic() - last > IDLE_TIMEOUT:
                return
            continue
        last = time.monotonic()
        for s in readable:
            other = b if s is a else a
            try:
                data = s.recv(65536)
            except OSError:
                data = b""
            if data:
                try:
                    other.sendall(data)
                except OSError:
                    return
            else:
                open_[s] = False
                try:
                    other.shutdown(socket.SHUT_WR)
                except OSError:
                    pass


# ── salida por la ruta de la conexión ───────────────────────────────────────────────────────────────────────────

def _to_proxy(p: dict[str, Any]) -> socket.socket:
    host = p["host"][1:-1] if p["host"].startswith("[") else p["host"]
    if p.get("via_interface"):
        sock, _ = ni.connect(host, p["port"], p["via_interface"], timeout=CONNECT_TIMEOUT)
        return sock
    try:
        return socket.create_connection((host, p["port"]), timeout=CONNECT_TIMEOUT)
    except OSError as e:
        raise EgressError("proxy-unreachable", f"{p['host']}:{p['port']}: {e.strerror or e}") from None


def _proxy_connect_once(p: dict[str, Any], target: str, auth_header: str | None) -> tuple[socket.socket, int, list]:
    sock = _to_proxy(p)
    req = f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n"
    if auth_header:
        req += f"Proxy-Authorization: {auth_header}\r\n"
    sock.sendall((req + "\r\n").encode("iso-8859-1"))
    try:
        head, rest = _read_head(sock, CONNECT_TIMEOUT)
    except (OSError, ConnectionError) as e:
        sock.close()
        raise EgressError("proxy-connect", f"{p['host']}:{p['port']}: {e}") from None
    status_line, headers = _parse_head(head)
    m = re.match(r"HTTP/\d\.\d\s+(\d{3})", status_line)
    status = int(m.group(1)) if m else 0
    if status == 200 and rest:
        sock.close()
        raise EgressError("proxy-connect", "el proxy envió datos antes de abrir el túnel")
    return sock, status, headers


def _refused(status: int, headers: list[tuple[str, str]], target: str) -> EgressError:
    """El proxy no abrió el túnel: su código y, si es Squid, su motivo (X-Squid-Error: ERR_ACCESS_DENIED 0…)."""
    squid = next((v.split()[0] for v in _get(headers, "X-Squid-Error") if v.strip()), "")
    detail = f"el proxy respondió {status or '?'} a CONNECT {target}" + (f" ({squid})" if squid else "")
    return EgressError("proxy-connect", detail)


_SCHEME_NAMES = {"basic": "Basic", "digest": "Digest", "ntlm": "NTLM", "negotiate": "Negotiate", "bearer": "Bearer"}


def _offered(headers: list[tuple[str, str]]) -> str:
    """Métodos que ofrece el proxy en sus `Proxy-Authenticate` («NTLM, Negotiate»)."""
    names = {_SCHEME_NAMES[s] for s, _ in parse_challenges(_get(headers, "Proxy-Authenticate"))}
    return ", ".join(sorted(names))


def _drain_body(sock: socket.socket, headers: list[tuple[str, str]], rest: bytes) -> None:
    """Lee y descarta el cuerpo de una respuesta (el 407 del NTLM) para seguir en la misma conexión."""
    sock.settimeout(CONNECT_TIMEOUT)
    if any("chunked" in v.lower() for v in _get(headers, "Transfer-Encoding")):
        buf = rest
        while True:
            while b"\r\n" not in buf:
                chunk = sock.recv(4096)
                if not chunk:
                    raise ConnectionError("conexión cerrada")
                buf += chunk
            line, _, buf = buf.partition(b"\r\n")
            size = int(line.split(b";")[0].strip() or b"0", 16)
            while len(buf) < size + 2:
                chunk = sock.recv(4096)
                if not chunk:
                    raise ConnectionError("conexión cerrada")
                buf += chunk
            buf = buf[size + 2:]
            if size == 0:
                return
    length = int((_get(headers, "Content-Length") or ["0"])[0] or 0)
    remaining = length - len(rest)
    while remaining > 0:
        chunk = sock.recv(min(65536, remaining))
        if not chunk:
            raise ConnectionError("conexión cerrada")
        remaining -= len(chunk)


def _connect_on(sock: socket.socket, p: dict[str, Any], target: str, auth: str) -> tuple[int, list, bytes]:
    req = (f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\nProxy-Authorization: {auth}\r\n"
           "Proxy-Connection: keep-alive\r\nConnection: keep-alive\r\n\r\n")
    sock.sendall(req.encode("iso-8859-1"))
    try:
        head, rest = _read_head(sock, CONNECT_TIMEOUT)
    except (OSError, ConnectionError) as e:
        sock.close()
        raise EgressError("proxy-ntlm-closed", f"{p['host']}:{p['port']}: {e}") from None
    status_line, headers = _parse_head(head)
    m = re.match(r"HTTP/\d\.\d\s+(\d{3})", status_line)
    return (int(m.group(1)) if m else 0), headers, rest


def _ntlm_tunnel(p: dict[str, Any], target: str, password: str) -> socket.socket:
    """S2S-127: NTLMv2 ante el proxy. Tipo 1, desafío tipo 2 en el 407 y tipo 3, todo por el mismo socket."""
    sock = _to_proxy(p)
    negotiate = ntlm.negotiate_message()
    status, headers, rest = _connect_on(sock, p, target, "NTLM " + base64.b64encode(negotiate).decode())
    if status == 200:  # el proxy no pedía autenticación
        if rest:
            sock.close()
            raise EgressError("proxy-connect", "el proxy envió datos antes de abrir el túnel")
        return sock
    if status != 407:
        sock.close()
        raise _refused(status, headers, target)
    token = next((m.group(1) for v in _get(headers, "Proxy-Authenticate")
                  for m in [re.match(r"(?i)^\s*NTLM\s+([A-Za-z0-9+/=]+)\s*$", v)] if m), None)
    if token is None:
        sock.close()
        offered = _offered(headers)
        if "NTLM" in offered:  # pide NTLM pero no contestó al tipo 1 con un desafío
            raise EgressError("proxy-auth", "el proxy no envió el desafío NTLM")
        raise EgressError("proxy-auth-method", offered)
    closing = any(v.lower() == "close" for v in _get(headers, "Proxy-Connection") + _get(headers, "Connection"))
    try:
        challenge = ntlm.Challenge(base64.b64decode(token))
        if closing:
            raise ConnectionError("el proxy cierra la conexión tras el desafío")
        _drain_body(sock, headers, rest)
    except (ValueError, ConnectionError, OSError) as e:
        sock.close()
        code = "proxy-ntlm-closed" if isinstance(e, (ConnectionError, OSError)) else "proxy-auth"
        raise EgressError(code, str(e)) from None
    auth = ntlm.authenticate_message(negotiate, challenge, p["user"], password)
    status, headers, rest = _connect_on(sock, p, target, "NTLM " + base64.b64encode(auth).decode())
    if status == 200 and not rest:
        return sock
    sock.close()
    if status == 200:
        raise EgressError("proxy-connect", "el proxy envió datos antes de abrir el túnel")
    if status == 407:
        raise EgressError("proxy-auth", "el proxy rechaza el usuario o la contraseña (NTLM)")
    raise _refused(status, headers, target)


def proxy_tunnel(conn_id: str, p: dict[str, Any], host: str, port: int) -> socket.socket:
    """Túnel `CONNECT host:port` a través del proxy de la conexión, con su autenticación."""
    target = f"[{host}]:{port}" if ":" in host and not host.startswith("[") else f"{host}:{port}"
    password = es.proxy_password(conn_id) if p["auth"] != "none" else ""
    if p["auth"] == "ntlm":
        return _ntlm_tunnel(p, target, password)
    first = _basic(p["user"], password) if p["auth"] == "basic" else None
    sock, status, headers = _proxy_connect_once(p, target, first)
    if status == 407 and p["auth"] == "digest":
        sock.close()
        challenge = _pick_digest(parse_challenges(_get(headers, "Proxy-Authenticate")))
        if not challenge:
            raise EgressError("proxy-auth-method", _offered(headers))
        sock, status, headers = _proxy_connect_once(
            p, target, digest_header(challenge, p["user"], password, "CONNECT", target))
    if status == 407:
        sock.close()
        offered = _offered(headers)
        if p["auth"] == "none":
            raise EgressError("proxy-auth-required", offered)
        if offered and _SCHEME_NAMES[p["auth"]] not in offered.split(", "):
            raise EgressError("proxy-auth-method", offered)
        raise EgressError("proxy-auth", "el proxy rechaza el usuario o la contraseña")
    if status != 200:
        sock.close()
        raise _refused(status, headers, target)
    return sock


def _pinned_ip(conn_id: str, route: dict, host: str) -> str | None:
    """S2S-135: la IP fija vale solo para el servidor de la conexión (un remoto SSH con otro nombre usa el DNS)."""
    ip = route.get("server_ip")
    if not ip:
        return None
    target = host.strip("[]").lower().rstrip(".")
    return ip if any(target == h.rstrip(".") for h in es.own_hosts(conn_id)) else None


def dial_info(conn_id: str, host: str, port: int) -> tuple[socket.socket, dict[str, Any]]:
    """Conexión TCP con host:port por la ruta de la conexión, y por dónde salió. Nunca usa otra salida."""
    route = es.get_egress(conn_id)
    if route["mode"] == "interface":
        pinned = _pinned_ip(conn_id, route, host)
        return ni.connect(host, port, route["interface"], timeout=CONNECT_TIMEOUT,
                          **({"server_ip": pinned} if pinned else {}))
    if route["mode"] == "proxy":
        sock = proxy_tunnel(conn_id, route["proxy"], host, port)
        return sock, {"local_ip": sock.getsockname()[0], "remote_ip": sock.getpeername()[0], "via": "proxy",
                      "interface": route["proxy"].get("via_interface") or ""}
    try:
        sock = socket.create_connection((host, port), timeout=CONNECT_TIMEOUT)
    except OSError as e:
        raise EgressError("connect", f"{host}:{port}: {e.strerror or e}") from None
    return sock, {"local_ip": sock.getsockname()[0], "remote_ip": sock.getpeername()[0], "via": "system"}


def dial(conn_id: str, host: str, port: int) -> socket.socket:
    return dial_info(conn_id, host, port)[0]


# ── servidor ────────────────────────────────────────────────────────────────────────────────────────────────────

def _reply(sock: socket.socket, status: str, headers: dict[str, str] | None = None, body: str = "") -> None:
    data = body.encode("utf-8")
    head = f"HTTP/1.1 {status}\r\n" + "".join(f"{k}: {v}\r\n" for k, v in (headers or {}).items())
    head += f"Content-Length: {len(data)}\r\nConnection: close\r\n\r\n"
    try:
        sock.sendall(head.encode("iso-8859-1") + data)
    except OSError:
        pass


def _read_request_body(client: socket.socket, headers: list[tuple[str, str]], rest: bytes) -> bytes:
    """Lee el cuerpo de una petición HTTP entrante (hasta Content-Length) para poder reenviarlo tras un 407."""
    length_vals = _get(headers, "Content-Length")
    if not length_vals:
        return rest
    try:
        length = int(length_vals[0])
    except ValueError:
        return rest
    if length <= len(rest):
        return rest
    if length > 16 * 1024 * 1024:
        raise EgressError("proxy-connect", "el cuerpo de la petición supera el límite de 16 MB para reenvío HTTP")
    client.settimeout(HEADER_TIMEOUT)
    chunks = [rest]
    remaining = length - len(rest)
    while remaining > 0:
        chunk = client.recv(min(65536, remaining))
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _proxy_http_once(
    p: dict[str, Any],
    method: str,
    target: str,
    version: str,
    keep: list[tuple[str, str]],
    body: bytes,
    auth_header: str | None,
    *,
    sock: socket.socket | None = None,
    keep_alive: bool = False,
) -> tuple[socket.socket, int, bytes, list[tuple[str, str]], bytes]:
    s = sock if sock is not None else _to_proxy(p)
    lines = [f"{method} {target} {version}"]
    lines.extend(f"{k}: {v}" for k, v in keep)
    if auth_header:
        lines.append(f"Proxy-Authorization: {auth_header}")
    if keep_alive:
        lines.append("Proxy-Connection: keep-alive")
        lines.append("Connection: keep-alive")
    else:
        lines.append("Proxy-Connection: close")
        lines.append("Connection: close")
    req_bytes = ("\r\n".join(lines) + "\r\n\r\n").encode("iso-8859-1") + body
    try:
        s.sendall(req_bytes)
        resp_head, resp_rest = _read_head(s, CONNECT_TIMEOUT)
    except (OSError, ConnectionError) as e:
        s.close()
        raise EgressError("proxy-connect", f"{p['host']}:{p['port']}: {e}") from None
    status_line, resp_headers = _parse_head(resp_head)
    m = re.match(r"HTTP/\d\.\d\s+(\d{3})", status_line)
    status = int(m.group(1)) if m else 0
    return s, status, resp_head, resp_headers, resp_rest


def _proxy_http_forward(
    conn_id: str,
    p: dict[str, Any],
    method: str,
    target: str,
    version: str,
    keep: list[tuple[str, str]],
    body: bytes,
) -> tuple[socket.socket, bytes, bytes]:
    """S2S-083: reenvío HTTP plano por proxy (`GET http://host:port/path HTTP/1.1`) con Basic/Digest/NTLMv2.
    Usado cuando el proxy prohíbe `CONNECT` a puertos distintos de 443 (p. ej. Squid con HTTP 403/405/501)."""
    password = es.proxy_password(conn_id) if p["auth"] != "none" else ""
    if p["auth"] == "ntlm":
        negotiate = ntlm.negotiate_message()
        sock, status, resp_head, resp_headers, resp_rest = _proxy_http_once(
            p, method, target, version, keep, body, "NTLM " + base64.b64encode(negotiate).decode(), keep_alive=True
        )
        if status != 407:
            return sock, resp_head, resp_rest
        token = next((m.group(1) for v in _get(resp_headers, "Proxy-Authenticate")
                      for m in [re.match(r"(?i)^\s*NTLM\s+([A-Za-z0-9+/=]+)\s*$", v)] if m), None)
        if token is None:
            sock.close()
            offered = _offered(resp_headers)
            if "NTLM" in offered:
                raise EgressError("proxy-auth", "el proxy no envió el desafío NTLM")
            raise EgressError("proxy-auth-method", offered)
        closing = any(v.lower() == "close" for v in _get(resp_headers, "Proxy-Connection") + _get(resp_headers, "Connection"))
        try:
            challenge = ntlm.Challenge(base64.b64decode(token))
            if closing:
                raise ConnectionError("el proxy cierra la conexión tras el desafío")
            _drain_body(sock, resp_headers, resp_rest)
        except (ValueError, ConnectionError, OSError) as e:
            sock.close()
            code = "proxy-ntlm-closed" if isinstance(e, (ConnectionError, OSError)) else "proxy-auth"
            raise EgressError(code, str(e)) from None
        auth = ntlm.authenticate_message(negotiate, challenge, p["user"], password)
        sock, status, resp_head, resp_headers, resp_rest = _proxy_http_once(
            p, method, target, version, keep, body, "NTLM " + base64.b64encode(auth).decode(), sock=sock, keep_alive=False
        )
        if status == 407:
            sock.close()
            raise EgressError("proxy-auth", "el proxy rechaza el usuario o la contraseña (NTLM)")
        return sock, resp_head, resp_rest

    first = _basic(p["user"], password) if p["auth"] == "basic" else None
    sock, status, resp_head, resp_headers, resp_rest = _proxy_http_once(
        p, method, target, version, keep, body, first, keep_alive=False
    )
    if status == 407 and p["auth"] == "digest":
        sock.close()
        challenge = _pick_digest(parse_challenges(_get(resp_headers, "Proxy-Authenticate")))
        if not challenge:
            raise EgressError("proxy-auth-method", _offered(resp_headers))
        sock, status, resp_head, resp_headers, resp_rest = _proxy_http_once(
            p, method, target, version, keep, body,
            digest_header(challenge, p["user"], password, method, target), keep_alive=False
        )
    if status == 407:
        sock.close()
        offered = _offered(resp_headers)
        if p["auth"] == "none":
            raise EgressError("proxy-auth-required", offered)
        if offered and _SCHEME_NAMES[p["auth"]] not in offered.split(", "):
            raise EgressError("proxy-auth-method", offered)
        raise EgressError("proxy-auth", "el proxy rechaza el usuario o la contraseña")
    return sock, resp_head, resp_rest


class _Handler(socketserver.BaseRequestHandler):
    def handle(self) -> None:  # noqa: C901 — flujo lineal de un proxy
        client: socket.socket = self.request
        if not _slots.acquire(timeout=5):
            _reply(client, "503 Service Unavailable")
            return
        try:
            try:
                head, rest = _read_head(client, HEADER_TIMEOUT)
            except (OSError, ConnectionError):
                return
            request_line, headers = _parse_head(head)
            conn_id = _conn_for((_get(headers, "Proxy-Authorization") or [""])[0])
            if not conn_id:
                _reply(client, "407 Proxy Authentication Required", {"Proxy-Authenticate": 'Basic realm="spec2ship"'})
                return
            parts = request_line.split(" ")
            if len(parts) != 3:
                _reply(client, "400 Bad Request")
                return
            method, target, version = parts
            if method.upper() == "CONNECT":
                self._connect(client, conn_id, target, rest)
            else:
                self._forward(client, conn_id, method, target, version, headers, rest)
        finally:
            _slots.release()

    @staticmethod
    def _split_target(target: str, default_port: int) -> tuple[str, int]:
        m = re.match(r"^\[([^\]]+)\](?::(\d+))?$", target) or re.match(r"^([^:]+)(?::(\d+))?$", target)
        if not m:
            raise ValueError(target)
        return m.group(1), int(m.group(2) or default_port)

    def _fail(self, client: socket.socket, conn_id: str, host: str, err: EgressError) -> None:
        _remember(conn_id, err, host)
        log.warning("Ruta de salida de %s hacia %s: %s %s", conn_id, host, err.code, err.detail)
        _reply(client, "502 Bad Gateway", {"X-S2S-Egress-Error": err.code, "Content-Type": "application/json"},
               '{"code": "%s"}' % err.code)

    def _connect(self, client: socket.socket, conn_id: str, target: str, rest: bytes) -> None:
        try:
            host, port = self._split_target(target, 443)
        except ValueError:
            _reply(client, "400 Bad Request")
            return
        try:
            upstream = dial(conn_id, host, port)
        except EgressError as e:
            self._fail(client, conn_id, host, e)
            return
        _last_error.pop(conn_id, None)
        with upstream:
            client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            if rest:
                upstream.sendall(rest)
            _relay(client, upstream)

    def _forward(self, client: socket.socket, conn_id: str, method: str, target: str, version: str,
                 headers: list[tuple[str, str]], rest: bytes) -> None:
        u = urllib.parse.urlsplit(target)
        if u.scheme != "http" or not u.hostname:
            _reply(client, "400 Bad Request")
            return
        host, port = u.hostname, u.port or 80
        route = es.get_egress(conn_id)
        keep = [(k, v) for k, v in headers if k.lower() not in ("proxy-authorization", "proxy-connection", "connection")]
        try:
            if route["mode"] == "proxy":
                try:
                    # Por el proxy de la conexión: primero CONNECT; si el proxy prohíbe CONNECT fuera de 443
                    # (403/405/501), reenvío HTTP estándar con la misma autenticación (S2S-083).
                    upstream = proxy_tunnel(conn_id, route["proxy"], host, port)
                except EgressError as e:
                    if e.code == "proxy-connect" and re.search(r"respondió (?:403|405|501)\b", e.detail):
                        body = _read_request_body(client, keep, rest)
                        upstream, resp_head, resp_rest = _proxy_http_forward(
                            conn_id, route["proxy"], method, target, version, keep, body
                        )
                        _last_error.pop(conn_id, None)
                        with upstream:
                            client.sendall(resp_head + b"\r\n\r\n" + resp_rest)
                            _relay(client, upstream)
                        return
                    raise
            else:
                upstream = dial(conn_id, host, port)
        except EgressError as e:
            self._fail(client, conn_id, host, e)
            return
        _last_error.pop(conn_id, None)
        path = urllib.parse.urlunsplit(("", "", u.path or "/", u.query, ""))
        out = f"{method} {path} {version}\r\n" + "".join(f"{k}: {v}\r\n" for k, v in keep) + "Connection: close\r\n\r\n"
        with upstream:
            upstream.sendall(out.encode("iso-8859-1") + rest)
            _relay(client, upstream)


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True


def start() -> int:
    """Arranca la pasarela (una vez por proceso) y devuelve su puerto en 127.0.0.1."""
    global _server
    with _lock:
        if _server is None:
            srv = _Server(("127.0.0.1", 0), _Handler)
            threading.Thread(target=srv.serve_forever, name="s2s-egress", daemon=True).start()
            _server = srv
            log.info("Pasarela de salida en 127.0.0.1:%s", srv.server_address[1])
        return int(_server.server_address[1])


def stop() -> None:
    global _server
    with _lock:
        srv, _server = _server, None
    if srv is not None:
        srv.shutdown()
        srv.server_close()


def proxy_url(conn_id: str) -> str:
    """URL de proxy para esa conexión (con su token). Solo para el entorno de un proceso o un ProxyHandler: nunca argv."""
    port = start()
    return f"http://{USER}:{token_for(conn_id)}@127.0.0.1:{port}"


def running_port() -> int | None:
    return int(_server.server_address[1]) if _server else None


def _reset_for_tests() -> None:
    stop()
    with _lock:
        _tokens.clear()
        _by_conn.clear()
    _last_error.clear()


__all__ = ["start", "stop", "proxy_url", "token_for", "dial", "proxy_tunnel", "last_error", "digest_header",
           "parse_challenges", "EgressError"]
