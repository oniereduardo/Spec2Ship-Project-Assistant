"""S2S-125: PostgreSQL 16 y Git 2.29 en Linux aunque el repositorio del sistema traiga versiones anteriores.

Gestores de paquetes, sudo, curl, rpm y psql son falsos: registran lo que se les pide y nunca tocan el sistema.
La instalación real se prueba en el CI (job «PostgreSQL 16 en Linux», contenedores Debian, Ubuntu y Rocky).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_unix_postgres_s2s119 as s119  # noqa: E402  — helpers de postgres_admin.sh

APP = Path(__file__).resolve().parents[3]
INSTALL = APP / "install.sh"
ADMIN = APP / "scripts" / "postgres_admin.sh"

pytestmark = pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"), reason="scripts de bash")


def _exe(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


def _fakes(tmp_path: Path, *, candidate: str = "14+238", codename: str = "jammy", os_id: str = "ubuntu",
           curl_ok: bool = True, git: str = "2.34.1") -> tuple[Path, dict[str, str]]:
    fb = tmp_path / "fakebin"
    log = tmp_path / "calls.log"
    _exe(fb / "sudo", '#!/usr/bin/env bash\n[[ "$1" == "-n" ]] && shift\necho "SUDO $*" >> "$FAKE_LOG"\n'
                      '[[ "$1" == "tee" ]] && cat > /dev/null\nexit 0\n')
    _exe(fb / "apt-cache", '#!/usr/bin/env bash\necho "APT-CACHE $*" >> "$FAKE_LOG"\n'
                           'if [[ "$1" == "policy" ]]; then echo "postgresql:"; echo "  Installed: (none)"; '
                           'echo "  Candidate: $FAKE_CANDIDATE"; fi\nexit 0\n')
    _exe(fb / "curl", '#!/usr/bin/env bash\necho "CURL $*" >> "$FAKE_LOG"\n[[ "$FAKE_CURL_OK" == "1" ]]\n')
    _exe(fb / "git", '#!/usr/bin/env bash\necho "git version $FAKE_GIT"\n')
    # Clústeres de Debian/Ubuntu: por defecto el 16 ya existe (el postinst lo crea)
    _exe(fb / "pg_lsclusters", '#!/usr/bin/env bash\nprintf "%b" "${FAKE_CLUSTERS-14  main    5432 online postgres /x /y\\n16  main    5433 down   postgres /x /y\\n}"\n')
    osr = tmp_path / "os-release"
    osr.write_text(f'ID={os_id}\nVERSION_CODENAME={codename}\n', encoding="utf-8")
    env = {**os.environ, "S2S_INSTALL_LIB": "1", "ORCH_ROOT": str(tmp_path / "orch"), "CI": "1",
           "PATH": f"{fb}{os.pathsep}{os.environ['PATH']}", "FAKE_LOG": str(log), "FAKE_CANDIDATE": candidate,
           "FAKE_CURL_OK": "1" if curl_ok else "0", "FAKE_GIT": git, "S2S_OS_RELEASE": str(osr),
           # La clave del PGDG: nunca la del sistema (en un runner con PostgreSQL ya existe)
           "S2S_PGDG_APT_KEY": str(tmp_path / "pgdg" / "apt.postgresql.org.asc")}
    return log, env


def _run(env: dict[str, str], body: str) -> subprocess.CompletedProcess[str]:
    code = f'source "{INSTALL}"\nSUDO="sudo -n"; SUDO_READY=1\n{body}'
    return subprocess.run(["bash", "-c", code], env=env, capture_output=True, text=True, timeout=60)


def _calls(log: Path) -> list[str]:
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


# ── Debian/Ubuntu ────────────────────────────────────────────────────────────────────────────────────────────────

def test_apt_old_repo_adds_pgdg_and_installs_postgresql_16(tmp_path: Path) -> None:
    """CA-01/CA-02: Ubuntu 22.04 (repositorio con la 14) → repositorio PGDG con signed-by y postgresql-16."""
    log, env = _fakes(tmp_path)
    r = _run(env, "apt_install_pg16 && echo rc=0 || echo rc=$?")
    assert "rc=0" in r.stdout, r.stdout + r.stderr
    calls = _calls(log)
    sudo = [c for c in calls if c.startswith("SUDO ")]
    assert sudo[0] == "SUDO apt-get update -qq"
    assert "SUDO apt-get install -y ca-certificates curl postgresql-common" in sudo
    # Antes de añadirlo se comprueba que postgresql.org publica para esta versión del sistema
    assert "CURL -fsSI https://apt.postgresql.org/pub/repos/apt/dists/jammy-pgdg/Release" in calls
    key = env["S2S_PGDG_APT_KEY"]
    assert f"SUDO curl -fsSL -o {key} https://www.postgresql.org/media/keys/ACCC4CF8.asc" in sudo
    assert "SUDO tee /etc/apt/sources.list.d/pgdg.list" in sudo
    assert sudo[-1] == "SUDO apt-get install -y postgresql-16 postgresql-client-16"
    assert not any("apt-key" in c or "apt.postgresql.org.sh" in c for c in calls)


def test_apt_creates_the_16_cluster_if_the_postinst_did_not(tmp_path: Path) -> None:
    """CI de Ubuntu 22.04: sin clúster 16, Spec2Ship acababa en el 14 del 5432. Se crea con pg_createcluster."""
    log, env = _fakes(tmp_path)
    env["FAKE_CLUSTERS"] = "14  main    5432 online postgres /x /y\\n"
    r = _run(env, "apt_install_pg16 && echo rc=0 || echo rc=$?")
    assert "rc=0" in r.stdout, r.stdout + r.stderr
    sudo = [c for c in _calls(log) if c.startswith("SUDO ")]
    assert sudo[-2:] == ["SUDO apt-get install -y postgresql-16 postgresql-client-16", "SUDO pg_createcluster 16 main"]


def test_apt_reuses_the_pgdg_key_of_postgresql_common(tmp_path: Path) -> None:
    """Nunca el apt.postgresql.org.sh del sistema (el de Ubuntu 22.04 usa apt-key y necesita gnupg): si
    postgresql-common trae la clave, se usa sin descargarla."""
    log, env = _fakes(tmp_path)
    key = Path(env["S2S_PGDG_APT_KEY"])
    key.parent.mkdir(parents=True)
    key.write_text("-----BEGIN PGP PUBLIC KEY BLOCK-----\n", encoding="utf-8")
    r = _run(env, "apt_install_pg16 && echo rc=0 || echo rc=$?")
    assert "rc=0" in r.stdout, r.stdout + r.stderr
    sudo = [c for c in _calls(log) if c.startswith("SUDO ")]
    assert not any(c.startswith("SUDO curl") or "apt.postgresql.org.sh" in c for c in sudo)
    assert "SUDO tee /etc/apt/sources.list.d/pgdg.list" in sudo


def test_apt_removes_the_pgdg_source_if_apt_update_fails(tmp_path: Path) -> None:
    """Una fuente que hace fallar apt-get update (clave, red) se quita: los apt-get siguientes deben funcionar."""
    log, env = _fakes(tmp_path)
    _exe(tmp_path / "fakebin" / "sudo", '#!/usr/bin/env bash\n[[ "$1" == "-n" ]] && shift\necho "SUDO $*" >> "$FAKE_LOG"\n'
                                        '[[ "$1" == "tee" ]] && { cat > /dev/null; touch "$FAKE_ADDED"; }\n'
                                        '[[ "$*" == "apt-get update -qq" && -f "$FAKE_ADDED" ]] && exit 100\nexit 0\n')
    env["FAKE_ADDED"] = str(tmp_path / "added")
    r = _run(env, "apt_install_pg16 && echo rc=0 || echo rc=$?")
    assert "rc=1" in r.stdout, r.stdout + r.stderr
    assert "se quita (/etc/apt/sources.list.d/pgdg.list)" in r.stdout + r.stderr
    sudo = [c for c in _calls(log) if c.startswith("SUDO ")]
    assert "SUDO rm -f /etc/apt/sources.list.d/pgdg.list" in sudo
    assert not any("postgresql-16" in c for c in sudo)


def test_apt_repo_with_16_adds_no_repository(tmp_path: Path) -> None:
    """CA-03: Ubuntu 24.04 ya trae la 16: ningún repositorio nuevo."""
    log, env = _fakes(tmp_path, candidate="16+257build1", codename="noble")
    r = _run(env, "apt_install_pg16 && echo rc=0 || echo rc=$?")
    assert "rc=0" in r.stdout, r.stderr
    calls = _calls(log)
    assert not any("pgdg" in c or "postgresql-common" in c or c.startswith("CURL") for c in calls)
    assert calls[-1] == "SUDO apt-get install -y postgresql-16 postgresql-client-16"


def test_apt_unsupported_release_never_leaves_a_broken_source(tmp_path: Path) -> None:
    """Ubuntu 20.04: postgresql.org ya no publica para focal → aviso, sin fuente nueva ni instalación."""
    log, env = _fakes(tmp_path, candidate="12+214", codename="focal", curl_ok=False)
    r = _run(env, "apt_install_pg16 && echo rc=0 || echo rc=$?")
    assert "rc=1" in r.stdout
    assert "no publica PostgreSQL para focal" in r.stdout + r.stderr
    sudo = [c for c in _calls(log) if c.startswith("SUDO ")]
    assert not any("tee" in c or "postgresql-16" in c for c in sudo)


def test_pg_needs_pgdg_only_for_old_apt_or_dnf_repos(tmp_path: Path) -> None:
    _, env = _fakes(tmp_path)
    r = _run(env, 'for pm in apt brew pacman none; do pg_needs_pgdg $pm && echo "$pm:si" || echo "$pm:no"; done')
    assert r.stdout.split() == ["apt:si", "brew:no", "pacman:no", "none:no"]
    env["FAKE_CANDIDATE"] = "(none)"  # el repositorio no trae PostgreSQL
    assert _run(env, "pg_needs_pgdg apt && echo si").stdout.strip() == "si"
    env["FAKE_CANDIDATE"] = "17+278"
    assert _run(env, "pg_needs_pgdg apt || echo no").stdout.strip() == "no"


# ── Fedora/RHEL (PGDG) ───────────────────────────────────────────────────────────────────────────────────────────

def _dnf_env(tmp_path: Path, server_version: str = "13.20") -> tuple[Path, dict[str, str], Path]:
    log, env = _fakes(tmp_path)
    fb = tmp_path / "fakebin"
    _exe(fb / "dnf", '#!/usr/bin/env bash\necho "DNF $*" >> "$FAKE_LOG"\n'
                     'if [[ "$*" == "-q info postgresql-server" ]]; then echo "Version      : $FAKE_SERVER_VERSION"; fi\n'
                     'exit 0\n')
    _exe(fb / "rpm", '#!/usr/bin/env bash\n[[ "$*" == "-E %rhel" ]] && echo 9\n[[ "$*" == "-E %fedora" ]] && echo 40\nexit 0\n')
    _exe(fb / "uname", '#!/usr/bin/env bash\n[[ "$1" == "-m" ]] && echo x86_64 || echo Linux\n')
    root = tmp_path / "root"
    data = root / "var" / "lib" / "pgsql" / "16" / "data"
    # postgresql-16-setup falso: crea el clúster con el puerto por defecto
    _exe(root / "usr" / "pgsql-16" / "bin" / "postgresql-16-setup",
         f'#!/usr/bin/env bash\necho "SETUP $*" >> "$FAKE_LOG"\nmkdir -p "{data}"\necho 16 > "{data}/PG_VERSION"\n'
         f'echo "#port = 5432" > "{data}/postgresql.conf"\n')
    env.update(FAKE_SERVER_VERSION=server_version, S2S_PG_ROOT=str(root),
               S2S_FEDORA_RELEASE=str(tmp_path / "no-fedora-release"))
    return log, env, data


def test_dnf_rhel_adds_pgdg_initdb_and_free_port(tmp_path: Path) -> None:
    """CA-04: Rocky/Alma 9 → RPM del PGDG, módulo de AppStream desactivado, postgresql16-server, clúster en el 5433."""
    log, env, data = _dnf_env(tmp_path)
    # Como root (SUDO vacío); otro PostgreSQL ocupa el 5432
    r = _run(env, 'SUDO=""; port_busy() { [[ "$1" == 5432 ]]; }; dnf_install_pg16 && echo rc=0 || echo rc=$?')
    assert "rc=0" in r.stdout, r.stdout + r.stderr
    calls = _calls(log)
    assert ("DNF install -y https://download.postgresql.org/pub/repos/yum/reporpms/EL-9-x86_64/"
            "pgdg-redhat-repo-latest.noarch.rpm") in calls
    assert "DNF -qy module disable postgresql" in calls
    assert "DNF install -y postgresql16-server postgresql16" in calls
    assert "SETUP initdb" in calls
    conf = (data / "postgresql.conf").read_text(encoding="utf-8")
    assert "port = 5433  # Spec2Ship (S2S-125)" in conf
    # pg16_port lee ese puerto (sin pg_lsclusters)
    r = _run(env, 'pg_lsclusters() { :; }; pg16_port')
    assert r.stdout.strip() == "5433", r.stderr


def test_dnf_fedora_with_16_uses_its_own_packages(tmp_path: Path) -> None:
    log, env, _ = _dnf_env(tmp_path, server_version="16.4")
    _exe(tmp_path / "fakebin" / "dnf", '#!/usr/bin/env bash\necho "DNF $*" >> "$FAKE_LOG"\n'
                                       '[[ "$*" == "-q info postgresql-server" ]] && echo "Version      : 16.4"\n'
                                       '[[ "$*" == "-q list postgresql16-server" ]] && exit 1\nexit 0\n')
    r = _run(env, "dnf_install_pg16 && echo rc=0 || echo rc=$?")
    assert "rc=0" in r.stdout, r.stderr
    calls = _calls(log)
    assert not any("pgdg" in c for c in calls)
    assert "SUDO dnf install -y postgresql-server postgresql" in calls


# ── Git en Ubuntu 20.04 ──────────────────────────────────────────────────────────────────────────────────────────

def test_old_git_on_ubuntu_adds_the_git_core_ppa(tmp_path: Path) -> None:
    """CA-05: Git 2.25 tras apt → PPA oficial git-core y reinstalación."""
    log, env = _fakes(tmp_path, git="2.25.1", codename="focal")
    r = _run(env, "apt_git_ppa_if_old && echo rc=0 || echo rc=$?")
    assert "rc=0" in r.stdout, r.stderr
    sudo = [c for c in _calls(log) if c.startswith("SUDO ")]
    assert sudo == ["SUDO apt-get install -y software-properties-common", "SUDO add-apt-repository -y ppa:git-core/ppa",
                    "SUDO apt-get update -qq", "SUDO apt-get install -y git"]


@pytest.mark.parametrize("fails, ok", [(2, True), (3, False)])
def test_git_ppa_retries_when_launchpad_fails(tmp_path: Path, fails: int, ok: bool) -> None:
    """Launchpad a veces responde «'~git-core' user or team does not exist»: se reintenta hasta 3 veces."""
    log, env = _fakes(tmp_path, git="2.25.1", codename="focal")
    _exe(tmp_path / "fakebin" / "sudo",
         '#!/usr/bin/env bash\n[[ "$1" == "-n" ]] && shift\necho "SUDO $*" >> "$FAKE_LOG"\n'
         'if [[ "$1" == "add-apt-repository" ]]; then n=$(($(cat "$FAKE_N" 2>/dev/null || echo 0) + 1)); echo "$n" > "$FAKE_N"\n'
         '  [[ "$n" -gt "$FAKE_FAILS" ]] || { echo "ERROR: \'~git-core\' user or team does not exist." >&2; exit 1; }; fi\nexit 0\n')
    env.update(FAKE_N=str(tmp_path / "n"), FAKE_FAILS=str(fails), S2S_RETRY_SLEEP="0")
    r = _run(env, "apt_git_ppa_if_old && echo rc=0 || echo rc=$?")
    sudo = [c for c in _calls(log) if c.startswith("SUDO ")]
    assert sudo.count("SUDO add-apt-repository -y ppa:git-core/ppa") == min(fails + 1, 3)
    if ok:
        assert "rc=0" in r.stdout and sudo[-1] == "SUDO apt-get install -y git", r.stdout + r.stderr
    else:
        assert "rc=1" in r.stdout and "Launchpad no respondió" in r.stdout + r.stderr
        assert "SUDO apt-get install -y git" not in sudo


@pytest.mark.parametrize("git, os_id", [("2.34.1", "ubuntu"), ("2.25.1", "debian")])
def test_git_ppa_only_for_old_git_on_ubuntu(tmp_path: Path, git: str, os_id: str) -> None:
    log, env = _fakes(tmp_path, git=git, os_id=os_id)
    r = _run(env, "apt_git_ppa_if_old && echo rc=0 || echo rc=$?")
    assert "rc=0" in r.stdout
    assert not [c for c in _calls(log) if c.startswith("SUDO ")]


# ── Detección y preguntas ────────────────────────────────────────────────────────────────────────────────────────

def test_scan_prefers_the_newest_psql_over_an_old_one_in_path(tmp_path: Path) -> None:
    """Debian con la 14 en el PATH (pg_wrapper) y la 16 instalada al lado: cuenta la 16."""
    fb = tmp_path / "fakebin"
    _exe(fb / "psql", '#!/bin/sh\necho "psql (PostgreSQL) 14.11"\n')
    new = _exe(tmp_path / "usr" / "lib" / "postgresql" / "16" / "bin" / "psql", '#!/bin/sh\necho "psql (PostgreSQL) 16.6"\n')
    env = {**os.environ, "PATH": f"{fb}{os.pathsep}{os.environ['PATH']}", "S2S_INSTALL_LIB": "1", "CI": "1",
           "S2S_PSQL_CANDIDATES": f"{tmp_path}/usr/lib/postgresql/*/bin/psql"}
    r = subprocess.run(["bash", "-c", f'source "{INSTALL}"; scan_postgres; echo "$PG_STATUS|$PG_VER|$PG_BIN"'],
                       env=env, capture_output=True, text=True, timeout=30)
    assert r.stdout.strip() == f"ok|16.6|{new}", r.stderr
    env["S2S_PSQL_CANDIDATES"] = ""  # solo la del PATH
    r = subprocess.run(["bash", "-c", f'source "{INSTALL}"; scan_postgres; echo "$PG_STATUS|$PG_VER"'],
                       env=env, capture_output=True, text=True, timeout=30)
    assert r.stdout.strip() == "outdated|14.11"


def test_postgresql_question_defaults_to_yes_and_names_the_repository() -> None:
    """CA-06/CA-07: «Sí» por defecto (como Windows); el repositorio se nombra antes y solo se añade si se acepta."""
    src = INSTALL.read_text(encoding="utf-8")
    assert 'prompt_yes_no "¿Deseas instalar/actualizar PostgreSQL 16 ahora?" "S"' in src
    assert 'prompt_yes_no "¿Deseas instalar/actualizar PostgreSQL 16 ahora?" "N"' not in src
    question = src.index('¿Deseas instalar/actualizar PostgreSQL 16 ahora?" "S"')
    assert src.rindex("repositorio oficial de postgresql.org", 0, question) < question
    # Los repositorios solo se añaden dentro de la instalación (install_tool_pkg), nunca al preguntar
    flow = src[src.index("# 2.4 PostgreSQL 16"):src.index("install_queue ${QUEUE")]
    assert "apt_add_pgdg" not in flow and "dnf_add_pgdg" not in flow


# ── postgres_admin.sh ────────────────────────────────────────────────────────────────────────────────────────────

def test_admin_peer_mode_uses_the_spec2ship_port(tmp_path: Path) -> None:
    """Con dos clústeres, «peer» por el socket debe ir al de Spec2Ship (5433), no al del 5432."""
    env, pwfile = s119._admin_env(tmp_path, FAKE_TCP_OK="1")
    r = subprocess.run(["bash", str(ADMIN), "setup", "ana", str(pwfile), "5433"], env=env, capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    peer = [ln for ln in (tmp_path / "calls.log").read_text(encoding="utf-8").splitlines()
            if ln.startswith("ARGS") and "-h localhost" not in ln and ln != "ARGS --version"]
    assert peer and all("-p 5433" in ln for ln in peer)


def test_admin_debian_with_systemctl_but_no_systemd_uses_the_init_script(tmp_path: Path) -> None:
    """Contenedor o WSL: el postgresql-common del PGDG instala systemd, pero no está en marcha. systemctl falla y
    se sigue con «service postgresql start» (antes, set -e cortaba el script ahí)."""
    env, pwfile = s119._admin_env(tmp_path, FAKE_TCP_OK="1")
    fb = tmp_path / "fakebin"
    _exe(fb / "systemctl", '#!/usr/bin/env bash\necho "SYSTEMCTL $*" >> "$FAKE_LOG"\n'
                           '[[ "$1" == "list-unit-files" ]] && exit 0\n'
                           'echo "System has not been booted with systemd as init system (PID 1)." >&2\nexit 1\n')
    _exe(fb / "service", '#!/usr/bin/env bash\necho "SERVICE $*" >> "$FAKE_LOG"\n')
    r = s119._run_admin(env, pwfile)
    assert r.returncode == 0, r.stdout + r.stderr
    calls = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert "SYSTEMCTL start postgresql" in calls and "SERVICE postgresql start" in calls
    assert "PostgreSQL listo" in r.stdout


def test_admin_with_systemd_does_not_call_the_init_script(tmp_path: Path) -> None:
    env, pwfile = s119._admin_env(tmp_path, FAKE_TCP_OK="1")
    _exe(tmp_path / "fakebin" / "service", '#!/usr/bin/env bash\necho "SERVICE $*" >> "$FAKE_LOG"\n')
    r = s119._run_admin(env, pwfile)
    assert r.returncode == 0, r.stdout + r.stderr
    calls = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert "SYSTEMCTL enable --now postgresql" in calls and "SERVICE" not in calls


def test_dnf_fedora_versioned_packages_without_pgdg_use_postgresql_server(tmp_path: Path) -> None:
    """Fedora publica también postgresql16-server, con otra estructura que el del PGDG (/usr/pgsql-16): sin haber
    añadido el PGDG se instala el postgresql-server del sistema y no se llama a postgresql-16-setup."""
    log, env, _ = _dnf_env(tmp_path, server_version="18.1")
    r = _run(env, "dnf_install_pg16 && echo rc=0 || echo rc=$?")
    assert "rc=0" in r.stdout, r.stderr
    calls = _calls(log)
    assert "SUDO dnf install -y postgresql-server postgresql" in calls
    assert not any("postgresql16-server" in c and "install" in c for c in calls)
    assert not any(c.startswith("SETUP") for c in calls)


_FAKE_INITDB = ('#!/usr/bin/env bash\necho "INITDB $*" >> "$FAKE_LOG"\n'
                'while [[ $# -gt 0 ]]; do [[ "$1" == "-D" ]] && d="$2"; shift; done\n'
                'mkdir -p "$d"\necho 17 > "$d/PG_VERSION"\n')


def _distro_admin_env(tmp_path: Path, *, systemd: bool) -> tuple[dict[str, str], Path, Path]:
    env, pwfile = s119._admin_env(tmp_path, FAKE_TCP_OK="1")
    fb = tmp_path / "fakebin"
    if not systemd:
        _exe(fb / "systemctl", '#!/usr/bin/env bash\necho "SYSTEMCTL $*" >> "$FAKE_LOG"\n'
                               'echo "System has not been booted with systemd as init system (PID 1)." >&2\nexit 1\n')
    _exe(fb / "initdb", _FAKE_INITDB)
    _exe(fb / "pg_ctl", '#!/usr/bin/env bash\necho "PG_CTL $*" >> "$FAKE_LOG"\n')
    root = tmp_path / "root"
    env["S2S_PG_ROOT"] = str(root)
    return env, pwfile, root


def test_admin_fedora_without_systemd_initdb_and_pg_ctl(tmp_path: Path) -> None:
    """S2S-119 CA-03: Fedora en un contenedor o WSL. postgresql-setup necesita systemd y falla: initdb directo como
    postgres y arranque con pg_ctl."""
    env, pwfile, root = _distro_admin_env(tmp_path, systemd=False)
    _exe(tmp_path / "fakebin" / "postgresql-setup",
         '#!/usr/bin/env bash\necho "PGSETUP $*" >> "$FAKE_LOG"\necho "Failed to get D-Bus connection" >&2\nexit 1\n')
    r = s119._run_admin(env, pwfile)
    assert r.returncode == 0, r.stdout + r.stderr
    data = root / "var" / "lib" / "pgsql" / "data"
    calls = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert "PGSETUP --initdb" in calls
    assert f"INITDB -D {data} --auth-local=peer --auth-host=scram-sha-256" in calls
    assert f"PG_CTL -D {data} -l {data.parent}/s2s-start.log -w start" in calls
    assert "PostgreSQL listo" in r.stdout


def test_admin_arch_without_systemd_initdb_and_pg_ctl(tmp_path: Path) -> None:
    """S2S-119 CA-03: Arch sin systemd. initdb en /var/lib/postgres/data y pg_ctl."""
    env, pwfile, root = _distro_admin_env(tmp_path, systemd=False)
    (root / "var" / "lib" / "postgres").mkdir(parents=True)
    r = s119._run_admin(env, pwfile)
    assert r.returncode == 0, r.stdout + r.stderr
    data = root / "var" / "lib" / "postgres" / "data"
    calls = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert f"INITDB -D {data} --auth-local=peer --auth-host=scram-sha-256" in calls
    assert f"PG_CTL -D {data} -l {data.parent}/s2s-start.log -w start" in calls


def test_admin_container_systemctl_that_ignores_start_falls_back_to_pg_ctl(tmp_path: Path) -> None:
    """Contenedor Fedora/Arch: «systemctl enable --now» devuelve 0 pero no arranca nada (no hay postmaster.pid)."""
    env, pwfile, root = _distro_admin_env(tmp_path, systemd=True)  # systemctl falso que siempre devuelve 0
    (root / "var" / "lib" / "postgres").mkdir(parents=True)
    r = s119._run_admin(env, pwfile)
    assert r.returncode == 0, r.stdout + r.stderr
    data = root / "var" / "lib" / "postgres" / "data"
    calls = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert "SYSTEMCTL enable --now postgresql" in calls
    assert f"PG_CTL -D {data} -l {data.parent}/s2s-start.log -w start" in calls


def test_admin_fedora_with_systemd_does_not_use_pg_ctl(tmp_path: Path) -> None:
    """Con systemd en marcha, postgresql-setup inicializa y systemctl arranca (hay postmaster.pid): nada de pg_ctl."""
    env, pwfile, root = _distro_admin_env(tmp_path, systemd=True)
    data = root / "var" / "lib" / "pgsql" / "data"
    _exe(tmp_path / "fakebin" / "postgresql-setup",
         f'#!/usr/bin/env bash\necho "PGSETUP $*" >> "$FAKE_LOG"\nmkdir -p "{data}"\necho 16 > "{data}/PG_VERSION"\n')
    _exe(tmp_path / "fakebin" / "systemctl",
         f'#!/usr/bin/env bash\necho "SYSTEMCTL $*" >> "$FAKE_LOG"\n[[ "$1" == "enable" ]] && echo 1 > "{data}/postmaster.pid"\nexit 0\n')
    r = s119._run_admin(env, pwfile)
    assert r.returncode == 0, r.stdout + r.stderr
    calls = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert "PGSETUP --initdb" in calls and "SYSTEMCTL enable --now postgresql" in calls
    assert "INITDB" not in calls and "PG_CTL" not in calls


def test_ci_covers_fedora_and_arch() -> None:
    ci = (APP / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert 'image: "fedora:latest", mode: postgres' in ci and 'image: "archlinux:latest", mode: postgres' in ci
    script = (APP / ".github" / "ci" / "linux-pg16.sh").read_text(encoding="utf-8")
    assert "pacman -Syu --noconfirm" in script


def test_ci_script_reports_failures_as_annotations() -> None:
    """install.sh define su propio fail() (sin anotación): el script de CI no debe depender de un fail() suyo, y
    todo fallo, también el de set -e, tiene que dejar una anotación ::error legible sin iniciar sesión."""
    ci = (APP / ".github" / "ci" / "linux-pg16.sh").read_text(encoding="utf-8")
    body = ci[ci.index("source ./install.sh"):]
    assert not any(ln.strip().startswith("fail ") or " fail " in ln for ln in body.splitlines())
    assert "trap 'on_err $? $LINENO \"$BASH_COMMAND\"' ERR" in ci
    assert '"$LOGS_DIR/install-postgresql-setup.log"' in ci


def test_admin_starts_pgdg_cluster_without_systemd(tmp_path: Path) -> None:
    """PGDG: initdb con postgresql-16-setup y, si systemctl no puede (contenedor), pg_ctl como postgres."""
    env, pwfile = s119._admin_env(tmp_path, FAKE_TCP_OK="1")
    _exe(tmp_path / "fakebin" / "systemctl", '#!/usr/bin/env bash\necho "SYSTEMCTL $*" >> "$FAKE_LOG"\nexit 1\n')
    root = tmp_path / "root"
    data = root / "var" / "lib" / "pgsql" / "16" / "data"
    binp = root / "usr" / "pgsql-16" / "bin"
    _exe(binp / "postgresql-16-setup", f'#!/usr/bin/env bash\necho "SETUP $*" >> "$FAKE_LOG"\nmkdir -p "{data}"\n'
                                       f'echo 16 > "{data}/PG_VERSION"\n')
    _exe(binp / "pg_ctl", '#!/usr/bin/env bash\necho "PG_CTL $*" >> "$FAKE_LOG"\n')
    env["S2S_PG_ROOT"] = str(root)
    r = s119._run_admin(env, pwfile)
    assert r.returncode == 0, r.stdout + r.stderr
    calls = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert "SETUP initdb" in calls
    assert "SYSTEMCTL enable --now postgresql-16" in calls
    assert f"PG_CTL -D {data} -l {root}/var/lib/pgsql/16/s2s-start.log -w start" in calls
    assert "RUNUSER -u postgres -- " + str(binp / "pg_ctl") in calls
