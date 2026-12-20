"""Emparejamiento del panel (#728): la confirmación de acciones exige una cookie que solo obtiene quien ve el código
en su pantalla; el token Bearer (que tienen los agentes) no basta y deja de entregarse por un GET abierto."""
import io
import os
import sys
import time

import pytest

from app.core import panel_session as ps


@pytest.fixture()
def codes(monkeypatch, client):
    seen = []
    monkeypatch.setattr(ps, "_deliver", lambda code: seen.append(code) or "dialog")
    monkeypatch.setattr(ps, "START_COOLDOWN", 0)
    yield seen
    client.cookies.clear()
    ps.revoke_all()
    ps._pending.clear()


def test_pairing_flow_attempts_and_expiry(client, codes):
    no_token = {"Authorization": ""}
    r = client.post("/api/panel/pair/start", headers=no_token)  # un navegador nuevo no tiene la clave
    assert r.status_code == 200 and r.json()["delivered"] == "dialog" and codes[-1] not in r.text
    for left in (4, 3, 2, 1):
        r = client.post("/api/panel/pair/complete", json={"code": "x"}, headers=no_token)
        assert r.status_code == 403 and f"quedan {left}" in r.json()["detail"]
    assert "Demasiados" in client.post("/api/panel/pair/complete", json={"code": "x"}).json()["detail"]
    assert client.post("/api/panel/pair/complete", json={"code": codes[-1]}).status_code == 410  # quemado

    client.post("/api/panel/pair/start")
    ps._pending["expires"] = 0
    assert client.post("/api/panel/pair/complete", json={"code": codes[-1]}).status_code == 410

    client.post("/api/panel/pair/start")
    r = client.post("/api/panel/pair/complete", json={"code": codes[-1]})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api" in cookie
    assert codes[-1] not in (ps.STORE.read_text() + r.text)  # ni el código ni la sesión en claro
    token = r.cookies.get(ps.COOKIE)
    assert token not in ps.STORE.read_text()
    client.cookies.clear()
    assert client.post("/api/panel/pair/complete", json={"code": codes[-1]}).status_code == 410  # un solo uso


def test_cookie_replaces_the_token_and_hides_it(client, codes):
    assert "token" in client.get("/api/settings").json()  # primer arranque: sin sesiones, como antes
    client.post("/api/panel/pair/start")
    token = client.post("/api/panel/pair/complete", json={"code": codes[-1]}).cookies.get(ps.COOKIE)
    client.cookies.clear()
    paired = {"Cookie": f"{ps.COOKIE}={token}"}

    assert "token" not in client.get("/api/settings").json()  # ya no la da a cualquiera
    assert "token" in client.get("/api/settings", headers=paired).json()
    assert client.get("/api/panel/session").json() == {"paired": False, "sessions": 1, "session_days": ps.SESSION_DAYS}
    assert client.get("/api/panel/session", headers=paired).json()["paired"] is True

    # El navegador emparejado escribe sin Bearer; sin cookie ni Bearer, no.
    assert client.patch("/api/settings", json={"poll_s": 3}, headers={**paired, "Authorization": ""}).status_code == 200
    assert client.patch("/api/settings", json={"poll_s": 3}, headers={"Authorization": ""}).status_code == 401
    assert client.post("/api/panel/sessions/revoke", headers={"Authorization": ""}).status_code == 401

    assert client.post("/api/panel/sessions/revoke").json()["revoked"] == 1
    assert client.get("/api/panel/session", headers=paired).json()["paired"] is False
    assert "token" in client.get("/api/settings").json()


def test_start_is_rate_limited_and_needs_a_channel(client, monkeypatch):
    monkeypatch.setattr(ps, "_last_start", 0.0)
    monkeypatch.setattr(ps, "_deliver", lambda code: None)
    r = client.post("/api/panel/pair/start")
    assert r.status_code == 503 and "terminal" in r.json()["detail"]
    monkeypatch.setattr(ps, "_deliver", lambda code: "terminal")
    assert client.post("/api/panel/pair/start").json()["delivered"] == "terminal"
    assert client.post("/api/panel/pair/start").status_code == 429
    ps._pending.clear()


@pytest.mark.parametrize("system,env,tool", [("Darwin", {}, "osascript"),
                                             ("Linux", {"DISPLAY": ":0"}, "zenity")])
def test_the_code_never_goes_in_argv(monkeypatch, system, env, tool):
    calls = []

    class FakePopen:
        def __init__(self, argv, stdin=None, **kw):
            self.stdin = io.BytesIO()
            self.stdin.close = lambda: calls.append((argv, self.stdin.getvalue().decode()))

    monkeypatch.setattr(ps.platform, "system", lambda: system)
    monkeypatch.setattr(ps.shutil, "which", lambda name: f"/usr/bin/{name}" if name == tool else None)
    monkeypatch.setattr(ps.subprocess, "Popen", FakePopen)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert ps._dialog("482915") is True
    argv, stdin = calls[-1]
    assert argv[0] == tool and "482915" not in " ".join(argv) and "482915" in stdin
    assert "\\u00" not in stdin and "Código" in stdin  # acentos tal cual: AppleScript no entiende \\uXXXX


# ── S2S-129: Windows abre la ventana desde el propio backend (user32), sin PowerShell ──────────────────────────────

class _FakeUser32:
    """`stays`: segundos que la ventana sigue abierta (alguien la ve); 0 = vuelve al instante con `ret`."""
    def __init__(self, ret: int = 1, timeout_api: bool = True, stays: float = 0.3):
        self.calls: list[tuple] = []
        self.ret, self.stays = ret, stays
        if not timeout_api:
            self.MessageBoxTimeoutW = None

    def MessageBoxTimeoutW(self, hwnd, text, title, flags, lang, ms):  # noqa: N802 (nombre de la API de Windows)
        self.calls.append(("timeout", text, title, flags, ms))
        time.sleep(self.stays)
        return self.ret

    def MessageBoxW(self, hwnd, text, title, flags):  # noqa: N802
        self.calls.append(("plain", text, title, flags))
        time.sleep(self.stays)
        return self.ret


def _windows(monkeypatch, user32, interactive: bool = True) -> None:
    monkeypatch.setattr(ps.platform, "system", lambda: "Windows")
    monkeypatch.setattr(ps, "_user32", lambda: user32)
    monkeypatch.setattr(ps, "_interactive_station", lambda u: interactive)
    monkeypatch.setattr(ps, "_MB_FAILED_WAIT", 0.05)
    monkeypatch.setattr(ps.subprocess, "Popen", lambda *a, **k: pytest.fail("en Windows no se lanza ningún proceso"))


def test_windows_shows_a_topmost_box_with_the_code_and_no_process(monkeypatch):
    u = _FakeUser32()
    _windows(monkeypatch, u)
    assert ps._dialog("482915") is True
    kind, text, title, flags, ms = u.calls[-1]
    assert kind == "timeout" and "482915" in text and "Código" in text and title == "Spec2Ship Project Assistant"
    assert flags & 0x40000 and flags & 0x10000  # MB_TOPMOST y MB_SETFOREGROUND: encima del navegador
    assert ms == ps.CODE_TTL * 1000


def test_windows_without_the_timeout_api_uses_messageboxw(monkeypatch):
    u = _FakeUser32(timeout_api=False)
    _windows(monkeypatch, u)
    assert ps._dialog("482915") is True
    assert u.calls[-1][0] == "plain"


@pytest.mark.parametrize("user32", ["fails", "dismissed-at-once", "no-visible-desktop", "missing"])
def test_windows_box_that_cannot_open_is_reported(monkeypatch, user32):
    """Si nadie puede ver la ventana, el panel lo dice (503) en vez de pedir un código que no llegó. «dismissed-at-once»:
    lo que hizo el Windows del CI (sin escritorio visible): MessageBoxTimeoutW devolvió 1 al instante."""
    if user32 == "fails":
        _windows(monkeypatch, _FakeUser32(ret=0, stays=0))
    elif user32 == "dismissed-at-once":
        _windows(monkeypatch, _FakeUser32(ret=1, stays=0))
    elif user32 == "no-visible-desktop":
        u = _FakeUser32()
        _windows(monkeypatch, u, interactive=False)
        assert ps._dialog("482915") is False and u.calls == []  # ni lo intenta
    else:
        _windows(monkeypatch, None)
        monkeypatch.setattr(ps, "_user32", lambda: (_ for _ in ()).throw(OSError("sin user32")))
    assert ps._dialog("482915") is False
    monkeypatch.setattr(ps, "_tty", lambda code: False)
    ps._pending.clear()
    monkeypatch.setattr(ps, "_last_start", 0.0)
    with pytest.raises(ps.PairingError) as e:
        ps.start()
    assert e.value.status == 503


@pytest.mark.skipif(sys.platform != "win32" or not os.environ.get("CI"), reason="Windows real sin nadie delante (CI)")
def test_windows_real_box_stays_open_until_it_expires():
    """En Windows de verdad (CI): la ventana se crea y sigue abierta hasta caducar, que es lo que `_windows_box` toma
    como «alguien la ve». Con un solo botón, MessageBoxTimeoutW puede devolver IDOK (1) al caducar en vez de 32000:
    lo que cuenta es el tiempo que estuvo abierta."""
    u = ps._user32()
    t0 = time.monotonic()
    ret = u.MessageBoxTimeoutW(None, "Spec2Ship · prueba S2S-129", "Spec2Ship Project Assistant", ps._MB_FLAGS, 0, 1500)
    elapsed = time.monotonic() - t0
    assert elapsed >= 1.2 and ret in (1, 32000), f"ret={ret} abierta={elapsed:.2f}s escritorio visible={ps._interactive_station(u)}"
    assert elapsed > ps._MB_FAILED_WAIT
