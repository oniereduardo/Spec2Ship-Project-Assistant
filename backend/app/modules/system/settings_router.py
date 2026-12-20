import time
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from app.core import settings
from app.core import secrets
from app.core.events import publish
from app.core.security import LOCAL_ORIGIN

router = APIRouter(prefix="/api/settings", tags=["settings"])


class ReportPatch(BaseModel):
    language: Optional[Literal["es", "en"]] = None
    title: Optional[str] = Field(None, min_length=1, max_length=120)
    accent: Optional[str] = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    font: Optional[Literal["sans", "serif", "mono"]] = None
    density: Optional[Literal["compact", "normal", "airy"]] = None
    show_header: Optional[bool] = None
    show_footer: Optional[bool] = None
    logo_position: Optional[Literal["left", "center", "right", "none"]] = None
    logo_size: Optional[int] = Field(None, ge=16, le=120)


class SettingsPatch(BaseModel):
    backend_url: Optional[str] = None
    transport: Optional[Literal["sse", "poll"]] = None
    poll_s: Optional[Literal[2, 3, 5]] = None
    confirm_run: Optional[bool] = None
    density: Optional[Literal["comfy", "compact"]] = None
    theme: Optional[Literal["dark", "light"]] = None
    hidden_projects: Optional[list[str]] = None
    workspace: Optional[str] = None
    onboarded: Optional[bool] = None
    plan_review: Optional[Literal["never", "high", "always"]] = None
    disabled_agents: Optional[list[str]] = None
    auto_assign: Optional[bool] = None
    gitlab_url: Optional[str] = None
    gitlab_token: Optional[str] = Field(None, description="'' lo borra; nunca se devuelve")
    notifications: Optional[dict[str, bool]] = None
    github_url: Optional[str] = None
    github_token: Optional[str] = Field(None, description="'' lo borra; nunca se devuelve")
    report: Optional[ReportPatch] = None
    language: Optional[Literal["es", "en"]] = None

    @field_validator("gitlab_url", "github_url")
    @classmethod
    def https_only(cls, v):
        if v is not None and not v.startswith("https://"):
            raise ValueError("La dirección debe empezar por https://")
        return v.rstrip("/") if v else v

    @field_validator("backend_url")
    @classmethod
    def local_only(cls, v):
        if v is not None and not LOCAL_ORIGIN.match(v.rstrip("/")):
            raise ValueError("Solo direcciones locales (localhost / 127.0.0.1)")
        return v.rstrip("/") if v else v


def _public(cfg: dict) -> dict:
    now = time.time()
    return {
        **{k: v for k, v in cfg.items() if not settings.is_secret(k)},
        "report": {**settings.DEFAULTS["report"], **{k: v for k, v in (cfg.get("report") or {}).items() if k != "hours"}},
        "gitlab_configured": bool(secrets.get("gitlab_token")),
        "github_configured": bool(secrets.get("github_token")),
        "secrets_store": secrets.store(),
        "config_file": str(settings.CONFIG_FILE),
        "agents_seen": {a: round(now - t) for a, t in sorted(settings.agents_seen.items(), key=lambda x: -x[1])},
        "security": {"bind": "127.0.0.1", "origin_check": True, "client_header": "X-Orchestrator-Client"},
    }


def machine_utc_offset_min() -> int:
    """Desfase horario de esta máquina en minutos (S2S-112). El panel lo usa para agrupar por día con la hora del
    sistema: la tabla de zonas horarias del navegador puede no coincidir con la del sistema (p. ej., Cuba en 2026)."""
    from datetime import datetime
    off = datetime.now().astimezone().utcoffset()
    return int(off.total_seconds() // 60) if off is not None else 0


def _for(request: Request, cfg: dict) -> dict:
    """La clave Bearer solo se entrega mientras no haya navegadores emparejados, o a uno emparejado: así un proceso
    cualquiera no la obtiene con un GET abierto (los agentes la leen de config.json, como siempre)."""
    from app.core import panel_session
    out = _public(cfg)
    out["utc_offset_min"] = machine_utc_offset_min()
    if panel_session.active_count() and not panel_session.valid(request.cookies.get(panel_session.COOKIE)):
        out.pop("token", None)
    return out


@router.get("")
def get_settings(request: Request):
    return _for(request, settings.load())


@router.patch("")
def patch_settings(body: SettingsPatch, request: Request):
    patch = body.model_dump(exclude_none=True)
    for key in settings.SECRET_KEYS & patch.keys():  # los secretos van al almacén del sistema
        secrets.put(key, patch.pop(key))
    if "report" in patch:
        patch["report"] = {**settings.DEFAULTS["report"], **settings.load().get("report", {}), **patch["report"]}
    if "notifications" in patch:
        patch["notifications"] = {**settings.load().get("notifications", {}), **patch["notifications"]}
    if "workspace" in patch and not Path(patch["workspace"]).expanduser().is_dir():
        raise HTTPException(400, f"No existe la carpeta {patch['workspace']}")
    prev_disabled = set(settings.load().get("disabled_agents", []))
    new_disabled = set(patch["disabled_agents"]) if "disabled_agents" in patch else prev_disabled
    newly_disabled = new_disabled - prev_disabled
    newly_enabled = prev_disabled - new_disabled
    cfg = settings.update(patch)
    publish("settings.updated", {k: ("***" if settings.is_secret(k) else v) for k, v in patch.items()})
    if newly_disabled or newly_enabled:  # S2S-108 · CA-07: reasignar al deshabilitar o al reactivar un agente
        from app.modules.agents.assignment import reassign_from_disabled, reassign_on_enable
        reassign_from_disabled(newly_disabled if newly_disabled and not newly_enabled else None)
        if newly_enabled:
            reassign_on_enable(newly_enabled)
    return _for(request, cfg)


@router.post("/token")
def regenerate_token():
    token = settings.rotate_token()
    publish("settings.updated", {"token": "rotated"})
    # Los agentes con el MCP del orquestador instalado llevan el token en su configuración: se actualiza con él
    from app.modules.integrations.mcps_service import refresh_local_mcp_headers
    try:
        refreshed = refresh_local_mcp_headers()
    except Exception:  # noqa: BLE001 — regenerar el token no falla por una configuración ajena
        refreshed = []
    return {"token": token, "agents_updated": [r["file"] for r in refreshed]}
