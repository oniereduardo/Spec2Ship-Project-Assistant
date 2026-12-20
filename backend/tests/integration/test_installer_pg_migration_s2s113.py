"""S2S-113: al configurar PostgreSQL, el instalador ofrece copiar los datos de SQLite si la base está vacía.

Usa una base PostgreSQL temporal propia (nunca la `spec2ship` real) y un SQLite de ejemplo.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from app.db import active_database_url, get_engine, is_postgresql
from app.db.schema import SCHEMA

APP = Path(__file__).resolve().parents[3]
INSTALLER = APP / "scripts" / "install-windows.ps1"
BACKEND = APP / "backend"

pytestmark = pytest.mark.skipif(not is_postgresql(), reason="Requiere PostgreSQL 16 activo (ORCH_DATABASE_URL)")


def _sample_sqlite(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    ts = "2026-12-08T12:00:00+00:00"
    conn.execute("INSERT INTO projects(id,name,path,description,stack,color,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                 ("demo", "Demo", "/tmp/demo", "", "", "", ts, ts))
    conn.execute("INSERT INTO tasks(id,project_id,code,title,status,priority,task_type,tags,files,created_at,updated_at) "
                 "VALUES(7,'demo','DEMO-007','Tarea de ejemplo','pending','medium','feature','[]','[]',?,?)", (ts, ts))
    conn.commit()
    conn.close()


@pytest.fixture()
def pg_target():
    base = active_database_url()
    name = f"s2s113_mig_{uuid.uuid4().hex[:8]}"
    admin = get_engine(base.rsplit("/", 1)[0] + "/postgres")
    with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        c.execute(text(f'CREATE DATABASE "{name}"'))
    url = base.rsplit("/", 1)[0] + f"/{name}"
    yield url
    get_engine(url).dispose()
    with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


def _cli(*args: str) -> dict:
    r = subprocess.run([sys.executable, "-m", "app.db.migration", *args], cwd=BACKEND, capture_output=True, text=True, timeout=120)
    return {"code": r.returncode, **json.loads(r.stdout.strip().splitlines()[-1])}


def test_migration_cli_status_and_migrate(tmp_path, pg_target):
    src = tmp_path / "orchestrator.db"
    _sample_sqlite(src)
    st = _cli("status", "--sqlite", str(src), "--pg", pg_target)
    assert st == {"code": 0, "ok": True, "sqlite_projects": 1, "sqlite_tasks": 1, "postgres_projects": 0}
    mig = _cli("migrate", "--sqlite", str(src), "--pg", pg_target)
    assert mig["code"] == 0 and mig["ok"] and mig["target_counts"]["projects"] == 1 and mig["target_counts"]["tasks"] == 1
    assert _cli("status", "--sqlite", str(src), "--pg", pg_target)["postgres_projects"] == 1
    missing = _cli("status", "--sqlite", str(tmp_path / "no-existe.db"), "--pg", pg_target)
    assert missing["sqlite_projects"] == 0 and missing["sqlite_tasks"] == 0


@pytest.mark.skipif(os.name == "nt" or not (shutil.which("pwsh") or Path("/opt/homebrew/bin/pwsh").is_file()),
                    reason="pwsh no disponible")
def test_installer_offers_and_copies_sqlite_data_once(tmp_path, pg_target):
    pwsh = shutil.which("pwsh") or "/opt/homebrew/bin/pwsh"
    src = tmp_path / "orchestrator.db"
    _sample_sqlite(src)
    code = f"""
    . '{INSTALLER}'
    $script:App = '{APP}'
    $script:Root = '{tmp_path}'
    function Get-OrchPgUrl {{ return '{pg_target}' }}  # S2S-123: la URL sale del puerto guardado
    $script:DbResult = New-DbResult 'postgresql'
    Invoke-OrchDataMigration
    Write-Host '--- segunda vez ---'
    Invoke-OrchDataMigration
    $script:DbResult = New-DbResult 'sqlite' 'skipped'
    Write-Host '--- con SQLite ---'
    Invoke-OrchDataMigration
    """
    env = {**os.environ, "ORCH_DB": str(src), "CI": "1", "ORCH_ROOT": str(tmp_path)}
    r = subprocess.run([pwsh, "-NoProfile", "-Command", code], env=env, capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stderr + r.stdout
    first, rest = r.stdout.split("--- segunda vez ---")
    second, sqlite_mode = rest.split("--- con SQLite ---")
    assert "Tus datos están en SQLite (1 proyectos y 1 tareas)" in first
    assert "¿Copiarlos ahora a PostgreSQL?" in first
    assert "Datos copiados a PostgreSQL: 1 proyectos y 1 tareas." in first
    assert "PostgreSQL ya tiene datos de Spec2Ship: no se copia nada" in second and "Copiando" not in second
    assert sqlite_mode.strip() == ""
    assert src.is_file()  # SQLite se conserva
    with get_engine(pg_target).connect() as c:
        assert c.execute(text("SELECT code FROM tasks")).scalar() == "DEMO-007"
