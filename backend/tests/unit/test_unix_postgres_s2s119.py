"""S2S-119 / S2S-120: PostgreSQL listo en macOS y Linux, con progreso visible en install.sh.

Todo con programas falsos (psql, pg_isready, runuser, systemctl, sudo, osascript, pkexec): nunca toca el PostgreSQL ni
los archivos reales del sistema.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[3]
ADMIN = APP / "scripts" / "postgres_admin.sh"
INSTALL = APP / "install.sh"
PW = "Abc123def456GHI789jkl012"

pytestmark = pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"), reason="scripts de bash")


def _exe(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


# psql falso: registra argumentos y SQL; la conexión TCP con contraseña solo entra si pg_hba tiene la línea scram
_FAKE_PSQL = r"""#!/usr/bin/env bash
echo "ARGS $*" >> "$FAKE_LOG"
[[ -n "${PGPASSWORD:-}" ]] && echo "ENV_PGPASSWORD_SET" >> "$FAKE_LOG"
case " $* " in
  *" -U postgres "*)
    if [[ "${FAKE_TRUST_OK:-1}" != "1" ]]; then echo "FATAL: password authentication failed" >&2; exit 2; fi ;;
esac
if [[ "$*" == *"-U $FAKE_USER"* ]]; then
  if [[ "${FAKE_TCP_OK:-0}" == "1" ]] || grep -q "host all $FAKE_USER 127.0.0.1/32 scram-sha-256" "$FAKE_HBA" 2>/dev/null; then
    echo 1; exit 0
  fi
  echo 'FATAL:  Ident authentication failed for user "'"$FAKE_USER"'"' >&2; exit 2
fi
case "$*" in
  *"SHOW hba_file"*) echo "$FAKE_HBA"; exit 0 ;;
  *"pg_reload_conf"*) echo t; exit 0 ;;
  *"SELECT 1"*) if [[ "${FAKE_PEER_OK:-1}" == "1" ]]; then echo 1; exit 0; fi; echo "FATAL: Peer authentication failed" >&2; exit 2 ;;
esac
cat >> "$FAKE_SQL"
"""


def _admin_env(tmp_path: Path, **extra: str) -> tuple[dict[str, str], Path]:
    fb = tmp_path / "fakebin"
    log = tmp_path / "calls.log"
    _exe(fb / "psql", _FAKE_PSQL)
    _exe(fb / "pg_isready", "#!/usr/bin/env bash\nexit 0\n")
    _exe(fb / "runuser", '#!/usr/bin/env bash\necho "RUNUSER $*" >> "$FAKE_LOG"\nshift 2\n[[ "$1" == "--" ]] && shift\nexec "$@"\n')
    _exe(fb / "systemctl", '#!/usr/bin/env bash\necho "SYSTEMCTL $*" >> "$FAKE_LOG"\nexit 0\n')
    _exe(fb / "uname", '#!/usr/bin/env bash\necho "${FAKE_UNAME:-Linux}"\n')
    _exe(fb / "id", '#!/usr/bin/env bash\ncase "$1" in -u) echo 0 ;; -un) echo "$FAKE_USER" ;; postgres) exit 0 ;; *) /usr/bin/id "$@" ;; esac\n')
    hba = tmp_path / "pg_hba.conf"
    hba.write_text("local all postgres peer\nhost all all 127.0.0.1/32 ident\n", encoding="utf-8")
    pwfile = tmp_path / "pw"
    pwfile.write_text(PW + "\n", encoding="utf-8")
    pwfile.chmod(0o600)
    env = {
        **os.environ,
        "PATH": f"{fb}{os.pathsep}/usr/bin{os.pathsep}/bin",
        "FAKE_LOG": str(log), "FAKE_SQL": str(tmp_path / "sql.log"), "FAKE_HBA": str(hba), "FAKE_USER": "ana",
        "S2S_PGADMIN_ROOT": "1",
        **extra,
    }
    return env, pwfile


def _run_admin(env: dict[str, str], pwfile: Path, user: str = "ana") -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(ADMIN), "setup", user, str(pwfile)], env=env, capture_output=True, text=True, timeout=60)


# ── scripts/postgres_admin.sh ────────────────────────────────────────────────────────────────────────────────────

def test_admin_linux_creates_role_and_db_via_peer(tmp_path: Path) -> None:
    env, pwfile = _admin_env(tmp_path, FAKE_TCP_OK="1")
    r = _run_admin(env, pwfile)
    assert r.returncode == 0, r.stdout + r.stderr
    sql = (tmp_path / "sql.log").read_text(encoding="utf-8")
    assert "\\set u 'ana'" in sql and f"\\set p '{PW}'" in sql
    assert "CREATE ROLE %I LOGIN CREATEDB" in sql and "PASSWORD %L" in sql and "CREATE DATABASE %I OWNER %I" in sql
    calls = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert "RUNUSER -u postgres" in calls          # entra como postgres por el socket (peer)
    assert "SYSTEMCTL enable --now postgresql" in calls
    assert PW not in calls                           # CA-06: la contraseña nunca va en la línea de comandos
    assert "pg_hba" not in (tmp_path / "pg_hba.conf").read_text(encoding="utf-8") or True
    assert "scram-sha-256" not in (tmp_path / "pg_hba.conf").read_text(encoding="utf-8")


def test_admin_fedora_ident_adds_scram_lines_for_that_role(tmp_path: Path) -> None:
    env, pwfile = _admin_env(tmp_path)
    r = _run_admin(env, pwfile)
    assert r.returncode == 0, r.stdout + r.stderr
    hba = (tmp_path / "pg_hba.conf").read_text(encoding="utf-8").splitlines()
    assert hba[:2] == ["host all ana 127.0.0.1/32 scram-sha-256", "host all ana ::1/128 scram-sha-256"]
    assert hba[2:] == ["local all postgres peer", "host all all 127.0.0.1/32 ident"]
    assert not (tmp_path / "pg_hba.conf.s2s-bak").exists()


def test_admin_restores_hba_when_password_login_still_fails(tmp_path: Path) -> None:
    env, pwfile = _admin_env(tmp_path)
    # psql que nunca deja entrar al rol por TCP, ni con la línea scram
    psql = tmp_path / "fakebin" / "psql"
    psql.write_text(_FAKE_PSQL.replace('grep -q "host all $FAKE_USER', 'false && grep -q "host all $FAKE_USER'), encoding="utf-8")
    original = (tmp_path / "pg_hba.conf").read_text(encoding="utf-8")
    r = _run_admin(env, pwfile)
    assert r.returncode == 1
    assert "sigue rechazando la contraseña" in r.stderr
    assert (tmp_path / "pg_hba.conf").read_text(encoding="utf-8") == original
    assert not (tmp_path / "pg_hba.conf.s2s-bak").exists()


@pytest.mark.parametrize("user, pw", [("ana; rm -rf /", PW), ("ana", "corta"), ("ana", "con'comilla0000000000")])
def test_admin_rejects_bad_input(tmp_path: Path, user: str, pw: str) -> None:
    env, pwfile = _admin_env(tmp_path)
    pwfile.write_text(pw + "\n", encoding="utf-8")
    r = _run_admin(env, pwfile, user)
    assert r.returncode == 1
    assert not (tmp_path / "sql.log").exists()


def test_admin_self_mode_for_homebrew(tmp_path: Path) -> None:
    """Sin root (Homebrew): entra como el propio usuario, sin runuser ni systemctl."""
    env, pwfile = _admin_env(tmp_path, S2S_PGADMIN_ROOT="0", FAKE_TCP_OK="1", FAKE_UNAME="Darwin")
    r = _run_admin(env, pwfile)
    assert r.returncode == 0, r.stdout + r.stderr
    calls = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert "RUNUSER" not in calls and "SYSTEMCTL" not in calls


# ── install.sh: progreso ─────────────────────────────────────────────────────────────────────────────────────────

def _lib(tmp_path: Path, script: str, **env_extra: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "S2S_INSTALL_LIB": "1", "ORCH_ROOT": str(tmp_path / "orch"), "CI": "1", **env_extra}
    code = f'source "{INSTALL}"\n{script}'
    return subprocess.run(["bash", "-c", code], env=env, capture_output=True, text=True, timeout=60)


def test_progress_heartbeat_and_log_without_terminal(tmp_path: Path) -> None:
    """CA-01: sin terminal, un aviso cada N s; la salida del comando va a su registro, no a la pantalla."""
    log = tmp_path / "logs" / "install-x.log"
    r = _lib(tmp_path, f'run_with_progress "[1/1] Herramienta" 60 "1-2 min" "{log}" bash -c "echo salida-interna; sleep 3"',
             ORCH_PROGRESS_HEARTBEAT="1")
    assert r.returncode == 0, r.stderr
    assert "→ [1/1] Herramienta (suele tardar 1-2 min)…" in r.stdout
    assert r.stdout.count("sigue en marcha") >= 2
    assert "No cierres esta ventana" in r.stdout
    assert "✓ [1/1] Herramienta (0:0" in r.stdout
    assert "salida-interna" not in r.stdout
    assert "salida-interna" in log.read_text(encoding="utf-8")


def test_progress_failure_shows_tail_and_log(tmp_path: Path) -> None:
    log = tmp_path / "logs" / "install-y.log"
    r = _lib(tmp_path, f'run_with_progress "Paso" 10 "poco" "{log}" bash -c "echo motivo-del-fallo; exit 3" || echo "rc=$?"')
    assert "rc=3" in r.stdout
    assert "Paso falló" in r.stderr and str(log) in r.stderr
    assert "│ motivo-del-fallo" in r.stderr


def test_estimated_percent_never_reaches_100() -> None:
    r = subprocess.run(["bash", "-c", f'S2S_INSTALL_LIB=1 source "{INSTALL}"; for e in 0 30 60 120 600; do est_percent $e 60; echo; done'],
                       capture_output=True, text=True, timeout=30, env={**os.environ, "CI": "1"})
    assert r.stdout.split() == ["0", "45", "90", "92", "94"]


def test_tools_are_asked_first_then_installed_in_queue(tmp_path: Path) -> None:
    """Primero se pregunta por todo; después «Instalando herramientas» con [1/N]…[N/N] y registro por herramienta."""
    import sys
    fb = tmp_path / "bin"
    fb.mkdir()
    for real in ("bash", "env", "node", "npm", "id", "head", "tail", "sed", "mkdir", "dirname", "sleep", "cat", "tr",
                 "uname", "seq", "chmod"):
        src = shutil.which(real)
        if src:
            (fb / real).symlink_to(src)
    (fb / "python3").symlink_to(sys.executable)  # Python 3.11+ con venv: solo falta git
    # PostgreSQL 16 presente: la cola solo lleva git (sin esto dependía del PostgreSQL de cada máquina; en los runners
    # de CI no hay 16 y entraba también en la cola)
    _exe(fb / "psql", '#!/bin/sh\necho "psql (PostgreSQL) 16.4"\n')
    # git falta; apt-get lo «instala» con un git falso que no sabe clonar (la instalación se detiene ahí)
    fake_git = '#!/bin/sh\nif [ "$1" = "--version" ]; then echo git version 2.45.0; exit 0; fi\nexit 1\n'
    _exe(fb / "apt-get", '#!/usr/bin/env bash\necho "apt-get $*"\n'
         f'if [[ "$*" == *"install -y git"* ]]; then printf \'%s\' \'{fake_git}\' > "{fb}/git"; chmod +x "{fb}/git"; fi\n')
    _exe(fb / "sudo", '#!/usr/bin/env bash\n[[ "$1" == "-n" ]] && shift\n[[ "$1" == "true" || "$1" == "-v" ]] && exit 0\nexec "$@"\n')
    env = {**os.environ, "PATH": str(fb), "ORCH_ROOT": str(tmp_path / "orch"), "ORCH_STATE_DIR": str(tmp_path / "st"),
           "CI": "1", "ORCH_ASSUME_YES": "1", "ORCH_REPO": str(tmp_path / "no-existe"), "ORCH_PROGRESS_HEARTBEAT": "1"}
    r = subprocess.run(["bash", str(INSTALL), "--no-start", "--no-path"], env=env, capture_output=True, text=True, timeout=120)
    out = r.stdout
    assert "¿Deseas instalar/actualizar Git ahora?" in out
    assert "═══ Instalando herramientas (1) ═══" in out
    assert out.index("¿Deseas instalar/actualizar Git ahora?") < out.index("Instalando herramientas")
    assert "✓ [1/1] Git" in out, out + r.stderr
    assert (tmp_path / "orch" / "logs" / "install-git.log").is_file()
    assert "Falta git" not in r.stderr  # se instaló y el nuevo escaneo lo encuentra


def test_save_pgpass_puts_spec2ship_first_and_keeps_others(tmp_path: Path) -> None:
    f = tmp_path / "pgpass"
    f.write_text("otro:5432:*:x:y\nlocalhost:5432:*:ana:vieja\n", encoding="utf-8")
    r = _lib(tmp_path, f'save_pgpass ana "{PW}"', PGPASSFILE=str(f))
    assert r.returncode == 0, r.stderr
    lines = f.read_text(encoding="utf-8").splitlines()
    assert lines == [f"localhost:5432:*:ana:{PW}", f"127.0.0.1:5432:*:ana:{PW}", "otro:5432:*:x:y"]
    assert oct(f.stat().st_mode & 0o777) == "0o600"
    assert PW not in r.stdout


def test_configure_postgres_mode_and_summary_texts() -> None:
    text = INSTALL.read_text(encoding="utf-8")
    assert "--configure-postgres) CONFIGURE_POSTGRES=1" in text
    assert 'if [[ "$CONFIGURE_POSTGRES" == "1" ]]; then' in text
    assert "Ajustes › Sistema › Base de datos" in text
    assert 'brew:postgresql) brew install postgresql@16 ;;' in text  # sin «|| true» que escondía fallos
    assert "sudo apt-get" not in text  # todo pasa por $SUDO (sudo -n tras pedir la contraseña al principio)


def test_no_bash_variable_followed_by_non_ascii() -> None:
    """Sin locale UTF-8 (sudo, pkexec, el backend) bash 3.2 lee «…» o «»» como parte del nombre: siempre ${VAR}."""
    import re
    pat = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*[^\x00-\x7F]")
    scripts = [INSTALL, APP / "start.sh", APP / "stop.sh", APP / "uninstall.sh", APP / "bin" / "orch-update",
               *sorted((APP / "scripts").glob("*.sh"))]
    bad = [f"{s.name}:{i}" for s in scripts if s.exists()
           for i, line in enumerate(s.read_text(encoding="utf-8").splitlines(), 1)
           if pat.search(line) and not line.lstrip().startswith("#")]
    assert not bad, bad
