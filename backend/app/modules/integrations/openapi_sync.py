"""Conector «Contrato OpenAPI → tareas»: descarga el contrato de una API, detecta los endpoints que el código del
proyecto aún no usa y los planifica como tareas de Spec2Ship (una por etiqueta, con subtareas por capa).

Configuración (no secreta) en la entrada del registro de conectores, `type: "openapi"`:

    source: {kind: url|file|wso2, url, file, verify_tls}
    auth:   {mode: none|bearer|basic|client_credentials, token_url, scope}          (para kind=url)
    wso2:   {am_url, is_url, token_path, api_id, scope, fallback_scope, environment} (para kind=wso2)
    scan:   {dirs: [...], strip_prefixes: [...], ignore: [...]}
    plan:   {agent, priority, subtasks: [{title, agent}]}

Secretos (llavero, clave `openapi_<id>_<campo>`; nunca salen por la API ni a los registros):
token, username, password, client_id, client_secret, y el cliente registrado por DCR en WSO2 (dcr_client_id,
dcr_client_secret), que se guarda para no registrar uno nuevo en cada ejecución.
"""
from __future__ import annotations

import base64
import html as html_lib
import http.cookiejar
import json
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, TypeGuard

from app.core.config import PROJECTS_DIR
from app.core import secrets
from app.modules.integrations import egress
from app.modules.memory_graph import sync as graph_sync
SECRET_FIELDS = (
    "token", "api_key", "username", "password", "client_id", "client_secret",
    "am_username", "am_password", "am_client_id", "am_client_secret",
)
DCR_FIELDS = ("dcr_client_id", "dcr_client_secret")
EGRESS_SECRET_FIELDS = ("proxy_password",)
METHODS = ("get", "post", "put", "patch", "delete")
TIMEOUT = 30
WSO2_BUDGET = 150  # s en total para todas las estrategias de WSO2
SKIP_DIRS = {"node_modules", ".git", "build", "dist", "target", ".dart_tool", ".gradle", ".idea", "out", "bin", "obj",
             "__pycache__", ".venv", "venv", "Pods", "coverage", ".next"}
DEFAULT_SUBTASKS = [
    {"title": "Modelos y contratos de datos (DTO) de {tag}", "agent": ""},
    {"title": "Cliente de API: {endpoints}", "agent": ""},
    {"title": "Lógica de aplicación y estado de {tag}", "agent": ""},
    {"title": "Interfaz de usuario de {tag}", "agent": ""},
    {"title": "Pruebas de {tag}", "agent": ""},
]


class OpenApiError(Exception):
    """Fallo esperable (red, credenciales, contrato inválido) con un mensaje para el usuario."""


# ───────────────────────── secretos ─────────────────────────

def secret_key(cid: str, field: str) -> str:
    return f"openapi_{cid}_{field}"


def secret(cid: str, field: str) -> str:
    return secrets.get(secret_key(cid, field))


def set_secrets(cid: str, values: dict, clear: list[str] | None = None) -> None:
    for f in clear or []:
        if f in SECRET_FIELDS + DCR_FIELDS + EGRESS_SECRET_FIELDS:
            secrets.put(secret_key(cid, f), "")
    for f, v in (values or {}).items():
        if f in SECRET_FIELDS and v:
            secrets.put(secret_key(cid, f), v)


def secret_status(cid: str) -> dict:
    return {f: bool(secret(cid, f)) for f in SECRET_FIELDS + DCR_FIELDS}


def forget(cid: str) -> None:
    set_secrets(cid, {}, list(SECRET_FIELDS + DCR_FIELDS + EGRESS_SECRET_FIELDS))


# ───────────────────────── HTTP ─────────────────────────

def _basic(user: str, pwd: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{pwd}".encode()).decode()


CREDENTIAL_HEADER_RE = re.compile(r"(authorization|cookie|api[-_]?key|token|secret)", re.I)


def build_request(url: str, *, method: str = "GET", headers: dict | None = None,
                  data: bytes | None = None) -> urllib.request.Request:
    """Petición saliente con las cabeceras de credenciales como `unredirected`: urllib no las reenvía si el servidor
    responde con una redirección, así un 30x (a otro host o no) nunca se lleva el token del IdP a otro destino."""
    req = urllib.request.Request(url, data=data, method=method)
    for k, v in {"Accept": "application/json", "User-Agent": "Spec2Ship-Project-Assistant", **(headers or {})}.items():
        if CREDENTIAL_HEADER_RE.search(k):
            req.add_unredirected_header(k, v)
        else:
            req.add_header(k, v)
    return req


def _request(url: str, *, method="GET", headers=None, data: bytes | None = None, verify=True,
             route_id: str | None = None) -> tuple[int, bytes]:
    req = build_request(url, method=method, headers=headers, data=data)
    ctx = None if verify else ssl._create_unverified_context()  # noqa: SLF001 — WSO2 de desarrollo con certificado propio
    try:
        with egress.open_url(route_id, req, timeout=TIMEOUT, context=ctx) as r:
            return getattr(r, "status", 200), r.read()
    except egress.EgressRouteError as e:
        raise OpenApiError(e.message) from e
    except urllib.error.HTTPError as e:
        return e.code, e.read() if hasattr(e, "read") else b""
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise OpenApiError(f"No se pudo conectar con {urllib.parse.urlparse(url).netloc}: {getattr(e, 'reason', e)}") from e


def _json(body: bytes):
    try:
        return json.loads(body.decode("utf-8", "replace"))
    except (json.JSONDecodeError, ValueError):
        return None


def is_spec(data: Any) -> TypeGuard[dict[str, Any]]:
    return isinstance(data, dict) and bool(data.get("openapi") or data.get("swagger")) and isinstance(data.get("paths"), dict)


def _load_text(text: str):
    data = _json(text.encode())
    if data is None:
        try:
            import yaml  # opcional: contratos en YAML
            data = yaml.safe_load(text)
        except Exception:  # noqa: BLE001
            data = None
    return data


# ───────────────────────── descarga del contrato ─────────────────────────

def _token(url: str, form: dict, auth_header: str | None, verify: bool, log: list[str] | None = None,
           *, route_id: str | None = None) -> str | None:
    h = {"Content-Type": "application/x-www-form-urlencoded"}
    if auth_header:
        h["Authorization"] = auth_header
    status, body = _request(url, method="POST", headers=h, data=urllib.parse.urlencode(form).encode(), verify=verify,
                            route_id=route_id)
    data = _json(body) or {}
    if log is not None:
        log.append(f"  POST {urllib.parse.urlparse(url).netloc}{urllib.parse.urlparse(url).path} → {status}")
    return data.get("access_token") if status == 200 else None


def _client_credentials(cfg: dict, cid: str, verify: bool, *, route_id: str | None = None) -> str:
    auth = cfg.get("auth") or {}
    if not auth.get("token_url"):
        raise OpenApiError("Falta la dirección del token (token_url) para client credentials")
    cli, sec = secret(cid, "client_id"), secret(cid, "client_secret")
    if not (cli and sec):
        raise OpenApiError("Faltan el client_id o el client_secret (Conectores › configurar)")
    form = {"grant_type": "client_credentials", **({"scope": auth["scope"]} if auth.get("scope") else {})}
    tok = _token(auth["token_url"], form, _basic(cli, sec), verify, route_id=route_id) or \
        _token(auth["token_url"], {**form, "client_id": cli, "client_secret": sec}, None, verify, route_id=route_id)
    if not tok:
        raise OpenApiError("El servidor de identidad rechazó el client_id/client_secret")
    return tok


def _fetch_url(cfg: dict, cid: str, log: list[str], *, route_id: str | None = None) -> dict:
    src, auth = cfg.get("source") or {}, cfg.get("auth") or {}
    url, verify, mode = src.get("url") or "", src.get("verify_tls", True), auth.get("mode") or "none"
    if not re.match(r"^https?://", url):
        raise OpenApiError("La URL del contrato debe empezar por http:// o https://")
    headers = {}
    if mode == "bearer":
        headers["Authorization"] = f"Bearer {secret(cid, 'token')}"
    elif mode == "basic":
        headers["Authorization"] = _basic(secret(cid, "username"), secret(cid, "password"))
    elif mode == "client_credentials":
        headers["Authorization"] = f"Bearer {_client_credentials(cfg, cid, verify, route_id=route_id)}"
    status, body = _request(url, headers=headers, verify=verify, route_id=route_id)
    log.append(f"GET {url} → {status}")
    if status in (401, 403):
        raise OpenApiError(f"El servidor respondió {status}: revisa la autenticación del conector")
    if status != 200:
        raise OpenApiError(f"El servidor respondió {status} al pedir el contrato")
    data = _load_text(body.decode("utf-8", "replace"))
    if not is_spec(data):
        raise OpenApiError("La respuesta no es un contrato OpenAPI/Swagger (faltan «openapi»/«swagger» o «paths»)")
    return data


def _fetch_file(cfg: dict, root: Path) -> dict:
    raw = (cfg.get("source") or {}).get("file") or ""
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = root / p
    if not p.is_file():
        raise OpenApiError(f"No existe el archivo del contrato: {p}")
    data = _load_text(p.read_text(encoding="utf-8", errors="replace"))
    if not is_spec(data):
        raise OpenApiError(f"{p.name} no es un contrato OpenAPI/Swagger")
    return data


def _wso2_tokens(cfg: dict, cid: str, verify: bool, allow_dcr: bool, log: list[str],
                 *, route_id: str | None = None):
    """Tokens de WSO2, en el orden en que solían funcionar: cliente DCR y cliente del API Manager contra `am_url`,
    cliente del IdP contra `is_url`; con el scope principal y el de reserva; grant password (cliente en cabecera o en
    el cuerpo) y client_credentials. Generador: se detiene en cuanto un token sirve."""
    w = cfg.get("wso2") or {}
    am, is_ = (w.get("am_url") or "").rstrip("/"), (w.get("is_url") or w.get("am_url") or "").rstrip("/")
    path = w.get("token_path") or "/oauth2/token"
    am_user = secret(cid, "am_username") or secret(cid, "username")
    am_pwd = secret(cid, "am_password") or secret(cid, "password")
    idp_user = secret(cid, "username") or am_user
    idp_pwd = secret(cid, "password") or am_pwd
    clients = []
    dcr = (secret(cid, "dcr_client_id"), secret(cid, "dcr_client_secret"))
    if not all(dcr) and allow_dcr and am_user and am_pwd:
        dcr = _wso2_dcr(am, am_user, am_pwd, verify, log, route_id=route_id)
        if all(dcr):
            secrets.put(secret_key(cid, "dcr_client_id"), dcr[0])
            secrets.put(secret_key(cid, "dcr_client_secret"), dcr[1])
    if all(dcr):
        clients.append(("cliente DCR", am, *dcr, am_user, am_pwd))
    am_conf = (secret(cid, "am_client_id"), secret(cid, "am_client_secret"))
    idp_conf = (secret(cid, "client_id"), secret(cid, "client_secret"))
    if all(am_conf):
        clients.append(("cliente AM", am, *am_conf, am_user, am_pwd))
    elif all(idp_conf):
        clients.append(("cliente configurado", am, *idp_conf, am_user, am_pwd))
    if all(idp_conf) and is_ != am:
        clients.append(("cliente IdP (IS)", is_, *idp_conf, idp_user, idp_pwd))
    scopes = [s for s in dict.fromkeys([w.get("scope") or "openid apim:subscribe apim:api_view",
                                        w.get("fallback_scope") or "openid"]) if s]
    seen, t0 = set(), time.monotonic()

    def _emit(tok: str | None) -> str:
        if tok and tok not in seen:
            seen.add(tok)
            return tok
        return ""

    # 1. Clientes OAuth2 contra el propio API Manager (DCR / AM)
    am_clients = [c for c in clients if c[1] == am]
    idp_clients = [c for c in clients if c[1] != am]
    for group in (am_clients,):
        for label, host, cli, sec, u, p in group:
            for scope in scopes:
                variants = []
                if u and p:
                    pw = {"grant_type": "password", "username": u, "password": p, "scope": scope}
                    variants += [("password", pw, _basic(cli, sec)), ("password+post", {**pw, "client_id": cli, "client_secret": sec}, None)]
                variants.append(("client_credentials", {"grant_type": "client_credentials", "scope": scope}, _basic(cli, sec)))
                for grant, form, hdr in variants:
                    if time.monotonic() - t0 > WSO2_BUDGET:
                        return
                    try:
                        tok = _token(host + path, form, hdr, verify, log, route_id=route_id)
                    except OpenApiError as e:
                        log.append(f"token {label} · {grant}: {e}")
                        break
                    log.append(f"token {label} · {grant} · «{scope}»: {'ok' if tok else 'rechazado'}")
                    if out := _emit(tok):
                        yield out

    # 2. Captura automática por SSO del DevPortal (am_url/devportal/services/configs → IdP commonauth → cookies de sesión)
    sso_creds = []
    if am_user and am_pwd:
        sso_creds.append((am_user, am_pwd))
    if idp_user and idp_pwd and (idp_user, idp_pwd) not in sso_creds:
        sso_creds.append((idp_user, idp_pwd))
    for u, p in sso_creds:
        if time.monotonic() - t0 > WSO2_BUDGET:
            return
        tok = _wso2_devportal_sso(am, u, p, verify, log, route_id=route_id)
        if out := _emit(tok):
            yield out

    # 3. Cliente OAuth2 del IdP externo (fallback si AM acepta tokens firmados por IS)
    for label, host, cli, sec, u, p in idp_clients:
        for scope in scopes:
            variants = []
            if u and p:
                pw = {"grant_type": "password", "username": u, "password": p, "scope": scope}
                variants += [("password", pw, _basic(cli, sec)), ("password+post", {**pw, "client_id": cli, "client_secret": sec}, None)]
            variants.append(("client_credentials", {"grant_type": "client_credentials", "scope": scope}, _basic(cli, sec)))
            for grant, form, hdr in variants:
                if time.monotonic() - t0 > WSO2_BUDGET:
                    return
                try:
                    tok = _token(host + path, form, hdr, verify, log, route_id=route_id)
                except OpenApiError as e:
                    log.append(f"token {label} · {grant}: {e}")
                    break
                log.append(f"token {label} · {grant} · «{scope}»: {'ok' if tok else 'rechazado'}")
                if out := _emit(tok):
                    yield out


def _parse_html_form(body: str, base_url: str) -> tuple[str, dict[str, str]]:
    """Extrae el primer `<form action=...>` y sus `<input name=... value=...>` de una página HTML de login SSO."""
    m = re.search(r'<form\b[^>]*action=["\']([^"\']+)["\'][^>]*>(.*?)</form>', body, re.I | re.S)
    if not m:
        return "", {}
    action = urllib.parse.urljoin(base_url, html_lib.unescape(m.group(1)))
    if not re.match(r"^https?://", action, re.I):
        return "", {}
    fields: dict[str, str] = {}
    for inp in re.finditer(r"<input\b([^>]+)>", m.group(2), re.I):
        attrs = inp.group(1)
        nm = re.search(r'name=["\']([^"\']+)["\']', attrs, re.I)
        if not nm:
            continue
        name = html_lib.unescape(nm.group(1))
        vm = re.search(r'value=["\']([^"\']*)["\']', attrs, re.I)
        fields[name] = html_lib.unescape(vm.group(1)) if vm else ""
    return action, fields


def _extract_wso2_cookie_token(cj: http.cookiejar.CookieJar) -> str:
    """Reconstruye el Bearer token de sesión del DevPortal de WSO2 (parte 1 + parte 2 HttpOnly)."""
    p1 = next((c.value for c in cj if c.name == "WSO2_AM_TOKEN_1_Default" and c.value), "")
    p2 = next((c.value for c in cj if c.name == "AM_ACC_TOKEN_DEFAULT_P2" and c.value), "")
    if p1 and p2:
        return p1 + p2
    p1 = next((c.value for c in cj if c.name.startswith("WSO2_AM_TOKEN_1_") and c.value), "")
    p2 = next((c.value for c in cj if c.name.startswith("AM_ACC_TOKEN_") and c.name.endswith("_P2") and c.value), "")
    return (p1 + p2) if (p1 and p2) else ""


def _wso2_devportal_sso(am: str, user: str, pwd: str, verify: bool, log: list[str],
                        *, route_id: str | None = None) -> str:
    """Obtiene el Bearer token de sesión del DevPortal siguiendo el flujo SSO estándar de WSO2
    (`am_url/devportal/services/configs` → formulario `commonauth` del IdP → callback en `am_url`).
    Solo actúa cuando el IdP presenta un formulario estándar usuario/contraseña; nunca guarda ni imprime el token."""
    cj = http.cookiejar.CookieJar()
    ctx = None if verify else ssl._create_unverified_context()  # noqa: SLF001

    def _open(url: str, *, data: bytes | None = None, headers: dict | None = None) -> tuple[str, str]:
        hdrs = {"User-Agent": "Spec2Ship-Project-Assistant", "Accept": "text/html,application/json,*/*", **(headers or {})}
        req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET", headers=hdrs)
        with egress.open_url(route_id, req, timeout=TIMEOUT, context=ctx, cookie_jar=cj) as r:
            return r.geturl(), r.read().decode("utf-8", "replace")

    try:
        url1, body1 = _open(f"{am}/devportal/services/configs")
        if tok := _extract_wso2_cookie_token(cj):
            log.append("SSO DevPortal: ok")
            return tok
        action, fields = _parse_html_form(body1, url1)
        if not action or ("password" not in fields and "username" not in fields):
            log.append("SSO DevPortal: sin formulario de acceso")
            return ""
        post_data = dict(fields)
        post_data["username"] = user
        if "usernameUserInput" in post_data:
            post_data["usernameUserInput"] = user
        post_data["password"] = pwd
        post_data.setdefault("tocommonauth", "true")
        url2, body2 = _open(
            action,
            data=urllib.parse.urlencode(post_data).encode(),
            headers={"Content-Type": "application/x-www-form-urlencoded", "Referer": url1},
        )
        if tok := _extract_wso2_cookie_token(cj):
            log.append("SSO DevPortal: ok")
            return tok
        # Un segundo paso opcional (p. ej. formulario auto-submit SAML o consentimiento OAuth2)
        action2, fields2 = _parse_html_form(body2, url2)
        if action2 and fields2 and "password" not in fields2:
            if "consent" in fields2:
                fields2["consent"] = "approve"
            _open(
                action2,
                data=urllib.parse.urlencode(fields2).encode(),
                headers={"Content-Type": "application/x-www-form-urlencoded", "Referer": url2},
            )
            if tok := _extract_wso2_cookie_token(cj):
                log.append("SSO DevPortal: ok")
                return tok
        log.append("SSO DevPortal: rechazado")
        return ""
    except egress.EgressRouteError as e:
        log.append(f"SSO DevPortal: {e.message}")
        return ""
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as e:
        log.append(f"SSO DevPortal: {getattr(e, 'reason', e)}")
        return ""


def _wso2_dcr(am: str, user: str, pwd: str, verify: bool, log: list[str],
              *, route_id: str | None = None) -> tuple[str, str]:
    body = json.dumps({"callbackUrl": "www.google.lk", "clientName": "spec2ship_openapi_sync", "owner": user,
                       "grantType": "password refresh_token client_credentials", "saasApp": True}).encode()
    for ver in ("v0.17", "v0.16"):
        try:
            status, raw = _request(f"{am}/client-registration/{ver}/register", method="POST", data=body, verify=verify,
                                   headers={"Content-Type": "application/json", "Authorization": _basic(user, pwd)},
                                   route_id=route_id)
        except OpenApiError as e:
            log.append(f"DCR {ver}: {e}")
            continue
        data = _json(raw) or {}
        log.append(f"DCR {ver} → {status}")
        if status in (200, 201) and data.get("clientId"):
            return data["clientId"], data.get("clientSecret", "")
    return "", ""


def _fetch_wso2(cfg: dict, cid: str, allow_dcr: bool, log: list[str], *, route_id: str | None = None) -> dict:
    w, src = cfg.get("wso2") or {}, cfg.get("source") or {}
    am, api_id = (w.get("am_url") or "").rstrip("/"), w.get("api_id") or ""
    env = urllib.parse.quote(w.get("environment") or "Default")
    verify = src.get("verify_tls", True)
    if not re.match(r"^https?://", am):
        raise OpenApiError("Falta la dirección del API Manager de WSO2 (am_url)")
    user = secret(cid, "am_username") or secret(cid, "username")
    pwd = secret(cid, "am_password") or secret(cid, "password")
    basic = _basic(user, pwd) if user and pwd else None

    def swagger_urls(aid: str) -> list[str]:
        return [f"{am}/api/am/devportal/v3/apis/{aid}/swagger?environmentName={env}",
                f"{am}/api/am/publisher/v4/apis/{aid}/swagger", f"{am}/api/am/publisher/v3/apis/{aid}/swagger"]

    t0 = time.monotonic()

    def attempt(url: str, headers: dict, what: str):
        if time.monotonic() - t0 > WSO2_BUDGET:
            raise OpenApiError(_wso2_failure(log, timeout=True))
        try:
            status, body = _request(url, headers=headers, verify=verify, route_id=route_id)
        except OpenApiError as e:
            log.append(f"{what}: {e}")
            return None
        data = _json(body)
        log.append(f"{what} → {status}{'' if status != 200 or is_spec(data) else ' (no es un contrato)'}")
        return data if status == 200 and is_spec(data) else None

    if src.get("url"):  # URL directa (p. ej. la de «descargar» del DevPortal)
        for what, h in [("URL · basic", {"Authorization": basic} if basic else None), ("URL · anónimo", {})]:
            if h is not None and (spec := attempt(src["url"], h, what)):
                return spec
    if api_id and basic:
        for u in swagger_urls(api_id):
            if spec := attempt(u, {"Authorization": basic}, f"{urllib.parse.urlparse(u).path} · basic"):
                return spec
    tokens = []
    for tok in _wso2_tokens(cfg, cid, verify, allow_dcr, log, route_id=route_id):
        tokens.append(tok)
        if api_id:
            dev = swagger_urls(api_id)[0]
            half = len(tok) // 2
            tries = [(u, {"Authorization": f"Bearer {tok}"}, f"{urllib.parse.urlparse(u).path} · bearer") for u in swagger_urls(api_id)]
            tries += [(f"{dev}&accessToken={urllib.parse.quote(tok)}", {}, "DevPortal · accessToken"),
                      (f"{dev}&accessToken={urllib.parse.quote(tok[:half])}",
                       {"Cookie": f"AM_ACC_TOKEN_DEFAULT_P2={tok[half:]}; WSO2_AM_TOKEN_1_Default={tok[half:]}"},
                       "DevPortal · cookie de sesión")]
            for u, h, what in tries:
                if spec := attempt(u, h, what):
                    return spec
        else:
            break  # sin api_id, un token válido basta para el descubrimiento
    if api_id and (spec := attempt(swagger_urls(api_id)[0], {}, "DevPortal · anónimo")):
        return spec
    # Descubrimiento: las APIs que el usuario puede ver (útil si el id cambió al publicar una versión nueva)
    auths = [("bearer", {"Authorization": f"Bearer {t}"}) for t in tokens[:2]] + ([("basic", {"Authorization": basic})] if basic else [])
    for prefix in ("devportal/v3", "publisher/v4", "publisher/v3"):
        for label, h in auths:
            try:
                status, body = _request(f"{am}/api/am/{prefix}/apis?limit=50", headers=h, verify=verify, route_id=route_id)
            except OpenApiError:
                continue
            items = (_json(body) or {}).get("list") or [] if status == 200 else []
            log.append(f"listado {prefix} · {label} → {status} ({len(items)} APIs)")
            for it in items:
                aid = it.get("id")
                if not aid or aid == api_id:
                    continue
                for u in swagger_urls(aid):
                    if spec := attempt(u, h, f"API {it.get('name', aid)} · {label}"):
                        log.append(f"Contrato encontrado en la API «{it.get('name', aid)}» ({aid}); actualiza api_id")
                        return spec
    raise OpenApiError(_wso2_failure(log, allow_dcr=allow_dcr, has_dcr=bool(secret(cid, "dcr_client_id"))))


def _wso2_failure(log: list[str], timeout: bool = False, *, allow_dcr: bool = True, has_dcr: bool = True) -> str:
    codes = re.findall(r"→ (\d{3})", "\n".join(log))
    if codes and codes.count("503") >= len(codes) * 0.8:
        return "WSO2 responde 503 (Service Unavailable) a todas las peticiones: revisa la VPN —algunos servidores solo responden con ella y otros sin ella— o prueba más tarde"
    if timeout:
        return f"WSO2 no devolvió el contrato en {WSO2_BUDGET} s (revisa la red: algunos servidores solo responden con o sin VPN)"
    if not allow_dcr and not has_dcr and "401" in codes:
        return ("WSO2 rechazó la autenticación en el API Manager (401) y aún no hay un cliente DCR registrado: "
                "activa «Permitir registro DCR en WSO2» al probar o sincronizar para obtener acceso a las APIs privadas")
    return ("WSO2 no devolvió el contrato con ninguna estrategia (revisa usuario, cliente y api_id, "
            "y si el servidor solo responde con o sin VPN)")


def fetch_spec(cfg: dict, cid: str, root: Path, *, allow_dcr: bool = False,
               route_id: str | None = None) -> tuple[dict, list[str]]:
    """(contrato, registro de intentos sin secretos)."""
    log: list[str] = []
    kind = (cfg.get("source") or {}).get("kind") or "url"
    if kind == "file":
        return _fetch_file(cfg, root), log
    if kind == "wso2":
        return _fetch_wso2(cfg, cid, allow_dcr, log, route_id=route_id), log
    return _fetch_url(cfg, cid, log, route_id=route_id), log


# ───────────────────────── endpoints del contrato ─────────────────────────

def _ref_name(schema) -> str:
    if not isinstance(schema, dict):
        return ""
    if schema.get("$ref"):
        return schema["$ref"].rsplit("/", 1)[-1]
    if schema.get("type") == "array":
        inner = _ref_name(schema.get("items"))
        return f"List<{inner}>" if inner else "List"
    for k in ("oneOf", "anyOf", "allOf"):
        if schema.get(k):
            return " | ".join(filter(None, (_ref_name(s) for s in schema[k])))
    return schema.get("type") or ""


def _body_schema(container) -> dict | None:
    content = (container or {}).get("content") or {}
    for ct in ("application/json", "*/*", *content.keys()):
        if ct in content:
            return content[ct].get("schema")
    return (container or {}).get("schema")


def endpoints(spec: dict) -> list[dict]:
    out = []
    for path, item in (spec.get("paths") or {}).items():
        if not isinstance(item, dict):
            continue
        for m in METHODS:
            op = item.get(m)
            if not isinstance(op, dict):
                continue
            req = _body_schema(op.get("requestBody"))
            if req is None:
                req = next((p.get("schema") for p in op.get("parameters") or [] if isinstance(p, dict) and p.get("in") == "body"), None)
            resp = op.get("responses") or {}
            ok = next((resp[c] for c in ("200", "201", "202", "default") if c in resp), None)
            out.append({"method": m.upper(), "path": path, "signature": f"{m.upper()} {path}",
                        "tag": (op.get("tags") or ["General"])[0], "summary": op.get("summary") or op.get("operationId") or "",
                        "request": _ref_name(req), "response": _ref_name(_body_schema(ok)) if ok else "",
                        "deprecated": bool(op.get("deprecated"))})
    return out


def server_prefixes(spec: dict) -> list[str]:
    """Rutas base del contrato (servers[].url de OpenAPI 3 o basePath de Swagger 2), p. ej. /payment/0.1.1."""
    out = [urllib.parse.urlparse(s.get("url", "")).path for s in spec.get("servers") or [] if isinstance(s, dict)]
    out.append(spec.get("basePath") or "")
    return [p.rstrip("/") for p in out if p and p.strip("/")]


# ───────────────────────── código del proyecto ─────────────────────────

_PARAM = re.compile(r"\$\{(?:[^{}]|\{[^{}]*\})*\}|\$[A-Za-z_]\w*|\{[^{}/]*\}|(?<=/):[A-Za-z_]\w*|(?<=/)<[^>/]+>")
_STRINGS = re.compile(r"`([^`]{1,300})`|\"([^\"\n]{1,300})\"|'([^'\n]{1,300})'")
_CLASS_MAP = re.compile(r"@RequestMapping\(\s*(?:(?:value|path)\s*=\s*)?\{?\s*\"([^\"]*)\"")
_METHOD_MAP = re.compile(r"@(Get|Post|Put|Patch|Delete|Request)Mapping(?:\(\s*(?:(?:value|path)\s*=\s*)?\{?\s*\"([^\"]*)\")?")
_CALL = re.compile(r"\.(get|post|put|patch|delete)\s*(?:<[^()]{0,80}>)?\s*\(\s*$", re.I)  # api.post<T>(  justo antes del literal
_VERSION = re.compile(r"^v\d+(\.\d+)*$")


def normalize(raw: str, strip: list[str] | tuple[str, ...] = ()) -> str:
    p = re.sub(r"^https?://[^/]+", "", raw.strip())
    p = _PARAM.sub("{param}", p).split("?")[0].split("#")[0]
    p = ("/" + re.sub(r"/+", "/", p).strip("/")).lower()
    for pre in sorted((s.lower().rstrip("/") for s in strip if s), key=len, reverse=True):
        if pre and (p == pre or p.startswith(pre + "/")):
            p = p[len(pre):] or "/"
            break
    return p


def _segments(p: str) -> list[str]:
    return [s for s in p.strip("/").split("/") if s and s != "api" and not _VERSION.match(s)]


def matches(endpoint: str, code: str) -> bool:
    """El literal del código corresponde al endpoint: mismas partes fijas; los parámetros del contrato aceptan
    cualquier cosa. Los segmentos `api` y de versión (v1, v2…) no cuentan."""
    a, b = _segments(endpoint), _segments(code)
    if not a or len(a) != len(b):
        return False
    if all(s == "{param}" for s in b):
        return False
    return all(x == y or x == "{param}" for x, y in zip(a, b))


def _literals(text: str, spring: bool) -> set[tuple[str | None, str]]:
    """(método o None, ruta) de cada literal con pinta de ruta. El método sale de la llamada que lo envuelve
    (`dio.post('/x')`, `api.get<T>(`/x`)`) o de la anotación de Spring; si no se sabe, vale para cualquiera."""
    found = set()
    for m in _STRINGS.finditer(text):
        s = next(g for g in m.groups() if g is not None)
        s = re.sub(r"^(\$\{(?:[^{}]|\{[^{}]*\})*\}|\{[^{}]*\})+", "", s.strip())  # ${baseUrl}/x → /x
        s = re.sub(r"^https?://[^/\s]+", "", s)
        if not s.startswith("/") or len(s) < 2 or re.search(r"\s", s) or re.search(r"\.(png|jpe?g|svg|css|js|json|html|md|dart|ttf)$", s):
            continue
        call = _CALL.search(text, max(0, m.start() - 100), m.start())
        method = call.group(1).upper() if call else None
        found.add((method, s))
        if s.endswith("/"):  # concatenación: '/users/' + id
            found.add((method, s + "{param}"))
    if spring:
        cls = text.find("class ")  # @RequestMapping antes de la clase = prefijo de todos sus métodos
        prefixes = [m.group(1) for m in _CLASS_MAP.finditer(text) if 0 <= m.start() < cls] or [""]
        for m in _METHOD_MAP.finditer(text):
            if m.start() < cls:
                continue
            method = None if m.group(1) == "Request" else m.group(1).upper()
            for pre in prefixes:
                found.add((method, ("/" + pre.strip("/") + "/" + (m.group(2) or "").strip("/")).rstrip("/") or "/"))
    return found


def scan_dirs(cfg: dict, root: Path, analyzer: str = "auto") -> tuple[list[Path], set[str]]:
    dirs = [d for d in (cfg.get("scan") or {}).get("dirs") or [] if d]
    exts = graph_sync.all_code_extensions() | {".java", ".kt", ".ts", ".tsx", ".js", ".jsx", ".dart", ".py", ".cs", ".go", ".swift"}
    if dirs:
        return [(root / d).resolve() for d in dirs], exts
    roots: list[Path] = []
    for c in graph_sync.components_for(root, analyzer or "auto"):
        r, _ = graph_sync.source_roots(c["analyzer"], c["dir"])
        roots += r
    return (roots or [root]), exts


def code_paths(dirs: list[Path], exts: set[str], strip: list[str]) -> set[tuple[str | None, str]]:
    out = set()
    for d in dirs:
        if not d.is_dir():
            continue
        for f in d.rglob("*"):
            if f.suffix not in exts or not f.is_file() or SKIP_DIRS & set(f.parts) or ".test." in f.name or "_test." in f.name:
                continue
            try:
                text = f.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for method, lit in _literals(text, f.suffix in (".java", ".kt")):
                out.add((method, normalize(lit, strip)))
    return out


# ───────────────────────── plan ─────────────────────────

def state_file(project_id: str, cid: str) -> Path:
    return PROJECTS_DIR / project_id / "openapi" / f"{cid}.json"


def load_state(project_id: str, cid: str) -> dict:
    f = state_file(project_id, cid)
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"planned": {}}


def save_state(project_id: str, cid: str, state: dict) -> None:
    f = state_file(project_id, cid)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def analyze(cfg: dict, spec: dict, root: Path, analyzer: str, planned_elsewhere: dict[str, str]) -> dict:
    """Clasifica cada endpoint: implementado (aparece en el código), planificado (ya tiene tarea) o pendiente."""
    scan = cfg.get("scan") or {}
    strip = [*scan.get("strip_prefixes", []), *server_prefixes(spec)]
    ignore = [re.compile(p) for p in scan.get("ignore", []) if p]
    dirs, exts = scan_dirs(cfg, root, analyzer)
    code = code_paths(dirs, exts, strip)
    eps, groups = endpoints(spec), {}
    counts = {"total": 0, "implemented": 0, "planned": 0, "missing": 0, "ignored": 0}
    for e in eps:
        n = normalize(e["path"], strip)
        if any(r.search(e["signature"]) for r in ignore):
            e["state"] = "ignored"
        elif any((m is None or m == e["method"]) and (c == n or matches(n, c)) for m, c in code):
            e["state"] = "implemented"
        elif e["signature"] in planned_elsewhere:
            e["state"], e["task"] = "planned", planned_elsewhere[e["signature"]]
        else:
            e["state"] = "missing"
        counts["total"] += 1
        counts[e["state"]] += 1
        groups.setdefault(e["tag"], []).append(e)
    info = spec.get("info") or {}
    return {"api": {"title": info.get("title") or "API", "version": info.get("version") or "",
                    "openapi": spec.get("openapi") or spec.get("swagger")},
            "counts": counts, "scanned": [str(d) for d in dirs], "code_paths": len(code),
            "groups": [{"tag": t, "endpoints": es, "missing": sum(e["state"] == "missing" for e in es)}
                       for t, es in sorted(groups.items(), key=lambda kv: (-sum(e["state"] == "missing" for e in kv[1]), kv[0].lower()))]}


def task_description(api: dict, tag: str, eps: list[dict], source: str) -> str:
    lines = [f"Endpoints del contrato **{api['title']}**{' v' + api['version'] if api['version'] else ''} "
             f"(etiqueta «{tag}») que el código aún no usa. Origen: {source}.", "",
             "| Método y ruta | Resumen | Petición | Respuesta |", "| :--- | :--- | :--- | :--- |"]
    for e in eps:
        lines.append(f"| `{e['signature']}` | {e['summary'] or '—'}{' (obsoleto)' if e['deprecated'] else ''} | "
                     f"`{e['request'] or '—'}` | `{e['response'] or '—'}` |")
    return "\n".join(lines)


def subtasks(cfg: dict, tag: str, eps: list[dict]) -> list[dict]:
    tmpl = (cfg.get("plan") or {}).get("subtasks") or DEFAULT_SUBTASKS
    sigs = ", ".join(f"`{e['signature']}`" for e in eps)
    out = []
    for s in tmpl:
        title = str(s.get("title") or "").replace("{tag}", tag).replace("{endpoints}", sigs).replace("{n}", str(len(eps)))
        if title.strip():
            out.append({"title": title[:500], "agent": s.get("agent") or "", "description": s.get("description") or ""})
    return out
