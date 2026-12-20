#!/usr/bin/env bash
# Desinstala Spec2Ship Project Assistant de este equipo (macOS y Linux). S2S-114
#   ./uninstall.sh                  pide confirmación y lo quita todo, también tus datos (~/.ai-orchestrator)
#   ./uninstall.sh --keep-data      conserva ~/.ai-orchestrator (proyectos, tareas, artefactos y copias)
#   ./uninstall.sh --drop-database  borra también la base spec2ship de PostgreSQL (pide confirmación aparte)
#   ./uninstall.sh --dry-run        muestra qué se quitaría sin tocar nada
#   ./uninstall.sh --yes            no pregunta
# Nunca desinstala Python, Node.js, Git ni PostgreSQL.
set -uo pipefail
APP="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$APP/bin/_env.sh"

DRY=0; YES=0; KEEP=0; DROP=0; ARGS=()
for a in "$@"; do
  case "$a" in
    --dry-run) DRY=1 ;;
    --yes|-y) YES=1 ;;
    --keep-data) KEEP=1; ARGS+=("$a") ;;
    --drop-database) DROP=1 ;;
    -h|--help) sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Opción desconocida: $a (usa --help)" >&2; exit 2 ;;
  esac
done

PY="$APP/backend/.venv/bin/python"
[[ -x "$PY" ]] || PY="$(command -v python3)"

if [[ $DRY == 1 ]]; then
  [[ $DROP == 1 ]] && ARGS+=(--drop-database)
  exec "$PY" "$APP/bin/orch" uninstall --dry-run ${ARGS[@]+"${ARGS[@]}"}
fi

if [[ $YES == 0 ]]; then
  if [[ $KEEP == 1 ]]; then what="conservando tus datos en $ORCH_ROOT"; else what="y BORRAR $ORCH_ROOT (proyectos, tareas, artefactos y copias)"; fi
  read -r -p "¿Desinstalar Spec2Ship de este equipo $what? [s/N] " ans
  [[ "$ans" =~ ^([sS]|[sS][iíIÍ]|[yY]|[yY][eE][sS])$ ]] || { echo "Cancelado."; exit 0; }
  if [[ $DROP == 1 ]]; then
    read -r -p "¿Borrar también la base spec2ship de PostgreSQL? No se puede deshacer. [s/N] " ans
    [[ "$ans" =~ ^([sS]|[sS][iíIÍ]|[yY]|[yY][eE][sS])$ ]] || DROP=0
  fi
fi
[[ $DROP == 1 ]] && ARGS+=(--drop-database)

echo "→ Deteniendo Spec2Ship…"
"$APP/stop.sh" >/dev/null 2>&1 || true
cd "$HOME" || cd /
exec "$PY" "$APP/bin/orch" uninstall --yes ${ARGS[@]+"${ARGS[@]}"}
