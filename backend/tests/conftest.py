"""Entorno aislado: cada ejecución usa un ORCH_ROOT y una carpeta personal (HOME) temporales, con dos repos git de juguete.

Nunca toca ~/.ai-orchestrator real (ni su base de datos, config.json, registro MCP o artefactos) ni los archivos
de instrucciones de los agentes en la carpeta personal.
"""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(tempfile.mkdtemp(prefix="orch-test-"))
os.environ["ORCH_ROOT"] = str(ROOT)
os.environ["ORCH_DB"] = str(ROOT / "projects" / "orchestrator.db")
os.environ["ORCH_SECRETS"] = "file"  # nunca tocar el llavero real del sistema
os.environ.pop("ORCH_PG_PORT", None)  # S2S-123: el puerto de PostgreSQL sale del config.json temporal (5432)
# Carpeta personal temporal: los archivos de instrucciones, hooks y MCP de los agentes (~/.claude/CLAUDE.md,
# ~/.gemini/GEMINI.md…) nunca son los reales, aunque el backend los actualice al arrancar (S2S-086).
_REAL_HOME = Path.home()
os.environ["ORCH_REAL_HOME"] = str(_REAL_HOME)  # para leer configuración propia de las pruebas (private-terms.txt)
os.environ["HOME"] = os.environ["USERPROFILE"] = str(ROOT / "home")
(ROOT / "home").mkdir(parents=True, exist_ok=True)
# Las cachés sí son las reales (gramáticas de tree-sitter de los extractores): descargarlas en cada ejecución es lento
# y sin red falla. Solo cachés: nada de configuración de agentes.
os.environ.setdefault("XDG_CACHE_HOME", str(_REAL_HOME / ".cache"))
if (_REAL_HOME / "Library" / "Caches").is_dir():
    (ROOT / "home" / "Library").mkdir(exist_ok=True)
    (ROOT / "home" / "Library" / "Caches").symlink_to(_REAL_HOME / "Library" / "Caches", target_is_directory=True)
if os.name == "nt":
    # Windows resuelve la caché de las gramáticas (%LOCALAPPDATA%) a partir del perfil del proceso: con el USERPROFILE
    # temporal apuntaba a una carpeta inexistente, no cargaba ninguna gramática y Java (sin plan B por regex) no
    # detectaba contratos. Unión de directorios (no requiere permisos de administrador) a la carpeta real.
    _local = Path(os.environ.get("LOCALAPPDATA") or _REAL_HOME / "AppData" / "Local")
    (ROOT / "home" / "AppData").mkdir(exist_ok=True)
    if _local.is_dir():
        subprocess.run(["cmd", "/c", "mklink", "/J", str(ROOT / "home" / "AppData" / "Local"), str(_local)],
                       capture_output=True, check=False)
        os.environ["LOCALAPPDATA"] = str(_local)
    (ROOT / "home" / "AppData" / "Local").mkdir(exist_ok=True)
os.environ.setdefault("GIT_CONFIG_NOSYSTEM", "1")

REAL = Path(__file__).resolve().parents[2]  # ~/.ai-orchestrator


def _git(path: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "t@example.com",
                        "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "t@example.com"})


def _scaffold() -> None:
    (ROOT / "core-rules").mkdir(parents=True)
    (ROOT / "core-rules" / "00-orchestrator-protocol.md").write_text("# Protocolo\n\nLos agentes reportan con orch.\n")
    (ROOT / "ORCHESTRATOR.md").write_text("# Orquestador\n\nPuntero.\n")
    (ROOT / "skills" / "demo").mkdir(parents=True)
    (ROOT / "skills" / "demo" / "SKILL.md").write_text("---\nname: demo\ndescription: Firma biométrica\n---\n# Demo\n\nUsa biometría.\n")
    (ROOT / "mcps" / "adapters").mkdir(parents=True)
    (ROOT / "mcps" / "adapters" / "fake.py").write_text("print('ok')\n")
    (ROOT / "mcps" / "mcps.json").write_text(json.dumps({"servers": [
        {"id": "script-demo", "name": "Script demo", "type": "external-script", "command": "python3", "script": "fake.py",
         "default_args": [], "confirm_flags": ["--yes"], "enabled": True, "tags": []},
        {"id": "http-secret", "name": "HTTP con secreto", "type": "http", "secret_source": {"file": "/no/existe.json", "path": ["x"]},
         "enabled": True, "tags": []},
    ]}, indent=2))
    (ROOT / "projects").mkdir(exist_ok=True)
    (ROOT / "artifacts").mkdir()
    for name in ("alpha", "beta"):
        repo = ROOT / "repos" / name
        (repo / "lib").mkdir(parents=True)
        (repo / "lib" / "main.dart").write_text("void main() {}\n")
        _git(repo, "init", "-q", "-b", "dev")
        _git(repo, "remote", "add", "origin", f"https://gitlab.example.com/grupo/{name}.git")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", f"feat: inicio de {name}")
        (repo / "lib" / "nuevo.dart").write_text("// sin commitear\n")


_scaffold()


@pytest.fixture(autouse=True)
def _no_windows_user_env(monkeypatch):
    """S2S-121: ninguna prueba lee ni escribe las variables de usuario reales del registro de Windows (PGUSER)."""
    from app.db import autoselect
    monkeypatch.setattr(autoselect, "_windows_user_env", lambda name: None)
    monkeypatch.setattr(autoselect, "_set_windows_user_env", lambda name, value: None)


@pytest.fixture(scope="session")
def root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def app_client():
    from fastapi.testclient import TestClient

    from app.core import settings
    from app.db import Base, get_engine, is_postgresql
    from app.main import app

    if is_postgresql():
        eng = get_engine()
        Base.metadata.drop_all(bind=eng)
        Base.metadata.create_all(bind=eng)

    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        token = settings.load()["token"]
        c.headers.update({"X-Orchestrator-Client": "pytest", "Authorization": f"Bearer {token}"})
        for name in ("alpha", "beta"):
            r = c.post("/api/projects", json={"id": name, "name": name.capitalize(), "path": str(ROOT / "repos" / name)})
            assert r.status_code in (200, 201), r.text
        # Instalación nueva: no hay agentes fijos; se registran como lo haría el asistente.
        for name, delivery in (("Claude Code", "claude-hook"), ("Antigravity", "antigravity-hook"), ("OpenCode", "opencode-plugin")):
            r = c.post("/api/agents/config", json={"name": name, "role": "pruebas", "color": "#7C7CF0", "delivery": delivery})
            assert r.status_code == 201, r.text
        # S2S-108: la asignación automática se prueba en test_assignment_s2s108.py; el resto de tests crea tareas sin agente
        assert c.patch("/api/settings", json={"auto_assign": False}).status_code == 200
        yield c


@pytest.fixture()
def client(app_client):
    return app_client


@pytest.fixture()
def panel(client, monkeypatch):
    """Cabeceras de un navegador emparejado con el panel (cookie de sesión); el código se captura sin diálogo."""
    from app.core import panel_session as ps
    seen = {}
    monkeypatch.setattr(ps, "_deliver", lambda code: seen.update(code=code) or "dialog")
    monkeypatch.setattr(ps, "_last_start", 0.0)
    assert client.post("/api/panel/pair/start").status_code == 200
    token = client.post("/api/panel/pair/complete", json={"code": seen["code"]}).cookies.get(ps.COOKIE)
    client.cookies.clear()
    yield {"Cookie": f"{ps.COOKIE}={token}"}
    client.cookies.clear()
    ps.revoke_all()


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(ROOT, ignore_errors=True)
