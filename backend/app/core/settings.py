"""Ajustes persistentes en ~/.ai-orchestrator/config.json (permisos 600: contiene el token)."""
import json
import os
import secrets
import threading
import time
from typing import Any

from .config import ORCH_ROOT, PROJECTS_DIR, port

CONFIG_FILE = ORCH_ROOT / "config.json"
_lock = threading.Lock()

DEFAULTS: dict[str, Any] = {
    "backend_url": f"http://127.0.0.1:{port()}",
    "transport": "sse",          # sse | poll
    "poll_s": 3,                 # 2 | 3 | 5
    "confirm_run": True,         # confirmar antes de ejecutar conectores y acciones
    "density": "comfy",          # comfy | compact
    "theme": "dark",
    "hidden_projects": [],
    "workspace": str(ORCH_ROOT.parent),
    "language": "es",               # es | en
    "onboarded": False,
    "plan_review": "high",          # never | high (complejidad alta y crítica, S2S-107) | always
    "disabled_agents": [],          # agentes deshabilitados: sin relevos ni tareas; las suyas se reasignan (S2S-108)
    "auto_assign": True,            # S2S-108: asignar las tareas sin agente por rol y estado del agente
    "git_guard": False,             # S2S-108: hook pre-commit en todos los proyectos (archivos reservados)
    "gitlab_url": "",
    "github_url": "https://api.github.com",
    "gitlab_token": "",             # secreto: nunca sale por la API ni por los eventos
    # Conexiones git adicionales [{"id", "provider": gitlab|github, "name", "url"}] (services/git_connections.py)
    "git_connections": [],
    # Opciones de comportamiento por conexión git {conn_id: {default_branch, auto_link_commits, publish_issues, default_repo}}
    "git_options": {},
    # S2S-126: ruta de salida por conexión git {conn_id: {mode: system|interface|proxy, interface, proxy: {host, port,
    # auth: none|basic|digest, user, via_interface}}}. La contraseña del proxy va en el llavero: conn_<id>_proxy_password
    "git_egress": {},
    "git_tls": {},  # S2S-128: certificado de confianza por conexión {conn_id: {pem, sha256, trusted_at}}
    "notifications": {"enabled": False, "questions": True, "reviews": True, "tests": True, "done": True},
    "basecamp": {"project_id": None, "vault_id": None,
                 "todoset_id": None, "lista_id": None, "sprint_todosets": {},
                 # projects_config: {<spec2ship_project_id>: {"project_id": int, "vault_id": int, "lista_id": int, "todoset_id": int}}
                 "projects_config": {},
                 # rules: [{"match": ["palabra", …], "group": "Grupo en Basecamp"}]; exclude: secciones que no se publican
                 "rules": [], "exclude": [], "account_id": None, "user_agent": ""},
    "jira": {"url": "", "email": "", "project_key": ""},
    "linear": {"team_id": ""},
    "bitbucket": {"url": "https://api.bitbucket.org/2.0", "email": ""},
    "slack": {},
    "report": {
        "language": "es",
        "title": "Reporte mensual · {mes}",
        "accent": "#7C7CF0",
        "font": "sans",
        "density": "normal",
        "show_header": True,
        "show_footer": True,
        "logo_position": "left",
        "logo_size": 40,
    },
    # [{"name", "role", "color", "delivery": claude-hook|antigravity-hook|opencode-plugin|manual|none}]
    "agents": [],
}

DELIVERY_TYPES = (
    "claude-hook", "antigravity-hook", "opencode-plugin",
    "codex-hook", "gemini-hook", "cursor-hook", "windsurf-hook", "copilot-hook",
    "manual", "none",
)

def _migrate(cfg: dict, existed: bool) -> bool:
    """Completa configuraciones de versiones anteriores con las claves nuevas. Devuelve True si cambió algo."""
    changed = False
    bc = cfg.get("basecamp")
    if isinstance(bc, dict) and "rules" not in bc:
        # Formato antiguo {"groups": {"<proyecto>": "<grupo>"}} → una regla por proyecto.
        groups = bc.pop("groups", {}) or {}
        bc["rules"] = [{"match": [pid], "group": g} for pid, g in groups.items() if g]
        bc.setdefault("exclude", [])
        changed = True
    if isinstance(bc, dict) and "script" in bc:
        bc.pop("script")  # la publicación ya no usa un script externo (services/basecamp_client.py)
        changed = True
    if isinstance(bc, dict):
        for k, v in DEFAULTS["basecamp"].items():
            if k not in bc:
                bc[k] = v
                changed = True
    return changed


# Secretos: nunca salen por la API ni por los eventos; se guardan en el llavero del sistema (services/secrets.py).
SECRET_KEYS = {
    "gitlab_token", "github_token",
    "basecamp_client_id", "basecamp_client_secret", "basecamp_refresh_token",
    "jira_token", "linear_token", "bitbucket_token", "slack_webhook_url",
}


def is_secret(key: str) -> bool:
    """Claves secretas: las fijas, los tokens de las conexiones git adicionales (`conn_<id>_token`), las contraseñas de
    sus proxies (`conn_<id>_proxy_password`, S2S-126) y las credenciales de los conectores de contrato OpenAPI
    (`openapi_<id>_<campo>`)."""
    return (key in SECRET_KEYS or (key.startswith("conn_") and key.endswith(("_token", "_proxy_password")))
            or key.startswith("openapi_"))

# Agentes vistos (cabecera X-Orchestrator-Agent): {nombre: epoch}. Solo en memoria.
agents_seen: dict[str, float] = {}


def new_token() -> str:
    return "orch_" + secrets.token_hex(16)


def _write(cfg: dict) -> None:
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(CONFIG_FILE)


def load() -> dict:
    with _lock:
        cfg: dict = {}
        existed = CONFIG_FILE.exists()
        if existed:
            try:
                cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                cfg = {}
        changed = False
        changed = _migrate(cfg, existed)
        for k, v in DEFAULTS.items():
            if k not in cfg:
                cfg[k] = json.loads(json.dumps(v))  # copia: los valores por defecto no se comparten
                changed = True
        if not cfg.get("token"):
            cfg["token"] = new_token()
            changed = True
        if not CONFIG_FILE.exists():
            # Instalación migrada (ya hay proyectos): no se fuerza el asistente de primer uso.
            cfg["onboarded"] = any(PROJECTS_DIR.glob("*/project.json"))
            changed = True
        if changed:
            _write(cfg)
        return cfg


def update(patch: dict) -> dict:
    cfg = load()
    with _lock:
        cfg.update(patch)
        _write(cfg)
    return cfg


def rotate_token() -> str:
    return update({"token": new_token()})["token"]


def seen(agent: str) -> None:
    agents_seen[agent[:60]] = time.time()


def edition() -> str:
    """Devuelve la edición activa ('community' | 'enterprise')."""
    from .edition import get_edition
    return get_edition()


def is_enterprise() -> bool:
    """Devuelve True únicamente cuando ORCH_EDITION='enterprise'."""
    from .edition import is_enterprise as _is_enterprise
    return _is_enterprise()
