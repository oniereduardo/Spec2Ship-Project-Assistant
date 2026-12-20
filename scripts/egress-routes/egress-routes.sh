#!/bin/bash
# Spec2Ship (S2S-134) · servicio de sistema de macOS: ruta por defecto propia de cada red elegida en «red concreta».
#
# Con una VPN de túnel completo (0/1 y 128.0/1 por utun), un socket atado a en0 no tiene camino fuera de la subred de
# en0. Una ruta «route -ifscope en0 default <puerta de enlace>» solo la usan los sockets atados a en0 (los de
# Spec2Ship): la VPN y el resto de programas siguen igual.
#
# Mantiene esa ruta para las interfaces que el usuario permitió con su contraseña de administrador (ALLOWED, en un
# archivo de root) y que Spec2Ship usa ahora (su archivo egress-interfaces). Se ejecuta al cambiar la red y cada 30 s.
# Quita solo las rutas que añadió él. Sin ninguna interfaz en uso, o si Spec2Ship se desinstaló, se desinstala solo.
set -u
PATH="${S2S_ROUTES_PATH:-/usr/bin:/bin:/usr/sbin:/sbin}"   # S2S_ROUTES_*: solo pruebas (launchd no los pone)
DIR="${S2S_ROUTES_DIR:-/Library/Application Support/Spec2Ship}"
PLIST="${S2S_ROUTES_PLIST:-/Library/LaunchDaemons/com.spec2ship.egress-routes.plist}"
LABEL=com.spec2ship.egress-routes
CONF="$DIR/egress-routes.conf"
STATE="$DIR/egress-routes.state"
IFACE_RE='^[a-z][a-z0-9]{0,15}$'
IP_RE='^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$'

[[ -f "$CONF" ]] || exit 0
ORCH_ROOT="$(sed -n 's/^ORCH_ROOT=//p' "$CONF" | head -1)"
ALLOWED=" $(sed -n 's/^ALLOWED=//p' "$CONF" | head -1) "
WANTED_FILE="$ORCH_ROOT/egress-interfaces"

wanted=""
if [[ -n "$ORCH_ROOT" && -f "$WANTED_FILE" ]]; then
  while read -r i; do
    [[ "$i" =~ $IFACE_RE ]] || continue
    [[ "$ALLOWED" == *" $i "* ]] && wanted="$wanted $i"
  done < "$WANTED_FILE"
fi

# Ruta con ámbito de la interfaz que ya existe (flag I en netstat), su puerta de enlace
scoped_gw() { netstat -rn -f inet | awk -v i="$1" '$1=="default" && $4==i && $3 ~ /I/ {print $2; exit}'; }

# 1. Quitar lo que añadió este servicio y ya no se quiere (o cuya puerta de enlace cambió)
if [[ -f "$STATE" ]]; then
  while read -r i gw; do
    [[ "$i" =~ $IFACE_RE && "$gw" =~ $IP_RE ]] || continue
    if [[ " $wanted " == *" $i "* && "$(ipconfig getoption "$i" router 2>/dev/null)" == "$gw" ]]; then
      continue
    fi
    [[ "$(scoped_gw "$i")" == "$gw" ]] && route -n delete -ifscope "$i" default "$gw" >/dev/null 2>&1
  done < "$STATE"
fi

# 2. Añadir la de cada interfaz en uso con su puerta de enlace actual
state=""
for i in $wanted; do
  gw="$(ipconfig getoption "$i" router 2>/dev/null)"
  [[ "$gw" =~ $IP_RE ]] || continue
  cur="$(scoped_gw "$i")"
  if [[ -z "$cur" ]]; then
    route -n add -ifscope "$i" default "$gw" >/dev/null 2>&1 || continue
    state="$state$i $gw"$'\n'
  elif [[ "$cur" == "$gw" ]]; then
    grep -qx "$i $gw" "$STATE" 2>/dev/null && state="$state$i $gw"$'\n'   # solo si la añadió este servicio
  fi
done
printf '%s' "$state" > "$STATE"

# 3. Sin interfaces en uso (Spec2Ship ya no tiene ninguna «red concreta») o sin Spec2Ship: se desinstala
if [[ -z "$wanted" && -z "$state" ]]; then
  gone=0
  if [[ -z "$ORCH_ROOT" || ! -d "$ORCH_ROOT" ]]; then
    gone=1
  elif [[ -f "$WANTED_FILE" ]] && ! grep -Eq "$IFACE_RE" "$WANTED_FILE"; then
    gone=1
  fi
  if [[ "$gone" == 1 ]]; then
    rm -f "$CONF" "$STATE" "$PLIST" "$DIR/egress-routes.sh"
    rmdir "$DIR" 2>/dev/null
    [[ -z "${S2S_ROUTES_DIR:-}" ]] && launchctl bootout "system/$LABEL" >/dev/null 2>&1
  fi
fi
exit 0
