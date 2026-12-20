"""S2S-083: almacenamiento, validación y resolución compartidos de rutas de salida (`egress`).

Unifica las rutas de salida de:
- Conexiones GitLab/GitHub (`settings["git_egress"][<id>]`, contraseña `conn_<id>_proxy_password`).
- Integradores API Managers & Swaggers (`api_managers.json` › `egress`, contraseña `openapi_<mid>_proxy_password`,
  identificados internamente como `apim:<mid>` para evitar cualquier colisión con ids de Git).
"""
from __future__ import annotations

import ipaddress
import json
import re
import urllib.parse
from pathlib import Path
from typing import Any

from app.core import config as core_config
from app.core import secrets

EGRESS_MODES = ("system", "interface", "proxy")
PROXY_AUTH = ("none", "basic", "digest", "ntlm")  # ntlm: S2S-127, solo NTLMv2
APIM_PREFIX = "apim:"

_HOST = re.compile(
    r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$"
)
_IFACE = re.compile(r"^[^\x00-\x1f\x7f]{1,128}$")


class EgressInvalid(ValueError):
    """Ruta de salida no válida: `field` es el campo del formulario (mode, interface, proxy.host…)."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


def apim_route_id(mid: str) -> str:
    return mid if mid.startswith(APIM_PREFIX) else f"{APIM_PREFIX}{mid}"


def is_apim_route(route_id: str | None) -> bool:
    return bool(route_id and route_id.startswith(APIM_PREFIX))


def apim_proxy_password_key(mid: str) -> str:
    clean = mid[len(APIM_PREFIX):] if mid.startswith(APIM_PREFIX) else mid
    return f"openapi_{clean}_proxy_password"


def _apim_registry_path() -> Path:
    return core_config.ORCH_ROOT / "api_managers.json"


def _all_apims() -> list[dict[str, Any]]:
    path = _apim_registry_path()
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        items = data.get("managers") if isinstance(data, dict) else None
        return [m for m in items if isinstance(m, dict) and m.get("id")] if isinstance(items, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def _load_apim(mid: str) -> dict[str, Any] | None:
    clean = mid[len(APIM_PREFIX):] if mid.startswith(APIM_PREFIX) else mid
    for m in _all_apims():
        if m.get("id") == clean:
            return m
    return None


def apim_primary_url(mgr: dict[str, Any]) -> str:
    """URL principal de un API Manager para «Probar ruta» y confianza TLS."""
    plat = mgr.get("platform") or "swagger_url"
    if plat == "wso2":
        return str((mgr.get("wso2") or {}).get("am_url") or mgr.get("base_url") or mgr.get("spec_url") or "").strip()
    if plat == "file":
        return str(mgr.get("base_url") or "").strip()
    return str(mgr.get("spec_url") or mgr.get("base_url") or "").strip()


def _apim_hosts(mgr: dict[str, Any]) -> set[str]:
    urls = [
        mgr.get("spec_url") or "",
        mgr.get("base_url") or "",
        (mgr.get("wso2") or {}).get("am_url") or "",
        (mgr.get("wso2") or {}).get("is_url") or "",
        (mgr.get("security") or {}).get("token_url") or "",
    ]
    out: set[str] = set()
    for raw in urls:
        host = (urllib.parse.urlsplit(str(raw)).hostname or "").lower()
        if host:
            out.add(host)
    return out


def normalize_egress(raw: Any) -> dict[str, Any]:
    """Normaliza una ruta guardada. Sin configuración: {"mode": "system"}."""
    if not isinstance(raw, dict) or raw.get("mode") not in EGRESS_MODES or raw.get("mode") == "system":
        return {"mode": "system"}
    if raw["mode"] == "interface":
        out: dict[str, Any] = {"mode": "interface", "interface": str(raw.get("interface") or "")}
        if raw.get("server_ip"):
            out["server_ip"] = str(raw["server_ip"])
        return out
    p = raw.get("proxy") if isinstance(raw.get("proxy"), dict) else {}
    return {
        "mode": "proxy",
        "proxy": {
            "host": str(p.get("host") or ""),
            "port": int(p.get("port") or 0),
            "auth": p.get("auth") if p.get("auth") in PROXY_AUTH else "none",
            "user": str(p.get("user") or ""),
            "via_interface": str(p.get("via_interface") or ""),
        },
    }


def _valid_host(host: str) -> bool:
    h = host[1:-1] if host.startswith("[") and host.endswith("]") else host
    try:
        ipaddress.ip_address(h)
        return True
    except ValueError:
        return bool(_HOST.match(host))


def _check_server_ip(value: object) -> str:
    """S2S-135: IP fija del servidor, opcional. Solo una IP literal: el nombre sigue siendo el del servidor (TLS)."""
    v = str(value or "").strip()
    if not v:
        return ""
    try:
        return str(ipaddress.ip_address(v[1:-1] if v.startswith("[") and v.endswith("]") else v))
    except ValueError:
        raise EgressInvalid("server_ip", "Escribe solo una IP (por ejemplo 10.50.0.204), sin nombre ni puerto") from None


def _check_interface(value: str, field: str, known: set[str] | None) -> str:
    v = (value or "").strip()
    if not v or not _IFACE.match(v):
        raise EgressInvalid(field, "Elige una red del equipo")
    if known is not None and v not in known:
        raise EgressInvalid(field, f"La red «{v}» no está en este equipo (¿VPN desconectada?)")
    return v


def validate_egress(
    data: dict,
    password: str | None,
    known_interfaces: set[str] | None,
    *,
    has_saved_password: bool = False,
) -> dict[str, Any]:
    """Normaliza y valida la ruta que llega del panel. `password` None = conservar la guardada.
    `known_interfaces` None = no comprobar que la red exista (pruebas)."""
    if not isinstance(data, dict):
        raise EgressInvalid("mode", "Ruta de salida no válida")
    mode = data.get("mode") or "system"
    if mode not in EGRESS_MODES:
        raise EgressInvalid("mode", f"Modo de salida desconocido: {mode}")
    if mode == "system":
        return {"mode": "system"}
    if mode == "interface":
        out: dict[str, Any] = {
            "mode": "interface",
            "interface": _check_interface(data.get("interface", ""), "interface", known_interfaces),
        }
        server_ip = _check_server_ip(data.get("server_ip"))
        if server_ip:
            out["server_ip"] = server_ip
        return out
    p = data.get("proxy") if isinstance(data.get("proxy"), dict) else {}
    host = str(p.get("host") or "").strip()
    if not host or "://" in host or "/" in host or "@" in host or not _valid_host(host):
        raise EgressInvalid("proxy.host", "Escribe solo el nombre o la IP del proxy, sin http://, ruta ni usuario")
    try:
        port = int(p.get("port"))
    except (TypeError, ValueError):
        port = 0
    if not 1 <= port <= 65535:
        raise EgressInvalid("proxy.port", "El puerto del proxy va de 1 a 65535")
    auth = p.get("auth") or "none"
    if auth not in PROXY_AUTH:
        raise EgressInvalid("proxy.auth", f"Autenticación desconocida: {auth}")
    user = str(p.get("user") or "").strip() if auth != "none" else ""
    if auth != "none":
        if not user or len(user) > 256 or any(ord(ch) < 32 for ch in user) or (auth == "basic" and ":" in user):
            raise EgressInvalid("proxy.user", "Escribe el usuario del proxy" + (" (sin «:»)" if ":" in user else ""))
        if auth == "ntlm" and (user.endswith("\\") or user.startswith("@") or user.endswith("@")):
            raise EgressInvalid("proxy.user", "Escribe el usuario como DOMINIO\\usuario o usuario@dominio")
        if not (password or (password is None and has_saved_password)):
            raise EgressInvalid("proxy.password", "Escribe la contraseña del proxy")
        if password is not None and any(ord(ch) < 32 for ch in password):
            raise EgressInvalid("proxy.password", "La contraseña del proxy tiene caracteres no válidos")
    via = str(p.get("via_interface") or "").strip()
    if via:
        via = _check_interface(via, "proxy.via_interface", known_interfaces)
    return {"mode": "proxy", "proxy": {"host": host, "port": port, "auth": auth, "user": user, "via_interface": via}}


def known_interfaces_for(current_route: dict[str, Any] | None = None) -> set[str]:
    """Redes del equipo más las ya guardadas en la ruta actual (para editar aunque la VPN esté desconectada)."""
    from app.modules.integrations import net_interfaces as ni

    known = {i.id for i in ni.list_interfaces()}
    if current_route:
        r = normalize_egress(current_route)
        known |= {r.get("interface", ""), (r.get("proxy") or {}).get("via_interface", "")} - {""}
    return known


# ── resolución unificada (GitLab/GitHub + API Managers) ─────────────────────────────────────────────────────────

def exists(route_id: str) -> bool:
    if is_apim_route(route_id):
        return _load_apim(route_id) is not None
    from app.modules.integrations import git_connections as gc

    return gc.get(route_id) is not None


def get_egress(route_id: str) -> dict[str, Any]:
    if is_apim_route(route_id):
        mgr = _load_apim(route_id)
        return normalize_egress(mgr.get("egress") if mgr else None)
    from app.modules.integrations import git_connections as gc

    return gc.egress(route_id)


def egress_public(route_id: str, raw: Any = None) -> dict[str, Any]:
    e = normalize_egress(raw) if raw is not None else get_egress(route_id)
    if e["mode"] == "proxy":
        e["proxy"]["has_password"] = bool(proxy_password(route_id))
    return e


def proxy_password(route_id: str) -> str:
    if is_apim_route(route_id):
        return secrets.get(apim_proxy_password_key(route_id))
    from app.modules.integrations import git_connections as gc

    return gc.proxy_password(route_id)


def display_name(route_id: str) -> str:
    if is_apim_route(route_id):
        mgr = _load_apim(route_id)
        return (mgr.get("name") if mgr else None) or route_id[len(APIM_PREFIX):]
    from app.modules.integrations import git_connections as gc

    conn = gc.get(route_id) or {}
    return conn.get("name") or route_id


def own_hosts(route_id: str) -> set[str]:
    if is_apim_route(route_id):
        mgr = _load_apim(route_id)
        return _apim_hosts(mgr) if mgr else set()
    from app.modules.integrations import git_connections as gc

    conn = gc.get(route_id) or {}
    own = (urllib.parse.urlsplit(conn.get("url") or "").hostname or conn.get("host") or "").lower()
    return {own} if own else set()


def apim_wanted_interfaces() -> set[str]:
    """Interfaces usadas por integradores API Manager («red concreta» o proxy alcanzado por una red)."""
    out: set[str] = set()
    for mgr in _all_apims():
        r = normalize_egress(mgr.get("egress"))
        iface = r.get("interface") if r["mode"] == "interface" else (r.get("proxy") or {}).get("via_interface")
        if iface:
            out.add(iface)
    return out
