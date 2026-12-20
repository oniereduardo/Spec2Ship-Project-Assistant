#!/usr/bin/env bash
# S2S-119 / S2S-120: deja PostgreSQL listo para Spec2Ship en macOS y Linux.
#
#   postgres_admin.sh setup <usuario> <archivo-con-contraseña> [puerto]
#
# El puerto (S2S-123) es el del PostgreSQL de Spec2Ship: 5432 o el que eligió el instalador porque otro PostgreSQL
# ocupaba el 5432. Va como argumento porque sudo, pkexec y el diálogo de macOS no conservan las variables de entorno.
#
# Lo lanzan el instalador (install.sh, con sudo) y el panel (Ajustes › Sistema › Base de datos, con el diálogo de
# administrador de macOS o pkexec en Linux). Como root:
#   1. Inicializa el clúster si falta (Fedora: postgresql-setup --initdb; PGDG: postgresql-<N>-setup initdb; Arch:
#      initdb) y arranca el servicio (sin systemd, con pg_ctl).
#   2. Entra como «postgres» por el socket (peer). Si no puede (EDB en macOS), añade un acceso «trust» temporal solo
#      para postgres en 127.0.0.1/::1 y deja pg_hba.conf como estaba al terminar.
#   3. Crea o actualiza el rol <usuario> (LOGIN CREATEDB, con la contraseña) y la base spec2ship.
#   4. Comprueba la conexión por TCP con esa contraseña. Si pg_hba.conf la rechaza (Fedora usa «ident»), añade dos
#      líneas scram-sha-256 solo para ese rol, con copia .s2s-bak que se restaura si no funciona.
# Sin root (PostgreSQL de Homebrew, que es del propio usuario) hace lo mismo como el usuario.
#
# La contraseña nunca va en la línea de comandos: llega en un archivo 0600 y a psql por la entrada estándar.
# El archivo lo crea y lo borra quien llama, que también guarda la contraseña en ~/.pgpass del usuario.
set -euo pipefail

ACTION="${1:-}"
DB_USER="${2:-}"
PWFILE="${3:-}"
DB_NAME="spec2ship"
PORT="${4:-${S2S_PG_PORT:-5432}}"
IS_ROOT="${S2S_PGADMIN_ROOT:-$([[ "$(id -u)" == "0" ]] && echo 1 || echo 0)}"

say() { printf '  → %s\n' "$*"; }
die() { printf '✗ %s\n' "$*" >&2; exit 1; }

[[ "$ACTION" == "setup" ]] || die "Uso: postgres_admin.sh setup <usuario> <archivo-con-contraseña> [puerto]"
[[ "$PORT" =~ ^[0-9]{2,5}$ ]] || die "Puerto no válido: $PORT"
[[ "$DB_USER" =~ ^[A-Za-z_][A-Za-z0-9_.-]{0,62}$ ]] || die "Nombre de usuario no válido: $DB_USER"
[[ -r "$PWFILE" ]] || die "No se puede leer el archivo de la contraseña"
PW="$(head -n 1 "$PWFILE")"
[[ "$PW" =~ ^[A-Za-z0-9]{16,64}$ ]] || die "La contraseña generada no tiene el formato esperado"

# Herramientas de PostgreSQL aunque no estén en el PATH (Homebrew keg-only, EDB, Debian, PGDG en Fedora)
for d in /opt/homebrew/opt/postgresql@16/bin /usr/local/opt/postgresql@16/bin /Library/PostgreSQL/16/bin \
         /Applications/Postgres.app/Contents/Versions/latest/bin /usr/lib/postgresql/16/bin /usr/pgsql-16/bin; do
  [[ -d "$d" ]] && PATH="$PATH:$d"
done
# S2S-125: si el psql del PATH es anterior a 16 (o no hay), antes el del PostgreSQL 16 o posterior más nuevo (Debian/
# Ubuntu y PGDG instalan varias versiones a la vez). S2S_PG_ROOT: raíz alternativa (pruebas).
PG_ROOT="${S2S_PG_ROOT:-}"
psql_major() {
  local raw
  raw="$(psql --version </dev/null 2>/dev/null || true)"
  [[ "$raw" =~ ([0-9]+)(\.[0-9]+)* ]] && printf '%s' "${BASH_REMATCH[1]}"
}
newest_pg_bin() {
  local d v best="" bestv=0
  for d in "$PG_ROOT"/usr/lib/postgresql/*/bin "$PG_ROOT"/usr/pgsql-*/bin; do
    v="${d%/bin}"; v="${v##*[-/]}"
    [[ "$v" =~ ^[0-9]+$ && -x "$d/psql" ]] || continue
    if (( v >= 16 && v > bestv )); then bestv=$v; best="$d"; fi
  done
  printf '%s' "$best"
}
if ! command -v psql >/dev/null 2>&1 || { m="$(psql_major)"; [[ -n "$m" ]] && (( m < 16 )); }; then
  nb="$(newest_pg_bin)"
  [[ -n "$nb" ]] && PATH="$nb:$PATH"
fi
export PATH
command -v psql >/dev/null 2>&1 || die "No se encuentra psql"

ADMIN_MODE="self"   # self: el usuario actual (Homebrew) · peer: postgres por el socket · tcp: postgres con trust temporal
TRUST_HBA=""; TRUST_PID=""

as_postgres() {
  if command -v runuser >/dev/null 2>&1; then runuser -u postgres -- "$@"; else sudo -n -u postgres "$@"; fi
}

psql_admin() {
  case "$ADMIN_MODE" in
    # -p también por el socket: con dos clústeres (Debian, PGDG), el de Spec2Ship no es el del 5432 (S2S-125)
    peer) (cd /tmp && as_postgres psql -X -q -w -v ON_ERROR_STOP=1 -p "$PORT" -d postgres "$@") ;;
    tcp)  psql -X -q -w -v ON_ERROR_STOP=1 -h localhost -p "$PORT" -U postgres -d postgres "$@" ;;
    *)    psql -X -q -w -v ON_ERROR_STOP=1 -p "$PORT" -d postgres "$@" ;;
  esac
}

reload_server() {
  if [[ -n "$TRUST_PID" ]]; then kill -HUP "$TRUST_PID" 2>/dev/null || true; sleep 1; return; fi
  psql_admin -tAc 'SELECT pg_reload_conf()' >/dev/null
  sleep 1
}

restore_trust() {
  if [[ -n "$TRUST_HBA" && -f "$TRUST_HBA.s2s-trust-bak" ]]; then
    cat "$TRUST_HBA.s2s-trust-bak" > "$TRUST_HBA"
    rm -f "$TRUST_HBA.s2s-trust-bak"
    [[ -n "$TRUST_PID" ]] && kill -HUP "$TRUST_PID" 2>/dev/null || true
    TRUST_HBA=""
  fi
}
trap restore_trust EXIT

# --- 1. Servidor inicializado y en marcha (solo root en Linux) ----------------------------------------------------
# PGDG en Fedora/RHEL (S2S-125): /usr/pgsql-<N>, datos en /var/lib/pgsql/<N>/data y servicio postgresql-<N>
pgdg_version() {
  local d v bestv=0
  for d in "$PG_ROOT"/usr/pgsql-*; do
    v="${d##*-}"
    [[ "$v" =~ ^[0-9]+$ && -x "$d/bin/pg_ctl" ]] || continue
    (( v >= 16 && v > bestv )) && bestv=$v
  done
  (( bestv > 0 )) && printf '%s' "$bestv"
}

start_pgdg() {
  local v="$1" data="$PG_ROOT/var/lib/pgsql/$1/data" bin="$PG_ROOT/usr/pgsql-$1/bin"
  if [[ ! -f "$data/PG_VERSION" ]]; then
    say "Inicializando el clúster de PostgreSQL $v (postgresql-$v-setup initdb)…"
    "$bin/postgresql-$v-setup" initdb || as_postgres "$bin/initdb" -D "$data" --auth-local=peer --auth-host=scram-sha-256
  fi
  if command -v systemctl >/dev/null 2>&1 && { systemctl enable --now "postgresql-$v" >/dev/null 2>&1 || systemctl start "postgresql-$v" >/dev/null 2>&1; }; then
    return 0
  fi
  # Sin systemd (contenedores): pg_ctl como postgres. La carpeta del socket la crearía systemd-tmpfiles
  [[ -n "$PG_ROOT" ]] || install -d -o postgres -g postgres -m 2775 /run/postgresql 2>/dev/null || true
  [[ -f "$data/postmaster.pid" ]] || as_postgres "$bin/pg_ctl" -D "$data" -l "$PG_ROOT/var/lib/pgsql/$v/s2s-start.log" -w start || true
}

start_server() {
  [[ "$IS_ROOT" == "1" && "$(uname -s)" == "Linux" ]] || return 0
  local pgdg
  pgdg="$(pgdg_version || true)"
  if [[ -n "$pgdg" ]]; then start_pgdg "$pgdg"; return 0; fi
  # Clúster de la distribución: Fedora (postgresql-setup, /var/lib/pgsql/data) o Arch (/var/lib/postgres/data)
  local data=""
  if command -v postgresql-setup >/dev/null 2>&1; then data="$PG_ROOT/var/lib/pgsql/data"
  elif [[ -d "$PG_ROOT/var/lib/postgres" ]] || { command -v pacman >/dev/null 2>&1 && id postgres >/dev/null 2>&1; }; then
    data="$PG_ROOT/var/lib/postgres/data"
  fi
  if [[ -n "$data" && ! -f "$data/PG_VERSION" ]]; then
    # postgresql-setup lee la unidad de systemd; sin systemd (contenedores, WSL) falla y se usa initdb directamente
    if command -v postgresql-setup >/dev/null 2>&1; then
      say "Inicializando el clúster de PostgreSQL (postgresql-setup --initdb)…"
      postgresql-setup --initdb || { rm -rf "${data:?}"/* 2>/dev/null || true; as_postgres initdb -D "$data" --auth-local=peer --auth-host=scram-sha-256; }
    elif command -v initdb >/dev/null 2>&1; then
      say "Inicializando el clúster de PostgreSQL (initdb)…"
      [[ -d "$data" ]] || install -d -o postgres -g postgres -m 0700 "$data" 2>/dev/null || mkdir -p "$data"
      as_postgres initdb -D "$data" --auth-local=peer --auth-host=scram-sha-256
    fi
  fi
  # systemctl puede estar instalado sin systemd en marcha (contenedores, WSL: el postgresql-common del PGDG instala
  # systemd como dependencia); entonces falla y sigue el script de init (service), pg_ctl o pg_ctlcluster, más abajo
  local started=0
  if command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files postgresql.service >/dev/null 2>&1; then
    { systemctl enable --now postgresql >/dev/null 2>&1 || systemctl start postgresql >/dev/null 2>&1; } && started=1
  fi
  if [[ "$started" == "0" ]] && command -v service >/dev/null 2>&1; then
    service postgresql start && started=1 || true
  fi
  # Fedora y Arch sin systemd: pg_ctl como postgres. No basta con lo que devuelva systemctl: en un contenedor,
  # «enable --now» crea el enlace, ignora el arranque y devuelve 0. Sin postmaster.pid, el servidor no está en marcha.
  # La carpeta del socket la crearía systemd-tmpfiles.
  if [[ -n "$data" && -f "$data/PG_VERSION" && ! -f "$data/postmaster.pid" ]] && command -v pg_ctl >/dev/null 2>&1; then
    [[ -n "$PG_ROOT" ]] || install -d -o postgres -g postgres -m 2775 /run/postgresql 2>/dev/null || true
    as_postgres pg_ctl -D "$data" -l "$(dirname "$data")/s2s-start.log" -w start || true
  fi
  # Debian/Ubuntu sin systemd (contenedores): solo el clúster del puerto de Spec2Ship, si sigue parado (S2S-125)
  if command -v pg_lsclusters >/dev/null 2>&1; then
    local v c p st
    while read -r v c p st _; do
      if [[ "$p" == "$PORT" && "$st" == down* ]]; then pg_ctlcluster "$v" "$c" start || true; fi
    done < <(pg_lsclusters --no-header 2>/dev/null || true)
  fi
}

wait_ready() {
  local i
  for i in $(seq 1 30); do
    pg_isready -q -h localhost -p "$PORT" 2>/dev/null && return 0
    sleep 1
  done
  return 1
}

# --- 2. Acceso de administración -----------------------------------------------------------------------------------
# El clúster en marcha en el puerto de Spec2Ship (línea 4 de postmaster.pid), no el primero que aparezca: con otro
# PostgreSQL en el 5432 (Homebrew, otra versión) se tocaría su pg_hba.conf en lugar del de Spec2Ship.
find_data_dir() {
  local d
  while IFS= read -r d; do
    [[ -n "$d" && -f "$d/postmaster.pid" && "$(sed -n 4p "$d/postmaster.pid" 2>/dev/null | tr -d '[:space:]')" == "$PORT" ]] \
      && { printf '%s' "$d"; return 0; }
  done < <(ps -axo command 2>/dev/null | sed -n 's/.*postgres.* -D *"\{0,1\}\([^" ]*\).*/\1/p'
           printf '%s\n' "$PG_ROOT"/Library/PostgreSQL/*/data "$PG_ROOT"/var/lib/pgsql/*/data "$PG_ROOT"/var/lib/pgsql/data \
             "$PG_ROOT"/var/lib/postgres/data "$PG_ROOT"/var/lib/postgresql/*/main)
  return 1
}

open_admin() {
  if [[ "$IS_ROOT" != "1" ]]; then
    ADMIN_MODE="self"
    psql_admin -tAc 'SELECT 1' >/dev/null 2>&1 && return 0
    die "No se puede entrar en PostgreSQL como $(id -un) por el socket local"
  fi
  if id postgres >/dev/null 2>&1; then
    ADMIN_MODE="peer"
    psql_admin -tAc 'SELECT 1' >/dev/null 2>&1 && return 0
  fi
  # Acceso «trust» temporal para postgres en 127.0.0.1/::1 (como en Windows); se deshace al salir
  local dir hba
  dir="$(find_data_dir)" || die "No se encuentra la carpeta de datos de PostgreSQL"
  hba="$dir/pg_hba.conf"
  [[ -f "$hba" ]] || die "No existe $hba"
  TRUST_PID="$(head -n 1 "$dir/postmaster.pid")"
  cp -p "$hba" "$hba.s2s-trust-bak"
  TRUST_HBA="$hba"
  { printf 'host all postgres 127.0.0.1/32 trust\nhost all postgres ::1/128 trust\n'; cat "$hba.s2s-trust-bak"; } > "$hba"
  kill -HUP "$TRUST_PID"
  sleep 1
  ADMIN_MODE="tcp"
  psql_admin -tAc 'SELECT 1' >/dev/null || die "PostgreSQL no aceptó el acceso temporal de administración"
}

# --- 3. Rol y base -------------------------------------------------------------------------------------------------
create_role_and_db() {
  # Usuario y contraseña ya validados (sin comillas): van por la entrada estándar, no en la línea de comandos.
  psql_admin <<SQL
\\set u '$DB_USER'
\\set p '$PW'
SELECT format('CREATE ROLE %I LOGIN CREATEDB', :'u') WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'u') \\gexec
SELECT format('ALTER ROLE %I WITH LOGIN CREATEDB PASSWORD %L', :'u', :'p') \\gexec
SELECT format('CREATE DATABASE %I OWNER %I', '$DB_NAME', :'u') WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = '$DB_NAME') \\gexec
SQL
}

# --- 4. Conexión por TCP con contraseña ----------------------------------------------------------------------------
tcp_login() {
  PGPASSWORD="$PW" PGCONNECT_TIMEOUT=5 psql -X -q -w -h localhost -p "$PORT" -U "$DB_USER" -d "$DB_NAME" -tAc 'SELECT 1' 2>&1
}

allow_password_login() {
  local hba out
  hba="$(psql_admin -tAc 'SHOW hba_file' | head -n 1)"
  [[ -n "$hba" && -f "$hba" ]] || die "No se encuentra pg_hba.conf"
  say "Permitiendo que «${DB_USER}» entre con contraseña por localhost (pg_hba.conf, copia en $hba.s2s-bak)…"
  local lines
  lines="$(printf 'host all %s 127.0.0.1/32 scram-sha-256\nhost all %s ::1/128 scram-sha-256' "$DB_USER" "$DB_USER")"
  cp -p "$hba" "$hba.s2s-bak"
  { printf '%s\n' "$lines"; cat "$hba.s2s-bak"; } > "$hba"
  reload_server
  if out="$(tcp_login)"; then
    rm -f "$hba.s2s-bak"
    # Con el acceso temporal activo, la copia que se restaurará al salir también debe llevar estas líneas
    if [[ "$TRUST_HBA" == "$hba" && -f "$hba.s2s-trust-bak" ]]; then
      { printf '%s\n' "$lines"; cat "$hba.s2s-trust-bak"; } > "$hba.s2s-trust-bak.tmp"
      cat "$hba.s2s-trust-bak.tmp" > "$hba.s2s-trust-bak"
      rm -f "$hba.s2s-trust-bak.tmp"
    fi
    return 0
  fi
  cat "$hba.s2s-bak" > "$hba"
  rm -f "$hba.s2s-bak"
  reload_server
  die "PostgreSQL sigue rechazando la contraseña de «${DB_USER}»: $out"
}

start_server
say "Esperando a que PostgreSQL responda en localhost:${PORT}…"
wait_ready || die "PostgreSQL no responde en localhost:$PORT"
open_admin
say "Creando el usuario «${DB_USER}» y la base «${DB_NAME}»…"
create_role_and_db
tcp_login >/dev/null || allow_password_login
restore_trust
say "PostgreSQL listo: base «${DB_NAME}», usuario «${DB_USER}»."
