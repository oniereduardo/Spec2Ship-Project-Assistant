"""S2S-128: permisos del token de GitLab/GitHub: qué le falta y dónde crear uno correcto.

Spec2Ship solo lee con el token (merge/pull requests, pipelines, el usuario): `git fetch` usa las credenciales git
del propio usuario, no este token.

- GitLab: `read_api` (o `api`). Un 403 con `insufficient_scope` (cuerpo JSON o `WWW-Authenticate`) dice qué permisos
  acepta la llamada; `GET /api/v4/personal_access_tokens/self` dice cuáles tiene el token.
- GitHub: token clásico, `repo` para repositorios privados (las cabeceras `X-OAuth-Scopes` y `X-Accepted-OAuth-Scopes`
  dicen qué tiene y qué pide la llamada); token detallado, permisos de lectura (`X-Accepted-GitHub-Permissions`).
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
from typing import Any, Mapping


GITLAB_READ = ("read_api", "api")       # cualquiera de los dos basta; se recomienda el de solo lectura
GITHUB_CLASSIC = "repo"                 # sin él, un token clásico solo ve repositorios públicos


def _split(value: str | None) -> list[str]:
    return [s for s in re.split(r"[\s,]+", value or "") if s]


def _header(headers: Mapping[str, str] | Any, name: str) -> str | None:
    if headers is None:
        return None
    get = getattr(headers, "get", None)
    return get(name) if get else None


# ── GitLab ──────────────────────────────────────────────────────────────────────────────────────────────────────

def gitlab_required_from_error(err: urllib.error.HTTPError, body: bytes | None = None) -> list[str]:
    """Permisos que acepta la llamada que dio 403 `insufficient_scope` (vacío si el 403 es por otra cosa)."""
    raw = body if body is not None else _read(err)
    try:
        data = json.loads(raw.decode("utf-8", errors="replace") or "null") if raw else None
    except ValueError:
        data = None
    if isinstance(data, dict) and data.get("error") == "insufficient_scope":
        return _split(data.get("scope")) or list(GITLAB_READ)
    auth = _header(err.headers, "WWW-Authenticate") or ""
    if 'error="insufficient_scope"' in auth:
        m = re.search(r'scope="([^"]*)"', auth)
        return _split(m.group(1) if m else "") or list(GITLAB_READ)
    return []


def gitlab_missing(scopes: list[str]) -> list[str]:
    return [] if set(scopes) & set(GITLAB_READ) else ["read_api"]


def recommend(required: list[str]) -> str:
    """El permiso que se pide al usuario entre los que acepta la llamada: el de solo lectura si vale."""
    for s in ("read_api", "read_user", "repo"):
        if s in required:
            return s
    return required[0] if required else "read_api"


def gitlab_token_url(base: str, version: str = "") -> str:
    """Página para crear el token con el permiso marcado. GitLab < 17 la tiene en /-/profile."""
    m = re.match(r"(\d+)", version or "")
    page = "/-/profile/personal_access_tokens" if m and int(m.group(1)) < 17 else \
        "/-/user_settings/personal_access_tokens"
    return f"{base.rstrip('/')}{page}?" + urllib.parse.urlencode({"name": "Spec2Ship", "scopes": "read_api"})


# ── GitHub ──────────────────────────────────────────────────────────────────────────────────────────────────────

def github_scopes(headers: Any) -> list[str] | None:
    """Permisos de un token clásico (cabecera X-OAuth-Scopes). None si no es clásico (detallado o de una app)."""
    v = _header(headers, "X-OAuth-Scopes")
    return None if v is None else _split(v)


def github_required_from_error(err: urllib.error.HTTPError) -> list[str]:
    """Lo que pide la llamada que falló: permisos clásicos o, con un token detallado, `permiso=nivel`."""
    accepted = _split(_header(err.headers, "X-Accepted-OAuth-Scopes"))
    if accepted:
        return accepted
    fine = _header(err.headers, "X-Accepted-GitHub-Permissions") or ""
    return [p.strip() for p in re.split(r"[;,]", fine) if p.strip()]


def github_web(api: str) -> str:
    """api.github.com → https://github.com; GitHub Enterprise https://ghe/api/v3 → https://ghe."""
    u = urllib.parse.urlsplit(api or "https://api.github.com")
    host = "github.com" if u.netloc.lower() == "api.github.com" else u.netloc
    return f"{u.scheme or 'https'}://{host}"


def github_token_url(api: str) -> str:
    return f"{github_web(api)}/settings/tokens/new?" + urllib.parse.urlencode(
        {"description": "Spec2Ship", "scopes": GITHUB_CLASSIC})


# ── común ───────────────────────────────────────────────────────────────────────────────────────────────────────

def token_url(conn: dict, version: str = "") -> str:
    return gitlab_token_url(conn["url"], version) if conn["provider"] == "gitlab" else github_token_url(conn["url"])


def required_from_error(conn: dict, err: urllib.error.HTTPError, body: bytes | None = None) -> list[str]:
    """Permisos que pedía la llamada que dio 403 por falta de permisos del token (vacío si el 403 es otra cosa)."""
    if err.code != 403:
        return []
    if conn["provider"] == "gitlab":
        return gitlab_required_from_error(err, body)
    return github_required_from_error(err)


def _read(err: urllib.error.HTTPError) -> bytes:
    try:
        return err.read() or b""
    except (OSError, ValueError):
        return b""
