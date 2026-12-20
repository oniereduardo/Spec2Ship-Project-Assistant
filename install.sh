#!/usr/bin/env bash
# Instalador interactivo multiplataforma de Spec2Ship Project Assistant para macOS y Linux.
#
#   curl -fsSL https://raw.githubusercontent.com/oniereduardo/Spec2Ship-Project-Assistant/main/install.sh | bash
#
# Opciones (variables de entorno o argumentos):
#   ORCH_ROOT=~/.ai-orchestrator   carpeta de datos (el código va en $ORCH_ROOT/app)
#   ORCH_REPO=<url git>            repositorio a clonar
#   ORCH_PORT=8000                 puerto del backend (se guarda en config.json)
#   ORCH_STATE_DIR=<ruta>          directorio alternativo para install_state.json
#   --branch <rama>                rama a instalar (por defecto main)
#   --no-start                     no arrancar ni abrir el panel al terminar
#   --no-path                      no registrar «org» / $ORCH_ROOT/bin en el PATH
#   --what-if                      simular el flujo sin escribir en disco ni instalar
#   --resume                       reanudar instalación previa limpiando flags pendientes
#   --no-pause                     modo no interactivo (sin esperar confirmación manual)
#   --configure-postgres           solo deja PostgreSQL listo para Spec2Ship (servidor, usuario, contraseña y base)
#   ORCH_ASSUME_YES=1              responde «Sí» a todo (instalación desatendida, CI)
set -euo pipefail

ORCH_ROOT="${ORCH_ROOT:-$HOME/.ai-orchestrator}"
ORCH_REPO="${ORCH_REPO:-https://github.com/oniereduardo/Spec2Ship-Project-Assistant.git}"
STATE_DIR="${ORCH_STATE_DIR:-$HOME/.local/state/orquestador}"
STATE_FILE="$STATE_DIR/install_state.json"

BRANCH="main"
START=1
ADD_PATH=1
WHAT_IF=0
RESUME=0
CONFIGURE_POSTGRES=0
NO_PAUSE="${ORCH_NO_PAUSE:-0}"
ASSUME_YES="${ORCH_ASSUME_YES:-0}"

[[ "${ORCH_NO_START:-0}" == "1" ]] && START=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --branch)
      [[ $# -ge 2 ]] || { printf '✗ Falta el valor para --branch\n' >&2; exit 2; }
      BRANCH="$2"; shift 2 ;;
    --no-start) START=0; shift ;;
    --no-path)  ADD_PATH=0; shift ;;
    --what-if)  WHAT_IF=1; shift ;;
    --resume)   RESUME=1; shift ;;
    --no-pause) NO_PAUSE=1; shift ;;
    --configure-postgres) CONFIGURE_POSTGRES=1; shift ;;
    -h|--help)
      cat <<'HELP'
Instalador interactivo de Spec2Ship Project Assistant para macOS y Linux.
Opciones:
  ORCH_ROOT=~/.ai-orchestrator   carpeta de datos (el código va en $ORCH_ROOT/app)
  ORCH_REPO=<url git>            repositorio a clonar
  ORCH_PORT=8000                 puerto del backend (se guarda en config.json)
  ORCH_STATE_DIR=<ruta>          directorio alternativo para install_state.json
  --branch <rama>                rama a instalar (por defecto main)
  --no-start                     no arrancar ni abrir el panel al terminar
  --no-path                      no añadir «org» al PATH
  --what-if                      simular sin ejecutar cambios en disco
  --resume                       reanudar una instalación pendiente
  --no-pause                     no solicitar prompts interactivos
  --configure-postgres           solo deja PostgreSQL listo para Spec2Ship (repara una instalación a medias)
  ORCH_ASSUME_YES=1              responde «Sí» a todo (instalación desatendida, CI)
HELP
      exit 0 ;;
    *) printf 'Opción desconocida: %s\n' "$1" >&2; exit 2 ;;
  esac
done

APP="$ORCH_ROOT/app"
MIN_PYTHON="3.11.0"
MIN_NODE="18.0.0"
# S2S-122: el repositorio usa SHA-256; un Git anterior a 2.29 no lo entiende y «git clone» falla con
# «protocol error: unexpected '<64 caracteres> HEAD'». Comprobado en CI (job «Git mínimo» de ci.yml).
MIN_GIT="2.29.0"
MIN_POSTGRES="16.0.0"

# Colores ANSI (solo si stdout es una terminal)
if [[ -t 1 ]]; then
  C_RED=$'\033[0;31m'; C_GREEN=$'\033[0;32m'; C_YELLOW=$'\033[0;33m'
  C_CYAN=$'\033[0;36m'; C_DIM=$'\033[0;90m'; C_NC=$'\033[0m'
else
  C_RED=''; C_GREEN=''; C_YELLOW=''; C_CYAN=''; C_DIM=''; C_NC=''
fi

say()     { printf '%s\n' "$*"; }
ok()      { printf '  %s✓ %s%s\n' "$C_GREEN" "$*" "$C_NC"; }
warn()    { printf '  %s⚠ %s%s\n' "$C_YELLOW" "$*" "$C_NC"; }
err()     { printf '  %s✗ %s%s\n' "$C_RED" "$*" "$C_NC" >&2; }
fail()    { printf '✗ %s\n' "$*" >&2; exit 1; }
section() { printf '\n%s═══ %s ═══%s\n' "$C_CYAN" "$*" "$C_NC"; }

# Cabecera de marca (isotipo + «S2S Project Assistant»)
# >>> s2s-banner (generado por scripts/brand/terminal_banner.py --write; no editar a mano)
S2S_BANNER_ROWS=(
  '0--0--2a-3a-3a-1ab3b-3b-3b-3b-3b-1bc3c-3c-3c-3c-3c-1cd3d-3d-3d-2d-'
  '2a-3a-3a-1ab3b-3b-3b-3b-3b-1bc1cW3W-3W-1cW3c-1cd3d-3d-3d-3d-1de3e-3e-2e-'
  '3a-1ab3b-3b-3b-3b-3b-1bc3c-3c-3c-1WL1WL1cd3d-3d-3d-3d-1de3e-3e-3e-3e-3e-0--0--0--0--2--3--3--3--3--3--3--2--0--0--2a-3a-3a-1ab3b-3b-1bc2c-0--0--2--3--3--3--3--3--3--2--'
  '3b-3b-3b-3b-3b-1bc3c-1cW1cW1cW1cW1LW1LW1dW1dW1dW1dW3e-3e-3e-3e-3e-1ef3f-0--0--0--0--3--3--0--0--0--0--1--1--0--0--1a-1a-0--0--0--0--3c-1cd0--0--3--3--0--0--0--0--1--1--'
  '3b-3b-1bW1bW3c-3c-3W-3W-3W-3W-3W-3W-3W-3W-3W-3W-3W-3W-3e-3e-1eW1fW3f-3f-0--0--0--0--3--3--0--0--0--0--0--0--0--0--0--0--0--0--0--0--3d-3d-0--0--3--3--'
  '3b-1bc1Wc1Wc1cL3c-3W-3W-3W-1Wd1Wd3W-3W-1We1We3W-3W-3W-1ef1fL1Wf1Wf3f-3f-0--0--0--0--1--3--3--3--3--3--3--2--0--0--2c-3c-3c-1cd3d-3d-1de1e-0--0--1--3--3--3--3--3--3--2--'
  '3c-3c-3c-3c-3W-3W-3W-3W-3W-3d-1de3W-3W-3e-3e-3W-3W-3W-3W-3W-3f-3f-1fg3g-0--0--0--0--0--0--0--0--0--0--3--3--0--0--3c-1cd0--0--0--0--0--0--0--0--0--0--0--0--0--0--3--3--'
  '3c-3c-3c-1cd1WL1Wd3W-3W-3W-1eW1eW3W-3W-1eW1eW3W-3W-3W-1Wf1WL1fg3g-3g-3g-0--0--0--0--2--2--0--0--0--0--3--3--0--0--3d-3d-0--0--0--0--0--0--0--0--2--2--0--0--0--0--3--3--'
  '3c-1cd3W-3W-3d-3d-3W-3W-3W-3W-3W-3W-3W-3W-3W-3W-3W-3W-1fg3g-3W-3W-3g-3g-0--0--0--0--1--3--3--3--3--3--3--1--0--0--1de3e-3e-3e-1ef3f-3f-1fg0--0--1--3--3--3--3--3--3--1--'
  '3d-3d-3d-3d-1de3e-3e-1We1We1We1Wf1Wf1Wf1Wf1Wf1Wf1Wg3g-3g-3g-3g-3g-1gh3h-'
  '1d-3d-1de3e-3e-3e-3e-3e-1ef3f-3f-3f-3f-3f-1fg3g-3g-3g-3g-3g-1gh3h-3h-1h-0--0--0--0--Pa-0a-Ra-0a-Oa-0b-Jb-0b-Eb-0c-Cc-0c-Tc-0d-0d-0d-Ad-0e-Se-0e-Se-0f-If-0f-Sf-0g-Tg-0g-Ag-0h-Nh-0h-Th-'
  '0--0--1e-3e-3e-3e-1ef3f-3f-3f-3f-3f-1fg3g-3g-3g-3g-3g-1gh3h-3h-1h-'
)
S2S_BANNER_WIDTH=61
s2s_banner_color() {
  case "$1" in
    a) S2S_TC='147;147;248'; S2S_C256=105 ;;
    b) S2S_TC='138;138;243'; S2S_C256=105 ;;
    c) S2S_TC='130;130;237'; S2S_C256=105 ;;
    d) S2S_TC='121;121;232'; S2S_C256=104 ;;
    e) S2S_TC='112;112;227'; S2S_C256=62 ;;
    f) S2S_TC='103;103;222'; S2S_C256=62 ;;
    g) S2S_TC='95;95;216'; S2S_C256=62 ;;
    h) S2S_TC='86;86;211'; S2S_C256=62 ;;
    W) S2S_TC='255;255;255'; S2S_C256=231 ;;
    L) S2S_TC='228;228;250'; S2S_C256=255 ;;
  esac
}
# Pinta la cabecera centrada. Solo en una terminal con color (no en logs, tuberías ni con NO_COLOR).
# ORCH_BANNER=truecolor|256|off fuerza el modo; COLUMNS fija el ancho (tests).
s2s_banner_sgr() {
  local f b
  if [ "$1" = "-" ]; then f=39; else
    s2s_banner_color "$1"
    if [ "$3" = truecolor ]; then f="38;2;$S2S_TC"; else f="38;5;$S2S_C256"; fi
  fi
  if [ "$2" = "-" ]; then b=49; else
    s2s_banner_color "$2"
    if [ "$3" = truecolor ]; then b="48;2;$S2S_TC"; else b="48;5;$S2S_C256"; fi
  fi
  S2S_SGR=$'\033'"[${f};${b}m"
}
s2s_banner() {
  local mode="${ORCH_BANNER:-}" cols pad row out cur g fg bg i n
  if [ -z "$mode" ]; then
    if [ ! -t 1 ] || [ -n "${NO_COLOR:-}" ] || [ "${TERM:-dumb}" = dumb ]; then return 0; fi
    case "${COLORTERM:-}" in truecolor|24bit) mode=truecolor ;; *) mode=256 ;; esac
  fi
  if [ "$mode" = off ]; then return 0; fi
  cols="${COLUMNS:-}"
  if [ -z "$cols" ]; then cols=$(tput cols 2>/dev/null || echo 80); fi
  pad=$(( (cols - S2S_BANNER_WIDTH) / 2 ))
  if [ "$pad" -lt 0 ]; then pad=0; fi
  printf '\n'
  for row in "${S2S_BANNER_ROWS[@]}"; do
    out=""; cur=""; n=${#row}; i=0
    while [ "$i" -lt "$n" ]; do
      g=${row:$i:1}; fg=${row:$((i + 1)):1}; bg=${row:$((i + 2)):1}
      if [ "$fg$bg" != "$cur" ]; then s2s_banner_sgr "$fg" "$bg" "$mode"; out="${out}${S2S_SGR}"; cur="$fg$bg"; fi
      # Llaves obligatorias: bash 3.2 lee los bytes de ▀ como parte del nombre si se escribe $out▀
      case "$g" in 0) out="${out} " ;; 1) out="${out}▀" ;; 2) out="${out}▄" ;; 3) out="${out}█" ;; *) out="${out}${g}" ;; esac
      i=$((i + 3))
    done
    printf '%*s\033[1m%s\033[0m\n' "$pad" '' "$out"
  done
  printf '\n'
}
# <<< s2s-banner

# Detección de sistema operativo compatible incluso con PATH vacío
detect_os() {
  case "${OSTYPE:-}" in
    darwin*) printf 'Darwin' ;;
    linux*)  printf 'Linux' ;;
    *)
      if command -v uname >/dev/null 2>&1; then
        uname -s
      else
        printf 'Unix'
      fi
      ;;
  esac
}
OS_NAME="$(detect_os)"

# Con «curl … | bash» la entrada estándar es el script: las respuestas se leen de la terminal (/dev/tty).
TTY_IN=""
if [[ -t 0 ]]; then
  TTY_IN="/dev/stdin"
elif { : </dev/tty; } 2>/dev/null; then
  TTY_IN="/dev/tty"
fi

is_interactive() {
  [[ -n "$TTY_IN" ]] && [[ "$NO_PAUSE" != "1" ]] && [[ -z "${CI:-}" ]] && [[ "${ORCH_NON_INTERACTIVE:-0}" != "1" ]]
}

# Se puede preguntar al usuario, o ORCH_ASSUME_YES=1 responde por él
can_ask() { is_interactive || [[ "$ASSUME_YES" == "1" ]]; }

# Acepta Enter vacío como Sí cuando default=S (Bash 3.2 compatible)
is_yes() {
  local raw="${1:-}" def="${2:-S}"
  # Recortar espacios extremos con builtins
  raw="${raw#"${raw%%[![:space:]]*}"}"
  raw="${raw%"${raw##*[![:space:]]}"}"
  if [[ -z "$raw" ]]; then
    [[ "$def" == "S" ]]
    return
  fi
  case "$raw" in
    s|S|si|SI|Si|sI|sí|SÍ|Sí|y|Y|yes|YES|Yes) return 0 ;;
    *) return 1 ;;
  esac
}

prompt_yes_no() {
  local question="$1" def="${2:-S}" suffix="[S/n]" ans=""
  [[ "$def" == "N" ]] && suffix="[s/N]"
  if [[ "$WHAT_IF" == "1" ]]; then
    if [[ "$def" == "S" ]]; then
      printf '  %s[WHATIF] %s %s → Sí (simulado)%s\n' "$C_DIM" "$question" "$suffix" "$C_NC"
      return 0
    else
      printf '  %s[WHATIF] %s %s → No (simulado)%s\n' "$C_DIM" "$question" "$suffix" "$C_NC"
      return 1
    fi
  fi
  if [[ "$ASSUME_YES" == "1" ]]; then
    printf '  %s %s → Sí (ORCH_ASSUME_YES)\n' "$question" "$suffix"
    return 0
  fi
  if ! is_interactive; then
    [[ "$def" == "S" ]]
    return
  fi
  printf '  %s %s ' "$question" "$suffix"
  read -r ans <"$TTY_IN" || ans=""
  is_yes "$ans" "$def"
}

# Comparación SemVer 100% en Bash puro (sin Python packaging ni binarios externos)
version_gte() {
  local a="${1:-}" b="${2:-}"
  [[ -n "$a" ]] || return 1
  local a1=0 a2=0 a3=0 b1=0 b2=0 b3=0
  # Extraer hasta 3 grupos numéricos iniciales
  if [[ "$a" =~ ([0-9]+)(\.([0-9]+))?(\.([0-9]+))? ]]; then
    a1="${BASH_REMATCH[1]:-0}"; a2="${BASH_REMATCH[3]:-0}"; a3="${BASH_REMATCH[5]:-0}"
  else
    return 1
  fi
  if [[ "$b" =~ ([0-9]+)(\.([0-9]+))?(\.([0-9]+))? ]]; then
    b1="${BASH_REMATCH[1]:-0}"; b2="${BASH_REMATCH[3]:-0}"; b3="${BASH_REMATCH[5]:-0}"
  else
    return 1
  fi
  (( 10#$a1 > 10#$b1 )) && return 0
  (( 10#$a1 < 10#$b1 )) && return 1
  (( 10#$a2 > 10#$b2 )) && return 0
  (( 10#$a2 < 10#$b2 )) && return 1
  (( 10#$a3 >= 10#$b3 ))
}

step() {
  if [[ "$WHAT_IF" == "1" ]]; then
    printf '  %s[WHATIF] Ejecutaría: %s%s\n' "$C_DIM" "$*" "$C_NC"
    return 0
  fi
  local tmp="${TMPDIR:-/tmp}" log
  log="$(mktemp "${tmp%/}/s2s-install.XXXXXX")"
  if ! "$@" >"$log" 2>&1; then
    tail -n 30 "$log" >&2 || true
    fail "Falló: $* (salida completa en $log)"
  fi
  rm -f "$log"
}

# ============================================================================
# S2S-119: progreso visible en los pasos largos
# ============================================================================
# Cada paso largo corre en segundo plano con su salida en logs/install-<paso>.log. En una terminal, una línea se
# redibuja cada segundo con porcentaje estimado, tiempo transcurrido y lo que suele tardar; sin terminal (CI, registro),
# un aviso cada ORCH_PROGRESS_HEARTBEAT segundos (30 por defecto). Así nunca parece colgado.

PROGRESS_HEARTBEAT="${ORCH_PROGRESS_HEARTBEAT:-30}"

fmt_elapsed() { printf '%d:%02d' $(( $1 / 60 )) $(( $1 % 60 )); }

# Lineal hasta el 90 % en el tiempo esperado; después avanza despacio y nunca pasa del 94 % hasta terminar.
est_percent() {
  local el="$1" exp="$2" p
  (( exp < 1 )) && exp=1
  if (( el <= exp )); then p=$(( el * 90 / exp )); else p=$(( 90 + (el - exp) * 4 / (exp * 2) )); fi
  (( p > 94 )) && p=94
  printf '%d' "$p"
}

progress_bar() {
  local n=$(( $1 / 10 )) i out=""
  for (( i = 0; i < 10; i++ )); do
    if (( i < n )); then out="${out}█"; else out="${out}░"; fi
  done
  printf '%s' "$out"
}

# run_with_progress <etiqueta> <segundos esperados> <texto «suele tardar»> <registro> <comando…>
run_with_progress() {
  local label="$1" expected="$2" hint="$3" log="$4"
  shift 4
  if [[ "$WHAT_IF" == "1" ]]; then
    printf '  %s[WHATIF] %s: %s%s\n' "$C_DIM" "$label" "$*" "$C_NC"
    return 0
  fi
  mkdir -p "$(dirname "$log")"
  local start=$SECONDS pid rc=0 el pct last_beat=0 tty=0
  [[ -t 1 ]] && tty=1
  "$@" >"$log" 2>&1 </dev/null &
  pid=$!
  [[ "$tty" == "0" ]] && printf '  → %s (suele tardar %s)…\n' "$label" "$hint"
  while kill -0 "$pid" 2>/dev/null; do
    el=$(( SECONDS - start ))
    if [[ "$tty" == "1" ]]; then
      pct="$(est_percent "$el" "$expected")"
      printf '\r\033[K  %s ▕%s▏ %3d %% · %s · suele tardar %s · no cierres esta ventana' \
        "$label" "$(progress_bar "$pct")" "$pct" "$(fmt_elapsed "$el")" "$hint"
    elif (( el - last_beat >= PROGRESS_HEARTBEAT )); then
      last_beat=$el
      printf '  … %s sigue en marcha (%s; suele tardar %s). No cierres esta ventana.\n' "$label" "$(fmt_elapsed "$el")" "$hint"
    fi
    sleep 0.5
  done
  wait "$pid" || rc=$?
  el=$(( SECONDS - start ))
  [[ "$tty" == "1" ]] && printf '\r\033[K'
  if [[ "$rc" == "0" ]]; then
    ok "$label ($(fmt_elapsed "$el"))"
  else
    err "$label falló tras $(fmt_elapsed "$el"). Registro completo: $log"
    tail -n 15 "$log" 2>/dev/null | sed 's/^/    │ /' >&2 || true
  fi
  return "$rc"
}

# sudo: la contraseña se pide una vez al principio y se mantiene viva, para que nunca quede oculta bajo la barra
SUDO="sudo"
SUDO_READY=0
SUDO_KEEPALIVE_PID=""
prepare_sudo() {
  [[ "$SUDO_READY" == "1" ]] && return 0
  if [[ "$(id -u)" == "0" ]]; then SUDO=""; SUDO_READY=1; return 0; fi
  command -v sudo >/dev/null 2>&1 || { warn "Falta sudo: no se pueden instalar paquetes del sistema."; return 1; }
  if ! sudo -n true 2>/dev/null; then
    if ! is_interactive; then
      warn "sudo necesita tu contraseña y no hay una terminal para pedirla (ejecuta el instalador en una terminal)."
      return 1
    fi
    say "  Se necesita tu contraseña de administrador (sudo) para instalar y configurar paquetes del sistema."
    sudo -v || return 1
  fi
  SUDO="sudo -n"
  SUDO_READY=1
  ( while kill -0 "$$" 2>/dev/null; do sudo -n true 2>/dev/null; sleep 50; done ) >/dev/null 2>&1 &
  SUDO_KEEPALIVE_PID=$!
  trap 'kill "$SUDO_KEEPALIVE_PID" 2>/dev/null || true' EXIT
}

# ============================================================================
# Estado persistente (install_state.json — esquema unificado v1)
# ============================================================================

SEL_PYTHON=true; SEL_NODE=true; SEL_GIT=true; SEL_POSTGRES=false; SEL_WSL=false
INS_PYTHON=false; INS_NODE=false; INS_GIT=false; INS_POSTGRES=false; INS_WSL=false
STATE_WSL_PENDING=false
STATE_RESUME_AFTER=false
STATE_AUTOSTART_CLEANUP=false
STATE_ORG_IN_PATH=false
STATE_LAUNCHER_CREATED=false

PY_CMD=""

load_state() {
  [[ -f "$STATE_FILE" ]] || return 0
  local helper="${PY_CMD:-python3}"
  command -v "$helper" >/dev/null 2>&1 || return 0
  local kv
  kv="$("$helper" - "$STATE_FILE" <<'PY' 2>/dev/null || true
import json, sys
try:
    data = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    sys.exit(0)
sel = data.get("selected_tools") or {}
ins = data.get("installed_tools") or {}
def b(v): return "true" if bool(v) else "false"
print(f"SEL_PYTHON={b(sel.get('python', True))}")
print(f"SEL_NODE={b(sel.get('node', True))}")
print(f"SEL_GIT={b(sel.get('git', True))}")
print(f"SEL_POSTGRES={b(sel.get('postgresql', False))}")
print(f"SEL_WSL={b(sel.get('wsl', False))}")
print(f"INS_PYTHON={b(ins.get('python', False))}")
print(f"INS_NODE={b(ins.get('node', False))}")
print(f"INS_GIT={b(ins.get('git', False))}")
print(f"INS_POSTGRES={b(ins.get('postgresql', False))}")
print(f"INS_WSL={b(ins.get('wsl', False))}")
print(f"STATE_WSL_PENDING={b(data.get('wsl_pending_reboot', False))}")
print(f"STATE_RESUME_AFTER={b(data.get('resume_after_reboot', False))}")
print(f"STATE_AUTOSTART_CLEANUP={b(data.get('auto_start_pending_cleanup', False))}")
print(f"STATE_ORG_IN_PATH={b(data.get('org_in_path', False))}")
print(f"STATE_LAUNCHER_CREATED={b(data.get('launcher_created', False))}")
PY
)"
  [[ -n "$kv" ]] && eval "$kv"
}

save_state() {
  if [[ "$WHAT_IF" == "1" ]]; then
    printf '  %s[WHATIF] Guardaría estado en %s%s\n' "$C_DIM" "$STATE_FILE" "$C_NC"
    return 0
  fi
  mkdir -p "$STATE_DIR"
  local ts="1970-01-01T00:00:00Z"
  if command -v date >/dev/null 2>&1; then
    ts="$(date -u +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || printf '1970-01-01T00:00:00Z')"
  fi
  cat > "$STATE_FILE" <<EOF
{
  "schema_version": 1,
  "selected_tools": {
    "python": $SEL_PYTHON,
    "node": $SEL_NODE,
    "git": $SEL_GIT,
    "postgresql": $SEL_POSTGRES,
    "wsl": $SEL_WSL
  },
  "installed_tools": {
    "python": $INS_PYTHON,
    "node": $INS_NODE,
    "git": $INS_GIT,
    "postgresql": $INS_POSTGRES,
    "wsl": $INS_WSL
  },
  "wsl_pending_reboot": $STATE_WSL_PENDING,
  "resume_after_reboot": $STATE_RESUME_AFTER,
  "auto_start_pending_cleanup": $STATE_AUTOSTART_CLEANUP,
  "org_in_path": $STATE_ORG_IN_PATH,
  "launcher_created": $STATE_LAUNCHER_CREATED,
  "timestamp": "$ts"
}
EOF
}

# ============================================================================
# CA-01: Escáner previo de versiones (Python, Node.js, Git, PostgreSQL)
# ============================================================================

GIT_STATUS="missing";    GIT_VER=""
NODE_STATUS="missing";   NODE_VER="";   NPM_OK=0
PY_STATUS="missing";     PY_VER="";     PY_HAS_VENV=0
PG_STATUS="missing";     PG_VER="";     PG_BIN=""

# S2S-122: Git demasiado antiguo para el repositorio SHA-256: qué hay, qué hace falta y cómo actualizarlo
git_requirement_message() {
  local how
  case "$(detect_pkg_manager)" in
    brew)   how="brew upgrade git" ;;
    apt)    how="sudo apt install git (si tu sistema no trae ${MIN_GIT} o superior, en Ubuntu: sudo add-apt-repository ppa:git-core/ppa)" ;;
    dnf)    how="sudo dnf upgrade git" ;;
    pacman) how="sudo pacman -Syu git" ;;
    *)      how="https://git-scm.com/downloads" ;;
  esac
  printf 'Git %s (%s) es anterior a %s y no puede descargar Spec2Ship (su repositorio usa SHA-256). Actualízalo: %s.' \
    "${GIT_VER}" "$(command -v git)" "${MIN_GIT}" "${how}"
}

scan_git() {
  GIT_STATUS="missing"; GIT_VER=""
  if command -v git >/dev/null 2>&1; then
    local raw
    raw="$(git --version 2>/dev/null || true)"
    if [[ "$raw" =~ ([0-9]+\.[0-9]+(\.[0-9]+)?) ]]; then
      GIT_VER="${BASH_REMATCH[1]}"
    fi
    if version_gte "$GIT_VER" "$MIN_GIT"; then
      GIT_STATUS="ok"
    else
      GIT_STATUS="outdated"
    fi
  fi
}

scan_node() {
  NODE_STATUS="missing"; NODE_VER=""; NPM_OK=0
  command -v npm >/dev/null 2>&1 && NPM_OK=1
  if command -v node >/dev/null 2>&1; then
    local raw
    raw="$(node -v 2>/dev/null || true)"
    NODE_VER="${raw#v}"
    if version_gte "$NODE_VER" "$MIN_NODE" && [[ "$NPM_OK" == "1" ]]; then
      NODE_STATUS="ok"
    elif version_gte "$NODE_VER" "$MIN_NODE"; then
      NODE_STATUS="incomplete"
    else
      NODE_STATUS="outdated"
    fi
  fi
}

scan_python() {
  PY_STATUS="missing"; PY_VER=""; PY_CMD=""; PY_HAS_VENV=0
  local best_cmd="" best_ver="" best_status="missing" best_venv=0
  local c ver venv_ok
  for c in python3 python3.14 python3.13 python3.12 python3.11; do
    command -v "$c" >/dev/null 2>&1 || continue
    ver="$("$c" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")' 2>/dev/null || true)"
    [[ -n "$ver" ]] || continue
    venv_ok=0
    "$c" -c 'import venv' >/dev/null 2>&1 && venv_ok=1
    if version_gte "$ver" "$MIN_PYTHON" && [[ "$venv_ok" == "1" ]]; then
      PY_CMD="$c"; PY_VER="$ver"; PY_HAS_VENV=1; PY_STATUS="ok"
      return 0
    fi
    if [[ -z "$best_cmd" ]]; then
      best_cmd="$c"; best_ver="$ver"; best_venv="$venv_ok"
      if version_gte "$ver" "$MIN_PYTHON"; then
        best_status="incomplete"
      else
        best_status="outdated"
      fi
    fi
  done
  if [[ -n "$best_cmd" ]]; then
    PY_CMD="$best_cmd"; PY_VER="$best_ver"; PY_HAS_VENV="$best_venv"; PY_STATUS="$best_status"
  fi
}

# S2S-125: el psql más nuevo entre el del PATH y las rutas conocidas (Debian/Ubuntu y PGDG instalan el 16 junto a uno
# antiguo, y en RHEL el del PGDG no está en el PATH). S2S_PSQL_CANDIDATES (aunque sea vacío) sustituye la lista.
PSQL_CANDIDATES_DEFAULT="/opt/homebrew/opt/postgresql@16/bin/psql /usr/local/opt/postgresql@16/bin/psql /opt/homebrew/bin/psql /usr/lib/postgresql/*/bin/psql /usr/pgsql-*/bin/psql"
scan_postgres() {
  PG_STATUS="missing"; PG_VER=""; PG_BIN=""
  local cand="" c raw ver
  local list=()
  command -v psql >/dev/null 2>&1 && list+=("$(command -v psql)")
  for c in ${S2S_PSQL_CANDIDATES-$PSQL_CANDIDATES_DEFAULT}; do
    [[ -x "$c" ]] && list+=("$c")
  done
  for c in ${list[@]+"${list[@]}"}; do
    raw="$("$c" --version 2>/dev/null || true)"
    [[ "$raw" =~ ([0-9]+(\.[0-9]+)*) ]] || continue
    ver="${BASH_REMATCH[1]}"
    if [[ -z "$cand" ]] || ! version_gte "$PG_VER" "$ver"; then cand="$c"; PG_VER="$ver"; fi
  done
  [[ -z "$cand" && ${#list[@]} -gt 0 ]] && cand="${list[0]}"
  if [[ -n "$cand" ]]; then
    PG_BIN="$cand"
    if version_gte "$PG_VER" "$MIN_POSTGRES"; then
      PG_STATUS="ok"
    else
      PG_STATUS="outdated"
    fi
  fi
}

scan_requirements() {
  scan_python
  scan_node
  scan_git
  scan_postgres
}

show_scan_report() {
  section "Diagnóstico de requisitos del sistema (CA-01)"
  print_row() {
    local name="$1" status="$2" ver="$3" req="$4" kind="$5"
    case "$status" in
      ok)         ok   "$(printf '%-12s %-10s (requerido %s, %s)' "$name" "$ver" "$req" "$kind")" ;;
      outdated)   warn "$(printf '%-12s %-10s DESACTUALIZADO (requerido %s, %s)' "$name" "$ver" "$req" "$kind")" ;;
      incomplete) warn "$(printf '%-12s %-10s INCOMPLETO (falta módulo venv o npm)' "$name" "$ver")" ;;
      *)
        if [[ "$kind" == "obligatorio" ]]; then
          err  "$(printf '%-12s NO INSTALADO (requerido %s, %s)' "$name" "$req" "$kind")"
        else
          warn "$(printf '%-12s NO INSTALADO (%s, %s)' "$name" "$req" "$kind")"
        fi
        ;;
    esac
  }
  print_row "Python"     "$PY_STATUS"   "$PY_VER"   ">= $MIN_PYTHON"       "obligatorio"
  print_row "Node.js"    "$NODE_STATUS" "$NODE_VER" ">= $MIN_NODE + npm"  "obligatorio"
  print_row "Git"        "$GIT_STATUS"  "$GIT_VER"  ">= $MIN_GIT"         "obligatorio"
  print_row "PostgreSQL" "$PG_STATUS"   "$PG_VER"   ">= $MIN_POSTGRES"    "opcional/recomendado"
}

# ============================================================================
# CA-02: Prompts educativos + gestor de paquetes nativo (brew/apt/dnf/pacman)
# ============================================================================

detect_pkg_manager() {
  if [[ "$OS_NAME" == "Darwin" ]] && command -v brew >/dev/null 2>&1; then printf 'brew'; return; fi
  if command -v apt-get >/dev/null 2>&1; then printf 'apt'; return; fi
  if command -v dnf >/dev/null 2>&1; then printf 'dnf'; return; fi
  if command -v pacman >/dev/null 2>&1; then printf 'pacman'; return; fi
  printf 'none'
}

show_tool_education() {
  local tool="$1" reason="${2:-no instalado}"
  printf '\n'
  case "$tool" in
    git)
      printf '  %s┌─ Git 2.x (%s)%s\n' "$C_YELLOW" "$reason" "$C_NC"
      printf '  │  ¿Para qué sirve?: Clona y actualiza Spec2Ship Project Assistant, y permite analizar ramas, commits y diffs.\n'
      printf '  │  Rendimiento:      Detecta cambios incrementales en tus repositorios sin re-escanear todo el código.\n'
      printf '  %s└─ Descarga manual:  https://git-scm.com%s\n' "$C_DIM" "$C_NC"
      ;;
    node)
      printf '  %s┌─ Node.js 18+ LTS y npm (%s)%s\n' "$C_YELLOW" "$reason" "$C_NC"
      printf '  │  ¿Para qué sirve?: Compila y sirve el panel web interactivo (React Flow, red neuronal y tablero Kanban).\n'
      printf '  │  Rendimiento:      Node 18+ con Vite compila el frontend en segundos y reduce consumo de memoria.\n'
      printf '  %s└─ Descarga manual:  https://nodejs.org%s\n' "$C_DIM" "$C_NC"
      ;;
    python)
      printf '  %s┌─ Python 3.11+ con módulo venv (%s)%s\n' "$C_YELLOW" "$reason" "$C_NC"
      printf '  │  ¿Para qué sirve?: Ejecuta el backend FastAPI, el grafo de memoria compartida y el CLI org/orch.\n'
      printf '  │  Rendimiento:      Python 3.11+ aporta mejoras del 25-60%% en asyncio y análisis AST.\n'
      printf '  %s└─ Descarga manual:  https://www.python.org/downloads/%s\n' "$C_DIM" "$C_NC"
      ;;
    postgresql)
      printf '  %s┌─ PostgreSQL 16 — recomendado (%s)%s\n' "$C_YELLOW" "$reason" "$C_NC"
      printf '  │  ¿Para qué sirve?: Base de datos relacional para tareas, contratos cross-project y grafo de memoria.\n'
      printf '  │  Rendimiento:      Elimina bloqueos de concurrencia de SQLite con múltiples agentes en paralelo.\n'
      printf '  %s└─ Descarga manual:  https://www.postgresql.org/download/%s\n' "$C_DIM" "$C_NC"
      ;;
  esac
}

# ── S2S-125: PostgreSQL 16 y Git 2.29 aunque el repositorio del sistema traiga versiones anteriores ──────────────────
OS_RELEASE="${S2S_OS_RELEASE:-/etc/os-release}"
PG_ROOT="${S2S_PG_ROOT:-}"          # raíz alternativa para /usr/pgsql-* y /var/lib/pgsql (pruebas)
PGDG_APT_URL="https://apt.postgresql.org/pub/repos/apt"
PGDG_APT_KEY_URL="https://www.postgresql.org/media/keys/ACCC4CF8.asc"
PGDG_YUM_URL="https://download.postgresql.org/pub/repos/yum/reporpms"
PGDG_APT_KEY="${S2S_PGDG_APT_KEY:-/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc}"
APT_SOURCES_DIR="${S2S_APT_SOURCES_DIR:-/etc/apt/sources.list.d}"

os_release_field() { ( . "$OS_RELEASE" 2>/dev/null && eval "printf '%s' \"\${$1:-}\"" ) || true; }

# Versión mayor de PostgreSQL que trae el repositorio del sistema (apt/dnf); vacío si no trae ninguno
pg_repo_major() {
  local pm="$1" v=""
  case "$pm" in
    apt) v="$(apt-cache policy postgresql 2>/dev/null | sed -n 's/^[[:space:]]*Candidate:[[:space:]]*\([0-9][0-9]*\).*/\1/p' | head -n 1)" ;;
    dnf) v="$(dnf -q info postgresql-server 2>/dev/null | sed -n 's/^Version[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' | sort -n | tail -n 1)" ;;
  esac
  printf '%s' "$v"
}

# ¿Hace falta el repositorio oficial de postgresql.org (PGDG) para tener PostgreSQL 16?
pg_needs_pgdg() {
  local pm="$1" major
  [[ "$pm" == "apt" || "$pm" == "dnf" ]] || return 1
  major="$(pg_repo_major "$pm")"
  [[ -z "$major" ]] || (( major < 16 ))
}

# Debian/Ubuntu: repositorio PGDG (si postgresql.org da soporte a esta versión del sistema) y postgresql-16.
# No se usa el apt.postgresql.org.sh de postgresql-common: el de Ubuntu 22.04 importa la clave con apt-key, que
# necesita gnupg (fallaba en el CI y dejaba una fuente sin clave que rompía todo apt-get update). Fuente con signed-by.
apt_add_pgdg() {
  local codename list="$APT_SOURCES_DIR/pgdg.list"
  codename="$(os_release_field VERSION_CODENAME)"
  [[ -n "$codename" ]] || { warn "No se sabe la versión del sistema (VERSION_CODENAME): no se añade el repositorio de PostgreSQL."; return 1; }
  $SUDO apt-get install -y ca-certificates curl postgresql-common || return 1
  # Sin soporte (p. ej. Ubuntu 20.04) no se añade: una fuente rota haría fallar todos los apt-get update
  if ! curl -fsSI "$PGDG_APT_URL/dists/${codename}-pgdg/Release" >/dev/null 2>&1; then
    warn "postgresql.org no publica PostgreSQL para ${codename}: no se añade su repositorio."
    return 1
  fi
  say "→ Añadiendo el repositorio oficial de PostgreSQL (apt.postgresql.org, ${codename}-pgdg)…"
  # La clave: la que trae postgresql-common (versiones recientes) o la de postgresql.org
  if [[ ! -s "$PGDG_APT_KEY" ]]; then
    $SUDO install -d "$(dirname "$PGDG_APT_KEY")" && $SUDO curl -fsSL -o "$PGDG_APT_KEY" "$PGDG_APT_KEY_URL" || {
      warn "No se pudo descargar la clave del repositorio de PostgreSQL ($PGDG_APT_KEY_URL)."
      return 1
    }
  fi
  printf 'deb [signed-by=%s] %s %s-pgdg main\n' "$PGDG_APT_KEY" "$PGDG_APT_URL" "$codename" |
    $SUDO tee "$list" >/dev/null || return 1
  if ! $SUDO apt-get update -qq; then
    # Nunca dejar una fuente que haga fallar los apt-get update siguientes
    warn "apt-get update falla con el repositorio de PostgreSQL: se quita ($list)."
    $SUDO rm -f "$list"
    $SUDO apt-get update -qq || true
    return 1
  fi
}

# El postinst de postgresql-<N> crea el clúster «main» (si otro ocupa el 5432 toma el 5433, S2S-123), pero si
# pg_createcluster falla solo lo avisa: sin clúster de esa versión, Spec2Ship acabaría en el PostgreSQL antiguo del
# 5432 (CI de Ubuntu 22.04 con un 14). Si falta, se crea aquí; si tampoco se puede, el error queda en el registro.
apt_pg_cluster() {
  local v="$1"
  command -v pg_lsclusters >/dev/null 2>&1 || return 0
  if pg_lsclusters --no-header 2>/dev/null | awk -v v="$v" '$1 == v { f = 1 } END { exit !f }'; then return 0; fi
  say "→ PostgreSQL $v quedó sin clúster: creándolo (pg_createcluster $v main)…"
  $SUDO pg_createcluster "$v" main || { warn "pg_createcluster $v main falló."; return 1; }
}

apt_install_pg16() {
  $SUDO apt-get update -qq || return 1
  if pg_needs_pgdg apt; then apt_add_pgdg || return 1; fi
  if apt-cache show postgresql-16 >/dev/null 2>&1; then
    $SUDO apt-get install -y postgresql-16 postgresql-client-16 && apt_pg_cluster 16
  else
    $SUDO apt-get install -y postgresql postgresql-client
  fi
}

# Fedora/RHEL y derivadas: RPM del repositorio PGDG y postgresql16-server
dnf_add_pgdg() {
  local kind rel url
  if [[ -r "${S2S_FEDORA_RELEASE:-/etc/fedora-release}" ]]; then kind="fedora"; rel="F-$(rpm -E %fedora)"
  else kind="redhat"; rel="EL-$(rpm -E %rhel)"; fi
  url="$PGDG_YUM_URL/${rel}-$(uname -m)/pgdg-${kind}-repo-latest.noarch.rpm"
  say "→ Añadiendo el repositorio oficial de PostgreSQL ($url)…"
  $SUDO dnf install -y "$url" || { warn "postgresql.org no publica PostgreSQL para ${rel}."; return 1; }
  # RHEL y derivadas: el módulo postgresql de AppStream taparía los paquetes del PGDG
  if [[ "$kind" == "redhat" ]]; then $SUDO dnf -qy module disable postgresql || true; fi
}

dnf_install_pg16() {
  local pgdg=0
  if pg_needs_pgdg dnf; then dnf_add_pgdg || return 1; pgdg=1; fi
  # postgresql16-server del PGDG (/usr/pgsql-16). Fedora también publica paquetes con versión, con otra estructura:
  # sin el PGDG se usa el postgresql-server del sistema, que ya es 16 o posterior
  if [[ "$pgdg" == "1" ]] && dnf -q list postgresql16-server >/dev/null 2>&1; then
    $SUDO dnf install -y postgresql16-server postgresql16 && pgdg_init 16
  else
    $SUDO dnf install -y postgresql-server postgresql
  fi
}

pg_as_postgres() {
  if [[ "$(id -u)" == "0" ]]; then runuser -u postgres -- "$@"; else $SUDO -u postgres "$@"; fi
}

# PGDG: inicializa el clúster si falta y, si otro PostgreSQL ocupa su puerto, le da el primero libre de 5433-5440
# (como Debian y Homebrew, S2S-123). El otro PostgreSQL no se toca. Lo arranca postgres_admin.sh.
pgdg_init() {
  local v="$1" data conf cur p
  data="$PG_ROOT/var/lib/pgsql/$v/data"; conf="$data/postgresql.conf"
  if ! $SUDO test -f "$data/PG_VERSION"; then
    $SUDO "$PG_ROOT/usr/pgsql-$v/bin/postgresql-$v-setup" initdb ||
      pg_as_postgres "$PG_ROOT/usr/pgsql-$v/bin/initdb" -D "$data" --auth-local=peer --auth-host=scram-sha-256 || return 1
  fi
  $SUDO test -f "$data/postmaster.pid" && return 0
  cur="$($SUDO cat "$conf" 2>/dev/null | conf_port /dev/stdin)"
  port_busy "$cur" || return 0
  for p in 5433 5434 5435 5436 5437 5438 5439 5440; do
    if ! port_busy "$p"; then
      printf '\nport = %s  # Spec2Ship (S2S-125): el %s lo usa otro PostgreSQL\n' "$p" "$cur" | $SUDO tee -a "$conf" >/dev/null
      say "  Otro PostgreSQL ya usa el puerto ${cur}: PostgreSQL $v escuchará en el ${p}; el otro no se toca."
      return 0
    fi
  done
  warn "Los puertos ${cur} y 5433-5440 están ocupados: PostgreSQL $v no podrá arrancar."
}

# Ubuntu con un Git anterior al mínimo (20.04 trae 2.25): PPA oficial git-core. En Debian queda el aviso de siempre.
apt_git_ppa_if_old() {
  local raw
  raw="$(git --version 2>/dev/null || true)"
  if [[ "$raw" =~ ([0-9]+\.[0-9]+(\.[0-9]+)?) ]] && version_gte "${BASH_REMATCH[1]}" "$MIN_GIT"; then return 0; fi
  [[ "$(os_release_field ID)" == "ubuntu" ]] || return 0
  say "→ Git del sistema anterior a ${MIN_GIT}: añadiendo el PPA oficial ppa:git-core/ppa…"
  $SUDO apt-get install -y software-properties-common || return 1
  # add-apt-repository consulta la API de Launchpad, que a veces falla un momento («user or team does not exist»)
  local i wait
  for i in 1 2 3; do
    $SUDO add-apt-repository -y ppa:git-core/ppa && break
    if [[ "$i" == "3" ]]; then warn "Launchpad no respondió: no se pudo añadir ppa:git-core/ppa. Vuelve a intentarlo más tarde."; return 1; fi
    wait=$((i * ${S2S_RETRY_SLEEP:-10}))
    say "  Launchpad no respondió; reintento en ${wait} s…"
    sleep "$wait"
  done
  $SUDO apt-get update -qq && $SUDO apt-get install -y git
}

install_tool_pkg() {
  local tool="$1" pm
  pm="$(detect_pkg_manager)"
  if [[ "$WHAT_IF" == "1" ]]; then
    printf '  %s[WHATIF] Instalaría %s usando gestor %s%s\n' "$C_DIM" "$tool" "$pm" "$C_NC"
    return 0
  fi
  case "$pm:$tool" in
    brew:git)        brew install git ;;
    brew:node)       brew install node ;;
    brew:python)     brew install python@3.12 ;;
    brew:postgresql) brew install postgresql@16 ;;
    apt:git)         $SUDO apt-get update -qq && $SUDO apt-get install -y git && apt_git_ppa_if_old ;;
    apt:node)        $SUDO apt-get update -qq && $SUDO apt-get install -y nodejs npm ;;
    apt:python)      $SUDO apt-get update -qq && $SUDO apt-get install -y python3 python3-venv python3-pip ;;
    apt:postgresql)  apt_install_pg16 ;;
    dnf:git)         $SUDO dnf install -y git ;;
    dnf:node)        $SUDO dnf install -y nodejs npm ;;
    dnf:python)      $SUDO dnf install -y python3 python3-pip ;;
    dnf:postgresql)  dnf_install_pg16 ;;
    pacman:git)      $SUDO pacman -Sy --noconfirm git ;;
    pacman:node)     $SUDO pacman -Sy --noconfirm nodejs npm ;;
    pacman:python)   $SUDO pacman -Sy --noconfirm python python-pip ;;
    pacman:postgresql) $SUDO pacman -Sy --noconfirm postgresql ;;
    *)
      warn "No se detectó un gestor de paquetes compatible para instalar $tool automáticamente."
      return 1
      ;;
  esac
}

tool_label() {
  case "$1" in git) printf 'Git' ;; node) printf 'Node.js y npm' ;; python) printf 'Python 3' ;; postgresql) printf 'PostgreSQL 16' ;; *) printf '%s' "$1" ;; esac
}
tool_seconds() {
  case "$1" in git) printf 60 ;; node) printf 90 ;; python) printf 120 ;; postgresql) printf 180 ;; *) printf 90 ;; esac
}
tool_hint() {
  case "$1" in git) printf '1-2 min' ;; node) printf '1-3 min' ;; python) printf '1-3 min' ;; postgresql) printf '2-4 min' ;; *) printf 'unos minutos' ;; esac
}

# S2S-119: instala en cola lo que se aceptó, con progreso «[i/N]» y un registro por herramienta.
install_queue() {
  local n=$# i=0 tool pm
  (( n == 0 )) && return 0
  if [[ "$WHAT_IF" == "1" ]]; then
    for tool in "$@"; do install_tool_pkg "$tool"; done
    return 0
  fi
  section "Instalando herramientas ($n)"
  pm="$(detect_pkg_manager)"
  if [[ "$pm" != "brew" && "$pm" != "none" ]] && ! prepare_sudo; then
    warn "Sin sudo no se pueden instalar: $*."
    return 0
  fi
  for tool in "$@"; do
    i=$(( i + 1 ))
    run_with_progress "[$i/$n] $(tool_label "$tool")" "$(tool_seconds "$tool")" "$(tool_hint "$tool")" \
      "$ORCH_ROOT/logs/install-$tool.log" install_tool_pkg "$tool" || warn "No se pudo instalar $(tool_label "$tool")."
  done
}

# ============================================================================
# CA-03: Lanzadores CLI (org + orch*) y registro global en PATH
# ============================================================================

create_cli_launchers() {
  if [[ "$WHAT_IF" == "1" ]]; then
    printf '  %s[WHATIF] Crearía lanzadores org, orch, orch-open, orch-test, orch-update en %s/bin%s\n' "$C_DIM" "$ORCH_ROOT" "$C_NC"
    return 0
  fi
  mkdir -p "$ORCH_ROOT/bin"
  # Comando global principal 'org' (CA-03) -> apunta al CLI de Spec2Ship
  cat > "$ORCH_ROOT/bin/org" <<EOF
#!/usr/bin/env bash
# Lanzador global 'org': el código vive en $APP (Spec2Ship Project Assistant).
ROOT="\$(cd "\$(dirname "\${BASH_SOURCE[0]}")/.." && pwd)"
export ORCH_ROOT="\${ORCH_ROOT:-\$ROOT}"
exec "\$ROOT/app/bin/orch" "\$@"
EOF
  chmod +x "$ORCH_ROOT/bin/org"

  for f in orch orch-open orch-test orch-update; do
    cat > "$ORCH_ROOT/bin/$f" <<EOF
#!/usr/bin/env bash
# Lanzador: el código vive en $APP (repositorio de Spec2Ship Project Assistant).
ROOT="\$(cd "\$(dirname "\${BASH_SOURCE[0]}")/.." && pwd)"
export ORCH_ROOT="\${ORCH_ROOT:-\$ROOT}"
exec "\$ROOT/app/bin/$f" "\$@"
EOF
    chmod +x "$ORCH_ROOT/bin/$f"
  done

  for f in start.sh stop.sh; do
    cat > "$ORCH_ROOT/$f" <<EOF
#!/usr/bin/env bash
# Lanzador: el código vive en $APP (repositorio de Spec2Ship Project Assistant).
ROOT="\$(cd "\$(dirname "\${BASH_SOURCE[0]}")" && pwd)"
export ORCH_ROOT="\${ORCH_ROOT:-\$ROOT}"
exec "\$ROOT/app/$f" "\$@"
EOF
    chmod +x "$ORCH_ROOT/$f"
  done
  ok "Lanzadores CLI creados en $ORCH_ROOT/bin (org, orch, orch-open, orch-test, orch-update)."
}

register_org_in_path() {
  if [[ "$ADD_PATH" != "1" ]]; then
    say "  Registro en PATH omitido por --no-path."
    return 0
  fi
  section "Registro global del comando 'org' en PATH (CA-03)"
  if ! prompt_yes_no "¿Deseas registrar el comando global 'org' en el PATH para usarlo desde cualquier terminal?" "S"; then
    return 0
  fi
  if [[ "$WHAT_IF" == "1" ]]; then
    printf '  %s[WHATIF] Registraría %s/bin/org en /usr/local/bin/org y en el perfil de shell.%s\n' "$C_DIM" "$ORCH_ROOT" "$C_NC"
    STATE_ORG_IN_PATH=true
    return 0
  fi

  # 1) Intentar enlace simbólico global en /usr/local/bin/org (y orch)
  local linked_global=0
  if [[ -d /usr/local/bin && -w /usr/local/bin ]]; then
    ln -sf "$ORCH_ROOT/bin/org"  /usr/local/bin/org
    ln -sf "$ORCH_ROOT/bin/orch" /usr/local/bin/orch
    linked_global=1
    ok "Enlace global creado en /usr/local/bin/org (y /usr/local/bin/orch)."
  elif is_interactive && command -v sudo >/dev/null 2>&1; then
    if prompt_yes_no "¿Crear enlace simbólico global en /usr/local/bin/org usando sudo?" "N"; then
      if sudo mkdir -p /usr/local/bin && sudo ln -sf "$ORCH_ROOT/bin/org" /usr/local/bin/org && sudo ln -sf "$ORCH_ROOT/bin/orch" /usr/local/bin/orch; then
        linked_global=1
        ok "Enlace global creado en /usr/local/bin/org."
      fi
    fi
  fi

  # 2) Añadir $ORCH_ROOT/bin al perfil de shell del usuario (sin duplicar)
  local line="export PATH=\"$ORCH_ROOT/bin:\$PATH\"  # Spec2Ship Project Assistant"
  local added="" rc
  for rc in "$HOME/.zshrc" "$HOME/.bashrc"; do
    [[ -f "$rc" ]] || continue
    if ! grep -qE "# (AI Orchestrator|Spec2Ship AI Orquestor|Spec2Ship AI Assistant|Spec2Ship Project Assistant)" "$rc" 2>/dev/null; then
      printf '\n%s\n' "$line" >> "$rc"
      added="$added $rc"
    fi
  done
  if [[ -z "$added" && ! -f "$HOME/.zshrc" && ! -f "$HOME/.bashrc" ]]; then
    if [[ "$(basename "${SHELL:-}")" == "zsh" || "$OS_NAME" == "Darwin" ]]; then
      printf '%s\n' "$line" >> "$HOME/.zshrc"; added=" $HOME/.zshrc"
    else
      printf '%s\n' "$line" >> "$HOME/.profile"; added=" $HOME/.profile"
    fi
  fi
  if [[ -n "$added" ]]; then
    ok "Añadido $ORCH_ROOT/bin al PATH en:$added (abre una terminal nueva para usar «org»)."
  elif [[ "$linked_global" == "0" ]]; then
    ok "$ORCH_ROOT/bin ya estaba configurado en tu perfil de shell."
  fi
  STATE_ORG_IN_PATH=true
}

# ============================================================================
# CA-05: Lanzador visual con icono oficial (.app/.command en macOS, .desktop en Linux)
# ============================================================================

build_icns_fallback() {
  local src_png="$1" dst_icns="$2"
  command -v sips >/dev/null 2>&1 && command -v iconutil >/dev/null 2>&1 || return 1
  local tmp_base iconset_dir
  tmp_base="$(mktemp -d "${TMPDIR:-/tmp}/s2s-icon.XXXXXX")"
  iconset_dir="$tmp_base/spec2ship.iconset"
  mkdir -p "$iconset_dir"
  local pair sz name
  for pair in "16:icon_16x16.png" "32:icon_16x16@2x.png" "32:icon_32x32.png" "64:icon_32x32@2x.png" \
              "128:icon_128x128.png" "256:icon_128x128@2x.png" "256:icon_256x256.png" "512:icon_256x256@2x.png" \
              "512:icon_512x512.png" "1024:icon_512x512@2x.png"; do
    sz="${pair%%:*}"; name="${pair#*:}"
    sips -s format png -z "$sz" "$sz" "$src_png" --out "$iconset_dir/$name" >/dev/null 2>&1 || true
  done
  iconutil -c icns "$iconset_dir" -o "$dst_icns" >/dev/null 2>&1 || { rm -rf "$tmp_base"; return 1; }
  rm -rf "$tmp_base"
}

create_visual_launcher() {
  section "Lanzador visual con icono oficial (CA-05)"
  if ! prompt_yes_no "¿Deseas crear un lanzador visual con icono para iniciar Spec2Ship sin consola manual?" "S"; then
    return 0
  fi

  if [[ "$WHAT_IF" == "1" ]]; then
    if [[ "$OS_NAME" == "Darwin" ]]; then
      printf '  %s[WHATIF] Crearía ~/Applications/Spec2Ship Project Assistant.app (con spec2ship.icns) y %s/Spec2Ship.command%s\n' "$C_DIM" "$ORCH_ROOT" "$C_NC"
    else
      printf '  %s[WHATIF] Crearía ~/.local/share/applications/spec2ship.desktop (con spec2ship-isotipo-512.png)%s\n' "$C_DIM" "$C_NC"
    fi
    STATE_LAUNCHER_CREATED=true
    return 0
  fi

  local prebuilt_icns="$APP/docs/brand/spec2ship.icns"
  local source_png="$APP/docs/brand/spec2ship-isotipo-512.png"

  if [[ "$OS_NAME" == "Darwin" ]]; then
    local app_dir="$HOME/Applications/Spec2Ship Project Assistant.app"
    # App con el nombre anterior del producto: se sustituye por la nueva
    rm -rf "$HOME/Applications/Spec2Ship AI Assistant.app"
    local macos_dir="$app_dir/Contents/MacOS"
    local res_dir="$app_dir/Contents/Resources"
    mkdir -p "$macos_dir" "$res_dir"

    if [[ -f "$prebuilt_icns" ]]; then
      cp -f "$prebuilt_icns" "$res_dir/Spec2Ship.icns"
    elif [[ -f "$source_png" ]]; then
      build_icns_fallback "$source_png" "$res_dir/Spec2Ship.icns" || cp -f "$source_png" "$res_dir/Spec2Ship.png"
    fi

    cat > "$app_dir/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>Spec2Ship Project Assistant</string>
  <key>CFBundleDisplayName</key>
  <string>Spec2Ship Project Assistant</string>
  <key>CFBundleIdentifier</key>
  <string>com.spec2ship.ai-assistant</string>
  <key>CFBundleVersion</key>
  <string>1.0</string>
  <key>CFBundleExecutable</key>
  <string>Spec2Ship</string>
  <key>CFBundleIconFile</key>
  <string>Spec2Ship</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>LSUIElement</key>
  <false/>
</dict>
</plist>
PLIST

    cat > "$macos_dir/Spec2Ship" <<EOF
#!/usr/bin/env bash
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:\$PATH"
export ORCH_ROOT="$ORCH_ROOT"
"$ORCH_ROOT/start.sh" && source "$APP/bin/_env.sh" && open_url "\$ORCH_API/"
EOF
    chmod +x "$macos_dir/Spec2Ship"

    # Lanzador .command adicional en $ORCH_ROOT
    cat > "$ORCH_ROOT/Spec2Ship.command" <<EOF
#!/usr/bin/env bash
export ORCH_ROOT="$ORCH_ROOT"
"$ORCH_ROOT/start.sh"
source "$APP/bin/_env.sh"
open_url "\$ORCH_API/"
EOF
    chmod +x "$ORCH_ROOT/Spec2Ship.command"
    ok "Lanzador macOS creado: $app_dir (y $ORCH_ROOT/Spec2Ship.command)."
  else
    local icon_dir="$HOME/.local/share/icons/hicolor/512x512/apps"
    local apps_dir="$HOME/.local/share/applications"
    mkdir -p "$icon_dir" "$apps_dir"
    local icon_target="$icon_dir/spec2ship.png"
    [[ -f "$source_png" ]] && cp -f "$source_png" "$icon_target"

    local desktop_file="$apps_dir/spec2ship.desktop"
    cat > "$desktop_file" <<EOF
[Desktop Entry]
Type=Application
Name=Spec2Ship Project Assistant
Comment=Asistente de proyectos gestionado con IA
Exec=bash -lc 'export ORCH_ROOT="$ORCH_ROOT"; "$ORCH_ROOT/start.sh" && source "$APP/bin/_env.sh" && open_url "\$ORCH_API/"'
Icon=$icon_target
Terminal=false
Categories=Development;Utility;
StartupNotify=true
EOF
    chmod +x "$desktop_file"
    if [[ -d "$HOME/Desktop" ]]; then
      cp -f "$desktop_file" "$HOME/Desktop/spec2ship.desktop"
      chmod +x "$HOME/Desktop/spec2ship.desktop"
    fi
    ok "Lanzador Linux creado: $desktop_file."
  fi
  STATE_LAUNCHER_CREATED=true
}

# ============================================================================
# S2S-119: PostgreSQL listo para Spec2Ship (servidor, usuario, contraseña y base)
# ============================================================================
# Usuario: el de la sesión. macOS con Homebrew ya lo tiene como superusuario sin contraseña; en Linux se crea con una
# contraseña generada (Spec2Ship entra por TCP a localhost, que en Debian/Fedora la exige) guardada en ~/.pgpass.
# La parte con permisos de administrador la hace scripts/postgres_admin.sh, el mismo que usa el panel.

DB_ENGINE="sqlite"
DB_REASON=""
PG_PORT="${S2S_PG_PORT:-5432}"
DB_OWNER=""  # se calcula en setup_postgres (id puede faltar en un PATH mínimo)

pg_admin_script() {
  local here
  here="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)"
  if [[ -n "$here" && -f "$here/scripts/postgres_admin.sh" ]]; then printf '%s' "$here/scripts/postgres_admin.sh"; return; fi
  printf '%s' "$APP/scripts/postgres_admin.sh"
}

pg_psql() { PGCONNECT_TIMEOUT=3 "$PSQL" -X -q -w -h localhost -p "$PG_PORT" "$@"; }

pg_wait_ready() {
  local secs="$1" i
  for (( i = 0; i < secs; i++ )); do
    "$PG_READY" -q -h localhost -p "$PG_PORT" 2>/dev/null && return 0
    sleep 1
  done
  return 1
}

gen_password() {
  LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom 2>/dev/null | head -c 24 || true
}

# Sustituye en ~/.pgpass solo las líneas de localhost:<puerto> de ese usuario y las pone primero (0600).
save_pgpass() {
  local user="$1" pw="$2" file="${PGPASSFILE:-$HOME/.pgpass}" tmp
  tmp="$(mktemp "${TMPDIR:-/tmp}/s2s-pgpass.XXXXXX")"
  {
    printf 'localhost:%s:*:%s:%s\n127.0.0.1:%s:*:%s:%s\n' "$PG_PORT" "$user" "$pw" "$PG_PORT" "$user" "$pw"
    if [[ -f "$file" ]]; then
      grep -v -E "^(localhost|127\.0\.0\.1):$PG_PORT:[^:]*:$user:" "$file" || true
    fi
  } > "$tmp"
  chmod 600 "$tmp"
  mv "$tmp" "$file"
  chmod 600 "$file"
  ok "Contraseña de PostgreSQL guardada para «${user}» en $file"
}

# S2S-123: ¿escucha algo en ese puerto de localhost? (sin lsof ni ss: /dev/tcp de bash)
port_busy() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

# Puerto de un postgresql.conf (la última línea «port = N» activa) o 5432.
conf_port() {
  local p
  p="$(sed -n 's/^[[:space:]]*port[[:space:]]*=[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$1" 2>/dev/null | tail -n 1)"
  printf '%s' "${p:-5432}"
}

# Puerto real del PostgreSQL 16 o posterior: pg_lsclusters (Debian/Ubuntu: el clúster nuevo toma el 5433 si el 5432
# está ocupado) o postgresql.conf de Homebrew. Nada si no lo sabe.
pg16_port() {
  local v p best="" bestv=0 d conf
  if command -v pg_lsclusters >/dev/null 2>&1; then
    while read -r v _ p _; do
      [[ "$v" =~ ^[0-9]+$ && "$p" =~ ^[0-9]+$ ]] || continue
      if (( v >= 16 && v > bestv )); then bestv=$v; best=$p; fi
    done < <(pg_lsclusters 2>/dev/null)
    [[ -n "$best" ]] && { printf '%s' "$best"; return 0; }
  fi
  # S2S-125: PGDG (Fedora/RHEL). /var/lib/pgsql solo lo lee postgres: con sudo ya preparado o como root
  for d in "$PG_ROOT"/usr/pgsql-*; do
    v="${d##*-}"
    [[ "$v" =~ ^[0-9]+$ ]] && (( v >= 16 && v > bestv )) || continue
    conf="$PG_ROOT/var/lib/pgsql/$v/data/postgresql.conf"
    if [[ -r "$conf" ]]; then p="$(conf_port "$conf")"
    elif [[ "$SUDO_READY" == "1" ]] && $SUDO test -f "$conf" 2>/dev/null; then p="$($SUDO cat "$conf" | conf_port /dev/stdin)"
    else continue; fi
    bestv=$v; best=$p
  done
  [[ -n "$best" ]] && { printf '%s' "$best"; return 0; }
  for d in ${S2S_BREW_PG_DIRS:-/opt/homebrew/var/postgresql@16 /usr/local/var/postgresql@16}; do
    conf="$d/postgresql.conf"
    [[ -f "$conf" ]] || continue
    conf_port "$conf"
    return 0
  done
  return 1
}

# Homebrew: si otro PostgreSQL ocupa el puerto del clúster de postgresql@16 (y este no está en marcha), le asigna el
# primero libre de 5433-5440 en su postgresql.conf antes de arrancarlo. El otro PostgreSQL no se toca.
brew_pg_free_port() {
  local d conf cur p
  for d in ${S2S_BREW_PG_DIRS:-/opt/homebrew/var/postgresql@16 /usr/local/var/postgresql@16}; do
    conf="$d/postgresql.conf"
    [[ -f "$conf" && -O "$conf" && ! -f "$d/postmaster.pid" ]] || continue
    cur="$(conf_port "$conf")"
    port_busy "$cur" || return 0
    for p in 5433 5434 5435 5436 5437 5438 5439 5440; do
      if ! port_busy "$p"; then
        printf '\nport = %s  # Spec2Ship (S2S-123): el %s lo usa otro PostgreSQL\n' "$p" "$cur" >> "$conf"
        say "  Otro PostgreSQL ya usa el puerto ${cur}: PostgreSQL 16 (Homebrew) escuchará en el ${p}; el otro no se toca."
        return 0
      fi
    done
    warn "Los puertos ${cur} y 5433-5440 están ocupados: PostgreSQL 16 (Homebrew) no podrá arrancar."
    return 0
  done
}

# Guarda el puerto en config.json («pg_port»): lo leen start.sh (bin/_env.sh), el backend y el panel.
save_pg_port() {
  local port="$1" py="$APP/backend/.venv/bin/python"
  [[ -x "$py" ]] || py="python3"
  mkdir -p "$ORCH_ROOT"
  "$py" - "$ORCH_ROOT/config.json" "$port" <<'PY' || warn "No se pudo guardar el puerto de PostgreSQL en config.json."
import json, os, sys
path, port = sys.argv[1], int(sys.argv[2])
try:
    cfg = json.load(open(path, encoding="utf-8"))
except (OSError, ValueError):
    cfg = None
if cfg is None and port == 5432:
    sys.exit(0)  # 5432 es el valor por defecto: nada que guardar
cfg = cfg or {}
if cfg.get("pg_port") == port or ("pg_port" not in cfg and port == 5432):
    sys.exit(0)
cfg["pg_port"] = port
with open(path, "w", encoding="utf-8") as fh:
    json.dump(cfg, fh, indent=2, ensure_ascii=False)
os.chmod(path, 0o600)
PY
  export ORCH_PG_PORT="$port"
}

# Servidor de Homebrew: es del usuario, no necesita administrador
pg_is_user_owned() {
  [[ "$OS_NAME" == "Darwin" ]] || return 1
  local d
  # S2S_BREW_PG_DIRS: otras carpetas de datos (pruebas)
  for d in ${S2S_BREW_PG_DIRS:-/opt/homebrew/var/postgresql@16 /usr/local/var/postgresql@16}; do
    # Solo el Homebrew del puerto de Spec2Ship (puede haber otro PostgreSQL, de sistema, en otro puerto)
    [[ -d "$d" && -O "$d" && "$(conf_port "$d/postgresql.conf")" == "$PG_PORT" ]] && return 0
  done
  return 1
}

setup_postgres() {
  section "Base de datos PostgreSQL"
  [[ -n "$DB_OWNER" ]] || DB_OWNER="${USER:-$(id -un 2>/dev/null || printf 'spec2ship')}"
  if [[ "$WHAT_IF" == "1" ]]; then
    printf '  %s[WHATIF] Arrancaría PostgreSQL, prepararía el usuario «%s» y crearía la base spec2ship.%s\n' "$C_DIM" "$DB_OWNER" "$C_NC"
    DB_ENGINE="postgresql"
    return 0
  fi
  scan_postgres
  if [[ -z "$PG_BIN" ]]; then DB_REASON="no-bin"; return 0; fi
  PSQL="$PG_BIN"
  PG_READY="$(dirname "$PG_BIN")/pg_isready"
  [[ -x "$PG_READY" ]] || PG_READY="pg_isready"

  if [[ "$OS_NAME" == "Darwin" ]] && command -v brew >/dev/null 2>&1 && brew list --versions postgresql@16 >/dev/null 2>&1; then
    brew_pg_free_port
    run_with_progress "Arrancando PostgreSQL (brew services)" 10 "unos segundos" "$LOGS_DIR/install-postgresql-service.log" \
      brew services start postgresql@16 || true
  fi

  # S2S-123: el puerto real del PostgreSQL 16 (otro PostgreSQL más antiguo puede tener el 5432); S2S_PG_PORT manda
  if [[ -z "${S2S_PG_PORT:-}" ]]; then
    local real_port
    real_port="$(pg16_port || true)"
    [[ -n "$real_port" ]] && PG_PORT="$real_port"
  fi
  [[ "$PG_PORT" != "5432" ]] && say "  PostgreSQL de Spec2Ship: puerto ${PG_PORT}."
  save_pg_port "$PG_PORT"

  # 1) ¿Ya funciona con lo que hay (usuario de la sesión, ~/.pgpass, PGUSER/PGPASSWORD)?
  if pg_wait_ready 10 && pg_psql -d postgres -tAc 'SELECT 1' >/dev/null 2>&1; then
    if [[ "$(pg_psql -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='spec2ship'" 2>/dev/null)" == "1" ]] \
       || pg_psql -d postgres -c 'CREATE DATABASE spec2ship' >/dev/null 2>&1; then
      DB_ENGINE="postgresql"
      ok "Spec2Ship usará PostgreSQL (base spec2ship, usuario «$(pg_psql -d postgres -tAc 'SELECT current_user' 2>/dev/null || printf '%s' "$DB_OWNER")»)."
      return 0
    fi
  fi

  # 2) Prepararlo: arrancar el servidor, crear el usuario con contraseña y la base (con sudo salvo en Homebrew)
  if ! prompt_yes_no "¿Preparo PostgreSQL para Spec2Ship? Arrancará el servicio, creará tu usuario «${DB_OWNER}» con una contraseña generada y la base spec2ship" "S"; then
    DB_REASON="skipped"
    return 0
  fi
  local admin pwfile pw rc=0
  admin="$(pg_admin_script)"
  [[ -f "$admin" ]] || { DB_REASON="no-script"; return 0; }
  pw="$(gen_password)"
  pwfile="$(mktemp "${TMPDIR:-/tmp}/s2s-pg.XXXXXX")"
  chmod 600 "$pwfile"
  printf '%s\n' "$pw" > "$pwfile"
  if pg_is_user_owned; then
    run_with_progress "Preparando PostgreSQL para Spec2Ship" 30 "menos de 1 min" "$LOGS_DIR/install-postgresql-setup.log" \
      bash "$admin" setup "$DB_OWNER" "$pwfile" "$PG_PORT" || rc=$?
  elif prepare_sudo; then
    # shellcheck disable=SC2086
    run_with_progress "Preparando PostgreSQL para Spec2Ship" 30 "menos de 1 min" "$LOGS_DIR/install-postgresql-setup.log" \
      $SUDO bash "$admin" setup "$DB_OWNER" "$pwfile" "$PG_PORT" || rc=$?
  else
    rc=1; DB_REASON="sudo"
  fi
  rm -f "$pwfile"
  if [[ "$rc" != "0" ]]; then
    [[ -z "$DB_REASON" ]] && DB_REASON="setup-failed"
    return 0
  fi
  save_pgpass "$DB_OWNER" "$pw"
  if PGUSER="$DB_OWNER" pg_psql -d spec2ship -tAc 'SELECT 1' >/dev/null 2>&1; then
    DB_ENGINE="postgresql"
    ok "Spec2Ship usará PostgreSQL (base spec2ship, usuario «${DB_OWNER}»)."
  else
    DB_REASON="setup-failed"
  fi
}

show_database_summary() {
  printf '\n'
  if [[ "$DB_ENGINE" == "postgresql" ]]; then
    ok "Base de datos: PostgreSQL 16 (spec2ship). Si había datos en SQLite, se copian al arrancar."
    return 0
  fi
  local why=""
  case "$DB_REASON" in
    no-bin)       why="no se encuentra PostgreSQL" ;;
    skipped)      why="elegiste seguir con SQLite" ;;
    sudo)         why="hacen falta permisos de administrador (sudo) y no se pudieron pedir" ;;
    no-script)    why="falta scripts/postgres_admin.sh" ;;
    setup-failed) why="no se pudo preparar PostgreSQL (revisa $LOGS_DIR/install-postgresql-setup.log)" ;;
    *)            return 0 ;;
  esac
  warn "Base de datos: SQLite, porque $why."
  say "    Para pasar a PostgreSQL más tarde: $APP/install.sh --configure-postgres, o en el panel: Ajustes › Sistema › Base de datos."
}

# ============================================================================
# Flujo principal
# ============================================================================

# Pruebas: «S2S_INSTALL_LIB=1 source install.sh» carga solo las funciones
if [[ "${S2S_INSTALL_LIB:-0}" == "1" ]]; then
  return 0 2>/dev/null || exit 0
fi

s2s_banner
export ORCH_BANNER_SHOWN=1  # start.sh no la repite al arrancar desde el instalador
say "🛰  Instalando Spec2Ship Project Assistant en $ORCH_ROOT ($OS_NAME)"
[[ "$WHAT_IF" == "1" ]] && printf '  %sModo simulación (--what-if): sin cambios en disco%s\n' "$C_DIM" "$C_NC"

# --- Modo --configure-postgres: solo PostgreSQL (repara una instalación a medias) ---
if [[ "$CONFIGURE_POSTGRES" == "1" ]]; then
  LOGS_DIR="$ORCH_ROOT/logs"
  setup_postgres
  show_database_summary
  if [[ "$DB_ENGINE" == "postgresql" ]]; then
    say "  Reinicia Spec2Ship para usarla: $ORCH_ROOT/stop.sh y $ORCH_ROOT/start.sh"
    exit 0
  fi
  exit 1
fi

# --- Paso 1: Escaneo inicial de requisitos (CA-01) --------------------------
scan_requirements
load_state

if [[ "$RESUME" == "1" ]]; then
  section "Reanudando instalación (--resume)"
  STATE_WSL_PENDING=false
  STATE_RESUME_AFTER=false
  save_state
  ok "Estado de reanudación limpiado. Continuando con la instalación…"
fi

show_scan_report

# --- Paso 2: Resolución interactiva y educativa de dependencias (CA-02) -----
section "Resolución interactiva de dependencias (CA-02)"

# S2S-119: primero se pregunta por todo lo que falta y después se instala en cola con progreso
QUEUE=()

# 2.1 Git (obligatorio)
SEL_GIT=true
if [[ "$GIT_STATUS" != "ok" ]]; then
  show_tool_education git "$([[ "$GIT_STATUS" == "outdated" ]] && printf 'versión %s desactualizada' "$GIT_VER" || printf 'no instalado')"
  if [[ "$GIT_STATUS" == "outdated" ]]; then
    printf '  %sGit %s no puede descargar Spec2Ship: hace falta %s o superior (repositorio SHA-256).%s\n' "$C_YELLOW" "${GIT_VER}" "${MIN_GIT}" "$C_NC"
    if [[ "$(detect_pkg_manager)" == "apt" && "$(os_release_field ID)" == "ubuntu" ]]; then
      say "  Si el Git de Ubuntu no llega a ${MIN_GIT}, se añadirá el PPA oficial de Git (ppa:git-core/ppa)."
    fi
  fi
  if can_ask && [[ "$WHAT_IF" == "0" ]] && prompt_yes_no "¿Deseas instalar/actualizar Git ahora?" "S"; then
    QUEUE+=(git)
  fi
fi

# 2.2 Node.js 18+ y npm (obligatorio)
SEL_NODE=true
if [[ "$NODE_STATUS" != "ok" ]]; then
  show_tool_education node "$([[ "$NODE_STATUS" == "outdated" ]] && printf 'versión %s desactualizada' "$NODE_VER" || printf 'no instalado o sin npm')"
  if can_ask && [[ "$WHAT_IF" == "0" ]] && prompt_yes_no "¿Deseas instalar/actualizar Node.js 18+ y npm ahora?" "S"; then
    QUEUE+=(node)
  fi
fi

# 2.3 Python 3.11+ con venv (obligatorio)
SEL_PYTHON=true
if [[ "$PY_STATUS" != "ok" ]]; then
  show_tool_education python "$([[ "$PY_STATUS" == "outdated" ]] && printf 'versión %s desactualizada' "$PY_VER" || printf 'no instalado o sin módulo venv')"
  if can_ask && [[ "$WHAT_IF" == "0" ]] && prompt_yes_no "¿Deseas instalar/actualizar Python 3.11+ ahora?" "S"; then
    QUEUE+=(python)
  fi
fi

# 2.4 PostgreSQL 16 (opcional / recomendado)
if [[ "$PG_STATUS" == "ok" ]]; then
  SEL_POSTGRES=true
  INS_POSTGRES=true
else
  show_tool_education postgresql "$([[ "$PG_STATUS" == "outdated" ]] && printf 'versión %s anterior a 16' "$PG_VER" || printf 'opcional recomendado para multi-agente')"
  # S2S-125: si el sistema no trae la 16, se dice qué repositorio oficial se añadirá (solo si se acepta)
  PG_PM="$(detect_pkg_manager)"
  if [[ "$WHAT_IF" == "0" ]] && pg_needs_pgdg "$PG_PM"; then
    PG_REPO_MAJOR="$(pg_repo_major "$PG_PM")"
    if [[ -n "$PG_REPO_MAJOR" ]]; then PG_REPO_MSG="trae PostgreSQL $PG_REPO_MAJOR"; else PG_REPO_MSG="no trae PostgreSQL"; fi
    say "  El repositorio de tu sistema ${PG_REPO_MSG}: se añadirá el repositorio oficial de postgresql.org para instalar la 16. El PostgreSQL que ya tengas no se toca."
  fi
  # Por defecto «Sí», como en Windows. Sin nadie a quien preguntar (CI, sin terminal) no se instala salvo ORCH_ASSUME_YES
  if { can_ask || [[ "$WHAT_IF" == "1" ]]; } && prompt_yes_no "¿Deseas instalar/actualizar PostgreSQL 16 ahora?" "S"; then
    SEL_POSTGRES=true
    [[ "$WHAT_IF" == "0" ]] && QUEUE+=(postgresql)
  else
    SEL_POSTGRES=false
  fi
fi

install_queue ${QUEUE[@]+"${QUEUE[@]}"}
scan_requirements

if [[ "$GIT_STATUS" == "outdated" ]]; then
  fail "$(git_requirement_message)"
elif [[ "$GIT_STATUS" != "ok" ]]; then
  fail "Falta git. Instálalo desde https://git-scm.com"
fi
INS_GIT=true

if [[ "$NODE_STATUS" != "ok" ]]; then
  if [[ "$NODE_STATUS" == "outdated" ]]; then
    fail "Hace falta Node.js 18 o superior (tienes v$NODE_VER). Instálalo desde https://nodejs.org"
  elif [[ "$NODE_STATUS" == "incomplete" ]]; then
    fail "Falta npm. Viene con Node.js (https://nodejs.org)"
  else
    fail "Falta node. Instala Node.js 18 o superior (https://nodejs.org)"
  fi
fi
INS_NODE=true

if [[ "$PY_STATUS" != "ok" ]]; then
  if [[ "$PY_STATUS" == "incomplete" ]]; then
    fail "Falta el módulo venv de Python (en Debian/Ubuntu: sudo apt install python3-venv)."
  else
    local_hint="https://www.python.org/downloads/ o el gestor de paquetes de tu sistema"
    [[ "$OS_NAME" == "Darwin" ]] && local_hint="brew install python, o https://www.python.org/downloads/"
    fail "Hace falta Python 3.11 o superior${PY_VER:+ (tienes $PY_VER)}. Instálalo: $local_hint."
  fi
fi
INS_PYTHON=true

if [[ "$SEL_POSTGRES" == "true" ]]; then
  if [[ "$PG_STATUS" == "ok" || "$WHAT_IF" == "1" ]]; then
    INS_POSTGRES=true
  elif [[ "$PG_STATUS" == "outdated" ]]; then
    warn "El sistema instaló PostgreSQL $PG_VER; Spec2Ship necesita la 16. Repositorio oficial: https://www.postgresql.org/download/"
  fi
fi

save_state

# --- Paso 3: Descarga o actualización del código ----------------------------
section "Código fuente y dependencias de Spec2Ship"
if [[ "$WHAT_IF" == "1" ]]; then
  printf '  %s[WHATIF] Clonaría/actualizaría %s (%s) en %s%s\n' "$C_DIM" "$ORCH_REPO" "$BRANCH" "$APP" "$C_NC"
else
  mkdir -p "$ORCH_ROOT"
  if [[ -d "$APP/.git" ]]; then
    say "→ Actualizando el código existente…"
    git -C "$APP" fetch --quiet origin "$BRANCH"
    git -C "$APP" checkout --quiet "$BRANCH"
    git -C "$APP" pull --ff-only --quiet
  elif [[ -e "$APP" ]]; then
    fail "$APP existe y no es un repositorio git; muévelo o bórralo antes de instalar."
  else
    say "→ Descargando el código…"
    git clone --quiet --branch "$BRANCH" "$ORCH_REPO" "$APP"
  fi
fi

# --- Paso 4: Backend Python y compilación del panel web ---------------------
# S2S-119: cada paso con progreso y su registro en logs/install-<paso>.log (antes, minutos sin mostrar nada)
LOGS_DIR="$ORCH_ROOT/logs"
long_step() {
  local label="$1" expected="$2" hint="$3" name="$4"
  shift 4
  if [[ "$WHAT_IF" == "1" ]]; then step "$@"; return 0; fi
  run_with_progress "$label" "$expected" "$hint" "$LOGS_DIR/install-$name.log" "$@" \
    || fail "Falló: $label. Salida completa en $LOGS_DIR/install-$name.log"
}

say "→ Preparando el backend (Python)…"
if [[ "$WHAT_IF" == "1" || ! -x "$APP/backend/.venv/bin/python" ]]; then
  long_step "Entorno de Python" 15 "unos segundos" venv "$PY_CMD" -m venv "$APP/backend/.venv"
fi
long_step "Actualizando pip" 20 "menos de 1 min" pip "$APP/backend/.venv/bin/pip" install --upgrade pip
long_step "Dependencias del backend" 90 "1-3 min" backend "$APP/backend/.venv/bin/pip" install -r "$APP/backend/requirements.txt"

say "→ Compilando el panel web…"
long_step "Dependencias del panel" 60 "1-2 min" npm-ci npm --prefix "$APP/frontend" ci --no-audit --no-fund
long_step "Compilando el panel" 40 "menos de 1 min" npm-build npm --prefix "$APP/frontend" run build

# --- Paso 4b: PostgreSQL listo para Spec2Ship (S2S-119) -----------------------
if [[ "$SEL_POSTGRES" == "true" && "$INS_POSTGRES" == "true" ]]; then
  setup_postgres
fi

# --- Paso 5: Lanzadores CLI, puerto, PATH global (CA-03) y lanzador visual (CA-05) ---
create_cli_launchers

if [[ -n "${ORCH_PORT:-}" && "$WHAT_IF" == "0" ]]; then
  "$APP/backend/.venv/bin/python" - "$ORCH_ROOT/config.json" "$ORCH_PORT" <<'PY'
import json, os, sys
path, port = sys.argv[1], int(sys.argv[2])
try:
    cfg = json.load(open(path, encoding="utf-8"))
except (OSError, ValueError):
    cfg = {}
cfg["port"] = port
with open(path, "w", encoding="utf-8") as fh:
    json.dump(cfg, fh, indent=2, ensure_ascii=False)
os.chmod(path, 0o600)
PY
  ok "Puerto $ORCH_PORT guardado en $ORCH_ROOT/config.json"
fi

register_org_in_path
create_visual_launcher
save_state

VER_STR=""
[[ -f "$APP/VERSION" ]] && VER_STR="$(cat "$APP/VERSION" 2>/dev/null || true)"
printf '\n'
ok "Spec2Ship Project Assistant ${VER_STR} instalado"
say "  Código: $APP"
say "  Datos:  $ORCH_ROOT"
show_database_summary

# --- Paso 6: Arranque inicial -----------------------------------------------
if [[ "$START" == "1" && "$WHAT_IF" == "0" ]]; then
  ORCH_ROOT="$ORCH_ROOT" "$APP/start.sh"
  source "$APP/bin/_env.sh"
  url="$ORCH_API/"
  open_url "$url"
  say "→ Panel: $url (el asistente de primer uso te guiará)"
fi
