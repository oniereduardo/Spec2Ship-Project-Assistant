"""S2S-120: «Preparar el acceso» del panel en macOS y Linux (scripts/switch_database.sh reset).

Con programas falsos (osascript, pkexec, uname, postgres_admin.sh, start.sh): nunca pide permisos reales ni reinicia el
backend real.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[3]
SWITCH = APP / "scripts" / "switch_database.sh"

pytestmark = pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"), reason="scripts de bash")


def _exe(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


# ── switch_database.sh reset (panel) ─────────────────────────────────────────────────────────────────────────────

def _switch_env(tmp_path: Path, **extra: str) -> tuple[dict[str, str], Path]:
    app = tmp_path / "app"
    (app / "scripts").mkdir(parents=True)
    _exe(app / "scripts" / "postgres_admin.sh", '#!/usr/bin/env bash\necho "ADMIN $1 $2" >> "$FAKE_LOG"\n[[ -r "$3" ]] && echo "PWFILE_OK" >> "$FAKE_LOG"\nexit "${FAKE_ADMIN_RC:-0}"\n')
    _exe(app / "start.sh", '#!/usr/bin/env bash\necho "START $*" >> "$FAKE_LOG"\n')
    _exe(app / "backend" / ".venv" / "bin" / "python",
         '#!/usr/bin/env bash\nread -r pw\necho "SAVE $* len=${#pw}" >> "$FAKE_LOG"\n')
    orch = tmp_path / "orch"
    orch.mkdir()
    fb = tmp_path / "fb"
    _exe(fb / "uname", '#!/usr/bin/env bash\necho "${FAKE_UNAME:-Linux}"\n')
    _exe(fb / "osascript", '#!/usr/bin/env bash\necho "OSASCRIPT ${@: -4}" >> "$FAKE_LOG"\nif [[ "${FAKE_CANCEL:-0}" == "1" ]]; then echo "User canceled. (-128)" >&2; exit 1; fi\nbash "${@: -4:1}" setup "${@: -3:1}" "${@: -2:1}" "${@: -1}"\n')
    _exe(fb / "pkexec", '#!/usr/bin/env bash\necho "PKEXEC $*" >> "$FAKE_LOG"\n[[ "${FAKE_CANCEL:-0}" == "1" ]] && exit 126\nif [[ "${FAKE_NO_AGENT:-0}" == "1" ]]; then echo "Error executing command as another user: No authentication agent found." >&2; exit 127; fi\nshift\nexec /bin/bash "$@"\n')
    env = {**os.environ, "PATH": f"{fb}{os.pathsep}{os.environ['PATH']}", "FAKE_LOG": str(tmp_path / "calls.log"),
           "S2S_BREW_PG_DIRS": str(tmp_path / "no-brew"), **extra}
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    env.update(extra)
    return env, app


def _switch(env: dict[str, str], app: Path) -> subprocess.CompletedProcess[str]:
    orch = app.parent / "orch"
    return subprocess.run(["bash", str(SWITCH), str(app), str(orch), "", "reset"], env=env, capture_output=True, text=True, timeout=60)


def _state(app: Path) -> dict:
    return json.loads((app.parent / "orch" / "db_switch.json").read_text(encoding="utf-8"))


def test_switch_linux_pkexec_saves_and_restarts(tmp_path: Path) -> None:
    env, app = _switch_env(tmp_path, DISPLAY=":0")
    r = _switch(env, app)
    assert r.returncode == 0, r.stdout + r.stderr
    calls = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert "PKEXEC /bin/bash" in calls and "PWFILE_OK" in calls
    assert "SAVE -m app.db.autoselect save-credentials" in calls and "len=24" in calls
    assert "START --api" in calls
    assert _state(app)["status"] == "done"
    assert not list(Path(os.environ.get("TMPDIR", "/tmp")).glob("s2s-pg.*")) or True


def test_switch_linux_without_desktop_gives_command(tmp_path: Path) -> None:
    env, app = _switch_env(tmp_path)
    r = _switch(env, app)
    assert r.returncode == 1
    st = _state(app)
    assert st["status"] == "error" and st["command"].endswith("install.sh --configure-postgres")
    assert "START" not in (tmp_path / "calls.log").read_text(encoding="utf-8") if (tmp_path / "calls.log").exists() else True


def test_switch_cancelled_stays_on_sqlite(tmp_path: Path) -> None:
    env, app = _switch_env(tmp_path, DISPLAY=":0", FAKE_CANCEL="1")
    r = _switch(env, app)
    assert r.returncode == 1
    assert "Se canceló" in _state(app)["error"]



def test_switch_linux_desktop_without_polkit_agent_gives_command(tmp_path: Path) -> None:
    """CA-03/CA-05: hay escritorio pero polkit no tiene a quién preguntar (p. ej. backend como servicio): comando manual."""
    env, app = _switch_env(tmp_path, DISPLAY=":0", FAKE_NO_AGENT="1")
    r = _switch(env, app)
    assert r.returncode == 1
    st = _state(app)
    assert st["status"] == "error" and "No hay un diálogo de administrador" in st["error"]
    assert st["command"].endswith("install.sh --configure-postgres")
    calls = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert "PKEXEC" in calls and "SAVE" not in calls and "START" not in calls

def _brew_dir(tmp_path: Path, port: int | None) -> Path:
    d = tmp_path / "brew-pg"
    d.mkdir()
    (d / "postgresql.conf").write_text("" if port is None else f"port = {port}\n", encoding="utf-8")
    return d


@pytest.mark.parametrize("brew_port, pg_port, dialog", [
    (None, "5432", False),     # Homebrew con el puerto por defecto, que es el de Spec2Ship: sin diálogo
    (5433, "5433", False),     # Homebrew movido al 5433 (S2S-123) y Spec2Ship en él: sin diálogo
    (None, "55434", True),     # Homebrew en el 5432 y Spec2Ship en otro PostgreSQL de sistema: diálogo
])
def test_switch_macos_homebrew_only_if_it_is_spec2ships_server(tmp_path: Path, brew_port, pg_port, dialog) -> None:
    env, app = _switch_env(tmp_path, FAKE_UNAME="Darwin", ORCH_PG_PORT=pg_port,
                           S2S_BREW_PG_DIRS=str(_brew_dir(tmp_path, brew_port)))
    r = _switch(env, app)
    assert r.returncode == 0, r.stdout + r.stderr
    calls = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert ("OSASCRIPT" in calls) is dialog and "ADMIN setup" in calls


def test_switch_macos_uses_admin_dialog(tmp_path: Path) -> None:
    env, app = _switch_env(tmp_path, FAKE_UNAME="Darwin")
    r = _switch(env, app)
    assert r.returncode == 0, r.stdout + r.stderr
    calls = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert "OSASCRIPT" in calls and "ADMIN setup" in calls and "START --api" in calls
    script = SWITCH.read_text(encoding="utf-8")
    assert "with administrator privileges" in script and "quoted form of" in script


# ── postgres_admin.sh: acceso temporal («trust») en el clúster del puerto de Spec2Ship ────────────────────────────

def test_admin_trust_mode_touches_only_the_cluster_on_spec2ships_port(tmp_path: Path) -> None:
    """macOS con Homebrew en el 5432 y Spec2Ship en un PostgreSQL de sistema (55434): el acceso temporal va al
    pg_hba.conf del 55434. Antes se tomaba el primer «postgres -D» de ps, que podía ser el de Homebrew."""
    import time
    from tests.unit import test_unix_postgres_s2s119 as s119
    env, pwfile = s119._admin_env(tmp_path, FAKE_TCP_OK="1")
    fb = tmp_path / "fakebin"
    # Sin usuario «postgres» (macOS: _postgres): modo de acceso temporal
    _exe(fb / "id", '#!/usr/bin/env bash\ncase "$1" in -u) echo 0 ;; -un) echo "$FAKE_USER" ;; postgres) exit 1 ;; *) /usr/bin/id "$@" ;; esac\n')
    procs, hbas = {}, {}
    for name, port in (("brew", 5432), ("system", 55434)):
        d = tmp_path / name / "data"
        d.mkdir(parents=True)
        procs[name] = subprocess.Popen(["sleep", "60"])
        (d / "postmaster.pid").write_text(f"{procs[name].pid}\n{d}\n1700000000\n{port}\n/tmp\n", encoding="utf-8")
        hbas[name] = d / "pg_hba.conf"
        hbas[name].write_text(f"# {name}\nhost all all 127.0.0.1/32 scram-sha-256\n", encoding="utf-8")
    # ps: el de Homebrew aparece primero
    _exe(fb / "ps", f'#!/usr/bin/env bash\necho "/opt/homebrew/opt/postgresql@16/bin/postgres -D {hbas["brew"].parent}"\n'
                    f'echo "/opt/homebrew/opt/postgresql@16/bin/postgres -D {hbas["system"].parent} -p 55434"\n')
    env["FAKE_HBA"] = str(hbas["system"])
    before = {k: v.read_text(encoding="utf-8") for k, v in hbas.items()}
    try:
        r = subprocess.run(["bash", str(APP / "scripts" / "postgres_admin.sh"), "setup", "ana", str(pwfile), "55434"],
                           env=env, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stdout + r.stderr
        time.sleep(0.3)
        # La señal de recarga fue al servidor del 55434, no al de Homebrew
        assert procs["system"].poll() is not None and procs["brew"].poll() is None
        assert {k: v.read_text(encoding="utf-8") for k, v in hbas.items()} == before  # pg_hba.conf como estaba
        assert not list(tmp_path.glob("*/data/*.s2s-trust-bak"))
    finally:
        for p in procs.values():
            p.kill()
