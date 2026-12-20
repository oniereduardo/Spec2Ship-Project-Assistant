#!/bin/bash
# Spec2Ship (S2S-134): instala o actualiza el servicio de rutas propias (como root, desde el diálogo de administrador).
#   install.sh <carpeta con estos archivos> <ORCH_ROOT> "<interfaces permitidas separadas por espacios>"
#   install.sh <carpeta> <ORCH_ROOT> ""   quita las rutas que añadió y el servicio
set -euo pipefail
SRC="$1"; ORCH_ROOT="$2"; IFACES="$3"
DIR="/Library/Application Support/Spec2Ship"
PLIST=/Library/LaunchDaemons/com.spec2ship.egress-routes.plist
LABEL=com.spec2ship.egress-routes
for i in $IFACES; do [[ "$i" =~ ^[a-z][a-z0-9]{0,15}$ ]] || { echo "interfaz no válida: $i" >&2; exit 2; }; done
[[ "$ORCH_ROOT" == /* && -d "$ORCH_ROOT" && "$ORCH_ROOT" != *$'\n'* ]] || { echo "ORCH_ROOT no válido" >&2; exit 2; }
if [[ -z "${IFACES// /}" ]]; then   # lista vacía: quitar las rutas que añadió el servicio y el propio servicio
  if [[ -f "$DIR/egress-routes.conf" ]]; then
    printf 'ORCH_ROOT=%s\nALLOWED=\n' "$ORCH_ROOT" > "$DIR/egress-routes.conf"
    /bin/bash "$DIR/egress-routes.sh" || true
  fi
  launchctl bootout "system/$LABEL" >/dev/null 2>&1 || true
  rm -f "$PLIST" "$DIR/egress-routes.sh" "$DIR/egress-routes.conf" "$DIR/egress-routes.state"
  rmdir "$DIR" 2>/dev/null || true
  echo ok
  exit 0
fi
install -d -m 755 -o root -g wheel "$DIR"
install -m 755 -o root -g wheel "$SRC/egress-routes.sh" "$DIR/egress-routes.sh"
printf 'ORCH_ROOT=%s\nALLOWED=%s\n' "$ORCH_ROOT" "$IFACES" > "$DIR/egress-routes.conf"
chown root:wheel "$DIR/egress-routes.conf"; chmod 644 "$DIR/egress-routes.conf"
install -m 644 -o root -g wheel "$SRC/com.spec2ship.egress-routes.plist" "$PLIST"
launchctl bootout "system/$LABEL" >/dev/null 2>&1 || true
launchctl bootstrap system "$PLIST"
/bin/bash "$DIR/egress-routes.sh"     # aplica ya, sin esperar a launchd
echo ok
