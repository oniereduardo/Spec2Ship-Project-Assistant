"""S2S-126: modelo de la ruta de salida por conexión (validación, persistencia, secretos y compatibilidad)."""
from __future__ import annotations

import json

import pytest

from app.core import secrets, settings
from app.modules.integrations import git_connections as gc

IFACES = {"en0", "utun4"}


@pytest.fixture(autouse=True)
def _clean(client):  # client: ORCH_ROOT temporal de la sesión
    yield
    for c in gc.all_connections():
        gc.clear_egress(c["id"])


def test_without_configuration_it_is_system() -> None:
    """CA-01: las conexiones de siempre salen como hasta ahora."""
    assert gc.egress("gitlab") == {"mode": "system"}
    assert gc.egress_public("github") == {"mode": "system"}


def test_interface_route_round_trip() -> None:
    out = gc.set_egress("gitlab", {"mode": "interface", "interface": "utun4"}, known_interfaces=IFACES)
    assert out == {"mode": "interface", "interface": "utun4"}
    assert settings.load()["git_egress"]["gitlab"] == {"mode": "interface", "interface": "utun4"}
    # Volver a «system» no deja restos
    assert gc.set_egress("gitlab", {"mode": "system"}) == {"mode": "system"}
    assert "gitlab" not in settings.load()["git_egress"]


def test_proxy_with_digest_keeps_password_in_the_secret_store_only() -> None:
    data = {"mode": "proxy", "proxy": {"host": "proxy.banco.local", "port": "3128", "auth": "digest", "user": "ana",
                                       "via_interface": "en0"}}
    out = gc.set_egress("gitlab", data, password="s3cr3t:con@raros", known_interfaces=IFACES)
    assert out == {"mode": "proxy", "proxy": {"host": "proxy.banco.local", "port": 3128, "auth": "digest", "user": "ana",
                                              "via_interface": "en0", "has_password": True}}
    assert gc.proxy_password("gitlab") == "s3cr3t:con@raros"
    stored = json.dumps(settings.load()["git_egress"])
    assert "s3cr3t" not in stored
    assert settings.is_secret(gc.proxy_password_key("gitlab"))
    # Sin contraseña nueva se conserva la guardada
    gc.set_egress("gitlab", data, password=None, known_interfaces=IFACES)
    assert gc.proxy_password("gitlab") == "s3cr3t:con@raros"
    # Sin autenticación, o al dejar de usar proxy, la contraseña se borra
    gc.set_egress("gitlab", {"mode": "proxy", "proxy": {"host": "10.0.0.8", "port": 8080, "auth": "none"}})
    assert gc.proxy_password("gitlab") == ""


@pytest.mark.parametrize("data, password, field", [
    ({"mode": "tunel"}, None, "mode"),
    ({"mode": "interface", "interface": ""}, None, "interface"),
    ({"mode": "interface", "interface": "eth9"}, None, "interface"),                     # no existe en el equipo
    ({"mode": "proxy", "proxy": {"host": "http://proxy", "port": 3128}}, None, "proxy.host"),
    ({"mode": "proxy", "proxy": {"host": "proxy/ruta", "port": 3128}}, None, "proxy.host"),
    ({"mode": "proxy", "proxy": {"host": "ana:pw@proxy", "port": 3128}}, None, "proxy.host"),
    ({"mode": "proxy", "proxy": {"host": "proxy", "port": 0}}, None, "proxy.port"),
    ({"mode": "proxy", "proxy": {"host": "proxy", "port": 70000}}, None, "proxy.port"),
    ({"mode": "proxy", "proxy": {"host": "proxy", "port": "abc"}}, None, "proxy.port"),
    ({"mode": "proxy", "proxy": {"host": "proxy", "port": 3128, "auth": "kerberos"}}, None, "proxy.auth"),
    ({"mode": "proxy", "proxy": {"host": "proxy", "port": 3128, "auth": "basic", "user": ""}}, "x", "proxy.user"),
    ({"mode": "proxy", "proxy": {"host": "proxy", "port": 3128, "auth": "basic", "user": "a:b"}}, "x", "proxy.user"),
    ({"mode": "proxy", "proxy": {"host": "proxy", "port": 3128, "auth": "digest", "user": "ana"}}, None, "proxy.password"),
    ({"mode": "proxy", "proxy": {"host": "proxy", "port": 3128, "via_interface": "eth9"}}, None, "proxy.via_interface"),
])
def test_invalid_routes_are_rejected_without_changes(data: dict, password: str | None, field: str) -> None:
    """CA-10: error por campo y la ruta anterior intacta."""
    gc.set_egress("gitlab", {"mode": "interface", "interface": "en0"}, known_interfaces=IFACES)
    with pytest.raises(gc.EgressInvalid) as e:
        gc.set_egress("gitlab", data, password=password, known_interfaces=IFACES)
    assert e.value.field == field
    assert gc.egress("gitlab") == {"mode": "interface", "interface": "en0"}


def test_ipv6_and_ip_proxy_hosts_are_valid() -> None:
    for host in ("192.168.0.5", "[2001:db8::5]", "2001:db8::5", "proxy-1.corp.example"):
        assert gc.validate_egress("gitlab", {"mode": "proxy", "proxy": {"host": host, "port": 8080}}, None, None)


def test_each_connection_has_its_own_route() -> None:
    """CA-02 (modelo): dos conexiones, dos rutas independientes."""
    gc.set_egress("gitlab", {"mode": "interface", "interface": "en0"}, known_interfaces=IFACES)
    gc.set_egress("github", {"mode": "proxy", "proxy": {"host": "proxy", "port": 3128}}, known_interfaces=IFACES)
    assert gc.egress("gitlab")["interface"] == "en0" and gc.egress("github")["proxy"]["host"] == "proxy"


def test_removing_a_connection_removes_its_route_and_proxy_password() -> None:
    """CA-11: al eliminar la conexión se borra la contraseña de su proxy."""
    conn = gc.create("gitlab", "GitLab interno", "https://gitlab.interno.test")
    gc.set_egress(conn["id"], {"mode": "proxy", "proxy": {"host": "proxy", "port": 3128, "auth": "basic", "user": "u"}},
                  password="pw-del-proxy")
    gc.remove(conn["id"])
    assert conn["id"] not in (settings.load().get("git_egress") or {})
    assert secrets.get(gc.proxy_password_key(conn["id"])) == ""


def test_unknown_connection() -> None:
    with pytest.raises(KeyError):
        gc.set_egress("no-existe", {"mode": "system"})
