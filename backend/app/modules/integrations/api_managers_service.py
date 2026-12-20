"""Integrador unificado de API Managers & Swaggers conectado al Grafo Neuronal de Memoria.

Sustituye los conectores OpenAPI aislados en `mcps.json` por un registro propio (`api_managers.json`)
configurable por proyecto con soporte multi-plataforma y multi-seguridad/IdP:
- Plataformas: `swagger_url`, `wso2`, `api_gateway` (Kong, Apigee, AWS/Azure APIM, etc.), `file`.
- Seguridad / Proveedor de Identidad: `none`, `bearer`, `api_key` (header/query), `basic`,
  `oauth2_client_credentials`, `oauth2_password` (Keycloak/WSO2 IS/Auth0/Custom IdP), `wso2_is`.
- Sincronización directa al Grafo Neuronal (`graph_nodes` con request/response JSON Schema, URL real,
  parámetros, errores y estado de implementación).
- Planificación automática de tareas en Spec2Ship para endpoints nuevos detectados.
- Prueba de endpoints en vivo contra el API Manager / Swagger usando las credenciales del llavero
  sin exponer jamás secretos a los agentes ni a las respuestas HTTP.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field

from app.core import config as core_config
from app.core import secrets
from app.core.context import current_workspace_id
from app.core.events import publish, publish_agent_activity
from app.modules.artifacts import router as artifacts
from app.modules.integrations import egress
from app.modules.integrations import egress_gateway as gw
from app.modules.integrations import egress_routes
from app.modules.integrations import egress_store as es
from app.modules.integrations import mcps_service
from app.modules.integrations import net_interfaces as ni
from app.modules.integrations import openapi_sync as oas
from app.modules.integrations import tls_trust
from app.modules.memory_graph import canonical_resolver
from app.modules.memory_graph.extractors.spec_extractors import extract_openapi_artifacts
from app.modules.tasks.service import add_log, attach_generated_plan, endpoints_classification, insert_task, next_code
from app.shared.errors_i18n import localize
from .repository import now, row, session

PlatformKind = Literal["swagger_url", "wso2", "api_gateway", "file"]
SecurityType = Literal[
    "none",
    "bearer",
    "api_key",
    "basic",
    "oauth2_client_credentials",
    "oauth2_password",
    "wso2_is",
]
GraphRole = Literal["consumer", "provider"]
HttpMethod = Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]

_SENSITIVE_HEADER_RE = re.compile(r"(authorization|set-cookie|cookie|x-api-key|api[-_]?key|token|secret)", re.I)
# Métodos que la sonda ejecuta sin confirmación humana (un agente/MCP solo puede leer).
SAFE_PROBE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_DEFAULT_PORTS = {"http": 80, "https": 443}


def _origin(url: str) -> tuple[str, str, int | None]:
    p = urllib.parse.urlsplit(url)
    scheme = p.scheme.lower()
    try:
        port = p.port or _DEFAULT_PORTS.get(scheme)
    except ValueError:
        port = None
    return scheme, (p.hostname or "").lower(), port


class SecurityConfig(BaseModel):
    type: SecurityType = "none"
    idp_name: str = ""
    token_url: str = ""
    scope: str = ""
    api_key_name: str = "X-API-Key"
    api_key_in: Literal["header", "query"] = "header"
    extra_headers: dict[str, str] = Field(default_factory=dict)


class Wso2Config(BaseModel):
    am_url: str = ""
    is_url: str = ""
    token_path: str = "/oauth2/token"
    api_id: str = ""
    scope: str = "openid apim:subscribe apim:api_view profile email"
    fallback_scope: str = "openid profile email"
    environment: str = "Default"


class ScanConfig(BaseModel):
    dirs: list[str] = Field(default_factory=list)
    strip_prefixes: list[str] = Field(default_factory=list)
    ignore: list[str] = Field(default_factory=list)


class SubtaskTemplate(BaseModel):
    title: str
    agent: str = ""
    description: str = ""


class PlanConfig(BaseModel):
    agent: str = ""
    priority: Literal["low", "medium", "high", "critical"] = "medium"
    subtasks: list[SubtaskTemplate] = Field(default_factory=list)


class ApiManagerIn(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    project_id: Optional[str] = None
    enabled: Optional[bool] = None
    platform: Optional[PlatformKind] = None
    graph_role: Optional[GraphRole] = None
    base_url: Optional[str] = None
    spec_url: Optional[str] = None
    spec_file: Optional[str] = None
    verify_tls: Optional[bool] = None
    auto_sync_graph: Optional[bool] = None
    auto_plan_new_endpoints: Optional[bool] = None
    security: Optional[SecurityConfig] = None
    wso2: Optional[Wso2Config] = None
    scan: Optional[ScanConfig] = None
    plan: Optional[PlanConfig] = None
    secrets: dict[str, str] = Field(default_factory=dict)
    clear_secrets: list[str] = Field(default_factory=list)
    egress: Optional[dict] = None  # S2S-083: ruta de salida de red / proxy
    proxy_password: Optional[str] = Field(None, max_length=500)  # vacía = conservar la guardada


class TlsTrustIn(BaseModel):
    sha256: str = Field(min_length=32, max_length=200)


class TlsImportIn(BaseModel):
    data: str = Field(min_length=1, max_length=400_000)


class SyncManagerIn(BaseModel):
    allow_dcr: bool = False
    auto_plan: Optional[bool] = None
    sprint: str = ""
    env: str = ""


class PlanManagerIn(BaseModel):
    tags: Optional[list[str]] = None
    signatures: Optional[list[str]] = None
    sprint: str = ""
    priority: Optional[Literal["low", "medium", "high", "critical"]] = None
    allow_dcr: bool = False


class ProbeEndpointIn(BaseModel):
    method: HttpMethod = "GET"
    path: str = Field(..., min_length=1)
    path_params: dict[str, str] = Field(default_factory=dict)
    query_params: dict[str, str] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)
    body: Any = None
    timeout: int = Field(default=20, ge=2, le=60)
    allow_dcr: bool = False


def _registry_path() -> Path:
    return core_config.ORCH_ROOT / "api_managers.json"


def _load_registry() -> dict[str, Any]:
    path = _registry_path()
    if not path.is_file():
        return {"managers": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("managers"), list):
            return data
    except (json.JSONDecodeError, OSError):
        pass
    return {"managers": []}


def _save_registry(reg: dict[str, Any]) -> None:
    path = _registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        path.with_suffix(".json.bak").write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    path.write_text(json.dumps(reg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _legacy_openapi_servers() -> list[dict[str, Any]]:
    reg = mcps_service._load_registry()
    return [s for s in reg.get("servers", []) if s.get("type") == "openapi"]


def _from_legacy_openapi(server: dict[str, Any]) -> dict[str, Any]:
    src = server.get("source") or {}
    auth = server.get("auth") or {}
    wso2 = server.get("wso2") or {}
    kind = src.get("kind") or "url"
    platform: PlatformKind = "wso2" if kind == "wso2" else ("file" if kind == "file" else "swagger_url")
    auth_mode = auth.get("mode") or "none"
    sec_type: SecurityType = (
        "wso2_is"
        if platform == "wso2"
        else ("oauth2_client_credentials" if auth_mode == "client_credentials" else auth_mode)  # type: ignore[assignment]
    )
    inferred_base = ""
    if platform == "wso2" and wso2.get("am_url"):
        inferred_base = str(wso2["am_url"]).rstrip("/")
    elif src.get("url"):
        u = urllib.parse.urlparse(str(src["url"]))
        if u.scheme and u.netloc:
            inferred_base = f"{u.scheme}://{u.netloc}"

    return {
        "id": server["id"],
        "name": server.get("name") or f"API Manager · {server.get('project_id') or server['id']}",
        "description": server.get("description") or "",
        "project_id": server.get("project_id") or "",
        "enabled": server.get("enabled", True),
        "platform": platform,
        "graph_role": "consumer",
        "base_url": inferred_base,
        "spec_url": str(src.get("url") or ""),
        "spec_file": str(src.get("file") or ""),
        "verify_tls": bool(src.get("verify_tls", True)),
        "auto_sync_graph": True,
        "auto_plan_new_endpoints": False,
        "security": {
            "type": sec_type,
            "idp_name": "WSO2 Identity Server" if sec_type == "wso2_is" else "",
            "token_url": str(auth.get("token_url") or ""),
            "scope": str(auth.get("scope") or wso2.get("scope") or ""),
            "api_key_name": "X-API-Key",
            "api_key_in": "header",
            "extra_headers": {},
        },
        "wso2": Wso2Config(**{k: v for k, v in wso2.items() if k in Wso2Config.model_fields}).model_dump(),
        "scan": ScanConfig(**{k: v for k, v in (server.get("scan") or {}).items() if k in ScanConfig.model_fields}).model_dump(),
        "plan": PlanConfig(**{k: v for k, v in (server.get("plan") or {}).items() if k in PlanConfig.model_fields}).model_dump(),
        "legacy_migrated": True,
    }


def _project_or_400(conn: Any, pid: str) -> dict[str, Any]:
    p = row(conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone())
    if not p:
        raise HTTPException(400, f"Proyecto '{pid}' no existe")
    return p


def _find(mid: str) -> tuple[dict[str, Any], dict[str, Any]]:
    reg = _load_registry()
    for m in reg.get("managers", []):
        if m.get("id") == mid:
            return reg, m
    raise HTTPException(404, f"Integración API Manager '{mid}' no encontrada")


def _public(mgr: dict[str, Any]) -> dict[str, Any]:
    out = dict(mgr)
    rid = es.apim_route_id(mgr["id"])
    out["secrets"] = oas.secret_status(mgr["id"])
    out["egress"] = es.egress_public(rid, mgr.get("egress"))
    out["egress_label"] = egress.route_label(rid)
    out["tls_trusted"] = tls_trust.trusted_public(rid)
    pid = mgr.get("project_id") or ""
    st = oas.load_state(pid, mgr["id"]) if pid else {}
    out["last_run"] = {
        k: st.get(k)
        for k in ("at", "api", "counts", "source_used", "graph_contracts", "resolved_base_url")
        if st.get(k) is not None
    } or None
    out["planned_count"] = len(st.get("planned") or {})
    return out


def _check_egress(mid: str | None, current_route: dict[str, Any] | None, route: dict, password: str | None) -> dict[str, Any]:
    known = es.known_interfaces_for(current_route)
    has_saved = bool(es.proxy_password(es.apim_route_id(mid))) if mid else False
    try:
        return es.validate_egress(route, password, known, has_saved_password=has_saved)
    except es.EgressInvalid as e:
        raise HTTPException(
            422,
            [{"loc": ["body", "egress", *e.field.split(".")], "field": e.field, "msg": str(e), "type": "value_error"}],
        ) from None


def _save_egress_secret(mid: str, clean_route: dict[str, Any], password: str | None) -> None:
    key = es.apim_proxy_password_key(mid)
    if clean_route["mode"] != "proxy" or clean_route["proxy"]["auth"] == "none":
        secrets.put(key, "")
    elif password is not None:
        secrets.put(key, password)
    egress_routes.sync_wanted()


def _validate(mgr: dict[str, Any]) -> None:
    plat = mgr.get("platform") or "swagger_url"
    if plat in ("swagger_url", "api_gateway") and not re.match(r"^https?://", mgr.get("spec_url") or ""):
        raise HTTPException(400, "La URL del contrato debe empezar por http:// o https://")
    if plat == "file" and not (mgr.get("spec_file") or "").strip():
        raise HTTPException(400, "Indica el archivo del contrato (ruta absoluta o relativa al proyecto)")
    if plat == "wso2" and not re.match(r"^https?://", (mgr.get("wso2") or {}).get("am_url") or ""):
        raise HTTPException(400, "Indica la dirección del API Manager de WSO2 (https://…)")
    if mgr.get("base_url") and not re.match(r"^https?://", str(mgr["base_url"])):
        raise HTTPException(400, "La URL base del API Manager debe empezar por http:// o https://")
    sec = mgr.get("security") or {}
    if sec.get("type") in ("oauth2_client_credentials", "oauth2_password") and not re.match(r"^https?://", sec.get("token_url") or ""):
        raise HTTPException(400, "Indica la URL de token del proveedor de identidad (https://…)")
    for pat in (mgr.get("scan") or {}).get("ignore", []):
        try:
            re.compile(pat)
        except re.error as exc:
            raise HTTPException(400, f"Patrón de ignorar no válido «{pat}»: {exc}") from exc
    for d in (mgr.get("scan") or {}).get("dirs", []):
        if Path(d).is_absolute() or ".." in Path(d).parts:
            raise HTTPException(400, f"Las carpetas a revisar son relativas al proyecto: «{d}»")


def _apply_fields(mgr: dict[str, Any], body: ApiManagerIn) -> None:
    for k in (
        "name",
        "description",
        "enabled",
        "platform",
        "graph_role",
        "base_url",
        "spec_url",
        "spec_file",
        "verify_tls",
        "auto_sync_graph",
        "auto_plan_new_endpoints",
    ):
        val = getattr(body, k)
        if val is not None:
            mgr[k] = val.strip() if isinstance(val, str) else val
    for k in ("security", "wso2", "scan", "plan"):
        val = getattr(body, k)
        if val is not None:
            mgr[k] = val.model_dump()


def list_managers(project_id: Optional[str] = None) -> dict[str, Any]:
    reg = _load_registry()
    items = reg.get("managers", [])
    if project_id:
        items = [m for m in items if m.get("project_id") == project_id]
    legacy = _legacy_openapi_servers()
    if project_id:
        legacy = [s for s in legacy if s.get("project_id") == project_id]
    return {
        "managers": [_public(m) for m in items],
        "legacy_count": len(legacy),
        "legacy_ids": [s["id"] for s in legacy],
    }


def get_manager(mid: str) -> dict[str, Any]:
    return _public(_find(mid)[1])


def create_manager(body: ApiManagerIn) -> dict[str, Any]:
    if not body.project_id:
        raise HTTPException(400, "Elige el proyecto del contrato")
    with session() as conn:
        proj = _project_or_400(conn, body.project_id)
    reg = _load_registry()
    taken = {m["id"] for m in reg.get("managers", [])}
    mid, n = f"apim-{proj['id']}", 2
    while mid in taken:
        mid, n = f"apim-{proj['id']}-{n}", n + 1

    clean_egress: dict[str, Any] | None = None
    password = body.proxy_password or None
    if body.egress is not None or password:
        clean_egress = _check_egress(None, None, body.egress or {"mode": "system"}, password)

    mgr: dict[str, Any] = {
        "id": mid,
        "name": body.name or f"API Manager · {proj['name']}",
        "description": body.description or "",
        "project_id": proj["id"],
        "enabled": True if body.enabled is None else body.enabled,
        "platform": body.platform or "swagger_url",
        "graph_role": body.graph_role or "consumer",
        "base_url": (body.base_url or "").strip(),
        "spec_url": (body.spec_url or "").strip(),
        "spec_file": (body.spec_file or "").strip(),
        "verify_tls": True if body.verify_tls is None else body.verify_tls,
        "auto_sync_graph": True if body.auto_sync_graph is None else body.auto_sync_graph,
        "auto_plan_new_endpoints": bool(body.auto_plan_new_endpoints),
        "security": SecurityConfig().model_dump(),
        "wso2": Wso2Config().model_dump(),
        "scan": ScanConfig().model_dump(),
        "plan": PlanConfig().model_dump(),
        "egress": clean_egress or {"mode": "system"},
    }
    _apply_fields(mgr, body)
    _validate(mgr)
    reg.setdefault("managers", []).append(mgr)
    _save_registry(reg)
    oas.set_secrets(mid, body.secrets, body.clear_secrets)
    if clean_egress is not None:
        _save_egress_secret(mid, clean_egress, password)
    publish("integration.updated", {"id": mid, "kind": "api_manager"})
    return _public(mgr)


def update_manager(mid: str, body: ApiManagerIn) -> dict[str, Any]:
    reg, mgr = _find(mid)
    if body.project_id and body.project_id != mgr.get("project_id"):
        with session() as conn:
            _project_or_400(conn, body.project_id)
        mgr["project_id"] = body.project_id
    candidate = {**mgr}
    _apply_fields(candidate, body)
    clean_egress: dict[str, Any] | None = None
    password = body.proxy_password or None
    if body.egress is not None or password:
        raw_route = body.egress if body.egress is not None else (mgr.get("egress") or {"mode": "system"})
        clean_egress = _check_egress(mid, mgr.get("egress"), raw_route, password)
        candidate["egress"] = clean_egress
    _validate(candidate)
    mgr.clear()
    mgr.update(candidate)
    _save_registry(reg)
    oas.set_secrets(mid, body.secrets, body.clear_secrets)
    if clean_egress is not None:
        _save_egress_secret(mid, clean_egress, password)
    publish("integration.updated", {"id": mid, "kind": "api_manager"})
    return _public(mgr)


def delete_manager(mid: str) -> dict[str, Any]:
    reg, _ = _find(mid)
    reg["managers"] = [m for m in reg.get("managers", []) if m.get("id") != mid]
    _save_registry(reg)
    oas.forget(mid)
    tls_trust.forget(es.apim_route_id(mid))
    egress_routes.sync_wanted()
    publish("integration.updated", {"id": mid, "kind": "api_manager", "deleted": True})
    return {"deleted": mid}


def migrate_legacy(remove_from_mcps: bool = True) -> dict[str, Any]:
    """Migra los conectores `type: openapi` de `mcps.json` a `api_managers.json` preservando sus secretos del llavero."""
    legacy = _legacy_openapi_servers()
    reg = _load_registry()
    existing_ids = {m["id"] for m in reg.get("managers", [])}
    migrated: list[str] = []
    skipped: list[str] = []

    for srv in legacy:
        if srv["id"] in existing_ids:
            skipped.append(srv["id"])
            continue
        reg.setdefault("managers", []).append(_from_legacy_openapi(srv))
        existing_ids.add(srv["id"])
        migrated.append(srv["id"])

    if migrated:
        _save_registry(reg)

    removed_from_mcps: list[str] = []
    if remove_from_mcps and legacy:
        mcp_reg = mcps_service._load_registry()
        mcps_service._backup(mcp_reg)
        kept = []
        for s in mcp_reg.get("servers", []):
            if s.get("type") == "openapi":
                removed_from_mcps.append(s["id"])
            else:
                kept.append(s)
        mcp_reg["servers"] = kept
        mcps_service._save_registry(mcp_reg)
        publish("mcp.updated", {"migrated_openapi": removed_from_mcps})

    if migrated or removed_from_mcps:
        publish("integration.updated", {"kind": "api_manager", "migrated": migrated})
    return {
        "migrated": migrated,
        "skipped": skipped,
        "removed_from_mcps": removed_from_mcps,
        "total_managers": len(reg.get("managers", [])),
    }


# ───────────────────────── autenticación multi-IdP ─────────────────────────


def _as_legacy_cfg(mgr: dict[str, Any]) -> dict[str, Any]:
    """Adapta la configuración de `ApiManager` al formato que consume `openapi_sync` para análisis y WSO2."""
    plat = mgr.get("platform") or "swagger_url"
    sec = mgr.get("security") or {}
    return {
        "id": mgr["id"],
        "name": mgr.get("name") or mgr["id"],
        "project_id": mgr.get("project_id") or "",
        "source": {
            "kind": "wso2" if plat == "wso2" else ("file" if plat == "file" else "url"),
            "url": mgr.get("spec_url") or "",
            "file": mgr.get("spec_file") or "",
            "verify_tls": bool(mgr.get("verify_tls", True)),
        },
        "auth": {
            "mode": "client_credentials" if sec.get("type") == "oauth2_client_credentials" else (
                sec.get("type") if sec.get("type") in ("none", "bearer", "basic") else "none"
            ),
            "token_url": sec.get("token_url") or "",
            "scope": sec.get("scope") or "",
        },
        "wso2": mgr.get("wso2") or Wso2Config().model_dump(),
        "scan": mgr.get("scan") or ScanConfig().model_dump(),
        "plan": mgr.get("plan") or PlanConfig().model_dump(),
    }


def _oauth2_password_token(mgr: dict[str, Any], log: list[str]) -> str:
    sec = mgr.get("security") or {}
    token_url = str(sec.get("token_url") or "").strip()
    if not token_url:
        raise oas.OpenApiError("Falta la URL de token (token_url) para OAuth2 Password")
    cid = mgr["id"]
    rid = es.apim_route_id(cid)
    user, pwd = oas.secret(cid, "username"), oas.secret(cid, "password")
    cli, csec = oas.secret(cid, "client_id"), oas.secret(cid, "client_secret")
    if not (user and pwd):
        raise oas.OpenApiError("Faltan usuario o contraseña en el llavero para OAuth2 Password")
    verify = bool(mgr.get("verify_tls", True))
    form: dict[str, str] = {"grant_type": "password", "username": user, "password": pwd}
    if sec.get("scope"):
        form["scope"] = str(sec["scope"])
    tok = None
    if cli and csec:
        tok = oas._token(token_url, form, oas._basic(cli, csec), verify, log, route_id=rid) or oas._token(
            token_url, {**form, "client_id": cli, "client_secret": csec}, None, verify, log, route_id=rid
        )
    elif cli:
        tok = oas._token(token_url, {**form, "client_id": cli}, None, verify, log, route_id=rid)
    else:
        tok = oas._token(token_url, form, None, verify, log, route_id=rid)
    if not tok:
        raise oas.OpenApiError("El proveedor de identidad rechazó las credenciales OAuth2 Password")
    return tok


def _build_auth_headers_and_query(
    mgr: dict[str, Any],
    *,
    allow_dcr: bool = False,
    log: list[str] | None = None,
) -> tuple[dict[str, str], dict[str, str]]:
    """Construye cabeceras y query params de autenticación según el IdP configurado (sin exponer secretos)."""
    attempts = log if log is not None else []
    sec = mgr.get("security") or {}
    stype = str(sec.get("type") or "none")
    cid = mgr["id"]
    verify = bool(mgr.get("verify_tls", True))
    headers: dict[str, str] = {str(k): str(v) for k, v in (sec.get("extra_headers") or {}).items() if k and v}
    query: dict[str, str] = {}

    if stype == "none":
        return headers, query
    if stype == "bearer":
        tok = oas.secret(cid, "token")
        if not tok:
            raise oas.OpenApiError("Falta el token Bearer en el llavero para esta integración")
        headers["Authorization"] = f"Bearer {tok}"
        return headers, query
    if stype == "api_key":
        key_val = oas.secret(cid, "api_key") or oas.secret(cid, "token")
        if not key_val:
            raise oas.OpenApiError("Falta la API Key en el llavero para esta integración")
        key_name = str(sec.get("api_key_name") or "X-API-Key").strip() or "X-API-Key"
        if sec.get("api_key_in") == "query":
            query[key_name] = key_val
        else:
            headers[key_name] = key_val
        return headers, query
    if stype == "basic":
        user, pwd = oas.secret(cid, "username"), oas.secret(cid, "password")
        if not (user and pwd):
            raise oas.OpenApiError("Faltan usuario o contraseña en el llavero para Basic Auth")
        headers["Authorization"] = oas._basic(user, pwd)
        return headers, query
    if stype == "oauth2_client_credentials":
        tok = oas._client_credentials(_as_legacy_cfg(mgr), cid, verify, route_id=es.apim_route_id(cid))
        headers["Authorization"] = f"Bearer {tok}"
        return headers, query
    if stype == "oauth2_password":
        tok = _oauth2_password_token(mgr, attempts)
        headers["Authorization"] = f"Bearer {tok}"
        return headers, query
    if stype == "wso2_is":
        legacy_cfg = _as_legacy_cfg(mgr)
        for tok in oas._wso2_tokens(legacy_cfg, cid, verify, allow_dcr, attempts, route_id=es.apim_route_id(cid)):
            headers["Authorization"] = f"Bearer {tok}"
            return headers, query
        user, pwd = oas.secret(cid, "username"), oas.secret(cid, "password")
        if user and pwd:
            headers["Authorization"] = oas._basic(user, pwd)
            return headers, query
        raise oas.OpenApiError("No se pudo obtener token desde WSO2 Identity Server / API Manager")
    return headers, query


def _fetch_spec(mgr: dict[str, Any], root: Path, *, allow_dcr: bool = False) -> tuple[dict[str, Any], list[str]]:
    log: list[str] = []
    plat = mgr.get("platform") or "swagger_url"
    rid = es.apim_route_id(mgr["id"])
    if plat == "file":
        return oas._fetch_file(_as_legacy_cfg(mgr), root), log
    if plat == "wso2":
        return oas._fetch_wso2(_as_legacy_cfg(mgr), mgr["id"], allow_dcr, log, route_id=rid), log

    url = str(mgr.get("spec_url") or "").strip()
    verify = bool(mgr.get("verify_tls", True))
    headers, q_auth = _build_auth_headers_and_query(mgr, allow_dcr=allow_dcr, log=log)
    if q_auth:
        parsed = urllib.parse.urlparse(url)
        existing_q = dict(urllib.parse.parse_qsl(parsed.query))
        existing_q.update(q_auth)
        url = urllib.parse.urlunparse(parsed._replace(query=urllib.parse.urlencode(existing_q)))
    status, body = oas._request(url, headers=headers, verify=verify, route_id=rid)
    log.append(f"GET {urllib.parse.urlparse(url).netloc}{urllib.parse.urlparse(url).path} → {status}")
    if status in (401, 403):
        raise oas.OpenApiError(f"El servidor respondió {status}: revisa la seguridad / IdP de la integración")
    if status != 200:
        raise oas.OpenApiError(f"El servidor respondió {status} al descargar el contrato OpenAPI/Swagger")
    data = oas._load_text(body.decode("utf-8", "replace"))
    if not isinstance(data, dict) or not oas.is_spec(data):
        raise oas.OpenApiError("La respuesta no es un contrato OpenAPI/Swagger válido")
    return data, log


def _resolve_base_url(mgr: dict[str, Any], spec: dict[str, Any] | None = None) -> str:
    if mgr.get("base_url"):
        return str(mgr["base_url"]).strip().rstrip("/")
    if spec:
        servers = spec.get("servers")
        if isinstance(servers, list) and servers:
            first = servers[0]
            if isinstance(first, dict) and isinstance(first.get("url"), str) and first["url"].startswith(("http://", "https://")):
                return first["url"].strip().rstrip("/")
        host = str(spec.get("host") or "").strip()
        if host:
            schemes = spec.get("schemes") or ["https"]
            scheme = schemes[0] if isinstance(schemes, list) and schemes else "https"
            bp = str(spec.get("basePath") or "").rstrip("/")
            return f"{scheme}://{host}{bp}"
    if mgr.get("platform") == "wso2" and (mgr.get("wso2") or {}).get("am_url"):
        return str(mgr["wso2"]["am_url"]).strip().rstrip("/")
    if mgr.get("spec_url"):
        u = urllib.parse.urlparse(str(mgr["spec_url"]))
        if u.scheme and u.netloc:
            return f"{u.scheme}://{u.netloc}"
    return ""


def _planned_signatures(conn: Any, project_id: str, state: dict[str, Any]) -> dict[str, str]:
    from app.modules.integrations.openapi_service import _planned_signatures as _oas_planned

    return _oas_planned(conn, project_id, state)


def _create_tasks_for_missing(
    mgr: dict[str, Any],
    proj: dict[str, Any],
    state: dict[str, Any],
    analysis: dict[str, Any],
    *,
    tags: list[str] | None = None,
    signatures: list[str] | None = None,
    sprint: str = "",
    priority: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    plan_cfg = mgr.get("plan") or {}
    wanted_sigs = set(signatures or [])
    created: list[dict[str, Any]] = []
    first = next_code(proj["id"])
    m = re.fullmatch(r"(.*?)(\d+)", first["code"])
    prefix, num, width = (m.group(1), int(m.group(2)), len(m.group(2))) if m else ("TSK-", 1, 3)
    legacy_cfg = _as_legacy_cfg(mgr)

    with session() as conn:
        for g in analysis["groups"]:
            if tags is not None and g["tag"] not in tags:
                continue
            eps = [e for e in g["endpoints"] if e["state"] == "missing" and (not wanted_sigs or e["signature"] in wanted_sigs)]
            if not eps:
                continue
            code = f"{prefix}{num:0{width}d}"
            num += 1
            n = len(eps)
            title = (
                f"API «{g['tag']}»: {eps[0]['summary'] or eps[0]['signature']}"
                if n == 1
                else f"API «{g['tag']}»: integrar {n} endpoints"
            )
            t = insert_task(
                conn,
                {
                    "project_id": proj["id"],
                    "code": code,
                    "title": title[:300],
                    "priority": priority or plan_cfg.get("priority") or "medium",
                    "agent": plan_cfg.get("agent") or "",
                    "sprint": sprint,
                    "tags": ["api-manager", "openapi", g["tag"]],
                    "description": oas.task_description(analysis["api"], g["tag"], eps, analysis["source_used"] or mgr["name"]),
                },
            )
            add_log(
                conn,
                project_id=proj["id"],
                task_id=t["id"],
                kind="status",
                agent="Spec2Ship Project Assistant",
                message=f"Tarea planificada desde API Manager «{mgr['name']}» ({n} endpoint{'s' if n != 1 else ''})",
            )
            subs = []
            for i, sub in enumerate(oas.subtasks(legacy_cfg, g["tag"], eps), 1):
                st = insert_task(
                    conn,
                    {
                        "project_id": proj["id"],
                        "parent_id": t["id"],
                        "code": f"{code}.{i}",
                        "position": i,
                        "title": sub["title"],
                        "description": sub["description"],
                        "agent": sub["agent"],
                        "priority": t["priority"],
                        "tags": ["api-manager", "openapi"],
                        "sprint": sprint,
                    },
                )
                subs.append(st)
            cx, hours = endpoints_classification(n)  # S2S-107: plan, complejidad y horas desde el principio
            t = attach_generated_plan(conn, t, subs, complexity=cx, hours=hours)
            for e in eps:
                state.setdefault("planned", {})[e["signature"]] = {"id": t["id"], "code": code, "at": now()}
            created.append({**t, "subtasks": subs, "endpoints": [e["signature"] for e in eps]})

    for t in created:
        publish("task.created", {k: v for k, v in t.items() if k != "subtasks"})
        for st in t["subtasks"]:
            publish("task.created", st)

    report = None
    if created:
        from app.modules.integrations.openapi_service import _report
        from app.modules.tasks import qa_standards as standards

        art_name = standards.standard_artifact_name(artifacts.project_prefix(proj["id"]), "spec", f"apim-{mgr['id']}", "md")
        report = artifacts.upsert(
            proj["id"],
            art_name,
            f"API Manager · {analysis['api']['title']}",
            "report",
            _report(analysis, created),
            tags=["api-manager", "openapi"],
        )
        publish("openapi.planned", {"id": mgr["id"], "project_id": proj["id"], "tasks": [t["code"] for t in created]})
    return created, report


# ───────────────────────── test / sync / plan / probe ─────────────────────────


def test_manager(mid: str, body: SyncManagerIn | None = None) -> dict[str, Any]:
    """Prueba conectividad + autenticación contra el API Manager / Swagger sin mutar el grafo."""
    _, mgr = _find(mid)
    opts = body or SyncManagerIn()
    with session() as conn:
        proj = _project_or_400(conn, mgr["project_id"])
    t0 = time.monotonic()
    try:
        spec, log = _fetch_spec(mgr, Path(proj["path"]).expanduser(), allow_dcr=opts.allow_dcr)
    except oas.OpenApiError as exc:
        return {
            "ok": False,
            "id": mid,
            "error": str(exc),
            "duration_ms": int((time.monotonic() - t0) * 1000),
        }
    eps = oas.endpoints(spec)
    info = spec.get("info") or {}
    return {
        "ok": True,
        "id": mid,
        "api": {"title": info.get("title") or mgr["name"], "version": str(info.get("version") or "")},
        "endpoints_count": len(eps),
        "resolved_base_url": _resolve_base_url(mgr, spec),
        "duration_ms": int((time.monotonic() - t0) * 1000),
        "attempts": log[-20:],
    }


def sync_manager(mid: str, body: SyncManagerIn | None = None) -> dict[str, Any]:
    """Descarga el contrato del API Manager/Swagger, actualiza el Grafo Neuronal y opcionalmente planifica endpoints nuevos."""
    _, mgr = _find(mid)
    opts = body or SyncManagerIn()
    ws = current_workspace_id()
    with session() as conn:
        proj = _project_or_400(conn, mgr["project_id"])
        state = oas.load_state(proj["id"], mid)
        planned = _planned_signatures(conn, proj["id"], state)

    root = Path(proj["path"]).expanduser()
    try:
        spec, log = _fetch_spec(mgr, root, allow_dcr=opts.allow_dcr)
    except oas.OpenApiError as exc:
        raise HTTPException(502, str(exc)) from exc

    legacy_cfg = _as_legacy_cfg(mgr)
    analysis = oas.analyze(legacy_cfg, spec, root, proj.get("analyzer") or "auto", planned)
    resolved_base = _resolve_base_url(mgr, spec)
    analysis["source_used"] = mgr.get("spec_url") or mgr.get("spec_file") or (mgr.get("wso2") or {}).get("am_url") or mgr["name"]
    analysis["attempts"] = log[-40:]

    state_by_sig = {e["signature"]: e["state"] for g in analysis["groups"] for e in g["endpoints"]}
    direction = "exposes" if mgr.get("graph_role") == "provider" else "consumes"
    sec = mgr.get("security") or {}

    graph_summary: dict[str, Any] = {"contracts_detected": 0, "nodes_created": 0, "edges_upserted": 0, "breaking_changes": []}
    ingested_node_ids: list[str] = []
    if mgr.get("auto_sync_graph", True):
        artifacts_list = extract_openapi_artifacts(
            spec,
            direction=direction,
            source_file=f"api-manager:{mid}",
            base_url=resolved_base,
            extra_meta={
                "api_manager_id": mid,
                "api_manager_name": mgr.get("name") or mid,
                "platform": mgr.get("platform") or "swagger_url",
                "security_type": sec.get("type") or "none",
                "idp_name": sec.get("idp_name") or "",
                "authoritative_spec": True,
            },
            state_by_signature=state_by_sig,
        )
        with session() as conn:
            graph_summary = canonical_resolver.resolve_and_persist(
                conn,
                workspace_id=ws,
                project_id=proj["id"],
                project_row=proj,
                artifacts=artifacts_list,
                env=opts.env,
                branch="",
                prune_sync=False,
            )
        ingested_node_ids = [f"canonical:{canonical_resolver.normalize_artifact_key(a)}" for a in artifacts_list[:24]]
        publish("graph.updated", {"project_id": proj["id"], "api_manager_id": mid, "ingested": graph_summary["contracts_detected"]})
        publish_agent_activity({
                "action": "sync_api_manager",
                "project_id": proj["id"],
                "node_id": f"project:{proj['id']}",
                "node_ids": [f"project:{proj['id']}", *ingested_node_ids],
            },
        )

    should_plan = opts.auto_plan if opts.auto_plan is not None else bool(mgr.get("auto_plan_new_endpoints"))
    created_tasks: list[dict[str, Any]] = []
    report = None
    if should_plan and analysis["counts"]["missing"] > 0:
        created_tasks, report = _create_tasks_for_missing(mgr, proj, state, analysis, sprint=opts.sprint)

    state.update(
        at=now(),
        api=analysis["api"],
        counts=analysis["counts"],
        source_used=analysis["source_used"],
        resolved_base_url=resolved_base,
        graph_contracts=graph_summary["contracts_detected"],
    )
    oas.save_state(proj["id"], mid, state)
    publish("integration.updated", {"id": mid, "kind": "api_manager", "synced": True})

    return {
        "id": mid,
        "project_id": proj["id"],
        "resolved_base_url": resolved_base,
        "api": analysis["api"],
        "counts": analysis["counts"],
        "groups": analysis["groups"],
        "scanned": analysis["scanned"],
        "code_paths": analysis["code_paths"],
        "attempts": analysis["attempts"],
        "graph": graph_summary,
        "auto_planned_tasks": [
            {"id": t["id"], "code": t["code"], "title": t["title"], "endpoints": t["endpoints"], "subtasks": len(t["subtasks"])}
            for t in created_tasks
        ],
        "artifact": report and report.get("name"),
    }


def plan_manager(mid: str, body: PlanManagerIn | None = None) -> dict[str, Any]:
    """Planifica tareas en Spec2Ship para endpoints pendientes detectados en el API Manager."""
    _, mgr = _find(mid)
    opts = body or PlanManagerIn()
    with session() as conn:
        proj = _project_or_400(conn, mgr["project_id"])
        state = oas.load_state(proj["id"], mid)
        planned = _planned_signatures(conn, proj["id"], state)

    root = Path(proj["path"]).expanduser()
    try:
        spec, log = _fetch_spec(mgr, root, allow_dcr=opts.allow_dcr)
    except oas.OpenApiError as exc:
        raise HTTPException(502, str(exc)) from exc

    analysis = oas.analyze(_as_legacy_cfg(mgr), spec, root, proj.get("analyzer") or "auto", planned)
    analysis["source_used"] = mgr.get("spec_url") or mgr.get("spec_file") or (mgr.get("wso2") or {}).get("am_url") or mgr["name"]
    analysis["attempts"] = log[-40:]
    created, report = _create_tasks_for_missing(
        mgr,
        proj,
        state,
        analysis,
        tags=opts.tags,
        signatures=opts.signatures,
        sprint=opts.sprint,
        priority=opts.priority,
    )
    state["at"] = now()
    oas.save_state(proj["id"], mid, state)
    return {
        "id": mid,
        "project_id": proj["id"],
        "created": [
            {"id": t["id"], "code": t["code"], "title": t["title"], "endpoints": t["endpoints"], "subtasks": len(t["subtasks"])}
            for t in created
        ],
        "artifact": report and report.get("name"),
        "counts": analysis["counts"],
    }


def probe_endpoint(mid: str, body: ProbeEndpointIn, *, human_confirmed: bool = False) -> dict[str, Any]:
    """Ejecuta una prueba HTTP real autenticada contra un endpoint del API Manager / Swagger.

    Salvaguardas (S2S-087 · CA-03):
    - Solo llama al origen (esquema, host y puerto) de la URL base de la integración: las credenciales del IdP
      nunca se adjuntan a una URL de otro dominio, aunque el `path` sea una URL completa.
    - Las cabeceras con credenciales no se reenvían si el servidor redirige (`oas.build_request`).
    - Los métodos que modifican datos (POST/PUT/PATCH/DELETE) exigen `human_confirmed`, que solo da un navegador
      emparejado con el panel; un agente (token Bearer o MCP) solo puede hacer GET/HEAD/OPTIONS.
    """
    if body.method not in SAFE_PROBE_METHODS and not human_confirmed:
        raise HTTPException(
            403,
            "Las pruebas que modifican datos (POST, PUT, PATCH, DELETE) solo se lanzan desde un navegador "
            "emparejado con el panel; un agente solo puede usar GET, HEAD u OPTIONS",
        )
    _, mgr = _find(mid)
    pid = mgr.get("project_id") or ""
    st = oas.load_state(pid, mid) if pid else {}
    base = _resolve_base_url(mgr) or str(st.get("resolved_base_url") or "").rstrip("/")
    if not base:
        raise HTTPException(400, "Esta integración no tiene URL base configurada para probar endpoints en vivo")

    raw_path = body.path.strip()
    for pk, pv in body.path_params.items():
        raw_path = raw_path.replace("{" + pk + "}", urllib.parse.quote(pv, safe=""))
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", raw_path) or raw_path.startswith("//"):
        target_url = raw_path
    else:
        target_url = base + ("/" + raw_path.lstrip("/"))
    if _origin(target_url) != _origin(base):
        raise HTTPException(
            400,
            f"La sonda solo puede llamar a la URL base de la integración ({base}); "
            "no se envían credenciales a otros dominios",
        )

    log: list[str] = []
    try:
        auth_headers, auth_query = _build_auth_headers_and_query(mgr, allow_dcr=body.allow_dcr, log=log)
    except oas.OpenApiError as exc:
        raise HTTPException(502, str(exc)) from exc

    merged_query = {**auth_query, **body.query_params}
    if merged_query:
        parsed = urllib.parse.urlparse(target_url)
        q_cur = dict(urllib.parse.parse_qsl(parsed.query))
        q_cur.update(merged_query)
        target_url = urllib.parse.urlunparse(parsed._replace(query=urllib.parse.urlencode(q_cur)))

    req_headers = {**auth_headers, **body.headers}
    payload_bytes: bytes | None = None
    if body.body is not None and body.method not in ("GET", "HEAD"):
        if isinstance(body.body, (dict, list)):
            payload_bytes = json.dumps(body.body, ensure_ascii=False).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
        else:
            payload_bytes = str(body.body).encode("utf-8")

    verify = bool(mgr.get("verify_tls", True))
    ctx = None if verify else ssl._create_unverified_context()  # noqa: SLF001
    rid = es.apim_route_id(mid)
    req = oas.build_request(target_url, method=body.method, headers=req_headers, data=payload_bytes)
    t0 = time.monotonic()
    status_code = 0
    resp_headers: dict[str, str] = {}
    raw_resp = b""
    error_msg = ""
    try:
        with egress.open_url(rid, req, timeout=body.timeout, context=ctx) as resp:
            status_code = int(getattr(resp, "status", 200))
            resp_headers = {
                k: ("••••" if _SENSITIVE_HEADER_RE.search(k) else v)
                for k, v in resp.headers.items()
            }
            raw_resp = resp.read(24576)
    except egress.EgressRouteError as exc:
        error_msg = exc.message
    except urllib.error.HTTPError as exc:
        status_code = exc.code
        resp_headers = {
            k: ("••••" if _SENSITIVE_HEADER_RE.search(k) else v)
            for k, v in (exc.headers.items() if exc.headers else [])
        }
        raw_resp = exc.read(24576) if hasattr(exc, "read") else b""
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        error_msg = str(getattr(exc, "reason", exc))

    duration_ms = int((time.monotonic() - t0) * 1000)
    resp_text = raw_resp.decode("utf-8", "replace")
    resp_json = None
    try:
        resp_json = json.loads(resp_text) if resp_text.strip() else None
    except json.JSONDecodeError:
        resp_json = None

    # Redactar query params de API Key en la URL devuelta
    safe_url = target_url
    if auth_query:
        parsed = urllib.parse.urlparse(target_url)
        q_safe = {k: ("••••" if k in auth_query else v) for k, v in urllib.parse.parse_qsl(parsed.query)}
        safe_url = urllib.parse.urlunparse(parsed._replace(query=urllib.parse.urlencode(q_safe)))

    norm_path = canonical_resolver.normalize_api_path(body.path)
    ckey = f"api:rest:{body.method}:{norm_path}"
    publish_agent_activity({
            "action": "test_api_endpoint",
            "project_id": pid,
            "node_id": f"canonical:{ckey}",
            "node_ids": [f"project:{pid}", f"canonical:{ckey}"] if pid else [f"canonical:{ckey}"],
        },
    )

    return {
        "ok": (200 <= status_code < 400) and not error_msg,
        "id": mid,
        "project_id": pid,
        "method": body.method,
        "url": safe_url,
        "canonical_key": ckey,
        "auth_type": (mgr.get("security") or {}).get("type") or "none",
        "status_code": status_code,
        "duration_ms": duration_ms,
        "response_headers": resp_headers,
        "response_json": resp_json,
        "response_text": resp_text[:8000] if resp_json is None else "",
        "error": error_msg or None,
        "attempts": log[-15:],
    }


# ───────────────────────── S2S-083: prueba de ruta y confianza TLS ─────────────────────────


def _only_paired_panel(request: Request) -> None:
    from app.core import panel_session

    if not panel_session.valid(request.cookies.get(panel_session.COOKIE)):
        raise HTTPException(403, "Confiar en un certificado solo se puede desde un navegador emparejado con el panel")


def _route_fix(route: dict[str, Any]) -> dict[str, Any] | None:
    iface = route.get("interface") if route["mode"] == "interface" else (route.get("proxy") or {}).get("via_interface")
    if not iface:
        return None
    st = egress_routes.status()
    return {
        "kind": "route",
        "interface": iface,
        "supported": st["supported"],
        "installed": st["installed"],
        "allowed": iface in st["allowed"],
        "active": iface in st["active"],
    }


def _tls_report(rid: str, host: str, port: int, status: str, reason: str) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": status == "ok", "status": status, "reason": reason, "trusted": tls_trust.trusted_public(rid)}
    if status == "untrusted":
        try:
            chain = tls_trust.peer_chain(rid, host, port)
        except (ni.EgressError, OSError, ssl.SSLError):
            chain = []
        out["chain"] = [tls_trust.cert_info(d) for d in chain]
        top = tls_trust.proposed(chain)
        out["proposed"] = tls_trust.cert_info(top) if top else None
    return out


def _https_target(mid: str) -> tuple[dict[str, Any], str, str, int]:
    _, mgr = _find(mid)
    target_url = es.apim_primary_url(mgr)
    if not target_url:
        raise HTTPException(400, "Esta integración no tiene dirección de servidor para probar la ruta")
    u = urllib.parse.urlsplit(target_url)
    if u.scheme != "https" or not u.hostname:
        raise HTTPException(400, "La conexión no usa HTTPS")
    return mgr, es.apim_route_id(mid), u.hostname, u.port or 443


def test_egress(mid: str, request: Request) -> dict[str, Any]:
    """Prueba la ruta guardada de un API Manager: conexión TCP por esa ruta, saludo TLS (si HTTPS y verify_tls)
    y prueba del contrato por la misma ruta."""
    _, mgr = _find(mid)
    target_url = es.apim_primary_url(mgr)
    if not target_url:
        raise HTTPException(400, "Esta integración no tiene dirección de servidor para probar la ruta")
    u = urllib.parse.urlsplit(target_url)
    host = u.hostname or ""
    if not host:
        raise HTTPException(400, "Esta integración no tiene dirección de servidor para probar la ruta")
    port = u.port or (443 if u.scheme == "https" else 80)
    rid = es.apim_route_id(mid)
    route = es.get_egress(rid)
    out: dict[str, Any] = {
        "id": mid,
        "mode": route["mode"],
        "route": localize(egress.route_label(rid), request.headers),
        "host": host,
        "port": port,
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    t0 = time.monotonic()
    try:
        sock, info = gw.dial_info(rid, host, port)
    except (ni.EgressError, OSError) as e:
        code = e.code if isinstance(e, ni.EgressError) else "connect"
        err = egress.EgressRouteError(rid, code, getattr(e, "detail", ""))
        fix = _route_fix(route) if code == "interface-no-route" else None
        if code == "dns-blocked" and route["mode"] == "interface":
            fix = {"kind": "server-ip", "interface": route["interface"]}
        return {
            **out,
            "ok": False,
            "stage": "route",
            "code": code,
            "error": localize(err.message, request.headers),
            **({"fix": fix} if fix else {}),
        }

    out.update(
        latency_ms=round((time.monotonic() - t0) * 1000),
        local_ip=info.get("local_ip", ""),
        remote_ip=info.get("remote_ip", ""),
        interface=info.get("interface", ""),
        interface_label=info.get("label", ""),
        dns=info.get("dns") or [],
        **({"server_ip": info["server_ip"]} if info.get("server_ip") else {}),
    )
    if route["mode"] == "proxy":
        out["proxy_auth"] = route["proxy"]["auth"]

    verify_tls = bool(mgr.get("verify_tls", True))
    if u.scheme != "https" or not verify_tls:
        sock.close()
    else:
        status, reason = tls_trust.check(rid, host, port, sock=sock)
        out["tls"] = _tls_report(rid, host, port, status, reason)
        if status == "untrusted":
            msg = f"Conexión «{mgr['name']}»: el servidor presenta un certificado que no es de confianza ({reason})"
            return {**out, "ok": False, "stage": "tls", "code": "tls-untrusted", "error": localize(msg, request.headers)}

    if mgr.get("platform") == "file":
        return {**out, "ok": True, "stage": "route", "api": None}

    res = test_manager(mid)
    if res.get("ok"):
        title = (res.get("api") or {}).get("title") or mgr["name"]
        detail = f"{title} ({res.get('endpoints_count', 0)} endpoints)"
        return {**out, "ok": True, "stage": "api", "api": {"ok": True, "detail": detail}}
    detail = str(res.get("error") or "No se pudo conectar")
    return {**out, "ok": False, "stage": "api", "api": {"ok": False, "detail": localize(detail, request.headers)}}


def trust_tls(mid: str, body: TlsTrustIn, request: Request) -> dict[str, Any]:
    _only_paired_panel(request)
    mgr, rid, host, port = _https_target(mid)
    try:
        chain = tls_trust.peer_chain(rid, host, port)
    except (ni.EgressError, OSError, ssl.SSLError) as e:
        raise HTTPException(502, f"No se pudo leer el certificado de {mgr['name']}: {getattr(e, 'detail', '') or e}")
    der = next((d for d in chain if tls_trust.same_fingerprint(tls_trust.fingerprint(d), body.sha256)), None)
    if der is None:
        raise HTTPException(409, "El servidor presenta ahora otro certificado: vuelve a probar la ruta y revísalo")
    before = tls_trust.trusted(rid)
    tls_trust.save(rid, der)
    status, reason = tls_trust.check(rid, host, port)
    if status != "ok":
        if before:
            tls_trust.save(rid, tls_trust.parse_certificates(before["pem"])[0])
        else:
            tls_trust.forget(rid)
        raise HTTPException(400, f"Confiar en ese certificado no basta: {reason}")
    return {"trusted": tls_trust.trusted_public(rid), "tls": {"ok": True, "status": "ok", "reason": ""}}


def import_tls(mid: str, body: TlsImportIn, request: Request) -> dict[str, Any]:
    _only_paired_panel(request)
    _, rid, host, port = _https_target(mid)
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
    tls_trust.save(rid, roots[0] if roots else ders[0])
    status, reason = tls_trust.check(rid, host, port)
    return {"trusted": tls_trust.trusted_public(rid), "tls": {"ok": status == "ok", "status": status, "reason": reason}}


def untrust_tls(mid: str, request: Request) -> dict[str, Any]:
    _only_paired_panel(request)
    _find(mid)
    tls_trust.forget(es.apim_route_id(mid))
    return {"trusted": None}
