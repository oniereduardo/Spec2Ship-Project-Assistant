"""Sesión del panel: una credencial que solo tiene el humano.

El token Bearer de config.json lo pueden leer los agentes (es como se autentican), así que no sirve para distinguir
al usuario de un agente. Para confirmar acciones externas o de repositorio, el navegador se empareja una vez:

1. El panel pide un código (`start`). El backend genera 6 dígitos de un solo uso (2 min, 5 intentos) y los muestra
   en un diálogo nativo del sistema o, sin escritorio, en la terminal interactiva donde corre el backend. El código no
   pasa por argumentos de proceso (se ve con `ps`), logs, la base de datos ni ninguna respuesta HTTP.
2. El usuario lo escribe en el panel (`complete`) y recibe una cookie HttpOnly + SameSite=Strict. En disco solo se
   guarda el hash de la sesión (`panel_sessions.json`, 0600).

Límite: un agente que controle el navegador o la pantalla podría completar el emparejamiento.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import secrets
import shutil
import subprocess
import threading
import time
from typing import Optional

from .config import ORCH_ROOT

COOKIE = "s2s_panel"
SESSION_DAYS = 30
CODE_TTL = 120
MAX_ATTEMPTS = 5
START_COOLDOWN = 5
STORE = ORCH_ROOT / "panel_sessions.json"

_lock = threading.Lock()
_pending: dict = {}  # {"code", "expires", "attempts"}; solo en memoria
_last_start = 0.0


class PairingError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _load() -> dict[str, float]:
    try:
        data = json.loads(STORE.read_text(encoding="utf-8"))
        return {h: float(exp) for h, exp in data.get("sessions", {}).items()}
    except (OSError, ValueError, AttributeError):
        return {}


def _save(sessions: dict[str, float]) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"sessions": sessions}, f)
    os.replace(tmp, STORE)


def _alive() -> dict[str, float]:
    now = time.time()
    return {h: exp for h, exp in _load().items() if exp > now}


def active_count() -> int:
    return len(_alive())


def valid(token: Optional[str]) -> bool:
    if not token:
        return False
    exp = _alive().get(_hash(token))
    return bool(exp)


# ───────────────────────── entrega del código ─────────────────────────

def _message(code: str) -> str:
    return (f"Código para emparejar el panel de Spec2Ship: {code}\n\n"
            "Escríbelo en el navegador. Caduca en 2 minutos. Si no lo has pedido tú, ignóralo.")


def _popen_stdin(argv: list[str], text: str, **kw) -> bool:
    try:
        p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
        p.stdin.write(text.encode("utf-8"))
        p.stdin.close()
        return True
    except OSError:
        return False


# MessageBox: OK, icono de información, encima de todo y al frente (no detrás del navegador)
_MB_FLAGS = 0x0 | 0x40 | 0x10000 | 0x40000
# Una ventana que alguien ve sigue abierta pasado este tiempo. Si vuelve antes, nadie la vio: no se pudo crear (0) o
# Windows la dio por aceptada sin mostrarla (1), como en una sesión sin escritorio visible (CI, servicio).
_MB_FAILED_WAIT = 0.5


def _user32():
    import ctypes
    return ctypes.WinDLL("user32", use_last_error=True)


def _interactive_station(user32) -> bool:
    """¿La sesión del backend tiene un escritorio visible? (estación de ventanas con WSF_VISIBLE). Si no se sabe, sí."""
    import ctypes
    from ctypes import wintypes

    class _Flags(ctypes.Structure):
        _fields_ = [("fInherit", wintypes.BOOL), ("fReserved", wintypes.BOOL), ("dwFlags", wintypes.DWORD)]

    try:
        station = user32.GetProcessWindowStation()
        flags, needed = _Flags(), wintypes.DWORD()
        if not station or not user32.GetUserObjectInformationW(station, 1, ctypes.byref(flags), ctypes.sizeof(flags),
                                                               ctypes.byref(needed)):  # 1 = UOI_FLAGS
            return True
        return bool(flags.dwFlags & 0x1)  # WSF_VISIBLE
    except Exception:
        return True


def _windows_box(msg: str) -> bool:
    """S2S-129: la ventana la abre el propio backend (user32), sin otro proceso: el código nunca va en argv, los acentos
    llegan bien y queda encima del navegador. Antes era `powershell -Command -`, que fallaba en silencio."""
    try:
        user32 = _user32()
    except (OSError, AttributeError, ImportError):
        return False
    if not _interactive_station(user32):
        return False
    title = "Spec2Ship Project Assistant"
    result: list[int] = []

    def show() -> None:
        try:
            box = getattr(user32, "MessageBoxTimeoutW", None)
            if box is not None:  # no documentada pero presente desde XP: se cierra sola cuando caduca el código
                result.append(int(box(None, msg, title, _MB_FLAGS, 0, CODE_TTL * 1000)))
            else:
                result.append(int(user32.MessageBoxW(None, msg, title, _MB_FLAGS)))
        except Exception:
            result.append(0)

    t = threading.Thread(target=show, name="s2s-pair-dialog", daemon=True)
    t.start()
    t.join(_MB_FAILED_WAIT)
    return t.is_alive()  # sigue abierta: alguien la está viendo


def _dialog(code: str) -> bool:
    """Diálogo nativo sin poner el código en argv (lo leería `ps`): el texto entra por stdin."""
    msg = _message(code)
    system = platform.system()
    if system == "Darwin" and shutil.which("osascript"):
        script = ("display dialog " + json.dumps(msg, ensure_ascii=False) + ' with title "Spec2Ship Project Assistant" buttons {"OK"} '
                  'default button 1 with icon note giving up after ' + str(CODE_TTL))
        return _popen_stdin(["osascript", "-"], script)
    if system == "Windows":
        return _windows_box(msg)
    if (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) and shutil.which("zenity"):
        return _popen_stdin(["zenity", "--text-info", "--title=Spec2Ship Project Assistant", f"--timeout={CODE_TTL}"], msg)
    return False


def _tty(code: str) -> bool:
    if platform.system() == "Windows":
        return False
    try:
        with open("/dev/tty", "w", encoding="utf-8") as t:
            t.write("\n" + _message(code) + "\n")
        return True
    except OSError:
        return False


def _deliver(code: str) -> Optional[str]:
    if _dialog(code):
        return "dialog"
    if _tty(code):
        return "terminal"
    return None


# ───────────────────────── emparejamiento ─────────────────────────

def start() -> dict:
    global _last_start
    with _lock:
        now = time.time()
        if now - _last_start < START_COOLDOWN:
            raise PairingError(429, "Espera unos segundos antes de pedir otro código")
        code = f"{secrets.randbelow(10 ** 6):06d}"
        how = _deliver(code)
        if not how:
            _pending.clear()
            raise PairingError(503, "No hay forma de mostrarte el código: sin escritorio ni terminal interactiva. "
                                    "Arranca Spec2Ship desde una terminal (./start.sh) y vuelve a intentarlo")
        _last_start = now
        _pending.clear()
        _pending.update({"code": code, "expires": now + CODE_TTL, "attempts": 0})
        return {"delivered": how, "expires_in": CODE_TTL}


def complete(code: str) -> str:
    """Devuelve el token de sesión (va solo en la cookie)."""
    with _lock:
        if not _pending or time.time() > _pending["expires"]:
            _pending.clear()
            raise PairingError(410, "El código ha caducado o no se ha pedido; pide otro")
        _pending["attempts"] += 1
        if not secrets.compare_digest(str(code or "").strip(), _pending["code"]):
            left = MAX_ATTEMPTS - _pending["attempts"]
            if left <= 0:
                _pending.clear()
                raise PairingError(403, "Demasiados intentos; pide otro código")
            raise PairingError(403, f"Código incorrecto; quedan {left} intentos")
        _pending.clear()
        token = secrets.token_urlsafe(32)
        sessions = _alive()
        sessions[_hash(token)] = time.time() + SESSION_DAYS * 86400
        _save(sessions)
        return token


def end(token: Optional[str]) -> None:
    if not token:
        return
    with _lock:
        sessions = _alive()
        sessions.pop(_hash(token), None)
        _save(sessions)


def revoke_all() -> int:
    with _lock:
        n = active_count()
        _save({})
        return n
