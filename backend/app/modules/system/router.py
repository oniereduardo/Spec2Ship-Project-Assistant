"""Qué funciona en este equipo: avisos, credenciales, PDF, git y entrega automática de cada agente."""
import os
import platform
import shutil
import sys
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.core.config import APP_ROOT, ORCH_ROOT, app_version
from app.modules.agents import instructions
from app.modules.artifacts.export import find_chrome
from app.modules.agents.service import DELIVERY_FILES, _auto_delivery, _instructions, configured

router = APIRouter(prefix="/api/system", tags=["system"])


def _notifier() -> str | None:
    system = platform.system()
    return {"Darwin": "osascript", "Linux": "notify-send", "Windows": "powershell"}.get(system) \
        if shutil.which({"Darwin": "osascript", "Linux": "notify-send", "Windows": "powershell"}.get(system, "-")) else None


def _credentials() -> str | None:
    system = platform.system()
    if system == "Darwin" and shutil.which("security"):
        return "Llavero de macOS"
    if system == "Linux" and shutil.which("secret-tool"):
        return "secret-tool (GNOME Keyring / KWallet)"
    if system == "Windows":
        return "Administrador de credenciales de Windows"
    return None


@router.get("")
@router.get("/info")
def system_status():
    from app.core import secrets
    from app.core.edition import capabilities, get_edition
    notifier, creds, chrome = _notifier(), _credentials(), find_chrome()
    return {
        "edition": get_edition(),
        "capabilities": capabilities().as_dict(),
        "secrets_store": secrets.store(), "secrets_label": creds if secrets.store() == "keyring" else "config.json (este equipo)",
        "os": {"Darwin": "macOS", "Linux": "Linux", "Windows": "Windows"}.get(platform.system(), platform.system()),
        "os_version": platform.release(), "python": sys.version.split()[0],
        "version": app_version(), "app": str(APP_ROOT), "root": str(ORCH_ROOT),
        "checks": [
            {"id": "notifications", "label": "Avisos del sistema", "ok": bool(notifier), "detail": notifier or
             ("Instala libnotify (notify-send)" if platform.system() == "Linux" else "No disponible")},
            {"id": "credentials", "label": "Guardado seguro de credenciales", "ok": bool(creds), "detail": creds or
             "Instala secret-tool para guardar tokens fuera de config.json"},
            {"id": "pdf", "label": "Exportar a PDF", "ok": bool(chrome), "detail": chrome or "Instala Google Chrome o Chromium"},
            {"id": "git", "label": "Git", "ok": bool(shutil.which("git")), "detail": shutil.which("git") or "Instala git"},
            {"id": "node", "label": "Node.js (panel y conectores)", "ok": bool(shutil.which("node")), "detail": shutil.which("node") or "Instala Node.js"},
        ],
        "agents": [{"name": a["name"], "delivery": a.get("delivery", "manual"), "installed": _auto_delivery(a["name"]), "instructions": _instructions(a["name"]),
                    "instructions_file": str(instructions.target(a.get("delivery", "")) or "") or None,
                    "files": [os.path.expanduser(f) for f in DELIVERY_FILES.get(a.get("delivery", ""), [])]}
                   for a in configured()],
    }


@router.get("/autostart")
def get_autostart():
    from app.modules.system import autostart
    return autostart.status()


class AutostartIn(BaseModel):
    enabled: bool
    confirm: bool = False


@router.post("/autostart")
def set_autostart(body: AutostartIn):
    """Activa o quita el arranque automático al iniciar sesión (escribe un archivo en la carpeta del usuario)."""
    from app.modules.system import autostart
    if not body.confirm:
        raise HTTPException(400, "Cambiar el arranque automático exige confirmación explícita")
    try:
        return autostart.enable() if body.enabled else autostart.disable()
    except ValueError as e:
        raise HTTPException(400, str(e))


# ── S2S-117: base de datos (Ajustes › Sistema) ────────────────────────────────────────────────────────────────────

def _only_paired_panel(request: Request) -> None:
    """Guardar una contraseña o reiniciar Spec2Ship solo desde un navegador emparejado: un agente tiene el token
    Bearer, pero no la cookie HttpOnly del panel."""
    from app.core import panel_session
    if not panel_session.valid(request.cookies.get(panel_session.COOKIE)):
        raise HTTPException(403, "Cambiar la base de datos solo se puede desde un navegador emparejado con el panel")


@router.get("/database")
def database_status():
    from app.modules.system import database_switch
    return database_switch.status()


class PostgresPasswordIn(BaseModel):
    password: str = Field(min_length=1, max_length=200)
    user: str = Field(default="postgres", pattern=r"^[A-Za-z_][A-Za-z0-9_.-]{0,62}$")


@router.post("/database/credentials")
def database_credentials(body: PostgresPasswordIn, request: Request):
    from app.modules.system import database_switch
    _only_paired_panel(request)
    try:
        return database_switch.save_password_and_restart(body.password, body.user)
    except ValueError as e:
        raise HTTPException(400, str(e))


class ResetPostgresIn(BaseModel):
    confirm: bool = False  # S2S-117 CA-05: el usuario lo aceptó en el panel (sin UAC si Spec2Ship es administrador)


@router.post("/database/reset-postgres")
def database_reset_postgres(request: Request, body: ResetPostgresIn | None = None):
    from app.modules.system import database_switch
    _only_paired_panel(request)
    try:
        return database_switch.reset_and_restart(bool(body and body.confirm))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/database/retry")
def database_retry(request: Request):
    from app.modules.system import database_switch
    _only_paired_panel(request)
    try:
        return database_switch.retry()
    except ValueError as e:
        raise HTTPException(400, str(e))


class PickPathIn(BaseModel):
    mode: Literal["file", "dir"] = "file"
    initial_path: str = Field(default="", max_length=1024)
    project_id: str = Field(default="", max_length=120)
    relative_to_project: bool = False
    extensions: list[str] = Field(default_factory=list, max_length=20)
    title: str = Field(default="", max_length=120)


@router.post("/pick-path")
def pick_system_path(body: PickPathIn):
    """Abre el explorador nativo del sistema operativo para elegir un archivo o carpeta local."""
    from app.modules.system import path_picker
    try:
        return path_picker.pick_path(
            mode=body.mode,
            initial_path=body.initial_path,
            project_id=body.project_id,
            relative_to_project=body.relative_to_project,
            extensions=body.extensions,
            title=body.title,
        )
    except RuntimeError as e:
        raise HTTPException(501, str(e))
