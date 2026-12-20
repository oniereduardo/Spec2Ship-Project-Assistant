"""S2S-134: ruta propia de una red elegida en «red concreta» cuando una VPN de túnel completo se lleva todo el tráfico.

En macOS, un socket atado a en0 (`IP_BOUND_IF`) no tiene camino fuera de la subred de en0 si la VPN instala `0/1` y
`128.0/1` por su túnel. Una ruta `route -ifscope en0 default <puerta de enlace>` lo resuelve y solo la usan los
sockets atados a en0. La mantiene un servicio de sistema (`scripts/egress-routes/`), instalado una vez con el diálogo
de administrador:

- `ALLOWED` (archivo de root): interfaces que el usuario permitió con su contraseña.
- `ORCH_ROOT/egress-interfaces` (lo escribe Spec2Ship): interfaces que usan ahora sus conexiones. El servicio solo
  mantiene la ruta de las que están en las dos listas; sin ninguna en uso, se desinstala solo.

En Linux (`SO_BINDTODEVICE`) el kernel ya busca solo rutas de esa interfaz y en Windows el socket va atado a la IP de
la interfaz: no hace falta servicio (si aun así no hay camino, el mensaje lo explica).
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from app.core.config import APP_ROOT, ORCH_ROOT
from app.modules.integrations import egress_store as es
from app.modules.integrations import git_connections as gc

SERVICE_DIR = Path("/Library/Application Support/Spec2Ship")
SCRIPTS = APP_ROOT / "scripts" / "egress-routes"
IFACE_RE = re.compile(r"^[a-z][a-z0-9]{0,15}$")
ADMIN_TIMEOUT = 300   # lo que el usuario tarda en escribir su contraseña


def supported() -> bool:
    return sys.platform == "darwin"


def wanted_file() -> Path:
    return ORCH_ROOT / "egress-interfaces"


def wanted_interfaces() -> list[str]:
    """Interfaces por las que salen ahora las conexiones (Git y API Managers): «red concreta» o proxy por una red."""
    out: set[str] = set()
    for c in gc.all_connections():
        r = gc.egress(c["id"])
        iface = r.get("interface") if r["mode"] == "interface" else (r.get("proxy") or {}).get("via_interface")
        if iface and IFACE_RE.match(iface):
            out.add(iface)
    for iface in es.apim_wanted_interfaces():
        if IFACE_RE.match(iface):
            out.add(iface)
    return sorted(out)


def sync_wanted() -> None:
    """Escribe la lista que lee el servicio. Se llama al cambiar una ruta, al borrar una conexión y al arrancar."""
    if not supported():
        return
    data = "".join(f"{i}\n" for i in wanted_interfaces())
    path = wanted_file()
    try:
        if path.exists() and path.read_text(encoding="utf-8") == data:
            return
        tmp = path.with_suffix(".tmp")
        tmp.write_text(data, encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def _read_kv(path: Path) -> dict[str, str]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    return {k: v for k, _, v in (ln.partition("=") for ln in lines) if k}


def status() -> dict[str, Any]:
    conf = _read_kv(SERVICE_DIR / "egress-routes.conf")
    active: dict[str, str] = {}
    try:
        for line in (SERVICE_DIR / "egress-routes.state").read_text(encoding="utf-8").splitlines():
            iface, _, gw = line.partition(" ")
            if iface and gw:
                active[iface] = gw
    except OSError:
        pass
    return {"supported": supported(), "installed": bool(conf), "allowed": conf.get("ALLOWED", "").split(),
            "active": active, "wanted": wanted_interfaces() if supported() else []}


def _admin(args: list[str], prompt: str) -> str:
    """Ejecuta un script como root con el diálogo de administrador de macOS. ValueError si se cancela o falla."""
    script = ('on run argv\n'
              'set cmd to "/bin/bash"\n'
              'repeat with a in argv\nset cmd to cmd & " " & quoted form of (a as text)\nend repeat\n'
              f'do shell script cmd with prompt "{prompt}" with administrator privileges\n'
              'end run')
    try:
        r = subprocess.run(["osascript", "-e", script, *args], capture_output=True, text=True,
                           timeout=ADMIN_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise ValueError("No se concedió el permiso de administrador a tiempo") from None
    except OSError as e:
        raise ValueError(f"No se pudo pedir el permiso de administrador: {e}") from None
    if r.returncode != 0:
        if "-128" in r.stderr:
            raise ValueError("Se canceló el permiso de administrador: no se cambió nada")
        raise ValueError(f"No se pudo preparar la ruta propia: {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout


def allow(iface: str) -> dict[str, Any]:
    """Permite (una vez, con la contraseña de administrador) que las conexiones salgan por `iface` aunque haya una VPN.
    Instala el servicio o añade la interfaz a su lista."""
    if not supported():
        raise ValueError("La ruta propia por red solo hace falta y solo existe en macOS")
    from app.modules.integrations import net_interfaces as ni

    if not IFACE_RE.match(iface) or iface not in {i.id for i in ni.list_interfaces()}:
        raise ValueError(f"La red «{iface}» no está en este equipo")
    current = status()
    allowed = sorted(set(current["allowed"]) | {iface})
    sync_wanted()
    _admin([str(SCRIPTS / "install.sh"), str(SCRIPTS), str(ORCH_ROOT), " ".join(allowed)],
           f"Spec2Ship necesita permiso para que sus conexiones salgan por {iface} aunque haya una VPN activa.")
    return status()


def remove() -> dict[str, Any]:
    """Quita el servicio y las rutas que añadió."""
    if not supported() or not status()["installed"]:
        return status()
    _admin([str(SCRIPTS / "install.sh"), str(SCRIPTS), str(ORCH_ROOT), ""],
           "Spec2Ship va a quitar su ruta propia por red.")
    return status()
