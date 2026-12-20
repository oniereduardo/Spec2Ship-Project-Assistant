"""S2S-126: la ruta de salida en la API de conexiones, el listado de redes y «Probar ruta»."""
from __future__ import annotations

import json
import socket
import threading

import pytest

from app.core import secrets
from app.modules.integrations import egress_gateway as gw, git_connections as gc
from app.modules.integrations import net_interfaces as ni

IFACES = [ni.NetInterface("en0", "Wi-Fi", "wifi", True, ["192.168.1.20"]),
          ni.NetInterface("utun4", "VPN (utun4)", "vpn", True, ["10.8.0.2"]),
          ni.NetInterface("en7", "Ethernet", "ethernet", False)]


@pytest.fixture(autouse=True)
def machine(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(ni, "list_interfaces", lambda include_down=True: list(IFACES))
    gw._reset_for_tests()
    yield
    for c in gc.all_connections():
        gc.clear_egress(c["id"])
    gw._reset_for_tests()


@pytest.fixture()
def corp(client):
    c = client.post("/api/integrations", json={"provider": "gitlab", "name": "GitLab del banco",
                                               "url": "https://gitlab.corp.test"}).json()
    yield c["id"]
    client.delete(f"/api/integrations/{c['id']}")


def _item(client, iid: str) -> dict:
    return next(i for i in client.get("/api/integrations").json()["integrations"] if i["id"] == iid)


def test_lists_the_networks_of_this_computer(client) -> None:
    r = client.get("/api/integrations/network/interfaces").json()
    assert [i["id"] for i in r["interfaces"]] == ["en0", "utun4", "en7"]
    assert r["interfaces"][2] == {"id": "en7", "label": "Ethernet", "kind": "ethernet", "up": False, "ipv4": [], "ipv6": []}


def test_existing_connections_default_to_system(client, corp) -> None:
    """CA-01."""
    item = _item(client, corp)
    assert item["egress"] == {"mode": "system"} and item["egress_label"] == "el sistema"


def test_route_is_saved_per_connection(client, corp) -> None:
    """CA-02: cada conexión con su ruta; la principal no cambia."""
    r = client.put(f"/api/integrations/{corp}", json={"egress": {"mode": "interface", "interface": "utun4"}})
    assert r.status_code == 200 and r.json()["egress"] == {"mode": "interface", "interface": "utun4"}
    assert r.json()["egress_label"] == "la red utun4"
    assert _item(client, "gitlab")["egress"] == {"mode": "system"}


def test_proxy_password_is_never_returned_and_is_kept_when_empty(client, corp) -> None:
    """CA-05/CA-11."""
    route = {"mode": "proxy", "proxy": {"host": "proxy.banco", "port": 8080, "auth": "digest", "user": "ana",
                                        "via_interface": "en7"}}
    r = client.put(f"/api/integrations/{corp}", json={"egress": route, "proxy_password": "S3creto!"})
    assert r.status_code == 200, r.text
    assert r.json()["egress"]["proxy"] == {**route["proxy"], "has_password": True}
    assert "S3creto" not in json.dumps(client.get("/api/integrations").json())
    # Guardar otra vez sin contraseña (campo vacío) la conserva
    r = client.put(f"/api/integrations/{corp}", json={"name": "GitLab del banco", "egress": route, "proxy_password": ""})
    assert r.status_code == 200 and gc.proxy_password(corp) == "S3creto!"
    # Sin autenticación, se borra
    client.put(f"/api/integrations/{corp}", json={"egress": {**route, "proxy": {**route["proxy"], "auth": "none"}}})
    assert gc.proxy_password(corp) == ""


@pytest.mark.parametrize("route, field", [
    ({"mode": "proxy", "proxy": {"host": "http://proxy.banco", "port": 8080}}, "proxy.host"),
    ({"mode": "proxy", "proxy": {"host": "proxy.banco", "port": 70000}}, "proxy.port"),
    ({"mode": "proxy", "proxy": {"host": "proxy.banco", "port": 8080, "auth": "basic", "user": ""}}, "proxy.user"),
    ({"mode": "proxy", "proxy": {"host": "proxy.banco", "port": 8080, "auth": "basic", "user": "ana"}}, "proxy.password"),
    ({"mode": "interface", "interface": "wlan9"}, "interface"),
    ({"mode": "tor"}, "mode"),
])
def test_invalid_route_is_rejected_per_field_and_changes_nothing(client, corp, route, field) -> None:
    """CA-10: error por campo y nada cambia (ni el nombre que venía en la misma petición)."""
    r = client.put(f"/api/integrations/{corp}", json={"name": "Otro nombre", "egress": route})
    assert r.status_code == 422
    assert r.json()["detail"][0]["field"] == field and r.json()["detail"][0]["loc"][:2] == ["body", "egress"]
    item = _item(client, corp)
    assert item["name"] == "GitLab del banco" and item["egress"] == {"mode": "system"}


def test_validation_errors_follow_the_language(client, corp) -> None:
    r = client.put(f"/api/integrations/{corp}", headers={"X-Orchestrator-Lang": "en"},
                   json={"egress": {"mode": "interface", "interface": "wlan9"}})
    assert r.json()["detail"][0]["msg"] == "Network “wlan9” is not on this computer (VPN disconnected?)"


def test_saved_network_can_be_kept_while_it_is_missing(client, corp, monkeypatch) -> None:
    """La VPN desconectada no impide editar el resto de la conexión."""
    client.put(f"/api/integrations/{corp}", json={"egress": {"mode": "interface", "interface": "utun4"}})
    monkeypatch.setattr(ni, "list_interfaces", lambda include_down=True: IFACES[:1])
    r = client.put(f"/api/integrations/{corp}", json={"name": "Banco", "egress": {"mode": "interface", "interface": "utun4"}})
    assert r.status_code == 200 and r.json()["name"] == "Banco"


def test_new_connection_with_route_and_removal_clears_the_password(client) -> None:
    """CA-11: al eliminar la conexión se borra su contraseña del proxy."""
    route = {"mode": "proxy", "proxy": {"host": "10.0.0.5", "port": 3128, "auth": "basic", "user": "ana"}}
    bad = client.post("/api/integrations", json={"provider": "github", "name": "GH", "url": "https://github.corp.test",
                                                 "egress": route})
    assert bad.status_code == 422 and not any(c["name"] == "GH" for c in gc.all_connections())
    r = client.post("/api/integrations", json={"provider": "github", "name": "GH", "url": "https://github.corp.test",
                                               "egress": route, "proxy_password": "pw"})
    assert r.status_code == 201 and r.json()["egress"]["proxy"]["has_password"] is True
    cid = r.json()["id"]
    assert secrets.get(gc.proxy_password_key(cid)) == "pw"
    client.delete(f"/api/integrations/{cid}")
    assert secrets.get(gc.proxy_password_key(cid)) == "" and gc.egress(cid) == {"mode": "system"}


def test_route_test_reports_interface_ip_and_latency(client, corp, monkeypatch) -> None:
    """CA-03: «Probar ruta» dice por qué red y con qué IP local salió."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    threading.Thread(target=lambda: srv.accept()[0].close(), daemon=True).start()
    seen = []

    def fake_connect(host, port, iface_id, timeout=15.0):
        seen.append((host, port, iface_id))
        s = socket.create_connection(srv.getsockname())
        return s, {"interface": iface_id, "label": "VPN (utun4)", "local_ip": "10.8.0.2", "remote_ip": "10.1.1.1",
                   "method": "bound-if"}
    monkeypatch.setattr(ni, "connect", fake_connect)
    client.put(f"/api/integrations/{corp}", json={"egress": {"mode": "interface", "interface": "utun4"}})
    r = client.post(f"/api/integrations/{corp}/egress/test").json()
    assert seen == [("gitlab.corp.test", 443, "utun4")]
    assert r["ok"] is True and r["stage"] == "route" and r["api"] is None  # sin token, solo la ruta
    assert (r["interface"], r["interface_label"], r["local_ip"]) == ("utun4", "VPN (utun4)", "10.8.0.2")
    assert isinstance(r["latency_ms"], int) and r["route"] == "la red utun4"
    srv.close()


def test_route_test_explains_a_failed_route(client, corp, monkeypatch) -> None:
    """CA-04: falla cerrada, con la conexión y la ruta en el mensaje."""
    def down(host, port, iface_id, timeout=15.0):
        raise ni.EgressError("interface-down", iface_id)
    monkeypatch.setattr(ni, "connect", down)
    client.put(f"/api/integrations/{corp}", json={"egress": {"mode": "interface", "interface": "utun4"}})
    r = client.post(f"/api/integrations/{corp}/egress/test").json()
    assert r["ok"] is False and r["code"] == "interface-down"
    assert r["error"] == "Conexión «GitLab del banco», salida por la red utun4: esa red está desactivada"
    item = _item(client, corp)  # la tarjeta muestra el fallo de la ruta (con token, su estado pasa a «error»)
    assert item["last_test"]["ok"] is False and item["last_test"]["detail"] == r["error"]
    en = client.post(f"/api/integrations/{corp}/egress/test", headers={"X-Orchestrator-Lang": "en"}).json()
    assert en["error"] == "Connection “GitLab del banco”, route network utun4: that network is down"
    assert client.post("/api/integrations/nada/egress/test").status_code == 404


def test_api_failure_names_the_real_cause_tls_handshake_timeout(client, monkeypatch) -> None:
    """Prueba real: un servidor que acepta TCP pero nunca completa el TLS (como un GitLab tras una VPN con problemas).
    Antes: «No se pudo conectar… Revisa la dirección o tu conexión.», sin el motivo."""
    from app.modules.integrations import service
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    held: list[socket.socket] = []
    threading.Thread(target=lambda: held.append(srv.accept()[0]), daemon=True).start()
    monkeypatch.setattr(service, "HTTP_TIMEOUT", 1)
    c = client.post("/api/integrations", json={"provider": "gitlab", "name": "GitLab mudo",
                                               "url": f"https://127.0.0.1:{srv.getsockname()[1]}",
                                               "token": "glpat-prueba"}).json()
    try:
        r = client.post(f"/api/integrations/{c['id']}/test").json()
        assert r["last_test"]["ok"] is False
        assert r["last_test"]["detail"] == ("No se pudo conectar con GitLab mudo: la conexión se abrió, pero el servidor "
                                            "no completó el saludo TLS en 1 s (suele ser la red de destino: VPN o "
                                            "cortafuegos)")
        from app.shared.errors_i18n import to_en
        assert "did not complete the TLS handshake within 1 s" in to_en(r["last_test"]["detail"])
    finally:
        client.delete(f"/api/integrations/{c['id']}")
        for s in held:
            s.close()
        srv.close()


@pytest.mark.parametrize(("err", "expected"), [
    (ConnectionResetError(), "el servidor o el proxy cortaron la conexión"),
    (ConnectionRefusedError(), "rechazó la conexión"),
    (TimeoutError("timed out"), "no respondió en 8 s"),
    (socket.gaierror(8, "nodename nor servname provided"), "no se encuentra el nombre gitlab.corp.test"),
    (ValueError("otra cosa"), ""),
])
def test_net_reason_by_kind_of_failure(err, expected) -> None:
    import ssl
    import urllib.error
    from app.modules.integrations.service import net_reason
    assert net_reason(urllib.error.URLError(err), "gitlab.corp.test") == expected
    cert = ssl.SSLCertVerificationError(1, "certificate verify failed")
    cert.verify_message = "unable to get local issuer certificate"
    assert net_reason(urllib.error.URLError(cert)).startswith(
        "su certificado no es válido (unable to get local issuer certificate). Si la ruta pasa por un proxy")
