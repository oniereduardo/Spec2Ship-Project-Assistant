"""S2S-126: git fetch por la ruta de la conexión de cada remoto, y ProxyCommand para remotos SSH.

Un `git` de mentira en el PATH registra los `fetch` (argv y entorno) y delega el resto en el git real.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from app.modules.integrations import egress_gateway as gw, git_connections as gc
from app.modules.integrations import net_interfaces as ni

APP = Path(__file__).resolve().parents[3]
HELPER = APP / "scripts" / "egress_ssh_proxy.py"
REAL_GIT = shutil.which("git")

pytestmark = pytest.mark.skipif(os.name == "nt", reason="git de mentira en sh")


@pytest.fixture()
def fake_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    log = tmp_path / "fetch.jsonl"
    shim = tmp_path / "shim"
    shim.mkdir()
    (shim / "git").write_text(f'''#!{sys.executable}
import json, os, subprocess, sys
args = sys.argv[1:]
if "fetch" in args:
    keys = ("https_proxy", "http_proxy", "GIT_SSH_COMMAND", "S2S_EGRESS_PROXY", "GIT_CONFIG_PARAMETERS", "NO_PROXY")
    with open({str(log)!r}, "a") as fh:
        fh.write(json.dumps({{"argv": args, "env": {{k: os.environ.get(k) for k in keys}}}}) + "\\n")
    sys.exit(int(os.environ.get("FAKE_FETCH_RC", "0")))
sys.exit(subprocess.call([{REAL_GIT!r}, *args]))
''')
    (shim / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{shim}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("NO_PROXY", "*")
    return log


def _calls(log: Path) -> list[dict]:
    return [json.loads(ln) for ln in log.read_text().splitlines()] if log.exists() else []


@pytest.fixture()
def project(client, tmp_path: Path):
    """Proyecto con origin en un GitLab interno (conexión adicional) y upstream en GitHub (principal)."""
    d = tmp_path / "repo"
    d.mkdir()
    subprocess.run([REAL_GIT, "init", "-q", str(d)], check=True)
    subprocess.run([REAL_GIT, "-C", str(d), "remote", "add", "origin", "https://gitlab.corp.test/banco/tpv.git"], check=True)
    subprocess.run([REAL_GIT, "-C", str(d), "remote", "add", "upstream", "https://github.com/one/r1.git"], check=True)
    assert client.post("/api/projects", json={"id": "egress-p", "name": "egress-p", "path": str(d)}).status_code == 201
    corp = client.post("/api/integrations", json={"provider": "gitlab", "name": "GitLab del banco",
                                                  "url": "https://gitlab.corp.test", "token": "TOK-CORP"}).json()
    client.put("/api/integrations/github", json={"url": "https://api.github.com", "token": "TOK-GH"})
    gw._reset_for_tests()
    yield d, corp["id"]
    client.delete("/api/projects/egress-p")
    client.delete(f"/api/integrations/{corp['id']}")
    client.patch("/api/settings", json={"github_token": ""})
    for c in gc.all_connections():
        gc.clear_egress(c["id"])
    gw._reset_for_tests()


def test_without_routes_it_is_the_usual_fetch_all(client, fake_git: Path, project) -> None:
    """CA-01: sin rutas, `git fetch --all --prune` y el entorno de siempre."""
    r = client.post("/api/repo/egress-p/fetch")
    assert r.status_code == 200, r.text
    calls = _calls(fake_git)
    assert [c["argv"][-3:] for c in calls] == [["fetch", "--all", "--prune"]]
    assert calls[0]["env"]["https_proxy"] is None and calls[0]["env"]["NO_PROXY"] == "*"


def test_each_remote_uses_the_route_of_its_connection(client, fake_git: Path, project) -> None:
    """CA-08: origin (GitLab del banco) por su red; upstream (GitHub) sin ruta. El token nunca va en argv."""
    _, corp = project
    gc.set_egress(corp, {"mode": "interface", "interface": "utun4"})
    r = client.post("/api/repo/egress-p/fetch")
    assert r.status_code == 200, r.text
    calls = {c["argv"][-1]: c for c in _calls(fake_git)}
    assert set(calls) == {"origin", "upstream"}
    assert calls["origin"]["argv"][-3:] == ["fetch", "--prune", "origin"]
    tok = gw.token_for(corp)
    assert calls["origin"]["env"]["https_proxy"] == f"http://s2s:{tok}@127.0.0.1:{gw.running_port()}"
    assert "http.proxy=" in calls["origin"]["env"]["GIT_CONFIG_PARAMETERS"] and calls["origin"]["env"]["NO_PROXY"] is None
    assert calls["upstream"]["env"]["https_proxy"] is None and calls["upstream"]["env"]["NO_PROXY"] == "*"
    assert all(tok not in " ".join(c["argv"]) for c in calls.values())


def test_ssh_remote_gets_proxycommand_and_keeps_the_users_ssh_command(client, fake_git: Path, project) -> None:
    d, corp = project
    subprocess.run([REAL_GIT, "-C", str(d), "remote", "set-url", "origin", "git@gitlab.corp.test:banco/tpv.git"], check=True)
    subprocess.run([REAL_GIT, "-C", str(d), "config", "core.sshCommand", "ssh -i ~/.ssh/clave_banco"], check=True)
    gc.set_egress(corp, {"mode": "interface", "interface": "en0"})
    assert client.post("/api/repo/egress-p/fetch").status_code == 200
    origin = next(c for c in _calls(fake_git) if c["argv"][-1] == "origin")
    cmd = origin["env"]["GIT_SSH_COMMAND"]
    assert cmd.startswith("ssh -i ~/.ssh/clave_banco -o ProxyCommand=")
    assert "egress_ssh_proxy.py" in cmd and "%h %p" in cmd
    assert origin["env"]["S2S_EGRESS_PROXY"].startswith("http://s2s:") and gw.token_for(corp) not in cmd


def test_plink_is_rejected_with_a_clear_error(client, fake_git: Path, project) -> None:
    d, corp = project
    subprocess.run([REAL_GIT, "-C", str(d), "remote", "set-url", "origin", "git@gitlab.corp.test:banco/tpv.git"], check=True)
    subprocess.run([REAL_GIT, "-C", str(d), "config", "core.sshCommand", "plink -batch"], check=True)
    gc.set_egress(corp, {"mode": "interface", "interface": "en0"})
    r = client.post("/api/repo/egress-p/fetch")
    assert r.status_code == 502 and "no admite ProxyCommand" in r.json()["detail"]


def test_failed_fetch_explains_the_route_failure(client, fake_git: Path, project, monkeypatch) -> None:
    """CA-04: si la ruta falló, el error dice cuál y por qué (no el stderr genérico de git)."""
    _, corp = project
    gc.set_egress(corp, {"mode": "proxy", "proxy": {"host": "proxy.banco", "port": 3128}})
    monkeypatch.setenv("FAKE_FETCH_RC", "128")
    gw._remember(corp, ni.EgressError("proxy-unreachable", "proxy.banco:3128"), "gitlab.corp.test")
    r = client.post("/api/repo/egress-p/fetch")
    assert r.status_code == 502
    assert r.json()["detail"] == ("Remoto «origin»: Conexión «GitLab del banco», salida por el proxy proxy.banco:3128: "
                                  "el proxy no responde · Remoto «upstream»: git fetch falló")
    en = client.post("/api/repo/egress-p/fetch", headers={"X-Orchestrator-Lang": "en"}).json()["detail"]
    assert en == ("Remote “origin”: Connection “GitLab del banco”, route proxy proxy.banco:3128: the proxy is not "
                  "responding · Remote “upstream”: git fetch failed")


def test_ssh_helper_tunnels_through_the_gateway(client, monkeypatch: pytest.MonkeyPatch) -> None:
    """El ProxyCommand real: stdin/stdout ↔ CONNECT en la pasarela ↔ destino, por la ruta de la conexión."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def echo() -> None:
        c, _ = srv.accept()
        data = b""
        while True:
            chunk = c.recv(1024)
            if not chunk:
                break
            data += chunk
        c.sendall(b"SSH-2.0-eco " + data.upper())
        c.close()
    threading.Thread(target=echo, daemon=True).start()
    used: list[str] = []

    def fake_connect(host, port, iface_id, timeout=15.0):
        used.append(iface_id)
        return socket.create_connection((host, port)), {}
    monkeypatch.setattr(ni, "connect", fake_connect)
    gw._reset_for_tests()
    gc.set_egress("gitlab", {"mode": "interface", "interface": "en0"})
    env = {**os.environ, "S2S_EGRESS_PROXY": gw.proxy_url("gitlab")}
    p = subprocess.run([sys.executable, str(HELPER), "127.0.0.1", str(srv.getsockname()[1])], input=b"hola",
                       capture_output=True, env=env, timeout=20)
    assert p.returncode == 0, p.stderr
    assert p.stdout == b"SSH-2.0-eco HOLA" and used == ["en0"]
    # Sin token válido, la pasarela no abre nada
    env["S2S_EGRESS_PROXY"] = f"http://s2s:falso@127.0.0.1:{gw.running_port()}"
    p = subprocess.run([sys.executable, str(HELPER), "127.0.0.1", "22"], input=b"", capture_output=True, env=env, timeout=20)
    assert p.returncode == 1 and b"407" in p.stderr
    gc.clear_egress("gitlab")
    gw._reset_for_tests()
    srv.close()
