"""S2S-132: en Windows, Spec2Ship no pierde el puerto de su PostgreSQL.

- bin/_env.ps1 resuelve el puerto en $OrchPgPort sin escribir $env:ORCH_PG_PORT («& start.ps1» corre en la consola del
  usuario y la variable se quedaba fija en ella, mandando sobre config.json).
- Find-OrchRunningPgPort encuentra el puerto del PostgreSQL 16+ en marcha (cmdlets de Windows falsos en pwsh).
- start.ps1 lo guarda en config.json si falta, y su comprobación de respaldo usa el puerto de config.json.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[3]
ENV_PS1 = APP / "bin" / "_env.ps1"
START_PS1 = APP / "start.ps1"
PWSH = shutil.which("pwsh") or ("/opt/homebrew/bin/pwsh" if Path("/opt/homebrew/bin/pwsh").is_file() else None)
needs_pwsh = pytest.mark.skipif(not PWSH, reason="pwsh no disponible")

# Servicios de Windows falsos: PostgreSQL 14 (pid 10, hijo 11 en el 5432) y PostgreSQL 16 (pid 20, hijo 21 en el 5433),
# con la ruta con barras normales, como la escribe el instalador de EDB.
_FAKE_WINDOWS = r"""
function Get-CimInstance {
  [CmdletBinding()] param([string]$ClassName, [string]$Filter)
  if ($ClassName -eq 'Win32_Service') { return $script:FakeServices }
  if ($Filter -match 'ParentProcessId=(\d+)') { $p = [int]$Matches[1]; return @($script:FakeChildren | Where-Object { $_.Parent -eq $p }) }
}
function Get-NetTCPConnection { [CmdletBinding()] param([string]$State) return $script:FakeListen }
$script:FakeServices = @(
  [pscustomobject]@{ Name = 'postgresql-x64-14'; ProcessId = 10; PathName = '"C:/Program Files/PostgreSQL/14/bin/pg_ctl.exe" runservice -N "postgresql-x64-14" -D "C:/Program Files/PostgreSQL/14/data" -w' },
  [pscustomobject]@{ Name = 'postgresql-x64-16'; ProcessId = 20; PathName = '"C:\Program Files\PostgreSQL\16\bin\pg_ctl.exe" runservice -N "postgresql-x64-16" -D "C:\Program Files\PostgreSQL\16\data" -w' }
)
$script:FakeChildren = @([pscustomobject]@{ Parent = 10; ProcessId = 11 }, [pscustomobject]@{ Parent = 20; ProcessId = 21 })
$script:FakeListen = @([pscustomobject]@{ OwningProcess = 11; LocalPort = 5432 }, [pscustomobject]@{ OwningProcess = 21; LocalPort = 5433 },
                       [pscustomobject]@{ OwningProcess = 21; LocalPort = 5433 })
"""


def _pwsh(tmp_path: Path, body: str, config: dict | None = None, env_port: str | None = None) -> dict:
    root = tmp_path / "orch"
    root.mkdir(exist_ok=True)
    if config is not None:
        (root / "config.json").write_text(json.dumps(config), encoding="utf-8")
    env = {**os.environ, "ORCH_ROOT": str(root), "HOME": str(tmp_path)}
    env.pop("ORCH_PG_PORT", None)
    if env_port:
        env["ORCH_PG_PORT"] = env_port
    code = f"$ErrorActionPreference = 'Stop'\n. '{ENV_PS1}'\n{body}"
    r = subprocess.run([PWSH, "-NoProfile", "-Command", code], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr + r.stdout
    return json.loads([ln for ln in r.stdout.splitlines() if ln.startswith("{")][-1])


_REPORT = "[pscustomobject]@{ port = $OrchPgPort; env = \"$env:ORCH_PG_PORT\" } | ConvertTo-Json -Compress"


@needs_pwsh
@pytest.mark.parametrize("config, env_port, port", [
    ({"pg_port": 5433}, None, 5433),     # CA-02/CA-03: el de config.json
    ({"port": 8000}, None, 5432),        # sin pg_port: 5432
    (None, None, 5432),                  # sin config.json
    ({"pg_port": 5433}, "5440", 5440),   # CA-04: una ORCH_PG_PORT del usuario manda
])
def test_env_ps1_resolves_the_port_without_touching_the_console(tmp_path, config, env_port, port):
    """CA-01: tras cargar _env.ps1 la consola no queda con ORCH_PG_PORT puesta por Spec2Ship."""
    r = _pwsh(tmp_path, _REPORT, config, env_port)
    assert r["port"] == port
    assert r["env"] == (env_port or "")


@needs_pwsh
def test_env_ps1_reads_config_again_in_the_same_console(tmp_path):
    """Lo que vio el usuario: la consola se quedaba con 5432 aunque después se guardara el 5433 en config.json."""
    cfg = tmp_path / "orch" / "config.json"
    body = f"""
    $first = $OrchPgPort
    '{{"pg_port": 5433}}' | Set-Content -Path '{cfg}' -Encoding utf8
    . '{ENV_PS1}'
    [pscustomobject]@{{ first = $first; second = $OrchPgPort; env = "$env:ORCH_PG_PORT" }} | ConvertTo-Json -Compress
    """
    r = _pwsh(tmp_path, body, {"port": 8000})
    assert (r["first"], r["second"], r["env"]) == (5432, 5433, "")


@needs_pwsh
@pytest.mark.parametrize("prefer, setup, port", [
    (5432, "", 5433),                                                   # 14 en el 5432 y 16 en el 5433: el 16
    (5432, "$script:FakeServices = @($script:FakeServices[0])", None),  # solo el 14: nada
    (5432, "$script:FakeListen = @()", None),                           # el 16 no escucha (arrancando): nada
    (5433, "", 5433),
])
def test_find_running_pg_port_takes_postgresql_16_or_later(tmp_path, prefer, setup, port):
    r = _pwsh(tmp_path, f"{_FAKE_WINDOWS}\n{setup}\n[pscustomobject]@{{ port = (Find-OrchRunningPgPort -Prefer {prefer}) }} | ConvertTo-Json -Compress", {})
    assert r["port"] == port


@needs_pwsh
def test_find_running_pg_port_prefers_the_current_port_then_the_newest(tmp_path):
    two = r"""
    $script:FakeServices = @(
      [pscustomobject]@{ Name = 'postgresql-x64-16'; ProcessId = 20; PathName = 'C:/Program Files/PostgreSQL/16/bin/pg_ctl.exe runservice' },
      [pscustomobject]@{ Name = 'postgresql-x64-17'; ProcessId = 30; PathName = 'C:/Program Files/PostgreSQL/17/bin/pg_ctl.exe runservice' })
    $script:FakeChildren = @([pscustomobject]@{ Parent = 20; ProcessId = 21 }, [pscustomobject]@{ Parent = 30; ProcessId = 31 })
    $script:FakeListen = @([pscustomobject]@{ OwningProcess = 21; LocalPort = 5432 }, [pscustomobject]@{ OwningProcess = 31; LocalPort = 5434 })
    """
    r = _pwsh(tmp_path, f"{_FAKE_WINDOWS}\n{two}\n[pscustomobject]@{{ a = (Find-OrchRunningPgPort -Prefer 5432); b = (Find-OrchRunningPgPort -Prefer 0) }} | ConvertTo-Json -Compress", {})
    assert (r["a"], r["b"]) == (5432, 5434)


@needs_pwsh
def test_find_running_pg_port_without_windows_cmdlets_is_null(tmp_path):
    """Fuera de Windows (o si WMI falla) no hay puerto, sin romper start.ps1."""
    if sys.platform == "win32":
        pytest.skip("aquí Get-CimInstance existe")
    r = _pwsh(tmp_path, "[pscustomobject]@{ port = (Find-OrchRunningPgPort -Prefer 5432) } | ConvertTo-Json -Compress", {})
    assert r["port"] is None


def test_start_ps1_wiring():
    env_ps1 = ENV_PS1.read_text(encoding="utf-8-sig")
    assert "$env:ORCH_PG_PORT =" not in env_ps1  # nunca se escribe en la consola
    start = START_PS1.read_text(encoding="utf-8-sig")
    assert "$env:ORCH_PG_PORT" not in start.split("function Resolve-OrchDatabaseUrl")[1].split("function Get-OrchSqliteFallbackMessage")[0]
    assert "$pgPort = $script:OrchPgPort" in start and "localhost:$($script:OrchPgPort)" in start
    # la detección va antes de que el backend decida la base, y solo si no hay pg_port ni ORCH_PG_PORT
    detect = start.index("Find-OrchRunningPgPort -Prefer $script:OrchPgPort")
    assert detect < start.index("$auto = if ($backendUp) { $null } else { Invoke-OrchDatabaseAuto }")
    guard = start[start.rindex("\nif (", 0, detect):detect]
    assert "-not (Get-OrchConfigPgPort)" in guard and "$env:ORCH_PG_PORT -notmatch" in guard and "Test-IsWindowsPlatform" in guard


def test_start_ps1_saves_the_port_with_the_backend_settings(tmp_path):
    """El comando que usa Save-OrchConfigPgPort guarda pg_port y conserva el resto de config.json."""
    start = START_PS1.read_text(encoding="utf-8-sig")
    cmd = start.split('& $py -c "', 1)[1].split('" $Port', 1)[0]
    root = tmp_path / "orch"
    root.mkdir()
    (root / "config.json").write_text(json.dumps({"token": "orch_x", "port": 8123}), encoding="utf-8")
    env = {**os.environ, "ORCH_ROOT": str(root)}
    r = subprocess.run([sys.executable, "-c", cmd, "5433"], cwd=APP / "backend", env=env, capture_output=True, text=True,
                       timeout=60)
    assert r.returncode == 0, r.stderr
    cfg = json.loads((root / "config.json").read_text(encoding="utf-8"))
    assert cfg["pg_port"] == 5433 and cfg["token"] == "orch_x" and cfg["port"] == 8123


# ── la consola queda como estaba (ORCH_ROOT, ORCH_PORT, ORCH_DATABASE_URL, PATH…) ──────────────────────────────────

_CONSOLE = """
$names = 'ORCH_ROOT', 'ORCH_PORT', 'ORCH_DATABASE_URL', 'PATH', 'PGCONNECT_TIMEOUT', 'ORCH_UNINSTALL_ROOT_BY_CALLER'
function Snap { $h = [ordered]@{}; foreach ($n in $names) { $h[$n] = [Environment]::GetEnvironmentVariable($n) }; $h }
$before = Snap
"""


def _console(tmp_path: Path, body: str, keep_root: bool = False) -> dict:
    """Una sesión de pwsh como la consola del usuario: ejecuta `body` (scripts con «&») y compara $env: antes y después."""
    home = tmp_path / "home"
    (home / ".ai-orchestrator").mkdir(parents=True, exist_ok=True)
    (home / ".ai-orchestrator" / "config.json").write_text(json.dumps({"port": 59999}), encoding="utf-8")
    env = {k: v for k, v in os.environ.items()
           if k not in ("ORCH_ROOT", "ORCH_PORT", "ORCH_DATABASE_URL", "ORCH_PG_PORT")}
    # En Windows el $HOME de pwsh sale del perfil, no de HOME: sin USERPROFILE propio, ORCH_ROOT sería la instalación
    # real y stop.ps1 pararía su backend. El estado de instalación (%LOCALAPPDATA%) tampoco se toca.
    env["HOME"] = env["USERPROFILE"] = str(home)
    env["ORCH_STATE_DIR"] = str(tmp_path / "state")
    if keep_root:
        env["ORCH_ROOT"] = str(home / ".ai-orchestrator")
    code = f"{_CONSOLE}\n{body}\n$after = Snap\n" \
           "[pscustomobject]@{ before = $before; after = $after } | ConvertTo-Json -Compress -Depth 3"
    r = subprocess.run([PWSH, "-NoProfile", "-Command", code], env=env, capture_output=True, text=True, timeout=120)
    out = [ln for ln in r.stdout.splitlines() if ln.startswith('{"before"')]
    assert out, r.stderr + r.stdout
    return json.loads(out[-1])


@needs_pwsh
@pytest.mark.parametrize("keep_root", [False, True])
def test_stop_and_start_leave_the_console_as_it_was(tmp_path, keep_root):
    """Lo que vio el usuario: tras «& stop.ps1» / «& start.ps1» la consola se quedaba con ORCH_ROOT y ORCH_PORT.
    start.ps1 -PreflightOnly termina con exit (también cuando falla la validación previa)."""
    body = f"""
    & '{APP / 'stop.ps1'}' | Out-Null
    try {{ & '{START_PS1}' -PreflightOnly *> $null }} catch {{ }}
    """
    r = _console(tmp_path, body, keep_root)
    assert r["after"] == r["before"]
    assert r["after"]["ORCH_PORT"] is None and (r["after"]["ORCH_ROOT"] is None) is (not keep_root)


@needs_pwsh
@pytest.mark.parametrize("ending", ["", "exit 3", "throw 'boom'"])
def test_restore_undoes_database_url_and_path_even_on_exit_or_error(tmp_path, ending):
    """ORCH_DATABASE_URL vieja hacía que el siguiente arranque se saltara la detección (start.ps1), y el PATH crecía."""
    script = tmp_path / "fake-start.ps1"
    script.write_text(f""". '{ENV_PS1}'
try {{
  $env:ORCH_DATABASE_URL = 'postgresql+psycopg://u@localhost:5433/spec2ship'
  $env:PATH = 'C:\\PostgreSQL\\16\\bin' + [IO.Path]::PathSeparator + $env:PATH
  $env:ORCH_UNINSTALL_ROOT_BY_CALLER = '1'
  {ending}
}} finally {{ Restore-OrchEnv }}
""", encoding="utf-8")
    r = _console(tmp_path, f"try {{ & '{script}' }} catch {{ }}")
    assert r["after"] == r["before"]


def test_every_console_script_restores_the_environment():
    """start, stop, uninstall y orch-update: «try» tras cargar _env.ps1 y «finally { Restore-OrchEnv }» al final; el
    lanzador que crea el instalador devuelve ORCH_ROOT."""
    for rel in ("start.ps1", "stop.ps1", "uninstall.ps1", "bin/orch-update.ps1"):
        text = (APP / rel).read_text(encoding="utf-8-sig")
        head = text[text.index("_env.ps1')"):]
        assert head.split("\n", 2)[1].strip() == "try {", rel
        assert text.rstrip().endswith("} finally {\n  Restore-OrchEnv  # S2S-132: la consola queda como estaba; el backend ya heredó lo suyo\n}".rstrip()) \
            or text.rstrip().endswith("} finally {\n  Restore-OrchEnv  # S2S-132: la consola queda como estaba\n}"), rel
    env_ps1 = ENV_PS1.read_text(encoding="utf-8-sig")
    assert "$env:ORCH_ROOT = Join-Path $env:USERPROFILE" not in env_ps1
    start = START_PS1.read_text(encoding="utf-8-sig")
    assert start.count("$env:ORCH_ROOT =") == 0                         # el valor por defecto lo pone _env.ps1
    installer = (APP / "scripts" / "install-windows.ps1").read_text(encoding="utf-8-sig")
    assert "finally { `$env:ORCH_ROOT = `$orchRootBefore }" in installer
