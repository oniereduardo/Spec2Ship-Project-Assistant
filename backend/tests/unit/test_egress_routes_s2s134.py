"""S2S-134: ruta propia de la red elegida cuando una VPN de túnel completo se lleva todo el tráfico (macOS).

El servicio de sistema se prueba con `route`, `netstat`, `ipconfig` y `launchctl` falsos (S2S_ROUTES_PATH) sobre una
tabla de rutas en archivos: nunca toca la tabla real ni pide la contraseña."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from app.core.config import APP_ROOT
from app.modules.integrations import egress_routes as er, git_connections as gc
from app.modules.integrations import net_interfaces as ni

IFACES = [ni.NetInterface("en0", "Wi-Fi", "wifi", True, ["10.12.180.143"]),
          ni.NetInterface("utun4", "VPN (utun4)", "vpn", True, ["10.98.0.7"])]


@pytest.fixture()
def service_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    d = tmp_path / "service"
    d.mkdir()
    monkeypatch.setattr(er, "SERVICE_DIR", d)
    monkeypatch.setattr(er, "wanted_file", lambda: tmp_path / "egress-interfaces")
    monkeypatch.setattr(er, "supported", lambda: True)
    monkeypatch.setattr(ni, "list_interfaces", lambda include_down=True: list(IFACES))
    return d


def test_wanted_interfaces_come_from_the_routes_in_use(service_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    routes = {"a": {"mode": "interface", "interface": "en0"}, "b": {"mode": "system"},
              "c": {"mode": "proxy", "proxy": {"host": "p", "port": 3128, "via_interface": "en7"}},
              "d": {"mode": "proxy", "proxy": {"host": "p", "port": 3128}},
              "e": {"mode": "interface", "interface": "en0; rm -rf /"}}
    monkeypatch.setattr(gc, "all_connections", lambda: [{"id": k} for k in routes])
    monkeypatch.setattr(gc, "egress", lambda cid: routes[cid])
    assert er.wanted_interfaces() == ["en0", "en7"]
    er.sync_wanted()
    f = er.wanted_file()
    assert f.read_text(encoding="utf-8") == "en0\nen7\n"
    mtime = f.stat().st_mtime_ns
    er.sync_wanted()                                            # sin cambios no se reescribe
    assert f.stat().st_mtime_ns == mtime


def test_status_reads_the_service_files(service_dir: Path) -> None:
    assert er.status()["installed"] is False
    (service_dir / "egress-routes.conf").write_text("ORCH_ROOT=/x\nALLOWED=en0 en7\n", encoding="utf-8")
    (service_dir / "egress-routes.state").write_text("en0 10.12.180.1\n", encoding="utf-8")
    st = er.status()
    assert (st["installed"], st["allowed"], st["active"]) == (True, ["en0", "en7"], {"en0": "10.12.180.1"})


class Osascript:
    def __init__(self, rc: int = 0, stderr: str = "") -> None:
        self.rc, self.stderr, self.calls = rc, stderr, []

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        return subprocess.CompletedProcess(cmd, self.rc, "ok\n", self.stderr)


def test_allow_asks_for_the_admin_password_with_the_allowed_list(service_dir, monkeypatch) -> None:
    (service_dir / "egress-routes.conf").write_text("ORCH_ROOT=/x\nALLOWED=en7\n", encoding="utf-8")
    fake = Osascript()
    monkeypatch.setattr(er.subprocess, "run", fake)
    er.allow("en0")
    cmd = fake.calls[0]
    assert cmd[:2] == ["osascript", "-e"] and "with administrator privileges" in cmd[2]
    assert "en0" in cmd[2] and "VPN" in cmd[2]                 # el diálogo dice para qué es
    assert cmd[3:] == [str(er.SCRIPTS / "install.sh"), str(er.SCRIPTS), str(er.ORCH_ROOT), "en0 en7"]
    assert er.wanted_file().exists()                           # la lista en uso ya está escrita para el servicio


def test_allow_rejects_unknown_networks_cancel_and_other_systems(service_dir, monkeypatch) -> None:
    fake = Osascript(rc=1, stderr="execution error: User canceled. (-128)")
    monkeypatch.setattr(er.subprocess, "run", fake)
    for bad in ("en9", "en0 en7", "../x"):
        with pytest.raises(ValueError, match="no está en este equipo"):
            er.allow(bad)
    assert fake.calls == []
    with pytest.raises(ValueError, match="Se canceló el permiso de administrador"):
        er.allow("en0")
    monkeypatch.setattr(er, "supported", lambda: False)
    with pytest.raises(ValueError, match="solo existe en macOS"):
        er.allow("en0")


def test_route_test_offers_the_route_and_only_the_paired_panel_allows_it(client, panel, service_dir,
                                                                       monkeypatch) -> None:
    """CA-05: con VPN de túnel completo «Probar ruta» lo explica y ofrece la ruta propia; un agente no puede darla."""
    c = client.post("/api/integrations", json={"provider": "gitlab", "name": "Gitlab XETID",
                                               "url": "https://gitlab.xutil.cu"}).json()
    try:
        def no_route(host, port, iface_id, timeout=15.0):
            raise ni.EgressError("interface-no-route", f"{host}:{port} por {iface_id}")
        monkeypatch.setattr(ni, "connect", no_route)
        client.put(f"/api/integrations/{c['id']}", json={"egress": {"mode": "interface", "interface": "en0"}})
        r = client.post(f"/api/integrations/{c['id']}/egress/test").json()
        assert r["ok"] is False and r["code"] == "interface-no-route" and "VPN" in r["error"]
        assert r["fix"] == {"kind": "route", "interface": "en0", "supported": True, "installed": False,
                            "allowed": False, "active": False}
        fake = Osascript()
        monkeypatch.setattr(er.subprocess, "run", fake)
        denied = client.post("/api/integrations/network/routes", json={"interface": "en0"},
                             headers={"X-Orchestrator-Lang": "en"})
        assert denied.status_code == 403 and "system routes" in denied.json()["detail"] and fake.calls == []
        ok = client.post("/api/integrations/network/routes", json={"interface": "en0"}, headers=panel)
        assert ok.status_code == 200 and len(fake.calls) == 1
        assert client.post("/api/integrations/network/routes", json={"interface": "en9"},
                           headers=panel).status_code == 400
        assert client.get("/api/integrations/network/routes").json()["supported"] is True
    finally:
        client.delete(f"/api/integrations/{c['id']}")


# ── el servicio de sistema (bash) con herramientas falsas ─────────────────────────────────────────────────────────

FAKES = {
    # tabla: <dir>/routes con líneas «iface gw» (rutas con ámbito); la VPN y la ruta normal de en0 siempre están
    "netstat": """#!/bin/bash
echo "Routing tables"; echo; echo "Internet:"
echo "Destination        Gateway            Flags               Netif Expire"
echo "0/1                10.98.0.1          UGScg               utun4"
echo "default            10.12.180.1        UGScg                 en0"
while read -r i gw; do [ -n "$i" ] && echo "default            $gw        UGScIg                $i"; done < "$FAKE/routes"
""",
    "route": """#!/bin/bash
echo "route $*" >> "$FAKE/log"
# route -n add|delete -ifscope IF default GW
op="$2"; i="$4"; gw="$6"
if [ "$op" = add ]; then echo "$i $gw" >> "$FAKE/routes"
else grep -vx "$i $gw" "$FAKE/routes" > "$FAKE/routes.new"; mv "$FAKE/routes.new" "$FAKE/routes"; fi
""",
    "ipconfig": """#!/bin/bash
[ -f "$FAKE/router.$2" ] && cat "$FAKE/router.$2"
""",
    "launchctl": """#!/bin/bash
echo "launchctl $*" >> "$FAKE/log"
""",
}


class Daemon:
    def __init__(self, root: Path) -> None:
        self.fake = root / "fake"
        self.bin = root / "bin"
        self.dir = root / "Spec2Ship"
        self.orch = root / "orch"
        self.plist = root / "com.spec2ship.egress-routes.plist"
        for d in (self.fake, self.bin, self.dir, self.orch):
            d.mkdir()
        for name, body in FAKES.items():
            (self.bin / name).write_text(body, encoding="utf-8")
            (self.bin / name).chmod(0o755)
        (self.fake / "routes").write_text("", encoding="utf-8")
        shutil.copy(APP_ROOT / "scripts" / "egress-routes" / "egress-routes.sh", self.dir / "egress-routes.sh")
        self.plist.write_text("<plist/>", encoding="utf-8")
        self.allow("en0")
        self.gateway("en0", "10.12.180.1")

    def allow(self, ifaces: str) -> None:
        (self.dir / "egress-routes.conf").write_text(f"ORCH_ROOT={self.orch}\nALLOWED={ifaces}\n", encoding="utf-8")

    def gateway(self, iface: str, gw: str) -> None:
        (self.fake / f"router.{iface}").write_text(gw + "\n", encoding="utf-8")

    def want(self, *ifaces: str) -> None:
        (self.orch / "egress-interfaces").write_text("".join(f"{i}\n" for i in ifaces), encoding="utf-8")

    def routes(self) -> list[str]:
        return (self.fake / "routes").read_text(encoding="utf-8").split()

    def state(self) -> str:
        p = self.dir / "egress-routes.state"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def run(self) -> None:
        env = {**os.environ, "FAKE": str(self.fake), "S2S_ROUTES_DIR": str(self.dir),
               "S2S_ROUTES_PLIST": str(self.plist), "S2S_ROUTES_PATH": f"{self.bin}:/usr/bin:/bin"}
        r = subprocess.run(["/bin/bash", str(self.dir / "egress-routes.sh")], env=env, capture_output=True,
                           text=True, timeout=20)
        assert r.returncode == 0, r.stderr


needs_bash = pytest.mark.skipif(sys.platform == "win32" or not Path("/bin/bash").exists(),
                                reason="el servicio de rutas es de macOS (bash)")


@needs_bash
def test_service_adds_keeps_and_follows_the_gateway(tmp_path: Path) -> None:
    d = Daemon(tmp_path)
    d.want("en0", "utun4")                                       # utun4 no está permitida: no se toca
    d.run()
    assert d.routes() == ["en0", "10.12.180.1"] and d.state() == "en0 10.12.180.1\n"
    d.run()                                                      # idempotente
    assert d.routes() == ["en0", "10.12.180.1"]
    d.gateway("en0", "192.168.1.1")                              # otra Wi-Fi: la ruta sigue a su puerta de enlace
    d.run()
    assert d.routes() == ["en0", "192.168.1.1"] and d.state() == "en0 192.168.1.1\n"


@needs_bash
def test_service_never_removes_routes_it_did_not_add(tmp_path: Path) -> None:
    d = Daemon(tmp_path)
    d.allow("en0 en7")
    d.gateway("en7", "172.16.0.1")
    (d.fake / "routes").write_text("en7 172.16.0.1\n", encoding="utf-8")   # la puso otro (o el usuario)
    d.want("en0", "en7")
    d.run()
    assert sorted(d.state().splitlines()) == ["en0 10.12.180.1"]
    d.want("en0")
    d.run()
    assert "en7" in d.routes()                                   # no era suya: se queda


@needs_bash
def test_service_removes_its_routes_and_uninstalls_when_no_longer_used(tmp_path: Path) -> None:
    d = Daemon(tmp_path)
    d.want("en0")
    d.run()
    assert d.routes()
    d.want()                                                     # ninguna conexión usa ya «red concreta»
    d.run()
    assert d.routes() == [] and not (d.dir / "egress-routes.conf").exists()
    assert not d.plist.exists() and not d.dir.exists()
    assert "route -n delete -ifscope en0 default 10.12.180.1" in (d.fake / "log").read_text(encoding="utf-8")


@needs_bash
def test_service_uninstalls_when_spec2ship_is_gone(tmp_path: Path) -> None:
    d = Daemon(tmp_path)
    d.want("en0")
    d.run()
    shutil.rmtree(d.orch)
    d.run()
    assert d.routes() == [] and not d.dir.exists() and not d.plist.exists()


@needs_bash
def test_service_keeps_waiting_while_the_list_is_missing(tmp_path: Path) -> None:
    """Instalado pero sin lista todavía (Spec2Ship no ha arrancado): no se desinstala."""
    d = Daemon(tmp_path)
    d.run()
    assert (d.dir / "egress-routes.conf").exists() and d.routes() == []
