"""Integraciones (GitLab, GitHub, Basecamp; Jira próximamente): estado, credenciales, prueba de conexión y baja.

Los tokens y credenciales se guardan con services.secrets (llavero del sistema) y nunca se devuelven.
"""
import base64
import binascii
import http.client
import json
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.core import settings
from app.core.events import publish
from .repository import session
from app.modules.integrations import git_connections as gc
from app.modules.integrations import egress
from app.modules.integrations import egress_gateway as gw
from app.modules.integrations import net_interfaces as ni
from app.modules.integrations import providers as pv
from app.modules.integrations import tls_trust
from app.modules.integrations import token_scopes as ts
from app.core import secrets
from app.shared.errors_i18n import localize


CATALOG = {
    "gitlab": {"name": "GitLab", "desc": "Ramas, merge requests y pipelines", "url_key": "gitlab_url",
               "secrets": {"token": "gitlab_token"}, "url_example": "https://gitlab.com",
               "capabilities": ["git", "issues", "publish"]},
    "github": {"name": "GitHub", "desc": "Ramas, pull requests y GitHub Actions", "url_key": "github_url",
               "secrets": {"token": "github_token"}, "url_example": "https://api.github.com",
               "capabilities": ["git", "issues", "publish"]},
    "basecamp": {"name": "Basecamp", "desc": "Publicación del reporte mensual como to-dos",
                 "secrets": {"client_id": "basecamp_client_id", "client_secret": "basecamp_client_secret",
                             "refresh_token": "basecamp_refresh_token"},
                 "capabilities": ["publish"]},
    **pv.PROVIDER_SPECS,
}
_last_test: dict[str, dict] = {}
UA = "Spec2Ship Project Assistant (local)"


def basecamp_credentials() -> dict[str, str]:
    """client_id, client_secret y refresh_token del almacén seguro de Spec2Ship."""
    return {k: secrets.get(v) for k, v in CATALOG["basecamp"]["secrets"].items()}


def _is_git(iid: str) -> bool:
    return gc.get(iid) is not None


def _configured(iid: str) -> bool:
    if _is_git(iid):
        return gc.configured(gc.get(iid))
    c = CATALOG[iid]
    if c.get("soon"):
        return False
    if iid == "basecamp":
        creds = basecamp_credentials()
        return all(creds.values()) and bool(settings.load().get("basecamp", {}).get("account_id"))
    if iid in pv.PROVIDER_SPECS:
        return pv.is_configured(iid)
    return all(secrets.get(v) for v in c["secrets"].values()) and bool(settings.load().get(c["url_key"]))


def _projects_by_connection() -> dict[str, list[dict]]:
    """Qué proyectos usa cada conexión git (elegida a mano o automática por el remoto)."""
    from app.modules.integrations.repo_service import _remotes  # import tardío: repo importa este módulo
    from pathlib import Path
    out: dict[str, list[dict]] = {}
    with session() as conn:
        projects = [dict(r) for r in conn.execute("SELECT id, name, path, repo_connection FROM projects ORDER BY name")]
    for p in projects:
        if not (Path(p["path"]) / ".git").exists():
            continue
        c, _ = gc.resolve(p["repo_connection"], _remotes(p["path"]))
        if c:
            out.setdefault(c["id"], []).append({"id": p["id"], "name": p["name"], "auto": not p["repo_connection"]})
    return out


GIT_OPT_DEFAULTS = {
    "default_branch": "",
    "auto_link_commits": True,
    "publish_issues": False,
    "default_repo": "",
}


def _public_git(conn: dict, used: dict | None = None) -> dict:
    meta, cat = gc.PROVIDERS[conn["provider"]], CATALOG[conn["provider"]]
    configured, last = gc.configured(conn), _last_test.get(conn["id"])
    where = secrets.where(conn["token_key"])
    opts = {**GIT_OPT_DEFAULTS, **((settings.load().get("git_options") or {}).get(conn["id"]) or {})}
    return {"id": conn["id"], "provider": conn["provider"], "name": conn["name"], "desc": cat["desc"],
            "primary": conn["primary"], "url": conn["url"], "host": conn["host"], "url_example": meta["url_example"],
            "status": "off" if not configured else ("error" if last and not last["ok"] else "ok"),
            "configured": configured, "fields": ["name", "url", "token"], "store": secrets.store(), "last_test": last,
            "capabilities": list(cat.get("capabilities", ["git"])),
            "options": opts,
            "egress": gc.egress_public(conn["id"]), "egress_label": egress.route_label(conn["id"]),
            "tls_trusted": tls_trust.trusted_public(conn["id"]),
            "keys": [{"field": "token", "key": conn["token_key"], "where": where,
                      "entry": f"{secrets.SERVICE} › {conn['token_key']}" if where == "keyring" else None}],
            "projects": (used or {}).get(conn["id"], [])}


def _public(iid: str, used: dict | None = None) -> dict:
    if _is_git(iid):
        return _public_git(gc.get(iid), used)
    c, cfg = CATALOG[iid], settings.load()
    configured = _configured(iid)
    last = _last_test.get(iid)
    status = "soon" if c.get("soon") else ("off" if not configured else ("error" if last and not last["ok"] else "ok"))
    out = {"id": iid, "provider": iid, "name": c["name"], "desc": c["desc"], "status": status, "configured": configured,
           "fields": list(c.get("fields", [])), "capabilities": list(c.get("capabilities", [])),
           "store": secrets.store(), "last_test": last}
    if c.get("url_key"):
        out["url"] = cfg.get(c["url_key"], "")
        out["url_example"] = c["url_example"]
        out["fields"] = ["url", "token"]
    elif iid in pv.PROVIDER_SPECS:
        pcfg = cfg.get(iid) or {}
        if "url" in c.get("fields", []):
            out["url"] = pcfg.get("url", "")
            out["url_example"] = c.get("url_example", "")
        if "email" in c.get("fields", []):
            out["email"] = pcfg.get("email", "")
        if "project_key" in c.get("fields", []):
            out["project_key"] = pcfg.get("project_key", "")
        if "team_id" in c.get("fields", []):
            out["team_id"] = pcfg.get("team_id", "")
    # Qué claves hay guardadas y dónde (nunca el valor): entrada del llavero = servicio «ai-orchestrator», cuenta = clave.
    out["keys"] = [{"field": f, "key": k, "where": secrets.where(k),
                    "entry": f"{secrets.SERVICE} › {k}" if secrets.where(k) == "keyring" else None}
                   for f, k in c.get("secrets", {}).items()]
    if iid == "basecamp":
        out["account_id"] = cfg.get("basecamp", {}).get("account_id")
        out["fields"] = ["account_id", "client_id", "client_secret", "refresh_token"]
    return out


def list_integrations():
    """Integraciones del catálogo; tras GitLab y GitHub, sus conexiones adicionales."""
    used = _projects_by_connection()
    items = []
    for iid in CATALOG:
        if iid in gc.PROVIDERS:
            items += [_public_git(c, used) for c in gc.all_connections() if c["provider"] == iid]
        else:
            items.append(_public(iid))
    return {"integrations": items, "store": secrets.store()}


class IntegrationIn(BaseModel):
    name: Optional[str] = Field(None, max_length=80)
    url: Optional[str] = Field(None, max_length=300)
    token: Optional[str] = Field(None, max_length=500)
    email: Optional[str] = Field(None, max_length=200)
    project_key: Optional[str] = Field(None, max_length=40)
    team_id: Optional[str] = Field(None, max_length=80)
    account_id: Optional[int] = None
    client_id: Optional[str] = Field(None, max_length=300)
    client_secret: Optional[str] = Field(None, max_length=300)
    refresh_token: Optional[str] = Field(None, max_length=1000)
    options: Optional[dict] = None
    egress: Optional[dict] = None  # S2S-126: ruta de salida (solo GitLab/GitHub)
    proxy_password: Optional[str] = Field(None, max_length=500)  # vacía = conservar la guardada


def _get(iid: str) -> dict:
    if _is_git(iid):
        return CATALOG[gc.get(iid)["provider"]]
    if iid not in CATALOG:
        raise HTTPException(404, f"Integración '{iid}' no existe")
    if CATALOG[iid].get("soon"):
        raise HTTPException(409, f"{CATALOG[iid]['name']} estará disponible próximamente")
    return CATALOG[iid]


def _known_interfaces(conn_id: str | None) -> set[str]:
    """Redes del equipo, más las que la conexión ya tenía guardadas (p. ej. la VPN, desconectada ahora): así se puede
    editar el resto de la conexión sin la VPN conectada."""
    known = {i.id for i in ni.list_interfaces()}
    if conn_id:
        r = gc.egress(conn_id)
        known |= {r.get("interface", ""), (r.get("proxy") or {}).get("via_interface", "")} - {""}
    return known


def _check_egress(conn_id: str | None, route: dict, password: str | None) -> set[str]:
    """Valida la ruta antes de cambiar nada. Error por campo (422) con el formato de FastAPI más `field`."""
    known = _known_interfaces(conn_id)
    try:
        gc.validate_egress(conn_id or "", route, password, known)
    except gc.EgressInvalid as e:
        raise HTTPException(422, [{"loc": ["body", "egress", *e.field.split(".")], "field": e.field,
                                   "msg": str(e), "type": "value_error"}]) from None
    return known


def save_integration(iid: str, body: IntegrationIn):
    c = _get(iid)
    data = body.model_dump(exclude_none=True)
    if _is_git(iid):
        if "url" in data and not data["url"].startswith("https://"):
            raise HTTPException(400, "La dirección debe empezar por https://")
        route = password = known = None
        if "egress" in data or data.get("proxy_password"):
            route, password = data.get("egress") or gc.egress(iid), data.get("proxy_password") or None
            known = _check_egress(iid, route, password)
        conn = gc.update(iid, url=data.get("url"), name=data.get("name"))
        if route is not None:
            gc.set_egress(iid, route, password, known)
        if "token" in data:
            secrets.put(conn["token_key"], data["token"])
        if "options" in data and isinstance(data["options"], dict):
            all_opts = dict(settings.load().get("git_options") or {})
            clean_opts = {
                **GIT_OPT_DEFAULTS,
                **(all_opts.get(iid) or {}),
                **{k: v for k, v in data["options"].items() if k in GIT_OPT_DEFAULTS},
            }
            all_opts[iid] = clean_opts
            settings.update({"git_options": all_opts})
        _last_test.pop(iid, None)
        publish("integration.updated", {"id": iid})
        return _public(iid)
    if iid in pv.PROVIDER_SPECS:
        pcfg = dict(settings.load().get(iid) or {})
        if "url" in data:
            if not data["url"].startswith("https://"):
                raise HTTPException(400, "La dirección debe empezar por https://")
            pcfg["url"] = data["url"].rstrip("/")
        for k in ("email", "project_key", "team_id"):
            if k in data:
                pcfg[k] = data[k].strip()
        settings.update({iid: pcfg})
    elif "url" in data:
        if not data["url"].startswith("https://"):
            raise HTTPException(400, "La dirección debe empezar por https://")
        settings.update({c["url_key"]: data["url"].rstrip("/")})
    if iid == "basecamp" and "account_id" in data:
        settings.update({"basecamp": {**settings.load().get("basecamp", {}), "account_id": data["account_id"]}})
    for field, key in c.get("secrets", {}).items():
        if field in data:
            secrets.put(key, data[field])
    _last_test.pop(iid, None)
    publish("integration.updated", {"id": iid})
    return _public(iid)


class ConnectionIn(BaseModel):
    provider: str = Field(..., pattern="^(gitlab|github)$")
    name: str = Field(..., min_length=1, max_length=80)
    url: str = Field(..., max_length=300)
    token: str = Field("", max_length=500)
    egress: Optional[dict] = None
    proxy_password: Optional[str] = Field(None, max_length=500)


def add_connection(body: ConnectionIn):
    """Otra conexión de GitLab o GitHub (otro servidor u otra cuenta en el mismo servidor)."""
    if not body.url.startswith("https://"):
        raise HTTPException(400, "La dirección debe empezar por https://")
    password = body.proxy_password or None
    known = _check_egress(None, body.egress, password) if body.egress else None
    conn = gc.create(body.provider, body.name, body.url)
    if body.token:
        secrets.put(conn["token_key"], body.token)
    if body.egress:
        gc.set_egress(conn["id"], body.egress, password, known)
    publish("integration.updated", {"id": conn["id"], "created": True})
    return _public(conn["id"])


def remove_integration(iid: str):
    c = _get(iid)
    if _is_git(iid):
        extra = gc.is_extra(iid)
        gc.remove(iid)
        released = []
        if extra:  # los proyectos que la tenían elegida vuelven a la conexión automática
            with session() as conn:
                released = [r["id"] for r in conn.execute("SELECT id FROM projects WHERE repo_connection=?", (iid,))]
                conn.execute("UPDATE projects SET repo_connection='' WHERE repo_connection=?", (iid,))
        _last_test.pop(iid, None)
        publish("integration.updated", {"id": iid, "removed": True})
        return {**({} if extra else _public(iid)), "id": iid, "removed": True, "deleted": extra,
                "projects_released": released, "note": "Las claves se borraron de este equipo."}
    for key in c.get("secrets", {}).values():
        secrets.put(key, "")
    _last_test.pop(iid, None)
    publish("integration.updated", {"id": iid, "removed": True})
    return {**_public(iid), "note": "Las claves se borraron de este equipo."}


HTTP_TIMEOUT = 8


def _http(url: str, headers: dict, data: bytes | None = None, conn_id: str | None = None):
    """GET/POST JSON. Con `conn_id` (GitLab/GitHub) sale por la ruta de esa conexión (S2S-126)."""
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, **headers})
    with egress.open_url(conn_id, req, timeout=HTTP_TIMEOUT) as r:
        return json.loads(r.read().decode() or "null")


def net_reason(err: BaseException, host: str = "") -> str:
    """Motivo concreto de un fallo de red (S2S-126): «No se pudo conectar» a secas no distingue un servidor que no
    completa el TLS (VPN, cortafuegos) de un certificado que no se acepta (proxy que inspecciona HTTPS). Vacío si no
    se reconoce."""
    e = err.reason if isinstance(err, urllib.error.URLError) and isinstance(err.reason, BaseException) else err
    text = str(e)
    if isinstance(e, ssl.SSLCertVerificationError):
        return ("su certificado no es válido ({}). Si la ruta pasa por un proxy que inspecciona HTTPS, instala su "
                "certificado raíz en el sistema o confía en él en esta conexión (Probar ruta)"
                ).format(e.verify_message or e.reason or "?")
    if isinstance(e, (TimeoutError, socket.timeout)) or "timed out" in text:
        if "handshake" in text:
            return (f"la conexión se abrió, pero el servidor no completó el saludo TLS en {HTTP_TIMEOUT} s (suele "
                    "ser la red de destino: VPN o cortafuegos)")
        return f"no respondió en {HTTP_TIMEOUT} s"
    if isinstance(e, ssl.SSLError):
        return f"falló el TLS ({e.reason or text})"
    if isinstance(e, (ConnectionResetError, http.client.RemoteDisconnected, ConnectionAbortedError)):
        return "el servidor o el proxy cortaron la conexión"
    if isinstance(e, ConnectionRefusedError):
        return "rechazó la conexión"
    if isinstance(e, socket.gaierror):
        return f"no se encuentra el nombre {host}" if host else "no se encuentra el nombre del servidor"
    return ""


def _http_full(url: str, headers: dict, conn_id: str | None = None) -> tuple[object, object]:
    """Como `_http`, también con las cabeceras de la respuesta (permisos del token de GitHub)."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, **headers})
    with egress.open_url(conn_id, req, timeout=HTTP_TIMEOUT) as r:
        return json.loads(r.read().decode() or "null"), r.headers


def _gitlab_version(conn: dict, hdr: dict) -> str:
    try:
        return str((_http(f"{conn['url']}/api/v4/version", hdr, conn_id=conn["id"]) or {}).get("version") or "")
    except (urllib.error.URLError, egress.EgressRouteError, TimeoutError, OSError, ValueError):
        return ""


def _token_check(conn: dict, hdr: dict, gh_headers=None) -> dict | None:
    """S2S-128: permisos del token aunque la prueba pase, para avisar antes de que falle una consulta. None si tiene
    los necesarios o no se puede saber (GitLab antiguo, token de una app de GitHub…)."""
    if conn["provider"] == "gitlab":
        try:
            me = _http(f"{conn['url']}/api/v4/personal_access_tokens/self", hdr, conn_id=conn["id"]) or {}
        except (urllib.error.URLError, egress.EgressRouteError, TimeoutError, OSError, ValueError):
            return None
        scopes = [str(x) for x in me.get("scopes") or []]
        if not scopes or not ts.gitlab_missing(scopes):
            return None
        return {"missing": "read_api", "has": scopes, "create_url": ts.gitlab_token_url(conn["url"], _gitlab_version(conn, hdr)),
                "warning": "Al token le falta el permiso «read_api»: no podrá leer merge requests ni pipelines"}
    scopes = ts.github_scopes(gh_headers)
    if scopes is None or ts.GITHUB_CLASSIC in scopes:
        return None
    return {"missing": ts.GITHUB_CLASSIC, "has": scopes, "create_url": ts.github_token_url(conn["url"]),
            "warning": "El token no tiene el permiso «repo»: solo verá repositorios públicos"}


def _test(iid: str) -> tuple[bool, str]:
    ok, detail, _token = _test_full(iid)
    return ok, detail


def _test_full(iid: str) -> tuple[bool, str, dict | None]:
    """(ok, detalle, permisos del token que faltan o None)."""
    cfg = settings.load()
    conn = gc.get(iid)
    try:
        if conn and conn["provider"] == "gitlab":
            hdr = {"PRIVATE-TOKEN": gc.token(conn)}
            me = _http(f"{conn['url']}/api/v4/user", hdr, conn_id=conn["id"])
            return True, f"Conectado como {me.get('username')}", _token_check(conn, hdr)
        if conn and conn["provider"] == "github":
            me, headers = _http_full(f"{conn['url']}/user", {"Authorization": f"Bearer {gc.token(conn)}",
                                                             "Accept": "application/vnd.github+json"}, conn_id=conn["id"])
            return True, f"Conectado como {me.get('login')}", _token_check(conn, {}, headers)
        if iid == "basecamp":
            creds = basecamp_credentials()
            tok = _http("https://launchpad.37signals.com/authorization/token", {}, urllib.parse.urlencode({
                "type": "refresh", "refresh_token": creds["refresh_token"], "client_id": creds["client_id"],
                "client_secret": creds["client_secret"]}).encode())["access_token"]
            ua = cfg.get("basecamp", {}).get("user_agent") or UA
            me = _http(f"https://3.basecampapi.com/{cfg['basecamp']['account_id']}/my/profile.json",
                       {"Authorization": f"Bearer {tok}", "User-Agent": ua})
            return True, f"Conectado como {me.get('name')}", None
        if iid in pv.PROVIDER_SPECS:
            ok, detail = pv.test_provider(iid)
            return ok, detail, None
    except egress.EgressRouteError as e:  # la ruta de salida de la conexión, no la clave (S2S-126)
        return False, e.message, None
    except urllib.error.HTTPError as e:
        required = ts.required_from_error(conn, e) if conn else []
        if required:  # S2S-128: qué permiso falta y dónde crear un token con él
            need = ts.recommend(required)
            return False, f"La clave no tiene permiso suficiente: le falta «{need}»", {
                "missing": need, "required": required, "create_url": ts.token_url(conn)}
        return False, {401: "La clave no es válida o caducó", 403: "La clave no tiene permiso suficiente",
                       404: "No se encontró la cuenta o la dirección"}.get(e.code, f"El servicio respondió {e.code}"), None
    except (urllib.error.URLError, TimeoutError, OSError, KeyError, ValueError) as e:
        name = conn["name"] if conn else CATALOG[iid]["name"]
        reason = net_reason(e, conn["host"] if conn else "")
        if reason:
            return False, f"No se pudo conectar con {name}: {reason}", None
        return False, f"No se pudo conectar con {name}. Revisa la dirección o tu conexión.", None
    return False, "Integración desconocida", None


def test_integration(iid: str):
    _get(iid)
    if not _configured(iid):
        raise HTTPException(400, "Falta configurar la dirección o las claves")
    ok, detail, token = _test_full(iid)
    _last_test[iid] = {"ok": ok, "detail": detail, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                       **({"token": token} if token else {})}
    publish("integration.tested", {"id": iid, "ok": ok})
    return _public(iid)


def list_network_interfaces():
    """Redes del equipo para elegir la salida de una conexión (S2S-126)."""
    return {"interfaces": [i.as_dict() for i in ni.list_interfaces()], "platform": sys.platform}


class RouteAllowIn(BaseModel):
    interface: str = Field(min_length=1, max_length=16)


ROUTE_ONLY_PANEL = "Cambiar las rutas del sistema solo se puede desde un navegador emparejado con el panel"


def network_routes():
    """S2S-134: estado del servicio de rutas propias por red (macOS)."""
    from app.modules.integrations import egress_routes
    return egress_routes.status()


def allow_network_route(body: RouteAllowIn, request: Request):
    """S2S-134: permitir (con la contraseña de administrador) salir por una red aunque una VPN se lleve el tráfico."""
    from app.modules.integrations import egress_routes
    _only_paired_panel(request, ROUTE_ONLY_PANEL)
    try:
        return egress_routes.allow(body.interface)
    except ValueError as e:
        raise HTTPException(400, str(e))


def remove_network_routes(request: Request):
    from app.modules.integrations import egress_routes
    _only_paired_panel(request, ROUTE_ONLY_PANEL)
    try:
        return egress_routes.remove()
    except ValueError as e:
        raise HTTPException(400, str(e))


def _route_fix(route: dict) -> dict | None:
    """S2S-134: qué ofrecer cuando la red elegida no tiene camino fuera de su subred (VPN de túnel completo)."""
    from app.modules.integrations import egress_routes
    iface = route.get("interface") if route["mode"] == "interface" else (route.get("proxy") or {}).get("via_interface")
    if not iface:
        return None
    st = egress_routes.status()
    return {"kind": "route", "interface": iface, "supported": st["supported"], "installed": st["installed"],
            "allowed": iface in st["allowed"], "active": iface in st["active"]}


def test_egress(iid: str, request: Request):
    """Prueba la ruta guardada de una conexión: abre una conexión con su servidor por esa ruta (interfaz e IP local,
    latencia, proxy y su autenticación) y, si hay token, llama a la API por la misma ruta."""
    conn = gc.get(iid)
    if conn is None:
        raise HTTPException(404, f"No existe la conexión «{iid}»: créala en Ajustes › Integraciones")
    u = urllib.parse.urlsplit(conn["url"])
    host, port = u.hostname or conn["host"], u.port or 443
    route = gc.egress(iid)
    out = {"id": iid, "mode": route["mode"], "route": localize(egress.route_label(iid), request.headers),
           "host": host, "port": port,
           "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    t0 = time.monotonic()
    try:
        sock, info = gw.dial_info(iid, host, port)
    except (ni.EgressError, OSError) as e:
        code = e.code if isinstance(e, ni.EgressError) else "connect"
        err = egress.EgressRouteError(iid, code, getattr(e, "detail", ""))
        _last_test[iid] = {"ok": False, "detail": err.message, "at": out["at"]}  # la tarjeta pasa a «Con error»
        publish("integration.tested", {"id": iid, "ok": False})
        fix = _route_fix(route) if code == "interface-no-route" else None
        if code == "dns-blocked" and route["mode"] == "interface":  # S2S-135: la VPN bloquea el DNS fuera del túnel
            fix = {"kind": "server-ip", "interface": route["interface"]}
        return {**out, "ok": False, "stage": "route", "code": code, "error": localize(err.message, request.headers),
                **({"fix": fix} if fix else {})}
    out.update(latency_ms=round((time.monotonic() - t0) * 1000), local_ip=info.get("local_ip", ""),
               remote_ip=info.get("remote_ip", ""), interface=info.get("interface", ""),
               interface_label=info.get("label", ""), dns=info.get("dns") or [],
               **({"server_ip": info["server_ip"]} if info.get("server_ip") else {}))
    if route["mode"] == "proxy":
        out["proxy_auth"] = route["proxy"]["auth"]
    if u.scheme != "https":
        sock.close()
    else:  # S2S-128: el saludo TLS, sobre la misma conexión, con los certificados del sistema y el de confianza
        status, reason = tls_trust.check(iid, host, port, sock=sock)
        out["tls"] = _tls_report(iid, host, port, status, reason)
        if status == "untrusted":  # la API fallaría igual: se muestra el certificado para decidir si confiar
            msg = f"Conexión «{conn['name']}»: el servidor presenta un certificado que no es de confianza ({reason})"
            _last_test[iid] = {"ok": False, "detail": msg, "at": out["at"]}
            publish("integration.tested", {"id": iid, "ok": False})
            return {**out, "ok": False, "stage": "tls", "code": "tls-untrusted",
                    "error": localize(msg, request.headers)}
    if not gc.configured(conn):
        return {**out, "ok": True, "stage": "route", "api": None}
    ok, detail, token = _test_full(iid)
    _last_test[iid] = {"ok": ok, "detail": detail, "at": out["at"], **({"token": token} if token else {})}
    publish("integration.tested", {"id": iid, "ok": ok})
    return {**out, "ok": ok, "stage": "api", "api": {"ok": ok, "detail": localize(detail, request.headers),
                                                     "token": _localized_token(token, request)}}


def _localized_token(token: dict | None, request: Request) -> dict | None:
    return {**token, "warning": localize(token["warning"], request.headers)} if token and token.get("warning") else token


# ── S2S-128: certificado de confianza de una conexión ─────────────────────────────────────────────────────────

class TlsTrustIn(BaseModel):
    sha256: str = Field(min_length=32, max_length=200)  # huella que el usuario vio: se confía solo si sigue siendo esa


class TlsImportIn(BaseModel):
    data: str = Field(min_length=1, max_length=400_000)  # archivo .pem/.crt/.cer: texto PEM o DER en base64


def _tls_report(iid: str, host: str, port: int, status: str, reason: str) -> dict:
    """Estado TLS de «Probar ruta»: si se acepta el certificado, en cuál se confía y, si no se acepta, la cadena que
    presenta el servidor y el certificado que se propone (sin PEM: solo lo que el usuario revisa)."""
    out: dict = {"ok": status == "ok", "status": status, "reason": reason, "trusted": tls_trust.trusted_public(iid)}
    if status == "untrusted":
        try:
            chain = tls_trust.peer_chain(iid, host, port)
        except (ni.EgressError, OSError, ssl.SSLError):
            chain = []
        out["chain"] = [tls_trust.cert_info(d) for d in chain]
        top = tls_trust.proposed(chain)
        out["proposed"] = tls_trust.cert_info(top) if top else None
    return out


def _only_paired_panel(request: Request,
                       what: str = "Confiar en un certificado solo se puede desde un navegador emparejado con el panel"
                       ) -> None:
    """Confiar en un certificado cambia a quién se envía el token, y una ruta propia toca el sistema: solo desde un
    navegador emparejado (un agente tiene el token Bearer, pero no la cookie HttpOnly del panel)."""
    from app.core import panel_session
    if not panel_session.valid(request.cookies.get(panel_session.COOKIE)):
        raise HTTPException(403, what)


def _https_target(iid: str) -> tuple[dict, str, int]:
    conn = gc.get(iid)
    if conn is None:
        raise HTTPException(404, f"No existe la conexión «{iid}»: créala en Ajustes › Integraciones")
    u = urllib.parse.urlsplit(conn["url"])
    if u.scheme != "https":
        raise HTTPException(400, "La conexión no usa HTTPS")
    return conn, u.hostname or conn["host"], u.port or 443


def trust_tls(iid: str, body: TlsTrustIn, request: Request):
    """Confía en el certificado que el servidor presenta AHORA por la ruta de la conexión, si su huella es la que vio
    el usuario. Se comprueba después: si no basta (p. ej. el certificado es para otro nombre), se deshace."""
    _only_paired_panel(request)
    conn, host, port = _https_target(iid)
    try:
        chain = tls_trust.peer_chain(iid, host, port)
    except (ni.EgressError, OSError, ssl.SSLError) as e:
        raise HTTPException(502, f"No se pudo leer el certificado de {conn['name']}: {getattr(e, 'detail', '') or e}")
    der = next((d for d in chain if tls_trust.same_fingerprint(tls_trust.fingerprint(d), body.sha256)), None)
    if der is None:
        raise HTTPException(409, "El servidor presenta ahora otro certificado: vuelve a probar la ruta y revísalo")
    before = tls_trust.trusted(iid)
    tls_trust.save(iid, der)
    status, reason = tls_trust.check(iid, host, port)
    if status != "ok":
        if before:
            tls_trust.save(iid, tls_trust.parse_certificates(before["pem"])[0])
        else:
            tls_trust.forget(iid)
        raise HTTPException(400, f"Confiar en ese certificado no basta: {reason}")
    _last_test.pop(iid, None)
    return {"trusted": tls_trust.trusted_public(iid), "tls": {"ok": True, "status": "ok", "reason": ""}}


def import_tls(iid: str, body: TlsImportIn, request: Request):
    """Confía en un certificado de un archivo (el raíz del proxy que da el equipo de TI). Se guarda aunque el servidor
    no responda ahora; el resultado dice si ya se acepta su certificado."""
    _only_paired_panel(request)
    conn, host, port = _https_target(iid)
    raw = body.data.strip()
    if "-----BEGIN" in raw:
        data = raw.encode("ascii", errors="ignore")
    else:
        try:
            data = base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(400, "El archivo no contiene ningún certificado (PEM o DER)")
    ders = tls_trust.parse_certificates(data)
    if not ders:
        raise HTTPException(400, "El archivo no contiene ningún certificado (PEM o DER)")
    roots = [d for d in ders if tls_trust.cert_info(d)["self_signed"]]
    tls_trust.save(iid, roots[0] if roots else ders[0])
    status, reason = tls_trust.check(iid, host, port)
    _last_test.pop(iid, None)
    return {"trusted": tls_trust.trusted_public(iid), "tls": {"ok": status == "ok", "status": status, "reason": reason}}


def untrust_tls(iid: str, request: Request):
    _only_paired_panel(request)
    if gc.get(iid) is None:
        raise HTTPException(404, f"No existe la conexión «{iid}»: créala en Ajustes › Integraciones")
    tls_trust.forget(iid)
    _last_test.pop(iid, None)
    return {"trusted": None}


def list_provider_items(iid: str, query: str = "", limit: int = 20):
    """Obtiene incidencias/elementos desde un proveedor compatible (p. ej. Jira o Linear) para planificar tareas."""
    _get(iid)
    if not _configured(iid):
        raise HTTPException(400, f"{CATALOG[iid]['name']} no está configurado")
    try:
        items = pv.fetch_items(iid, query=query, limit=limit)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise HTTPException(502, f"Error al consultar {CATALOG[iid]['name']}: {e}")
    return {"provider": iid, "items": items}


class ImportItemIn(BaseModel):
    external_id: str = ""
    title: str = Field(..., min_length=1, max_length=240)
    description: str = ""
    priority: str = "medium"
    estimated_hours: Optional[float] = Field(None, ge=0.25, le=500)
    labels: list[str] = Field(default_factory=list)


class ImportBatchIn(BaseModel):
    project_id: str
    items: list[ImportItemIn] = Field(..., min_length=1, max_length=50)
    agent: Optional[str] = None


def import_provider_items(iid: str, body: ImportBatchIn):
    """Importa incidencias de un proveedor externo (Jira, Linear) como tareas planificadas en Spec2Ship."""
    _get(iid)
    from app.modules.tasks.service import insert_task
    from app.shared.schemas import TaskIn
    created = []
    with session() as conn:
        for it in body.items:
            tags = list(dict.fromkeys([iid] + ([it.external_id] if it.external_id else []) + list(it.labels)))
            prio = it.priority if it.priority in ("low", "medium", "high", "critical") else "medium"
            desc = it.description
            if it.external_id and it.external_id not in desc:
                desc = f"[{iid.upper()} {it.external_id}]\n\n{desc}".strip()
            task = insert_task(conn, TaskIn(
                project_id=body.project_id,
                title=it.title,
                description=desc,
                priority=prio,
                agent=body.agent or "",
                tags=tags,
                estimated_hours=it.estimated_hours or 4.0,
            ).model_dump())
            created.append(task)
    publish("integration.imported", {"id": iid, "project_id": body.project_id, "count": len(created)})
    return {"provider": iid, "created": created}


class PublishIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=240)
    body: str = ""
    target: str = ""


def publish_to_provider(iid: str, body: PublishIn):
    """Publica un resumen, artefacto o tarea en cualquier integración con capacidad de publicación."""
    _get(iid)
    if not _configured(iid):
        raise HTTPException(400, f"{CATALOG[iid]['name']} no está configurado")
    try:
        res = pv.publish_item(iid, title=body.title, body=body.body, target=body.target)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise HTTPException(502, f"Error al publicar en {CATALOG[iid]['name']}: {e}")
    publish("integration.published", {"id": iid, "title": body.title})
    return res
