"""S2S-117: pasar Spec2Ship de SQLite a PostgreSQL desde el panel (Ajustes › Sistema › Base de datos).

El arranque (start.sh / start.ps1 → app.db.autoselect) ya copia los datos solo cuando hay credenciales. Este módulo
cubre lo que no puede ser automático:
- Guardar la contraseña de «postgres» que escribe el usuario (se valida antes y nunca se devuelve ni se registra).
- Restablecer el acceso pidiendo permiso de administrador con el diálogo del sistema (S2S-120): UAC en Windows, el
  diálogo de contraseña de administrador en macOS (no hace falta con Homebrew) y polkit (pkexec) en Linux.
Ambos terminan reiniciando Spec2Ship con scripts/switch_database.(ps1|sh), con el mismo patrón que la actualización.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import Any

from app.core.config import APP_ROOT, DB_PATH, ORCH_ROOT
from app.core import events
from app.db import autoselect


def _is_windows() -> bool:
    return sys.platform == "win32"


def _is_elevated() -> bool:
    """Spec2Ship corre como administrador: Windows no muestra UAC (ni macOS/Linux su diálogo) y la confirmación del
    panel es la única ocasión de cancelar el restablecimiento."""
    try:
        if _is_windows():
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
        return os.geteuid() == 0
    except (AttributeError, OSError):
        return False


POSIX_PG_DIRS = (
    "/opt/homebrew/opt/postgresql@16/bin", "/usr/local/opt/postgresql@16/bin", "/Library/PostgreSQL",
    "/Applications/Postgres.app", "/usr/lib/postgresql", "/usr/pgsql-16/bin",
)


def _postgres_installed() -> bool:
    """Hay un PostgreSQL local cuyo acceso se puede restablecer desde el panel."""
    if shutil.which("psql") or shutil.which("pg_ctl"):
        return True
    if _is_windows():
        return os.path.isdir(os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "PostgreSQL"))
    return any(os.path.isdir(d) for d in POSIX_PG_DIRS)


def status() -> dict[str, Any]:
    from app.db import is_postgresql
    state = autoselect.read_state(ORCH_ROOT)
    engine = "postgresql" if is_postgresql() else "sqlite"
    switch = autoselect.read_switch(ORCH_ROOT)
    if engine == "postgresql" and switch.get("status") == "error":
        switch = {}  # S2S-120: el error de un intento anterior ya no aplica (p. ej. se arregló con el comando manual)
    return {
        "engine": engine,
        "state": {k: v for k, v in state.items() if k != "url"},
        "switch": switch,
        "sqlite_path": str(DB_PATH),
        "platform": "windows" if _is_windows() else sys.platform,
        "can_reset": _postgres_installed() and engine == "sqlite",
        "elevated": _is_elevated(),
        "pg_port": autoselect.pg_port(),
        "pid": os.getpid(),
    }


def _launch(reset: bool) -> None:
    if _is_windows():
        cmd = [
            "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(APP_ROOT / "scripts" / "switch_database.ps1"),
            "-AppRoot", str(APP_ROOT), "-OrchRoot", str(ORCH_ROOT), "-OldPid", str(os.getpid()),
        ]
        if reset:
            cmd.append("-ResetPostgres")
    else:
        cmd = ["bash", str(APP_ROOT / "scripts" / "switch_database.sh"), str(APP_ROOT), str(ORCH_ROOT), str(os.getpid())]
        if reset:
            cmd.append("reset")
    log_dir = ORCH_ROOT / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_fh = open(log_dir / "db_switch.log", "a", encoding="utf-8")
    subprocess.Popen(cmd, cwd=str(APP_ROOT), stdout=log_fh, stderr=subprocess.STDOUT, start_new_session=True)


def _require_sqlite() -> None:
    from app.db import is_postgresql
    if is_postgresql():
        raise ValueError("Spec2Ship ya usa PostgreSQL")
    if autoselect.read_switch(ORCH_ROOT).get("status") in ("waiting-admin", "restarting"):
        raise ValueError("Ya hay un cambio de base de datos en curso")


def save_password_and_restart(password: str, user: str = "postgres") -> dict[str, Any]:
    """Valida la contraseña contra el PostgreSQL de Spec2Ship, la guarda en pgpass y reinicia para copiar los datos."""
    _require_sqlite()
    if not password:
        raise ValueError("Escribe la contraseña de PostgreSQL")
    port = autoselect.pg_port()
    url = autoselect.with_user(autoselect.default_pg_url(port), user)
    why = autoselect.check_login(url, password)
    if why == "auth":
        raise ValueError(f"PostgreSQL rechaza la contraseña de «{user}»")
    if why == "role":
        raise ValueError(f"El usuario «{user}» no existe en PostgreSQL")
    if why == "no-server":
        raise ValueError(f"PostgreSQL no responde en localhost:{port}: comprueba que su servicio está arrancado")
    if why:
        raise ValueError("No se pudo entrar en PostgreSQL")
    autoselect.save_credentials(user, password, port)
    autoselect.write_switch(ORCH_ROOT, "restarting", "Reiniciando Spec2Ship para pasar a PostgreSQL…")
    events.publish("database.switch", {"status": "restarting"})
    _launch(reset=False)
    return status()


def _waiting_admin_step() -> str:
    if _is_elevated():
        return "Restableciendo el acceso a PostgreSQL…"
    if _is_windows():
        return "Acepta el aviso de Windows (UAC) para restablecer la contraseña de PostgreSQL…"
    if sys.platform == "darwin":
        return "Preparando PostgreSQL: si macOS lo pide, escribe tu contraseña de administrador en el diálogo…"
    return "Autoriza en el diálogo del sistema para preparar PostgreSQL…"


def reset_and_restart(confirm: bool = False) -> dict[str, Any]:
    """Restablece el acceso con permiso de administrador (UAC, diálogo de macOS o pkexec) y reinicia. Solo con la
    confirmación del panel: si Spec2Ship ya es administrador el sistema no pregunta nada."""
    if not confirm:
        raise ValueError("Confirma en el panel que quieres restablecer el acceso a PostgreSQL y pasar tus datos a él")
    _require_sqlite()
    if not _postgres_installed():
        raise ValueError("No se encuentra PostgreSQL en este equipo")
    autoselect.write_switch(ORCH_ROOT, "waiting-admin", _waiting_admin_step())
    events.publish("database.switch", {"status": "waiting-admin"})
    _launch(reset=True)
    return status()


def retry() -> dict[str, Any]:
    """Reinicia Spec2Ship para volver a intentar el paso a PostgreSQL (p. ej. tras arrancar el servicio)."""
    _require_sqlite()
    autoselect.write_switch(ORCH_ROOT, "restarting", "Reiniciando Spec2Ship para pasar a PostgreSQL…")
    events.publish("database.switch", {"status": "restarting"})
    _launch(reset=False)
    return status()


def notify_startup() -> None:
    """Un aviso por cada cambio de situación: datos copiados, o PostgreSQL presente pero inaccesible."""
    from app.modules.system import notifications
    state = autoselect.read_state(ORCH_ROOT)
    if not state:
        return
    migrated = state.get("migrated") or {}
    reason = state.get("reason") or ""
    key = f"{state.get('engine')}:{reason}:{migrated.get('at', '')}"
    if state.get("notified") == key:
        return
    if migrated and state.get("engine") == "postgresql" and migrated.get("at"):
        notifications.create(
            "Datos copiados a PostgreSQL",
            f"Spec2Ship pasó a PostgreSQL con {migrated.get('projects', 0)} proyectos y {migrated.get('tasks', 0)} "
            f"tareas. SQLite queda como copia en {migrated.get('sqlite_path', '')}.",
            kind="system", level="success", link="settings:system",
        )
    elif reason in ("auth", "role", "no-db", "migration-failed"):
        notifications.create(
            "Spec2Ship sigue con SQLite",
            f"PostgreSQL está instalado, pero {state.get('message', '')}. Resuélvelo en Ajustes › Sistema › Base de datos.",
            kind="system", level="warn", link="settings:system",
        )
    state["notified"] = key
    autoselect.write_state(ORCH_ROOT, state)
