"""S2S-123: PostgreSQL 16 junto a otro PostgreSQL que ya usa el puerto 5432.

En un Windows con PostgreSQL 14.1 en el 5432, el instalador de PostgreSQL 16 (serverport=5432) fallaba con «el puerto
ya está ocupado». Ahora el 16 se instala en un puerto libre, que se guarda en config.json («pg_port») y usan el
arranque, el backend, el panel, el paso a PostgreSQL, el restablecimiento y la desinstalación.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
from pathlib import Path

import pytest

from app.core import config
from app.db import autoselect
from app.modules.system import database_switch

APP = Path(__file__).resolve().parents[3]
INSTALL_PS1 = APP / "scripts" / "install-windows.ps1"
UNIX = pytest.mark.skipif(os.name == "nt", reason="Scripts Unix: en Windows se prueba install-windows.ps1")
BASH = shutil.which("bash") or "bash"


@pytest.fixture()
def cfg_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(config, "ORCH_ROOT", tmp_path)
    monkeypatch.delenv("ORCH_PG_PORT", raising=False)
    return tmp_path


def _write_cfg(root: Path, data: dict) -> None:
    (root / "config.json").write_text(json.dumps(data), encoding="utf-8")


# ── CA-02 / CA-03: el puerto guardado manda; sin él, 5432 ────────────────────────────────────────────────────────

def test_pg_port_from_env_config_or_default(cfg_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert config.pg_port() == 5432  # CA-03: instalaciones existentes, sin puerto guardado
    _write_cfg(cfg_root, {"token": "t", "pg_port": 5433})
    assert config.pg_port() == 5433
    monkeypatch.setenv("ORCH_PG_PORT", "5440")
    assert config.pg_port() == 5440
    monkeypatch.delenv("ORCH_PG_PORT")
    _write_cfg(cfg_root, {"pg_port": "no-es-un-número"})
    assert config.pg_port() == 5432


def test_default_url_and_no_server_message_use_the_port(cfg_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write_cfg(cfg_root, {"pg_port": 5433})
    assert autoselect.default_pg_url() == "postgresql+psycopg://localhost:5433/spec2ship"
    monkeypatch.delenv("ORCH_USE_SQLITE", raising=False)
    res = autoselect.decide(cfg_root / "x.db", orch_root=cfg_root, pg_url="postgresql+psycopg://localhost:1/spec2ship")
    assert res["reason"] == "no-server" and res["port"] == 1
    assert res["message"] == "PostgreSQL no responde en localhost:1"


def test_decide_without_url_connects_to_the_saved_port(cfg_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write_cfg(cfg_root, {"pg_port": 5433})
    monkeypatch.delenv("ORCH_USE_SQLITE", raising=False)
    seen: list[str] = []
    monkeypatch.setattr(autoselect, "check_login", lambda url, password=None: seen.append(url) or "no-server")
    res = autoselect.decide(cfg_root / "x.db", orch_root=cfg_root)
    assert ":5433/spec2ship" in seen[0] and res["port"] == 5433
    assert "localhost:5433" in res["message"]


def test_pgpass_lines_use_the_port_and_keep_the_other_server(cfg_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    f = cfg_root / "pgpass"
    f.write_text("localhost:5432:*:postgres:la-del-14\n", encoding="utf-8")
    monkeypatch.setenv("PGPASSFILE", str(f))
    monkeypatch.setenv("PGUSER", "antes")
    autoselect.save_credentials("postgres", "la-del-16", port=5433)
    lines = f.read_text(encoding="utf-8").splitlines()
    assert lines == ["localhost:5433:*:postgres:la-del-16", "127.0.0.1:5433:*:postgres:la-del-16",
                     "localhost:5432:*:postgres:la-del-14"]  # la contraseña del PostgreSQL ajeno sigue ahí
    monkeypatch.delenv("PGUSER")
    assert autoselect._pgpass_user(5433) == "postgres"
    f.write_text("localhost:5432:*:ana:x\n", encoding="utf-8")
    assert autoselect._pgpass_user(5433) is None


# ── CA-04: el panel ───────────────────────────────────────────────────────────────────────────────────────────────

def test_panel_status_and_password_use_the_port(cfg_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import app.db as db
    _write_cfg(cfg_root, {"pg_port": 5434})
    monkeypatch.setattr(db, "is_postgresql", lambda *a, **k: False)
    monkeypatch.setattr(database_switch, "ORCH_ROOT", cfg_root)
    monkeypatch.setattr(database_switch, "_postgres_installed", lambda: True)
    assert database_switch.status()["pg_port"] == 5434
    seen: dict = {}
    monkeypatch.setattr(autoselect, "check_login", lambda url, password=None: seen.update(url=url) or "no-server")
    with pytest.raises(ValueError, match="no responde en localhost:5434"):
        database_switch.save_password_and_restart("x")
    assert ":5434/spec2ship" in seen["url"]
    saved: dict = {}
    monkeypatch.setattr(autoselect, "check_login", lambda url, password=None: "")
    monkeypatch.setattr(autoselect, "save_credentials", lambda user, pw, port=None: saved.update(port=port))
    monkeypatch.setattr(database_switch, "_launch", lambda reset: None)
    database_switch.save_password_and_restart("x")
    assert saved == {"port": 5434}


def test_no_server_message_is_translated_for_any_port() -> None:
    from app.shared import errors_i18n
    msg = "PostgreSQL no responde en localhost:5433: comprueba que su servicio está arrancado"
    assert errors_i18n.to_en(msg) == "PostgreSQL is not responding on localhost:5433: check that its service is running"


def test_database_card_names_an_unusual_port() -> None:
    jsx = (APP / "frontend" / "src" / "features" / "settings" / "components" / "DatabaseCard.jsx").read_text(encoding="utf-8")
    assert "st.pg_port !== 5432" in jsx and "spec2ship${pgPort}" in jsx


# ── arranque y scripts ───────────────────────────────────────────────────────────────────────────────────────────

@UNIX
def test_env_sh_exports_the_saved_port(tmp_path: Path) -> None:
    _write_cfg(tmp_path, {"port": 8123, "pg_port": 5433})
    env = {k: v for k, v in os.environ.items() if k not in ("ORCH_PG_PORT", "ORCH_PORT")}
    env["ORCH_ROOT"] = str(tmp_path)
    r = subprocess.run([BASH, "-c", f'source "{APP}/bin/_env.sh"; echo "$ORCH_PG_PORT"'], env=env,
                       capture_output=True, text=True, timeout=20)
    assert r.stdout.strip() == "5433", r.stderr
    (tmp_path / "config.json").unlink()
    r = subprocess.run([BASH, "-c", f'source "{APP}/bin/_env.sh"; echo "$ORCH_PG_PORT"'], env=env,
                       capture_output=True, text=True, timeout=20)
    assert r.stdout.strip() == "5432"


def test_start_ps1_and_env_ps1_use_the_saved_port() -> None:
    env_ps1 = (APP / "bin" / "_env.ps1").read_text(encoding="utf-8-sig")
    assert ").pg_port" in env_ps1 and "return 5432" in env_ps1  # S2S-132: en $OrchPgPort, sin exportarlo
    start = (APP / "start.ps1").read_text(encoding="utf-8-sig")
    assert "& $pgReady -h localhost -p $pgPort -q" in start
    assert '"postgresql+psycopg://localhost:$pgPort/spec2ship"' in start
    orch = (APP / "bin" / "orch").read_text(encoding="utf-8")
    assert 'f"postgresql+psycopg://localhost:{port}/spec2ship"' in orch


@UNIX
def test_postgres_admin_takes_the_port_as_argument(tmp_path: Path) -> None:
    r = subprocess.run([BASH, str(APP / "scripts" / "postgres_admin.sh"), "setup", "ana", str(tmp_path / "pw"), "54x"],
                       capture_output=True, text=True, timeout=20)
    assert r.returncode == 1 and "Puerto no válido: 54x" in r.stderr
    sw = (APP / "scripts" / "switch_database.sh").read_text(encoding="utf-8")
    # sudo, pkexec y el diálogo de macOS no conservan el entorno: el puerto va como argumento en los tres caminos
    assert sw.count('"$PWFILE" "$ORCH_PG_PORT"') == 3 and "quoted form of (item 4 of argv)" in sw


def _lib(tmp_path: Path, body: str, extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "S2S_INSTALL_LIB": "1", "ORCH_ROOT": str(tmp_path / "root"), "HOME": str(tmp_path),
           **(extra or {})}
    env.pop("ORCH_PG_PORT", None)
    return subprocess.run([BASH, "-c", f'source "{APP}/install.sh"; {body}'], env=env, capture_output=True,
                          text=True, timeout=30)


@UNIX
def test_pg16_port_from_pg_lsclusters(tmp_path: Path) -> None:
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "pg_lsclusters").write_text(
        "#!/bin/sh\necho 'Ver Cluster Port Status Owner    Data directory'\n"
        "echo '14  main    5432 online postgres /var/lib/postgresql/14/main'\n"
        "echo '16  main    5433 online postgres /var/lib/postgresql/16/main'\n", encoding="utf-8")
    (fake / "pg_lsclusters").chmod(0o755)
    r = _lib(tmp_path, "pg16_port", {"PATH": f"{fake}:{os.environ['PATH']}"})
    assert r.stdout == "5433", r.stderr


@UNIX
def test_homebrew_cluster_moves_off_a_busy_port_and_port_is_saved(tmp_path: Path) -> None:
    data = tmp_path / "brew-pg16"
    data.mkdir()
    conf = data / "postgresql.conf"
    with socket.socket() as other:  # «otro PostgreSQL» escuchando en el puerto del clúster de Homebrew
        other.bind(("127.0.0.1", 0))
        other.listen()
        busy = other.getsockname()[1]
        conf.write_text(f"port = {busy}\n", encoding="utf-8")
        # conf_port, no pg16_port: en Linux pg_lsclusters (si lo hay) daría el clúster del sistema, no el de Homebrew
        r = _lib(tmp_path, f'brew_pg_free_port; conf_port "{conf}"; echo; save_pg_port "$(conf_port "{conf}")"; echo "env=$ORCH_PG_PORT"',
                 {"S2S_BREW_PG_DIRS": str(data), "PATH": os.environ["PATH"]})
    assert r.returncode == 0, r.stderr
    out = r.stdout.splitlines()
    new = int(out[-2])
    assert 5433 <= new <= 5440 and new != busy
    assert f"escuchará en el {new}; el otro no se toca" in r.stdout
    assert conf.read_text(encoding="utf-8").startswith(f"port = {busy}\n")  # se añade, no se reescribe
    assert json.loads((tmp_path / "root" / "config.json").read_text(encoding="utf-8")) == {"pg_port": new}
    assert out[-1] == f"env={new}"


@UNIX
def test_save_pg_port_keeps_other_keys_and_skips_the_default(tmp_path: Path) -> None:
    r = _lib(tmp_path, "save_pg_port 5432")
    assert r.returncode == 0 and not (tmp_path / "root" / "config.json").exists()
    (tmp_path / "root").mkdir(exist_ok=True)
    _write_cfg(tmp_path / "root", {"token": "t", "port": 8000})
    _lib(tmp_path, "save_pg_port 5434")
    assert json.loads((tmp_path / "root" / "config.json").read_text(encoding="utf-8")) == {"token": "t", "port": 8000, "pg_port": 5434}


def test_install_sh_uses_the_real_port_before_connecting() -> None:
    text = (APP / "install.sh").read_text(encoding="utf-8")
    setup = text[text.index("setup_postgres() {"):text.index("show_database_summary() {")]
    assert setup.index('real_port="$(pg16_port || true)"') < setup.index("# 1) ¿Ya funciona")
    assert setup.index("brew_pg_free_port") < setup.index("brew services start postgresql@16")
    assert setup.count('"$pwfile" "$PG_PORT"') == 2


# ── install-windows.ps1 ──────────────────────────────────────────────────────────────────────────────────────────

def _ps(tmp_path: Path, body: str) -> dict:
    pwsh = shutil.which("pwsh") or ("/opt/homebrew/bin/pwsh" if Path("/opt/homebrew/bin/pwsh").is_file() else None)
    if not pwsh:
        pytest.skip("pwsh no disponible")
    home = tmp_path / "pwsh-home"
    home.mkdir(exist_ok=True)
    root = tmp_path / "orch-root"
    root.mkdir(exist_ok=True)
    env = {**os.environ, "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "XDG_DATA_HOME": str(home / ".local"),
           "XDG_CACHE_HOME": str(home / ".cache"), "CI": "1", "ORCH_ROOT": str(root), "ORCH_STATE_DIR": str(tmp_path / "st"),
           "APPDATA": str(tmp_path / "appdata")}
    env.pop("ORCH_PG_PORT", None)
    code = f"""
    $ErrorActionPreference = 'Stop'
    . '{INSTALL_PS1}'
    {body}
    """
    r = subprocess.run([pwsh, "-NoProfile", "-Command", code], env=env, capture_output=True, text=True, timeout=90)
    assert r.returncode == 0, r.stderr + r.stdout
    line = [ln for ln in r.stdout.splitlines() if ln.startswith("JSON:")][-1]
    return {**json.loads(line[5:]), "_out": r.stdout}


def test_ps1_picks_a_free_port_next_to_an_old_postgres(tmp_path: Path) -> None:
    r = _ps(tmp_path, r"""
      function Get-PortListener([int]$Port) {
        if ($Port -eq 5432) { return @{ pid = 10; name = 'postgres'; path = 'C:\Program Files\PostgreSQL\14\bin\postgres.exe' } }
        if ($Port -eq 5433) { return @{ pid = 11; name = 'node'; path = 'C:\node.exe' } }
        return $null
      }
      $port = Select-PostgresPort
      $script:PgPort = $port
      $opt = New-PostgresOptionFile 'Secreta123'
      $optText = Get-Content -Raw $opt; Remove-Item $opt
      Write-Output ('JSON:' + (@{ port = $port; opt = $optText; url = (Get-OrchPgUrl);
                                  why = (Get-DbReasonText 'no-server') } | ConvertTo-Json -Compress))
    """)
    assert r["port"] == 5434
    assert "Ya hay PostgreSQL 14 en el puerto 5432: PostgreSQL 16 se instalará en el puerto 5434" in r["_out"]
    assert "serverport=5434" in r["opt"]
    assert r["url"] == "postgresql+psycopg://localhost:5434/spec2ship"
    assert "localhost:5434" in r["why"]


def test_ps1_free_5432_and_no_free_port(tmp_path: Path) -> None:
    r = _ps(tmp_path, r"""
      function Get-PortListener([int]$Port) { return $null }
      $free = Select-PostgresPort
      function Get-PortListener([int]$Port) { return @{ pid = 1; name = 'otro'; path = 'C:\otro.exe' } }
      $none = Select-PostgresPort
      Write-Output ('JSON:' + (@{ free = $free; none = $none; reason = (Get-DbReasonText 'no-port') } | ConvertTo-Json -Compress))
    """)
    assert r["free"] == 5432 and r["none"] is None
    assert "los puertos 5433-5440 también están ocupados" in r["_out"]
    assert "ningún puerto libre entre 5432 y 5440" in r["reason"]


def test_ps1_saves_port_and_credentials_for_that_port(tmp_path: Path) -> None:
    root = tmp_path / "orch-root"
    root.mkdir()
    _write_cfg(root, {"token": "t", "port": 8000})
    pgpass = tmp_path / "appdata" / "postgresql" / "pgpass.conf"
    pgpass.parent.mkdir(parents=True)
    pgpass.write_text("localhost:5432:*:postgres:la-del-14\n", encoding="utf-8")
    r = _ps(tmp_path, r"""
      Save-OrchPgPort 5433
      $saved = Get-SavedPgPort
      Save-PostgresCredential 'postgres' 'la-del-16'
      Write-Output ('JSON:' + (@{ saved = $saved; env = $env:ORCH_PG_PORT } | ConvertTo-Json -Compress))
    """)
    assert r["saved"] == 5433 and r["env"] == "5433"
    assert json.loads((root / "config.json").read_text(encoding="utf-8")) == {"token": "t", "port": 8000, "pg_port": 5433}
    assert pgpass.read_text(encoding="utf-8").splitlines() == [
        "localhost:5432:*:postgres:la-del-14", "localhost:5433:*:postgres:la-del-16", "127.0.0.1:5433:*:postgres:la-del-16"]


def test_ps1_major_from_path_and_flow_wiring() -> None:
    src = INSTALL_PS1.read_text(encoding="utf-8-sig")
    assert "serverport=5432" not in src
    assert "$pgPort = if ($WhatIf) { 5432 } else { Select-PostgresPort }" in src
    assert "$script:PgPort = Get-SavedPgPort" in src
    init = src[src.index("function Initialize-OrchPostgres"):]
    assert init.index("Sync-OrchPgPort") < init.index("Get-OrchPostgresBin")
    assert "Where-Object { $_.port -eq $script:PgPort }" in src  # restablecer: el servicio de Spec2Ship, no el ajeno


def test_sync_port_never_assumes_5432_when_the_port_is_unknown(tmp_path: Path) -> None:
    # CI de Windows: el puerto del servicio recién instalado no se pudo leer y se suponía 5432, pisando el elegido
    r = _ps(tmp_path, r"""
      $script:PgPort = 5433
      function Get-PostgresServices { @([pscustomobject]@{ name = 'postgresql-x64-16'; status = 'Running'; major = 16; data = ''; port = $null }) }
      $unknown = Get-InstalledPostgresPort
      Sync-OrchPgPort
      $kept = Get-SavedPgPort
      function Get-PostgresServices { @([pscustomobject]@{ name = 'postgresql-x64-16'; status = 'Running'; major = 16; data = ''; port = 5434 }) }
      Sync-OrchPgPort
      Write-Output ('JSON:' + (@{ unknown = $unknown; kept = $kept; detected = (Get-SavedPgPort) } | ConvertTo-Json -Compress))
    """)
    assert r["unknown"] is None and r["kept"] == 5433 and r["detected"] == 5434
    src = INSTALL_PS1.read_text(encoding="utf-8-sig")
    services = src[src.index("function Get-PostgresServices"):src.index("function Get-InstalledPostgresPort")]
    assert "$port = 5432" not in services and "Get-ServiceListenPort $svc.Name" in services


def test_installed_port_prefers_the_running_service_over_a_stopped_newer_one(tmp_path: Path) -> None:
    # Runner de CI: PostgreSQL 17 parado en el 5432 y el 16 de Spec2Ship en marcha en el 5433
    r = _ps(tmp_path, r"""
      $script:PgPort = 5433
      function Get-PostgresServices { @(
        [pscustomobject]@{ name = 'postgresql-x64-16'; status = 'Running'; major = 16; data = ''; port = 5433 },
        [pscustomobject]@{ name = 'postgresql-x64-17'; status = 'Stopped'; major = 17; data = ''; port = 5432 }) }
      $running = Get-InstalledPostgresPort
      function Get-PostgresServices { @(
        [pscustomobject]@{ name = 'postgresql-x64-16'; status = 'Stopped'; major = 16; data = ''; port = 5433 },
        [pscustomobject]@{ name = 'postgresql-x64-17'; status = 'Stopped'; major = 17; data = ''; port = 5432 }) }
      $chosen = Get-InstalledPostgresPort
      Write-Output ('JSON:' + (@{ running = $running; chosen = $chosen } | ConvertTo-Json -Compress))
    """)
    assert r["running"] == 5433 and r["chosen"] == 5433
