"""S2S-117: elección de base al arrancar y paso a PostgreSQL desde el panel (sin servidor PostgreSQL real).

Las pruebas contra un PostgreSQL temporal están en tests/integration/test_db_autoselect_pg_s2s117.py.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from app.db import autoselect
from app.modules.system import database_switch

APP = Path(__file__).resolve().parents[3]
NO_SERVER_URL = "postgresql+psycopg://localhost:1/spec2ship"  # puerto 1: nadie escucha


# ── motivos y credenciales ──────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("err, reason", [
    ('connection to server at "localhost" (::1), port 5432 failed: Connection refused', "no-server"),
    ('FATAL:  password authentication failed for user "postgres"', "auth"),
    ("fe_sendauth: no password supplied", "auth"),
    ('FATAL:  la autentificación password falló para el usuario «postgres»', "auth"),
    ('FATAL:  role "Onier" does not exist', "role"),
    ("FATAL:  el rol «Onier» no existe", "role"),
    ("algo raro", "error"),
])
def test_classify(err: str, reason: str) -> None:
    assert autoselect.classify(err) == reason


def test_with_user_never_adds_a_password() -> None:
    assert autoselect.with_user(autoselect.DEFAULT_PG_URL, "postgres") == "postgresql+psycopg://postgres@localhost:5432/spec2ship"
    assert autoselect.with_user("postgresql+psycopg://ana@localhost:5432/spec2ship", "postgres").startswith("postgresql+psycopg://ana@")
    assert autoselect.with_user(autoselect.DEFAULT_PG_URL, None) == autoselect.DEFAULT_PG_URL


def test_save_credentials_replaces_only_that_user(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    f = tmp_path / "pgpass"
    f.write_text("otro:5432:*:ana:secreto\nlocalhost:5432:*:postgres:vieja\n127.0.0.1:5432:*:postgres:vieja\n", encoding="utf-8")
    monkeypatch.setenv("PGPASSFILE", str(f))
    monkeypatch.setenv("PGUSER", "antes")
    autoselect.save_credentials("postgres", r"a:b\c")
    lines = f.read_text(encoding="utf-8").splitlines()
    # Las de Spec2Ship primero (pg_user() toma la primera entrada de localhost:5432); las ajenas se conservan
    assert lines == [r"localhost:5432:*:postgres:a\:b\\c", r"127.0.0.1:5432:*:postgres:a\:b\\c", "otro:5432:*:ana:secreto"]
    assert os.environ["PGUSER"] == "postgres"
    if os.name != "nt":
        assert stat.S_IMODE(f.stat().st_mode) == 0o600
    # La lectura deshace el escape y encuentra el usuario
    monkeypatch.delenv("PGUSER")
    assert autoselect._pgpass_user() == "postgres"
    assert autoselect._split_pgpass(lines[0]) == ["localhost", "5432", "*", "postgres", r"a:b\c"]


def test_pg_user_prefers_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    f = tmp_path / "pgpass"
    f.write_text("localhost:5432:*:desde_pgpass:x\n", encoding="utf-8")
    monkeypatch.setenv("PGPASSFILE", str(f))
    monkeypatch.setenv("PGUSER", "desde_env")
    assert autoselect.pg_user() == "desde_env"
    monkeypatch.delenv("PGUSER")
    assert autoselect.pg_user() == "desde_pgpass"


# ── decisión sin PostgreSQL ─────────────────────────────────────────────────────────────────────────────────────

def test_decide_without_server_keeps_sqlite_and_writes_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ORCH_USE_SQLITE", raising=False)
    res = autoselect.decide(tmp_path / "orchestrator.db", orch_root=tmp_path, pg_url=NO_SERVER_URL)
    assert res["engine"] == "sqlite" and res["reason"] == "no-server" and res["url"] == ""
    assert res["needs_credentials"] is False
    state = json.loads((tmp_path / autoselect.STATE_NAME).read_text(encoding="utf-8"))
    assert state["reason"] == "no-server"


def test_decide_forced_sqlite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """CA-07: ORCH_USE_SQLITE manda, sin intentar conectar."""
    monkeypatch.setenv("ORCH_USE_SQLITE", "1")
    monkeypatch.setattr(autoselect, "check_login", lambda *a, **k: pytest.fail("no debe conectar"))
    res = autoselect.decide(tmp_path / "x.db", orch_root=tmp_path)
    assert res["engine"] == "sqlite" and res["reason"] == "forced"


def test_decide_auth_needs_credentials(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ORCH_USE_SQLITE", raising=False)
    monkeypatch.setattr(autoselect, "check_login", lambda *a, **k: "auth")
    monkeypatch.setenv("PGUSER", "postgres")
    res = autoselect.decide(tmp_path / "x.db", orch_root=tmp_path)
    assert res["engine"] == "sqlite" and res["needs_credentials"] is True
    assert "contraseña" in res["message"] and "postgres" in res["message"]


def test_decide_copy_that_raises_is_a_migration_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """CA-03: si la copia lanza (p. ej. base de solo lectura), el motivo es «falló la copia», no «no se pudo
    comprobar PostgreSQL», y Spec2Ship sigue en SQLite con el detalle del error."""
    from app.db import migration
    monkeypatch.delenv("ORCH_USE_SQLITE", raising=False)
    monkeypatch.setattr(autoselect, "check_login", lambda *a, **k: "")
    monkeypatch.setattr(autoselect, "ensure_database", lambda *a, **k: False)
    monkeypatch.setattr(migration, "sqlite_counts", lambda *a, **k: {"projects": 2, "tasks": 3})
    monkeypatch.setattr(migration, "postgres_project_count", lambda *a, **k: 0)

    def boom(*a, **k):
        raise RuntimeError("cannot execute CREATE TABLE in a read-only transaction")
    monkeypatch.setattr(migration, "migrate_sqlite_to_postgres", boom)
    res = autoselect.decide(tmp_path / "x.db", orch_root=tmp_path)
    assert res["engine"] == "sqlite" and res["reason"] == "migration-failed"
    assert res["message"] == "falló la copia de los datos de SQLite a PostgreSQL"
    assert "read-only transaction" in res["detail"]


def test_decide_keeps_previous_migration_and_notice_mark(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ORCH_USE_SQLITE", raising=False)
    prev = {"migrated": {"projects": 2, "tasks": 5, "at": "2026-12-08T00:00:00+00:00"}, "notified": "k"}
    (tmp_path / autoselect.STATE_NAME).write_text(json.dumps(prev), encoding="utf-8")
    res = autoselect.decide(tmp_path / "x.db", orch_root=tmp_path, pg_url=NO_SERVER_URL)
    assert res["migrated"] == prev["migrated"] and res["notified"] == "k"


def test_cli_auto_prints_one_json_line(tmp_path: Path) -> None:
    env = {**os.environ, "ORCH_ROOT": str(tmp_path)}
    env.pop("ORCH_USE_SQLITE", None)
    r = subprocess.run(
        [sys.executable, "-m", "app.db.migration", "auto", "--sqlite", str(tmp_path / "x.db"), "--pg", NO_SERVER_URL,
         "--state-dir", str(tmp_path)],
        cwd=APP / "backend", capture_output=True, text=True, timeout=60, env=env,
    )
    assert r.returncode == 0, r.stderr
    lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
    assert len(lines) == 1
    out = json.loads(lines[0])
    assert out["engine"] == "sqlite" and out["reason"] == "no-server"


# ── arranque: start.sh y start.ps1 usan la decisión ──────────────────────────────────────────────────────────────

def test_start_sh_uses_auto_only_with_backend_stopped() -> None:
    text = (APP / "start.sh").read_text(encoding="utf-8")
    assert "python -m app.db.migration auto" in text
    assert '! port_in_use "$ORCH_PORT"' in text
    assert "pg_isready -q" not in text  # la detección anterior cambiaba a PostgreSQL sin copiar los datos


_FAKE_PY = """#!/usr/bin/env bash
echo "→ progreso por stderr" >&2
echo 'ruido previo'
echo '{"engine": "postgresql", "url": "postgresql+psycopg://postgres@localhost:5432/spec2ship", "reason": ""}'
"""


@pytest.mark.skipif(os.name == "nt", reason="Python falso en bash (.venv/bin): en Windows start.ps1 usa .venv\\Scripts\\python.exe")
@pytest.mark.skipif(shutil.which("pwsh") is None, reason="requiere pwsh")
def test_start_ps1_invoke_auto_parses_json(tmp_path: Path) -> None:
    backend = tmp_path / "backend"
    py = backend / ".venv" / "bin" / "python"
    py.parent.mkdir(parents=True)
    py.write_text(_FAKE_PY, encoding="utf-8")
    py.chmod(0o755)
    code = f"""
    $ast = [System.Management.Automation.Language.Parser]::ParseFile('{APP / 'start.ps1'}', [ref]$null, [ref]$null)
    foreach ($name in 'Test-IsWindowsPlatform', 'Invoke-OrchDatabaseAuto') {{
      $fn = $ast.FindAll({{ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $name }}, $true) | Select-Object -First 1
      . ([scriptblock]::Create($fn.Extent.Text))
    }}
    $Backend = '{backend}'
    Remove-Item Env:ORCH_USE_SQLITE -ErrorAction SilentlyContinue
    Remove-Item Env:ORCH_DATABASE_URL -ErrorAction SilentlyContinue
    $r = Invoke-OrchDatabaseAuto
    "$($r.engine)|$($r.url)"
    $env:ORCH_USE_SQLITE = '1'
    $f = Invoke-OrchDatabaseAuto
    "forced:$($null -eq $f)"
    """
    r = subprocess.run(["pwsh", "-NoProfile", "-Command", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    out = r.stdout.strip().splitlines()
    assert out[0] == "postgresql|postgresql+psycopg://postgres@localhost:5432/spec2ship"
    assert out[1] == "forced:True"


def test_start_ps1_uses_auto_before_old_detection() -> None:
    text = (APP / "start.ps1").read_text(encoding="utf-8-sig")
    main = text[text.index("$backendUp = [bool](Test-OrchHealth)"):]
    assert main.index("Invoke-OrchDatabaseAuto") < main.index("Resolve-OrchDatabaseUrl")
    assert "$env:ORCH_DATABASE_URL = [string]$auto.url" in main


# ── API del panel ───────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture()
def on_sqlite(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    import app.db as db
    monkeypatch.setattr(db, "is_postgresql", lambda *a, **k: False)
    monkeypatch.setattr(database_switch, "ORCH_ROOT", tmp_path)
    launched: list[bool] = []
    monkeypatch.setattr(database_switch, "_launch", lambda reset: launched.append(reset))
    return launched


def test_database_status_endpoint(client) -> None:
    r = client.get("/api/system/database")
    assert r.status_code == 200
    body = r.json()
    assert body["engine"] in ("sqlite", "postgresql") and "switch" in body and "pid" in body
    assert "url" not in body["state"]


def test_credentials_require_paired_panel(client, on_sqlite) -> None:
    r = client.post("/api/system/database/credentials", json={"password": "x"})
    assert r.status_code == 403
    assert client.post("/api/system/database/retry").status_code == 403
    assert client.post("/api/system/database/reset-postgres").status_code == 403
    assert on_sqlite == []


def test_credentials_wrong_password(client, panel, on_sqlite, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(autoselect, "check_login", lambda url, password=None: "auth")
    monkeypatch.setattr(autoselect, "save_credentials", lambda *a: pytest.fail("no debe guardar"))
    r = client.post("/api/system/database/credentials", json={"password": "mala"}, headers=panel)
    assert r.status_code == 400
    assert "rechaza la contraseña" in r.json()["detail"]
    assert "mala" not in r.text
    assert on_sqlite == []


def test_credentials_ok_saves_and_restarts(client, panel, on_sqlite, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: dict[str, str] = {}
    monkeypatch.setattr(autoselect, "check_login", lambda url, password=None: seen.update(url=url, pw=password) or "")
    monkeypatch.setattr(autoselect, "save_credentials", lambda user, pw, port=None: seen.update(user=user, saved=pw))
    r = client.post("/api/system/database/credentials", json={"password": "buena"}, headers=panel)
    assert r.status_code == 200, r.text
    assert seen == {"url": "postgresql+psycopg://postgres@localhost:5432/spec2ship", "pw": "buena", "user": "postgres", "saved": "buena"}
    assert on_sqlite == [False]
    assert "buena" not in r.text
    assert json.loads((tmp_path / autoselect.SWITCH_NAME).read_text(encoding="utf-8"))["status"] == "restarting"
    # Con un cambio en curso no se lanza otro
    r = client.post("/api/system/database/retry", headers=panel)
    assert r.status_code == 400 and "en curso" in r.json()["detail"]


def test_credentials_rejects_bad_user(client, panel, on_sqlite) -> None:
    r = client.post("/api/system/database/credentials", json={"password": "x", "user": "a b;--"}, headers=panel)
    assert r.status_code == 422


@pytest.mark.parametrize("windows", [True, False])
def test_reset_on_every_platform(client, panel, on_sqlite, monkeypatch: pytest.MonkeyPatch, windows: bool) -> None:
    """S2S-120: también en macOS y Linux (diálogo de administrador o pkexec)."""
    monkeypatch.setattr(database_switch, "_is_windows", lambda: windows)
    monkeypatch.setattr(database_switch, "_postgres_installed", lambda: True)
    r = client.post("/api/system/database/reset-postgres", json={"confirm": True}, headers=panel)
    assert r.status_code == 200, r.text
    assert on_sqlite == [True]


@pytest.mark.parametrize("body", [None, {}, {"confirm": False}])
def test_reset_needs_the_panel_confirmation(client, panel, on_sqlite, monkeypatch: pytest.MonkeyPatch, body) -> None:
    """CA-05 en Windows real: Spec2Ship como administrador no recibe UAC; sin confirmar en el panel no se toca nada."""
    monkeypatch.setattr(database_switch, "_postgres_installed", lambda: True)
    kw = {} if body is None else {"json": body}
    r = client.post("/api/system/database/reset-postgres", headers=panel, **kw)
    assert r.status_code == 400 and "Confirma en el panel" in r.json()["detail"]
    assert on_sqlite == []
    assert not (database_switch.ORCH_ROOT / autoselect.SWITCH_NAME).exists()


@pytest.mark.parametrize("elevated", [True, False])
def test_status_says_whether_the_system_will_ask(client, panel, on_sqlite, monkeypatch: pytest.MonkeyPatch,
                                                 elevated: bool) -> None:
    """El panel avisa de que no habrá UAC; el paso en curso no pide aceptar un aviso que no va a salir."""
    monkeypatch.setattr(database_switch, "_is_windows", lambda: True)
    monkeypatch.setattr(database_switch, "_is_elevated", lambda: elevated)
    monkeypatch.setattr(database_switch, "_postgres_installed", lambda: True)
    assert client.get("/api/system/database").json()["elevated"] is elevated
    r = client.post("/api/system/database/reset-postgres", json={"confirm": True}, headers=panel)
    assert r.status_code == 200, r.text
    assert ("UAC" in r.json()["switch"]["step"]) is (not elevated)


def test_is_elevated_answers_on_this_machine() -> None:
    assert database_switch._is_elevated() in (True, False)


def test_reset_without_postgres(client, panel, on_sqlite, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(database_switch, "_postgres_installed", lambda: False)
    r = client.post("/api/system/database/reset-postgres", json={"confirm": True}, headers=panel)
    assert r.status_code == 400 and "No se encuentra PostgreSQL" in r.json()["detail"]
    assert on_sqlite == []


def test_launch_passes_reset_to_the_unix_script(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr(database_switch, "_is_windows", lambda: False)
    monkeypatch.setattr(database_switch, "ORCH_ROOT", tmp_path)
    monkeypatch.setattr(database_switch.subprocess, "Popen", lambda cmd, **k: seen.append(cmd))
    database_switch._launch(reset=True)
    database_switch._launch(reset=False)
    assert seen[0][1].endswith("switch_database.sh") and seen[0][-1] == "reset"
    assert seen[1][-1] != "reset"


def test_save_credentials_cli_reads_password_from_stdin(tmp_path: Path) -> None:
    f = tmp_path / "pgpass"
    env = {**os.environ, "PGPASSFILE": str(f)}
    r = subprocess.run([sys.executable, "-m", "app.db.autoselect", "save-credentials", "ana"], input="Secreta123\n",
                       cwd=APP / "backend", capture_output=True, text=True, timeout=60, env=env)
    assert r.returncode == 0, r.stderr
    assert f.read_text(encoding="utf-8").splitlines()[0] == "localhost:5432:*:ana:Secreta123"
    assert "Secreta123" not in r.stdout


def test_already_on_postgres_is_rejected(client, panel, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import app.db as db
    monkeypatch.setattr(db, "is_postgresql", lambda *a, **k: True)
    monkeypatch.setattr(database_switch, "ORCH_ROOT", tmp_path)
    r = client.post("/api/system/database/retry", headers=panel)
    assert r.status_code == 400 and "ya usa PostgreSQL" in r.json()["detail"]


# ── avisos al arrancar ──────────────────────────────────────────────────────────────────────────────────────────

def test_notify_startup_once_per_situation(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from app.modules.system import notifications
    created: list[tuple[str, str]] = []
    monkeypatch.setattr(notifications, "create", lambda title, body="", **k: created.append((title, k.get("level", ""))))
    monkeypatch.setattr(database_switch, "ORCH_ROOT", tmp_path)
    state = {"engine": "postgresql", "reason": "", "migrated": {"projects": 3, "tasks": 9, "at": "t1", "sqlite_path": "/x.db"}}
    autoselect.write_state(tmp_path, state)
    database_switch.notify_startup()
    database_switch.notify_startup()
    assert created == [("Datos copiados a PostgreSQL", "success")]

    autoselect.write_state(tmp_path, {**autoselect.read_state(tmp_path), "engine": "sqlite", "reason": "auth",
                                      "message": "PostgreSQL rechaza la contraseña del usuario «postgres»"})
    database_switch.notify_startup()
    assert created[-1] == ("Spec2Ship sigue con SQLite", "warn")
    database_switch.notify_startup()
    assert len(created) == 2


def test_switch_scripts_exist_and_reset_mode_in_installer() -> None:
    assert os.access(APP / "scripts" / "switch_database.sh", os.X_OK)
    ps = (APP / "scripts" / "switch_database.ps1").read_text(encoding="utf-8-sig")
    assert "-Verb RunAs" in ps and "-ResetPassword" in ps and "-NoPause" in ps
    inst = (APP / "scripts" / "install-windows.ps1").read_text(encoding="utf-8-sig")
    assert "[switch]$ResetPassword" in inst
    assert "if ($ResetPassword) { Invoke-ResetPostgresUnattended; return }" in inst
    assert "if ($ResetPassword) { $argList += '-ResetPassword' }" in inst


@pytest.mark.parametrize("engine_pg, shown", [(True, False), (False, True)])
def test_status_hides_an_old_switch_error_once_on_postgresql(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                             engine_pg: bool, shown: bool) -> None:
    """S2S-120 CA-05: tras ejecutar a mano el comando que mostró el panel y reiniciar, el panel no sigue en rojo."""
    import app.db as db
    monkeypatch.setattr(db, "is_postgresql", lambda *a, **k: engine_pg)
    monkeypatch.setattr(database_switch, "ORCH_ROOT", tmp_path)
    monkeypatch.setattr(database_switch, "_postgres_installed", lambda: True)
    autoselect.write_switch(tmp_path, "error", error="No hay un diálogo de administrador disponible.",
                            command="install.sh --configure-postgres")
    assert (database_switch.status()["switch"].get("status") == "error") is shown
