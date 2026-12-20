#!/usr/bin/env bash
# S2S-117 / S2S-120: pasa Spec2Ship a PostgreSQL desde el panel (Ajustes › Sistema › Base de datos).
#
#   switch_database.sh <APP_ROOT> <ORCH_ROOT> <OLD_PID> [reset]
#
# Con «reset» restablece antes el acceso con scripts/postgres_admin.sh: crea o actualiza el usuario de la sesión con
# una contraseña generada y la base spec2ship. Pide permiso de administrador con el diálogo nativo:
#   - macOS: diálogo de contraseña de administrador (osascript). Con PostgreSQL de Homebrew no hace falta.
#   - Linux de escritorio: diálogo de polkit (pkexec).
#   - Sin forma gráfica de pedirlo: falla y deja en db_switch.json el comando para ejecutarlo en una terminal.
# Después reinicia Spec2Ship: start.sh copia los datos de SQLite (python -m app.db.migration auto).
set -euo pipefail

APP_ROOT="${1:?Falta APP_ROOT}"
ORCH_ROOT="${2:?Falta ORCH_ROOT}"
OLD_PID="${3:-}"
MODE="${4:-}"
STATE_FILE="$ORCH_ROOT/db_switch.json"
ADMIN="$APP_ROOT/scripts/postgres_admin.sh"
PY="$APP_ROOT/backend/.venv/bin/python"
# S2S-123: puerto del PostgreSQL de Spec2Ship (ORCH_PG_PORT, «pg_port» en config.json o 5432)
if [[ -z "${ORCH_PG_PORT:-}" ]]; then
  ORCH_PG_PORT="$(python3 -c 'import json,sys
try: print(int(json.load(open(sys.argv[1], encoding="utf-8")).get("pg_port") or 5432))
except Exception: print(5432)' "$ORCH_ROOT/config.json" 2>/dev/null || echo 5432)"
fi
export ORCH_PG_PORT

set_state() {
  python3 -c '
import json, sys
from datetime import datetime, timezone
from pathlib import Path
path, status, step, err, cmd = sys.argv[1:6]
p = Path(path)
tmp = p.with_suffix(".tmp")
data = {"status": status, "step": step, "error": err, "command": cmd,
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
tmp.replace(p)
' "$STATE_FILE" "$1" "$2" "${3:-}" "${4:-}"
}

PWFILE=""
cleanup() { [[ -n "$PWFILE" ]] && rm -f "$PWFILE"; return 0; }
trap cleanup EXIT

fail_with() {
  set_state "error" "" "$1" "${2:-}"
  exit 1
}

# Servidor de Homebrew: es del usuario, no necesita administrador. Solo cuenta el del puerto de Spec2Ship: con un
# Homebrew en el 5432 y Spec2Ship en otro PostgreSQL (p. ej. el de EDB, de sistema), hace falta el diálogo.
user_owned_server() {
  [[ "$(uname -s)" == "Darwin" ]] || return 1
  local d p
  # S2S_BREW_PG_DIRS: otras carpetas de datos (pruebas)
  for d in ${S2S_BREW_PG_DIRS:-/opt/homebrew/var/postgresql@16 /usr/local/var/postgresql@16}; do
    [[ -d "$d" && -O "$d" ]] || continue
    p="$(sed -n 's/^[[:space:]]*port[[:space:]]*=[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$d/postgresql.conf" 2>/dev/null | tail -n 1)"
    [[ "${p:-5432}" == "$ORCH_PG_PORT" ]] && return 0
  done
  return 1
}

reset_access() {
  local user pw rc=0 out
  user="$(id -un)"
  pw="$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom 2>/dev/null | head -c 24 || true)"
  PWFILE="$(mktemp "${TMPDIR:-/tmp}/s2s-pg.XXXXXX")"
  chmod 600 "$PWFILE"
  printf '%s\n' "$pw" > "$PWFILE"
  local manual="$APP_ROOT/install.sh --configure-postgres"

  if user_owned_server; then
    set_state "waiting-admin" "Preparando PostgreSQL (Homebrew)…"
    out="$(bash "$ADMIN" setup "$user" "$PWFILE" "$ORCH_PG_PORT" 2>&1)" || rc=$?
  elif [[ "$(uname -s)" == "Darwin" ]]; then
    set_state "waiting-admin" "Escribe tu contraseña de administrador de macOS en el diálogo para preparar PostgreSQL…"
    out="$(osascript \
      -e 'on run argv' \
      -e 'do shell script "/bin/bash " & quoted form of (item 1 of argv) & " setup " & quoted form of (item 2 of argv) & " " & quoted form of (item 3 of argv) & " " & quoted form of (item 4 of argv) with prompt "Spec2Ship necesita preparar PostgreSQL (usuario y base spec2ship)." with administrator privileges' \
      -e 'end run' "$ADMIN" "$user" "$PWFILE" "$ORCH_PG_PORT" 2>&1)" || rc=$?
    if [[ "$rc" != "0" && "$out" == *"-128"* ]]; then
      fail_with "Se canceló el permiso de administrador: Spec2Ship sigue con SQLite."
    fi
  elif command -v pkexec >/dev/null 2>&1 && [[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
    set_state "waiting-admin" "Autoriza en el diálogo del sistema para preparar PostgreSQL…"
    out="$(pkexec /bin/bash "$ADMIN" setup "$user" "$PWFILE" "$ORCH_PG_PORT" 2>&1)" || rc=$?
    if [[ "$rc" == "126" ]]; then
      fail_with "Se canceló el permiso de administrador: Spec2Ship sigue con SQLite."
    fi
    if [[ "$rc" == "127" && "$out" == *"authentication agent"* ]]; then
      fail_with "No hay un diálogo de administrador disponible. Ejecuta este comando en una terminal:" "$manual"
    fi
  else
    fail_with "No hay un diálogo de administrador disponible. Ejecuta este comando en una terminal:" "$manual"
  fi
  if [[ "$rc" != "0" ]]; then
    fail_with "No se pudo preparar PostgreSQL: $(printf '%s' "$out" | tail -n 3 | tr '\n' ' ')" "$manual"
  fi
  printf '%s\n' "$pw" | (cd "$APP_ROOT/backend" && "$PY" -m app.db.autoselect save-credentials "$user") >/dev/null \
    || fail_with "PostgreSQL quedó preparado, pero no se pudo guardar la contraseña en ~/.pgpass." "$manual"
}

on_err() {
  set_state "error" "" "Revisa ${ORCH_ROOT}/logs/db_switch.log"
  exit 1
}
trap on_err ERR

if [[ "$MODE" == "reset" ]]; then
  reset_access
fi

set_state "restarting" "Reiniciando Spec2Ship para pasar a PostgreSQL…"
sleep 0.6
if [[ -n "$OLD_PID" ]] && kill -0 "$OLD_PID" 2>/dev/null; then
  kill "$OLD_PID" 2>/dev/null || true
  for _ in $(seq 1 20); do
    kill -0 "$OLD_PID" 2>/dev/null || break
    sleep 0.25
  done
fi
set_state "done" ""
bash "$APP_ROOT/start.sh" --api
