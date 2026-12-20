"""Gestión de sesiones SQLAlchemy 2 (PostgreSQL 16 principal + compatibilidad rollback SQLite)."""
from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session, sessionmaker

from ..core import config as _config
from ..shared.jsonfile import read_json
from .helpers import now
from .models import Base

_log = logging.getLogger(__name__)

# Referencias actualizables (también usadas por tests vía monkeypatch)
DB_PATH: Path = _config.DB_PATH
PROJECTS_DIR: Path = _config.PROJECTS_DIR
DATABASE_URL: str = _config.DATABASE_URL

_ENGINES: dict[str, Engine] = {}
_SERIAL_TABLES = {
    "tasks",
    "task_logs",
    "task_links",
    "outbound_rules",
    "outbound_deliveries",
    "agent_access_logs",
    "test_runs",
    "qa_reports",
    "messages",
    "notifications",
    "graph_edges",
    "project_members",
}
_INSERT_RE = re.compile(r"^\s*INSERT\s+INTO\s+([a-zA-Z_][a-zA-Z0-9_]*)\b", re.IGNORECASE)


def active_database_url() -> str:
    """Devuelve la URL SQLAlchemy activa (PostgreSQL si ORCH_DATABASE_URL/DATABASE_URL está configurada)."""
    url = (DATABASE_URL or os.environ.get("ORCH_DATABASE_URL", "")).strip()
    if url:
        return url
    db_path = Path(DB_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{db_path}"


def is_postgresql(url: str | None = None) -> bool:
    return (url or active_database_url()).startswith("postgresql")


def get_engine(url: str | None = None) -> Engine:
    target = url or active_database_url()
    eng = _ENGINES.get(target)
    if eng is not None:
        return eng
    if target.startswith("postgresql"):
        # S2S-124: una PGPASSWORD de sistema que PostgreSQL rechaza no debe tapar pgpass.conf
        from app.db.autoselect import drop_ignored_pgpassword
        drop_ignored_pgpassword(Path(_config.ORCH_ROOT))
        eng = create_engine(target, pool_pre_ping=True, future=True)
    else:
        eng = create_engine(
            target,
            connect_args={"check_same_thread": False, "timeout": 10},
            future=True,
        )

        @event.listens_for(eng, "connect")
        def _sqlite_pragmas(dbapi_conn, _record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys = ON")
            cur.execute("PRAGMA journal_mode = WAL")
            cur.close()

    _ENGINES[target] = eng
    return eng


def dispose_engines() -> None:
    for eng in list(_ENGINES.values()):
        eng.dispose()
    _ENGINES.clear()


def _translate_qmarks(sql: str, params: Sequence[Any] | Mapping[str, Any] | None) -> tuple[str, dict[str, Any]]:
    """Convierte placeholders posicionales `?` a parámetros nombrados `:pN` para SQLAlchemy Core."""
    if params is None:
        return sql, {}
    if isinstance(params, Mapping):
        return sql, dict(params)
    out: list[str] = []
    bind: dict[str, Any] = {}
    idx = 0
    in_single = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            in_single = not in_single
            out.append(ch)
        elif ch == "?" and not in_single:
            key = f"p{idx}"
            bind[key] = params[idx]
            out.append(f":{key}")
            idx += 1
        else:
            out.append(ch)
        i += 1
    return "".join(out), bind


class SARow:
    """Fila compatible tanto con acceso por nombre (`r['col']`, `dict(r)`) como por índice (`r[0]`)."""

    def __init__(self, sa_row: Any):
        self._row = sa_row
        self._mapping = sa_row._mapping

    def keys(self):
        return self._mapping.keys()

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return self._row[key]
        return self._mapping[key]

    def __iter__(self):
        return iter(self._row)

    def __len__(self) -> int:
        return len(self._mapping)

    def __contains__(self, key: Any) -> bool:
        return key in self._mapping

    def get(self, key: str, default: Any = None) -> Any:
        return self._mapping.get(key, default)


class SAResultProxy:
    """Wrapper ligero sobre CursorResult con soporte uniforme de lastrowid, rowcount y dict-access."""

    def __init__(self, result: Any, lastrowid: int | None = None):
        self._result = result
        self._lastrowid = lastrowid

    @property
    def lastrowid(self) -> int | None:
        if self._lastrowid is not None:
            return self._lastrowid
        return getattr(self._result, "lastrowid", None)

    @property
    def rowcount(self) -> int:
        return self._result.rowcount

    def fetchone(self):
        r = self._result.fetchone()
        return SARow(r) if r is not None else None

    def fetchall(self):
        return [SARow(r) for r in self._result.fetchall()]

    def __iter__(self):
        for r in self._result:
            yield SARow(r)


class SAConnection:
    """Adaptador transaccional sobre SQLAlchemy 2 Connection compatible con PostgreSQL 16 y SQLite."""

    def __init__(self, conn: Connection):
        self._conn = conn
        self.dialect_name = conn.dialect.name

    def execute(self, sql: str, params: Sequence[Any] | Mapping[str, Any] | None = None) -> SAResultProxy:
        stmt_sql, bind = _translate_qmarks(sql, params)
        lastrowid: int | None = None
        if self.dialect_name == "postgresql":
            m = _INSERT_RE.match(stmt_sql)
            if m and m.group(1).lower() in _SERIAL_TABLES and "returning" not in stmt_sql.lower():
                stmt_sql = f"{stmt_sql.rstrip().rstrip(';')} RETURNING id"
                res = self._conn.execute(text(stmt_sql), bind)
                row_id = res.fetchone()
                lastrowid = row_id[0] if row_id is not None else None
                return SAResultProxy(res, lastrowid=lastrowid)
        res = self._conn.execute(text(stmt_sql), bind)
        return SAResultProxy(res, lastrowid=lastrowid)


@contextmanager
def get_conn(url: str | None = None) -> Generator[SAConnection, None, None]:
    """Abre una unidad de trabajo transaccional sobre el engine SQLAlchemy 2 activo."""
    eng = get_engine(url)
    with eng.begin() as conn:
        yield SAConnection(conn)


@contextmanager
def sa_session(url: str | None = None) -> Generator[Session, None, None]:
    """Abre una SQLAlchemy 2 ORM Session (frontera lista para futura AsyncSession)."""
    eng = get_engine(url)
    factory = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False, future=True)
    with factory() as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise


def init_db(url: str | None = None) -> None:
    """Crea/actualiza el esquema mediante modelos SQLAlchemy 2, siembra usuario 'default' y proyectos."""
    eng = get_engine(url)
    Base.metadata.create_all(bind=eng, checkfirst=True)
    from .upgrade import add_missing_columns

    with eng.begin() as conn:
        add_missing_columns(conn)  # columnas nuevas en tablas que ya existían (S2S-107)
    ts = now()
    with eng.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users(id, name, email, created_at, updated_at) "
                "VALUES (:id, :name, :email, :ts, :ts) ON CONFLICT (id) DO NOTHING"
            ),
            {"id": _config.DEFAULT_USER_ID, "name": "Usuario local", "email": "", "ts": ts},
        )
    seed_projects(url=url)


def seed_projects(url: str | None = None) -> None:
    """Registra en la BD los proyectos descritos en projects/<slug>/project.json."""
    with get_conn(url) as conn:
        for meta_file in sorted(PROJECTS_DIR.glob("*/project.json")):
            try:
                meta = read_json(meta_file)  # S2S-133: repara los guardados en cp1252
                if not isinstance(meta, dict) or not meta.get("id") or not meta.get("path"):
                    raise ValueError("faltan «id» o «path»")
            except (OSError, ValueError, KeyError, TypeError) as e:
                # Un project.json ilegible no impide arrancar: el proyecto no se registra y queda el motivo en el log
                _log.warning("Se omite %s: %s", meta_file, e)
                continue
            exists = conn.execute(
                "SELECT 1 FROM projects WHERE id=? OR path=?",
                (meta["id"], meta["path"]),
            ).fetchone()
            if not exists:
                ts = now()
                conn.execute(
                    "INSERT INTO projects(id,name,path,description,stack,color,created_at,updated_at)"
                    " VALUES(?,?,?,?,?,?,?,?)",
                    (
                        meta["id"],
                        meta["name"],
                        meta["path"],
                        meta.get("description", ""),
                        meta.get("stack", "flutter"),
                        meta.get("color", ""),
                        ts,
                        ts,
                    ),
                )
