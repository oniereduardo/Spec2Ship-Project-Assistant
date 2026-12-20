"""S2S-117: al arrancar, elige la base de datos y pasa sola de SQLite a PostgreSQL.

`start.sh` y `start.ps1` lo ejecutan con el backend parado (`python -m app.db.migration auto`), así que también actúa al
final de cada actualización desde el panel:

- Si PostgreSQL responde en localhost (puerto 5432 o el guardado en config.json, S2S-123) y las credenciales del usuario funcionan (pgpass, PGUSER, PGPASSWORD o trust),
  crea la base `spec2ship` si falta.
- Si PostgreSQL no tiene proyectos y SQLite tiene datos, los copia (migración atómica e idempotente). SQLite se conserva
  intacto como copia.
- Si algo falla, Spec2Ship sigue en SQLite: nunca arranca con un PostgreSQL vacío teniendo datos en SQLite.
- Si PostgreSQL ya tiene proyectos, no copia nada (no hay fusión).
- S2S-124: si PostgreSQL rechaza la PGPASSWORD del entorno (p. ej. una variable de sistema antigua) pero entra con
  pgpass.conf, la ignora y lo anota (`ignored_pgpassword`): el backend y `orch` también la quitan al conectar.

El resultado queda en `<ORCH_ROOT>/db_state.json` (sin contraseñas): lo leen el panel y los avisos.
"""
from __future__ import annotations

import importlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_PG_URL = "postgresql+psycopg://localhost:5432/spec2ship"  # con el puerto por defecto; usa default_pg_url()
STATE_NAME = "db_state.json"
SWITCH_NAME = "db_switch.json"
CONNECT_TIMEOUT = 3

# Motivos por los que se queda en SQLite. «needs_credentials»: el panel pide la contraseña.
NEEDS_CREDENTIALS = ("auth", "role")
REASON_TEXT = {
    "forced": "ORCH_USE_SQLITE obliga a usar SQLite",
    "no-server": "PostgreSQL no responde en localhost:{port}",
    "auth": "PostgreSQL rechaza la contraseña del usuario «{user}»",
    "role": "el usuario «{user}» no existe en PostgreSQL",
    "no-db": "no se pudo crear la base «spec2ship»",
    "migration-failed": "falló la copia de los datos de SQLite a PostgreSQL",
    "error": "no se pudo comprobar PostgreSQL",
}

_NO_SERVER = re.compile(r"connection refused|could not connect|no route|timeout expired|is the server running|"
                        r"rechaz|no se pudo conectar", re.I)
_ROLE = re.compile(r'role ".+" does not exist|el rol .+ no existe', re.I)
_AUTH = re.compile(r"password|contrase|autentica|autentifica|fe_sendauth|no password supplied", re.I)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def classify(error: str) -> str:
    """Motivo corto a partir del error de libpq (en inglés o en español)."""
    if _ROLE.search(error):
        return "role"
    if _AUTH.search(error):
        return "auth"
    if _NO_SERVER.search(error):
        return "no-server"
    return "error"


def reason_text(reason: str, user: str | None = None, port: int | None = None) -> str:
    return REASON_TEXT.get(reason, reason).format(user=user or "postgres", port=port or pg_port())


def pg_port() -> int:
    """Puerto del PostgreSQL de Spec2Ship (config.json «pg_port», ORCH_PG_PORT o 5432)."""
    from app.core.config import pg_port as _configured
    return _configured()


def default_pg_url(port: int | None = None) -> str:
    return f"postgresql+psycopg://localhost:{port or pg_port()}/spec2ship"


def _url_port(url: str) -> int:
    from sqlalchemy.engine import make_url
    return make_url(url).port or 5432


# ---------------------------------------------------------------------------------------------- credenciales locales

def pgpass_file() -> Path:
    """El archivo que lee libpq: PGPASSFILE, %APPDATA%\\postgresql\\pgpass.conf en Windows o ~/.pgpass."""
    if os.environ.get("PGPASSFILE"):
        return Path(os.environ["PGPASSFILE"])
    if os.name == "nt" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "postgresql" / "pgpass.conf"
    return Path.home() / ".pgpass"


def _split_pgpass(line: str) -> list[str]:
    fields, cur, esc = [], [], False
    for ch in line:
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            fields.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    fields.append("".join(cur))
    return fields


def escape_pgpass(value: str) -> str:
    return value.replace("\\", "\\\\").replace(":", "\\:")


def _pgpass_user(port: int | None = None) -> str | None:
    """Usuario de la primera entrada de pgpass para localhost y el puerto de Spec2Ship."""
    want = str(port or pg_port())
    try:
        lines = pgpass_file().read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        f = _split_pgpass(line)
        if len(f) >= 5 and f[0] in ("localhost", "127.0.0.1", "*") and f[1] in (want, "*") and f[3] != "*":
            return f[3]
    return None


def _windows_user_env(name: str) -> str | None:
    """Variable de usuario de Windows (HKCU\\Environment): un proceso lanzado antes de definirla no la hereda."""
    if os.name != "nt":
        return None
    try:
        winreg: Any = importlib.import_module("winreg")
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            value, _ = winreg.QueryValueEx(key, name)
            return str(value) or None
    except OSError:
        return None


def _set_windows_user_env(name: str, value: str) -> None:
    """Variable de usuario de Windows (HKCU\\Environment) para los procesos que se lancen después."""
    if os.name != "nt":
        return
    try:
        winreg: Any = importlib.import_module("winreg")
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
    except OSError:
        pass


def pg_user(port: int | None = None) -> str | None:
    return os.environ.get("PGUSER") or _windows_user_env("PGUSER") or _pgpass_user(port)


def with_user(url: str, user: str | None) -> str:
    """Añade el usuario a la URL si no lo lleva (nunca la contraseña: la pone libpq desde pgpass)."""
    from sqlalchemy.engine import make_url
    u = make_url(url)
    if user and not u.username:
        u = u.set(username=user)
    return u.render_as_string(hide_password=False)


def _conninfo(url: str, dbname: str | None = None, password: str | None = None) -> str:
    from psycopg.conninfo import make_conninfo
    from sqlalchemy.engine import make_url
    u = make_url(url)
    params: dict[str, Any] = {
        "host": u.host or "localhost",
        "port": u.port or 5432,
        "dbname": dbname or u.database or "postgres",
        "connect_timeout": CONNECT_TIMEOUT,
    }
    if u.username:
        params["user"] = u.username
    if password is not None:
        params["password"] = password
    elif u.password:
        params["password"] = u.password
    return make_conninfo(**params)


def check_login(url: str, password: str | None = None) -> str:
    """'' si se puede entrar en la base `postgres` del servidor de la URL; si no, el motivo."""
    import psycopg
    try:
        with psycopg.connect(_conninfo(url, "postgres", password)) as conn:
            conn.execute("SELECT 1")
        return ""
    except psycopg.Error as e:
        return classify(str(e))


def ensure_database(url: str) -> bool:
    """Crea la base de la URL si no existe. True si se creó."""
    import psycopg
    from psycopg import sql
    from sqlalchemy.engine import make_url
    name = make_url(url).database or "spec2ship"
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", name):
        raise ValueError(f"Nombre de base no válido: {name}")
    with psycopg.connect(_conninfo(url, "postgres"), autocommit=True) as conn:
        if conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone():
            return False
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        return True


# --------------------------------------------------------------------------------------------------------- estado

def read_state(orch_root: Path) -> dict[str, Any]:
    try:
        data = json.loads((orch_root / STATE_NAME).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def write_state(orch_root: Path, data: dict[str, Any]) -> None:
    _write_json(orch_root / STATE_NAME, data)


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


# ------------------------------------------------------------------------------------------------------- decisión

def decide(
    sqlite_path: Path,
    *,
    orch_root: Path,
    pg_url: str | None = None,
    config_path: Path | None = None,
    migrate: bool = True,
) -> dict[str, Any]:
    """Elige la base para este arranque, copia los datos si hace falta y guarda el resultado en db_state.json."""
    from app.db.migration import migrate_sqlite_to_postgres, postgres_project_count, sqlite_counts

    previous = read_state(orch_root)
    base = pg_url or default_pg_url()
    port = _url_port(base)
    user = pg_user(port)
    url = with_user(base, user)
    res: dict[str, Any] = {
        "engine": "sqlite", "url": "", "reason": "", "message": "", "detail": "", "user": user or "",
        "needs_credentials": False, "migrated": previous.get("migrated"), "sqlite_path": str(sqlite_path),
        "checked_at": _now(), "notified": previous.get("notified", ""), "port": port,
    }

    def _sqlite(reason: str, detail: str = "") -> dict[str, Any]:
        res.update(reason=reason, message=reason_text(reason, user, port), detail=detail[:500],
                   needs_credentials=reason in NEEDS_CREDENTIALS)
        _write_json(orch_root / STATE_NAME, res)
        return res

    if os.environ.get("ORCH_USE_SQLITE"):
        return _sqlite("forced")
    stale_pgpassword: str | None = None
    try:
        why = check_login(url)
        if why == "auth" and os.environ.get("PGPASSWORD"):
            # S2S-124: libpq antepone PGPASSWORD a pgpass.conf; una variable de sistema antigua no debe dejar fuera
            # la contraseña que guardaron el instalador o el panel
            stale_pgpassword = os.environ.pop("PGPASSWORD")
            if check_login(url) == "":
                why = ""
                res["ignored_pgpassword"] = True
                _log("⚠ PostgreSQL rechaza la contraseña de la variable PGPASSWORD: Spec2Ship la ignora y usa pgpass.")
            else:
                os.environ["PGPASSWORD"] = stale_pgpassword
                stale_pgpassword = None
        if why:
            return _sqlite(why)
        try:
            if ensure_database(url):
                _log("→ Base «spec2ship» creada en PostgreSQL.")
        except Exception as e:  # noqa: BLE001 — sin permiso CREATEDB, nombre no válido…
            return _sqlite("no-db", str(e))

        src = sqlite_counts(sqlite_path)
        if postgres_project_count(url) == 0 and (src["projects"] or src["tasks"]):
            if not migrate:
                return _sqlite("pending-migration")
            _log(f"→ Copiando {src['projects']} proyectos y {src['tasks']} tareas de SQLite a PostgreSQL "
                 "(SQLite se conserva como copia)…")
            try:
                rep = migrate_sqlite_to_postgres(sqlite_path, url, config_path=config_path)
            except Exception as e:  # noqa: BLE001 — p. ej. una base de solo lectura: es la copia la que falla
                return _sqlite("migration-failed", f"{type(e).__name__}: {e}")
            if not rep.ok:
                return _sqlite("migration-failed", "; ".join(rep.errors[:3]))
            res["migrated"] = {
                "projects": rep.target_counts.get("projects", src["projects"]),
                "tasks": rep.target_counts.get("tasks", src["tasks"]),
                "at": _now(),
                "sqlite_path": str(sqlite_path),
            }
            _log(f"✓ Datos copiados a PostgreSQL: {res['migrated']['projects']} proyectos y "
                 f"{res['migrated']['tasks']} tareas.")
    except Exception as e:  # noqa: BLE001 — cualquier fallo inesperado deja SQLite
        return _sqlite("error", f"{type(e).__name__}: {e}")
    finally:
        if stale_pgpassword is not None:
            os.environ["PGPASSWORD"] = stale_pgpassword

    res.update(engine="postgresql", url=url)
    _write_json(orch_root / STATE_NAME, res)
    return res


def drop_ignored_pgpassword(orch_root: Path) -> bool:
    """S2S-124: quita del proceso la PGPASSWORD que el último arranque comprobó que PostgreSQL rechaza."""
    if not os.environ.get("PGPASSWORD"):
        return False
    state = read_state(orch_root)
    if state.get("engine") != "postgresql" or not state.get("ignored_pgpassword"):
        return False
    os.environ.pop("PGPASSWORD", None)
    return True


# --------------------------------------------------------------------------- credenciales y cambio desde el panel

def save_credentials(user: str, password: str, port: int | None = None) -> Path:
    """Guarda la contraseña en pgpass (solo las líneas de localhost y el puerto de Spec2Ship de ese usuario) y PGUSER."""
    port_s = str(port or pg_port())
    path = pgpass_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    u, p = escape_pgpass(user), escape_pgpass(password)
    keep: list[str] = []
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            f = _split_pgpass(line)
            if len(f) >= 5 and f[0] in ("localhost", "127.0.0.1") and f[1] == port_s and f[3] == user:
                continue
            if line.strip():
                keep.append(line)
    # Primero: pg_user() toma el usuario de la primera entrada de localhost con ese puerto
    lines = [f"localhost:{port_s}:*:{u}:{p}", f"127.0.0.1:{port_s}:*:{u}:{p}", *keep]
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")
    if os.name != "nt":
        os.chmod(path, 0o600)
    os.environ["PGUSER"] = user
    _set_windows_user_env("PGUSER", user)
    return path


def _cli(argv: list[str] | None = None) -> int:
    """`python -m app.db.autoselect save-credentials <usuario>`: la contraseña llega por la entrada estándar (nunca en
    la línea de comandos). Lo usa scripts/switch_database.sh tras restablecer el acceso desde el panel."""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2 or args[0] != "save-credentials":
        print("Uso: python -m app.db.autoselect save-credentials <usuario>  (contraseña por stdin)", file=sys.stderr)
        return 2
    password = sys.stdin.readline().rstrip("\n")
    if not password:
        print("Falta la contraseña en la entrada estándar", file=sys.stderr)
        return 2
    print(save_credentials(args[1], password))
    return 0


def read_switch(orch_root: Path) -> dict[str, Any]:
    try:
        data = json.loads((orch_root / SWITCH_NAME).read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_switch(orch_root: Path, status: str, step: str = "", error: str = "", command: str = "") -> None:
    _write_json(orch_root / SWITCH_NAME, {"status": status, "step": step, "error": error, "command": command,
                                          "at": _now()})


if __name__ == "__main__":
    sys.exit(_cli())
