#!/usr/bin/env bash
# S2S-125 (CI): dentro de un contenedor limpio (root, sin systemd), install.sh deja PostgreSQL 16 con la base spec2ship
# aunque el repositorio del sistema traiga una versión anterior, o Git 2.29 aunque el sistema traiga uno antiguo.
#
#   linux-pg16.sh postgres [versión-antigua]   instala esa versión antes y comprueba que sigue intacta en el 5432
#   linux-pg16.sh git
set -euo pipefail
MODE="${1:-postgres}"
OLD="${2:-}"
cd /src

# Anotación de GitHub (se leen sin iniciar sesión, los registros del job no): varias líneas con %0A
annotate() {
  local m="$1"
  m="${m//'%'/%25}"; m="${m//$'\r'/%0D}"; m="${m//$'\n'/%0A}"
  printf '::error title=s2s-125::%s\n' "$m"
}
# ci_fail <mensaje> [registro]: con las últimas líneas del registro. No se llama fail(): install.sh define la suya
# (sin anotación) y, al cargarlo después, la sustituía: el job fallaba con «exit code 1» y ningún motivo.
ci_fail() {
  local msg="$1" log="${2:-}"
  [[ -n "$log" && -s "$log" ]] && msg+=$'\n'"── $log ──"$'\n'"$(tail -n 40 "$log")"
  msg+=$'\n'"── puerto de Spec2Ship: ${PG_PORT:-?} · clústeres ──"$'\n'
  # pg_lsclusters solo existe en Debian/Ubuntu; en Fedora y Arch, los procesos de PostgreSQL
  if command -v pg_lsclusters >/dev/null 2>&1; then msg+="$(pg_lsclusters 2>&1 || true)"
  else msg+="$(ps -eo pid,user,args 2>/dev/null | grep -E '[p]ostgres|[p]ostmaster' || echo 'ningún proceso de PostgreSQL')"; fi
  annotate "$msg"
  exit 1
}

if command -v apt-get >/dev/null 2>&1; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq python3 procps >/dev/null
elif command -v pacman >/dev/null 2>&1; then
  # Arch: el sistema al día antes de instalar nada (install.sh usa pacman -Sy y una actualización parcial rompe)
  pacman -Syu --noconfirm --needed python procps-ng util-linux >/dev/null
else
  dnf install -y -q python3 procps-ng util-linux >/dev/null
fi

export S2S_INSTALL_LIB=1 ORCH_ROOT=/tmp/orch CI=1 ORCH_ASSUME_YES=1
mkdir -p "$ORCH_ROOT/logs"
set --  # install.sh no debe ver los argumentos de este script como opciones suyas
# shellcheck disable=SC1091
source ./install.sh
APP=/src
LOGS_DIR="$ORCH_ROOT/logs"
# Cualquier otro fallo (set -e): línea, orden y los registros del instalador
on_err() {
  annotate "línea $2: «$3» terminó con $1"$'\n'"$(tail -n 25 "$ORCH_ROOT"/logs/*.log 2>/dev/null || true)"
  exit "$1"
}
trap 'on_err $? $LINENO "$BASH_COMMAND"' ERR
prepare_sudo

if [[ "$MODE" == "git" ]]; then
  apt-get install -y -qq git >/dev/null
  echo "Git del sistema: $(git --version)"
  install_tool_pkg git 2>&1 | tee "$LOGS_DIR/ci-install-git.log" || ci_fail "install_tool_pkg git falló" "$LOGS_DIR/ci-install-git.log"
  scan_git
  echo "Git tras install.sh: $GIT_VER"
  [[ "$GIT_STATUS" == "ok" ]] || ci_fail "Git $GIT_VER sigue por debajo de $MIN_GIT"
  exit 0
fi

if [[ -n "$OLD" ]]; then
  apt-get install -y -qq "postgresql-$OLD" >/dev/null
  # El postinst puede haberlo arrancado ya (pg_ctlcluster start devuelve 2 si está en marcha)
  pg_ctlcluster "$OLD" main start || pg_lsclusters --no-header | grep -Eq "^$OLD +main +[0-9]+ +online" ||
    ci_fail "PostgreSQL $OLD no arranca"
  echo "PostgreSQL antiguo:"; pg_lsclusters
fi

echo "Repositorio del sistema: PostgreSQL $(pg_repo_major "$(detect_pkg_manager)")"
install_tool_pkg postgresql 2>&1 | tee "$LOGS_DIR/ci-install-postgresql.log" ||
  ci_fail "install_tool_pkg postgresql falló" "$LOGS_DIR/ci-install-postgresql.log"
scan_postgres
echo "psql: $PG_BIN ($PG_VER)"
[[ "$PG_STATUS" == "ok" ]] || ci_fail "Tras instalar, psql es $PG_VER ($PG_BIN)"

setup_postgres
if [[ "$DB_ENGINE" != "postgresql" ]]; then
  ci_fail "Spec2Ship no quedó en PostgreSQL (${DB_REASON:-?})" "$LOGS_DIR/install-postgresql-setup.log"
fi
ver="$(PGUSER="$DB_OWNER" pg_psql -d spec2ship -tAc 'SHOW server_version' 2>"$LOGS_DIR/ci-psql.err")" ||
  ci_fail "No se puede consultar la base spec2ship como $DB_OWNER en el puerto $PG_PORT" "$LOGS_DIR/ci-psql.err"
echo "spec2ship en el puerto $PG_PORT: PostgreSQL $ver"
(( ${ver%%.*} >= 16 )) || ci_fail "La base spec2ship está en PostgreSQL $ver" "$LOGS_DIR/ci-install-postgresql.log"

if [[ -n "$OLD" ]]; then
  pg_lsclusters
  [[ "$PG_PORT" != "5432" ]] || ci_fail "PostgreSQL 16 debería estar en otro puerto: el 5432 es del $OLD"
  pg_lsclusters --no-header | grep -Eq "^$OLD +main +5432 +online" || ci_fail "PostgreSQL $OLD dejó de estar en marcha en el 5432"
  grep -q "\"pg_port\": $PG_PORT" "$ORCH_ROOT/config.json" || ci_fail "config.json no guarda pg_port=$PG_PORT"
fi
echo "OK: PostgreSQL ${ver%% *} listo para Spec2Ship"
