"""S2S-126: único punto de salida del backend hacia GitLab/GitHub, por la ruta de cada conexión.

- `open_url(conn_id, req, timeout)`: con la ruta «system» (o sin conexión) es `urllib.request.urlopen`, como siempre.
  Con otra ruta va por la pasarela local (egress_gateway) con el token de la conexión y sin los proxies del entorno.
- `git_env(conn_id, env)`: el entorno de un proceso git para que su tráfico HTTP(S) salga por la ruta de la conexión.
  El token va solo en el entorno de ese proceso (nunca en argv, que ve cualquier usuario con `ps`).

Cualquier fallo de la ruta es `EgressRouteError`, con un mensaje que nombra la conexión y la ruta: nunca se intenta
otra salida.
"""
from __future__ import annotations

import base64
import http.cookiejar
import re
import ssl
import sys
import urllib.error
import urllib.request
from typing import Any

from app.modules.integrations import egress_gateway as gw
from app.modules.integrations import egress_store as es
from app.modules.integrations import tls_trust

# Motivo tras «Conexión «X», salida por <ruta>: …» (la ruta ya va en el prefijo; frases fijas, traducidas en errors_i18n)
MESSAGES = {
    "interface-missing": "esa red no está en este equipo (¿VPN desconectada?)",
    "interface-down": "esa red está desactivada",
    "interface-no-ip": "esa red no tiene dirección IP",
    "interface-family": "el servidor no tiene direcciones alcanzables por esa red",
    "interface-route": "el sistema no deja salir por esa red hacia ese servidor",
    "dns": "no se pudo resolver el servidor",
    # S2S-134: el nombre se pregunta al DNS de la red elegida, por esa red
    "dns-name": "esa red no conoce el servidor: su DNS no lo encuentra",
    "dns-blocked": "la VPN bloquea las consultas DNS fuera de su túnel: indica la IP del servidor en esta conexión",
    "dns-timeout": "el DNS de esa red no responde",
    "interface-no-route": "una VPN se lleva todo el tráfico y esa red no tiene ruta propia para salir de su subred",
    "connect": "no se pudo conectar con el servidor",
    "proxy-unreachable": "el proxy no responde",
    "proxy-auth-required": "el proxy pide usuario y contraseña",
    "proxy-auth-method": "el proxy pide otro método de autenticación",
    "proxy-auth": "el proxy rechaza el usuario o la contraseña",
    "proxy-ntlm-closed": "el proxy cortó la conexión durante la autenticación NTLM",
    "proxy-connect": "el proxy no abrió la conexión con el servidor",
    "gateway": "la pasarela de salida no respondió",
    "ssh-client": "el cliente SSH configurado no admite ProxyCommand (usa OpenSSH, no plink ni GIT_SSH)",
}


class EgressRouteError(OSError):
    """La ruta de salida de una conexión falló. `code` estable; `message` legible, sin secretos."""

    def __init__(self, conn_id: str, code: str, detail: str = "") -> None:
        self.conn_id, self.code, self.detail = conn_id, code, detail
        name = es.display_name(conn_id)
        reason = MESSAGES.get(code, MESSAGES["gateway"])
        if code in ("proxy-auth-method", "proxy-auth-required") and detail:  # detalle: los métodos que ofrece
            reason += f" (ofrece: {detail})"
        elif code == "proxy-connect" and detail:
            reason = connect_refused_reason(detail)
        elif code in ("dns-name", "dns-timeout", "dns-blocked") and detail:   # el nombre y el DNS de la red al que se preguntó
            reason += f" ({detail})"
        self.message = f"Conexión «{name}», salida por {route_label(conn_id)}: {reason}"
        super().__init__(self.message)


def connect_refused_reason(detail: str) -> str:
    """Por qué el proxy no abrió el túnel, con su respuesta y qué hacer: sin esto «Probar ruta» no distingue un destino
    prohibido de uno que el proxy no alcanza (p. ej. un servidor que solo existe en otra red)."""
    m = re.search(r"respondió (\d{3})", detail)
    if not m:
        return f"{MESSAGES['proxy-connect']} ({detail})"
    status = m.group(1)
    squid = (re.search(r"\((ERR_[A-Z_]+)\)", detail) or [None, ""])[1]
    tag = f"{status}, {squid}" if squid else status
    if squid == "ERR_ACCESS_DENIED" or (status == "403" and not squid):
        return (f"el proxy no permite conectar con ese servidor (respondió {tag}): pide que lo autoricen en el proxy "
                "o usa otra ruta para esta conexión")
    if squid == "ERR_DNS_FAIL":
        return (f"el proxy no encuentra ese servidor (respondió {tag}): su nombre no se resuelve desde el proxy; puede "
                "que solo exista en otra red")
    if status in ("502", "503", "504") or squid in ("ERR_CONNECT_FAIL", "ERR_READ_TIMEOUT", "ERR_CONNECT_TIMEOUT"):
        return f"el proxy no llega a ese servidor (respondió {tag}): puede que solo sea accesible desde otra red"
    return f"{MESSAGES['proxy-connect']} (respondió {tag})"


def route_label(conn_id: str) -> str:
    r = es.get_egress(conn_id)
    if r["mode"] == "interface":
        return f"la red {r['interface']}"
    if r["mode"] == "proxy":
        p = r["proxy"]
        via = f" (por la red {p['via_interface']})" if p.get("via_interface") else ""
        return f"el proxy {p['host']}:{p['port']}{via}"
    return "el sistema"


def uses_gateway(conn_id: str | None) -> bool:
    return bool(conn_id) and es.get_egress(conn_id)["mode"] != "system"


class _ToGateway(urllib.request.BaseHandler):
    """Envía cada petición a la pasarela con el token de la conexión (sin excepciones por no_proxy ni del sistema)."""

    handler_order = 100

    def __init__(self, conn_id: str) -> None:
        self.port = gw.start()
        self.auth = "Basic " + base64.b64encode(f"{gw.USER}:{gw.token_for(conn_id)}".encode()).decode()

    def _apply(self, req: urllib.request.Request) -> urllib.request.Request:
        if not req.has_proxy():
            # Host del servidor ANTES de desviar a la pasarela: este paso va antes que el de urllib que pone Host y,
            # con el proxy ya puesto, urllib ponía el de la pasarela (127.0.0.1:<puerto>). Un nginx que cierra las
            # peticiones a hosts desconocidos (444) cortaba la conexión sin responder (prueba real, S2S-126).
            if not req.has_header("Host"):
                req.add_unredirected_header("Host", req.host)
            req.add_header("Proxy-Authorization", self.auth)
            req.set_proxy(f"127.0.0.1:{self.port}", req.type)
        return req

    http_request = _apply
    https_request = _apply


def _translate(conn_id: str, err: BaseException) -> EgressRouteError | None:
    """Un fallo de la pasarela (502 con su código, túnel rechazado) → EgressRouteError con el motivo."""
    text = str(getattr(err, "reason", "") or err)
    code = ""
    if isinstance(err, urllib.error.HTTPError):
        code = err.headers.get("X-S2S-Egress-Error", "") if err.headers else ""
    if not code and ("Tunnel connection failed" in text or "502" in text):
        code = (gw.last_error(conn_id) or {}).get("code", "gateway")
    if not code:
        return None
    detail = (gw.last_error(conn_id) or {}).get("detail", "")
    return EgressRouteError(conn_id, code, detail)


def open_url(conn_id: str | None, req: urllib.request.Request | str, timeout: float = 10,
             context: ssl.SSLContext | None = None,
             cookie_jar: http.cookiejar.CookieJar | None = None) -> Any:
    """`urlopen` por la ruta de la conexión. Verifica con los certificados del sistema más el de confianza de la
    conexión (S2S-128), salvo que se pase otro contexto. Si se pasa `cookie_jar`, conserva cookies entre redirecciones."""
    if context is None and conn_id:
        context = tls_trust.context_for(conn_id)
    if not uses_gateway(conn_id):
        if cookie_jar is not None:
            handlers: list[urllib.request.BaseHandler] = [urllib.request.HTTPCookieProcessor(cookie_jar)]
            if context is not None:
                handlers.append(urllib.request.HTTPSHandler(context=context))
            return urllib.request.build_opener(*handlers).open(req, timeout=timeout)
        if context is not None:
            return urllib.request.urlopen(req, timeout=timeout, context=context)
        return urllib.request.urlopen(req, timeout=timeout)
    assert conn_id
    handlers = [urllib.request.ProxyHandler({}), _ToGateway(conn_id)]
    if cookie_jar is not None:
        handlers.insert(0, urllib.request.HTTPCookieProcessor(cookie_jar))
    if context is not None:
        handlers.append(urllib.request.HTTPSHandler(context=context))
    try:
        return urllib.request.build_opener(*handlers).open(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        mapped = _translate(conn_id, e)
        if mapped:
            raise mapped from None
        raise
    except (urllib.error.URLError, OSError) as e:
        mapped = _translate(conn_id, e)
        if mapped:
            raise mapped from None
        raise


def _git_param(entry: str) -> str:
    # git solo admite entradas entre comillas simples en GIT_CONFIG_PARAMETERS (shlex.quote no siempre las pone)
    return "'" + entry.replace("'", "'\\''") + "'"


def git_env(conn_id: str | None, env: dict[str, str]) -> dict[str, str]:
    """Entorno de un git para que salga por la ruta de la conexión y confíe en su certificado (S2S-128). Con «system» y
    sin certificado de confianza, el mismo entorno."""
    out = dict(env)
    params: list[str] = []
    if uses_gateway(conn_id):
        assert conn_id
        url = gw.proxy_url(conn_id)
        for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
            out[k] = url
        for k in ("no_proxy", "NO_PROXY", "all_proxy", "ALL_PROXY"):
            out.pop(k, None)
        # http.proxy del usuario (~/.gitconfig) mandaría sobre el entorno: se fija para este proceso, también por entorno
        params.append(f"http.proxy={url}")
    bundle = tls_trust.git_ca_bundle(conn_id)
    if bundle is not None:
        # sslCAInfo sustituye los certificados de git: el archivo lleva los raíz del sistema más el de confianza.
        # En Windows git usa schannel por defecto, que ignora sslCAInfo: se pide OpenSSL para esta orden.
        if sys.platform == "win32":
            params.append("http.sslBackend=openssl")
        params.append(f"http.sslCAInfo={bundle}")
    if params:
        prev = out.get("GIT_CONFIG_PARAMETERS", "").strip()
        out["GIT_CONFIG_PARAMETERS"] = " ".join([prev, *map(_git_param, params)]).strip()
    return out


def last_failure(conn_id: str | None) -> EgressRouteError | None:
    """Tras un git que falló: el último fallo de la ruta de esa conexión, si lo hubo."""
    if not conn_id:
        return None
    e = gw.last_error(conn_id)
    return EgressRouteError(conn_id, e["code"], e.get("detail", "")) if e else None
