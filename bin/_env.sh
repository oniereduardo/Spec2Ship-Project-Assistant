# Variables comunes de los scripts de Spec2Ship Project Assistant (se carga con «source»).
#   ORCH_ROOT  carpeta de datos (por defecto ~/.ai-orchestrator)
#   ORCH_PORT  puerto del backend: variable de entorno, «port» en $ORCH_ROOT/config.json o 8000
#   ORCH_PG_PORT  puerto de PostgreSQL: variable de entorno, «pg_port» en config.json o 5432
export ORCH_ROOT="${ORCH_ROOT:-$HOME/.ai-orchestrator}"
if [[ -z "${ORCH_PORT:-}" ]]; then
  ORCH_PORT="$(python3 - "$ORCH_ROOT/config.json" <<'PY' 2>/dev/null || echo 8000
import json, sys
try:
    print(int(json.load(open(sys.argv[1], encoding="utf-8")).get("port") or 8000))
except Exception:
    print(8000)
PY
)"
fi
export ORCH_PORT
# S2S-123: puerto del PostgreSQL de Spec2Ship: variable de entorno, «pg_port» en config.json o 5432 (otro puerto
# cuando el 5432 lo ocupa otro PostgreSQL). El backend y `python -m app.db.migration auto` lo leen de aquí.
if [[ -z "${ORCH_PG_PORT:-}" ]]; then
  ORCH_PG_PORT="$(python3 - "$ORCH_ROOT/config.json" <<'PY' 2>/dev/null || echo 5432
import json, sys
try:
    print(int(json.load(open(sys.argv[1], encoding="utf-8")).get("pg_port") or 5432))
except Exception:
    print(5432)
PY
)"
fi
export ORCH_PG_PORT
ORCH_API="${ORCH_API:-http://127.0.0.1:$ORCH_PORT}"

# ¿Hay algo escuchando en el puerto? (sin lsof, que no siempre está instalado en Linux)
port_in_use() {
  python3 -c 'import socket,sys; s=socket.socket(); s.settimeout(0.5); sys.exit(0 if s.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)' "$1"
}

# PIDs que escuchan en un puerto (lsof o fuser, según lo que haya).
port_pids() {
  if command -v lsof >/dev/null 2>&1; then lsof -tiTCP:"$1" -sTCP:LISTEN 2>/dev/null || true
  elif command -v fuser >/dev/null 2>&1; then fuser "$1/tcp" 2>/dev/null | tr -s ' ' '\n' | grep -E '^[0-9]+$' || true
  fi
}

open_url() {
  if command -v open >/dev/null 2>&1; then open "$1"
  elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$1" >/dev/null 2>&1 &
  else echo "  (abre $1 en el navegador)"; fi
}
