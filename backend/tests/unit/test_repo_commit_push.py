"""S2S-084: diff por archivo, commit selectivo y push al remoto desde Repositorio (con sesión emparejada y egress)."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.modules.integrations import egress, egress_gateway as gw, git_connections as gc


def _git(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True)
    return r.stdout


@pytest.fixture()
def git_proj(client, tmp_path: Path):
    """Repositorio local con remoto bare local para probar diff, commit selectivo, push y -u."""
    remote = tmp_path / "remote.git"
    local = tmp_path / "demo-repo"
    subprocess.run(["git", "init", "--bare", "-q", "-b", "main", str(remote)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(local)], check=True)
    _git(local, "config", "user.email", "qa@spec2ship.test")
    _git(local, "config", "user.name", "Spec2Ship QA")
    _git(local, "remote", "add", "origin", str(remote))
    (local / "README.md").write_text("hello\n", encoding="utf-8")
    _git(local, "add", "README.md")
    _git(local, "commit", "-q", "-m", "chore: initial commit")
    _git(local, "push", "-q", "-u", "origin", "main")

    pid = "demo-repo-s2s084"
    assert client.post("/api/projects", json={"id": pid, "name": "Demo Repo", "path": str(local)}).status_code == 201
    yield pid, local, remote
    client.delete(f"/api/projects/{pid}")


def test_diff_modified_untracked_binary_and_rejects_unsafe_paths(client, git_proj) -> None:
    """CA-02: diff unificado para modificados/nuevos, detección de binarios y rechazo 400 a path traversal/flags."""
    pid, local, _ = git_proj
    (local / "README.md").write_text("hello\nworld\n", encoding="utf-8")
    (local / "new_file.txt").write_text("line1\nline2\n", encoding="utf-8")
    (local / "bin.dat").write_bytes(b"\x00\x01\x02\x03binary")

    d_mod = client.get(f"/api/repo/{pid}/diff", params={"path": "README.md"})
    assert d_mod.status_code == 200
    assert "+world" in d_mod.json()["diff"] and d_mod.json()["binary"] is False

    d_new = client.get(f"/api/repo/{pid}/diff", params={"path": "new_file.txt"})
    assert d_new.status_code == 200
    assert d_new.json()["untracked"] is True and "+line1" in d_new.json()["diff"]

    d_bin = client.get(f"/api/repo/{pid}/diff", params={"path": "bin.dat"})
    assert d_bin.status_code == 200 and d_bin.json()["binary"] is True

    for bad in ("../outside", "/etc/passwd", "-flag", "sub/../../x", ""):
        assert client.get(f"/api/repo/{pid}/diff", params={"path": bad}).status_code == 400


def test_commit_and_push_require_paired_panel(client, git_proj) -> None:
    """CA-01: sin cookie de navegador emparejado, commit y push responden 403 sin tocar el repo."""
    pid, local, _ = git_proj
    (local / "README.md").write_text("changed\n", encoding="utf-8")

    c = client.post(f"/api/repo/{pid}/commit", json={"message": "feat: [S2S-084] test", "paths": ["README.md"]})
    assert c.status_code == 403
    p = client.post(f"/api/repo/{pid}/push", json={})
    assert p.status_code == 403
    # El cambio sigue sin commitear
    assert "README.md" in _git(local, "status", "--porcelain=v1")


def test_selective_commit_keeps_unselected_files_dirty_and_pushes(client, panel, git_proj) -> None:
    """CA-03 / CA-04: commit selectivo commitea solo los archivos marcados y push actualiza el remoto."""
    pid, local, remote = git_proj
    (local / "README.md").write_text("hello\nupdated\n", encoding="utf-8")
    (local / "keep_dirty.txt").write_text("do not commit\n", encoding="utf-8")
    (local / "included.txt").write_text("include me\n", encoding="utf-8")

    # Validaciones básicas
    assert client.post(f"/api/repo/{pid}/commit", json={"message": "   ", "paths": ["README.md"]}, headers=panel).status_code == 400
    assert client.post(f"/api/repo/{pid}/commit", json={"message": "feat: empty", "paths": []}, headers=panel).status_code == 400

    res = client.post(
        f"/api/repo/{pid}/commit",
        json={"message": "feat(repo): [S2S-084] selective commit", "paths": ["README.md", "included.txt"]},
        headers=panel,
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["ok"] is True and data["ahead"] == 1 and set(data["files"]) == {"README.md", "included.txt"}

    # keep_dirty.txt sigue sin commitear
    st = client.get(f"/api/repo/{pid}").json()
    assert [c["path"] for c in st["changes"]] == ["keep_dirty.txt"]
    assert st["ahead"] == 1

    # Push al remoto
    push_res = client.post(f"/api/repo/{pid}/push", json={}, headers=panel)
    assert push_res.status_code == 200, push_res.text
    assert push_res.json()["ok"] is True and push_res.json()["branch"] == "main"

    st_after = client.get(f"/api/repo/{pid}").json()
    assert st_after["ahead"] == 0
    assert data["hash"] in _git(remote, "rev-parse", "refs/heads/main")


def test_push_publishes_local_only_branch_with_upstream(client, panel, git_proj) -> None:
    """CA-05: rama solo local sin upstream se publica con `git push -u`."""
    pid, local, remote = git_proj
    _git(local, "checkout", "-q", "-b", "feat/ui-push")
    (local / "branch.txt").write_text("new branch\n", encoding="utf-8")

    c = client.post(f"/api/repo/{pid}/commit", json={"message": "feat: [S2S-084] branch file", "paths": ["branch.txt"]}, headers=panel)
    assert c.status_code == 200

    st_before = client.get(f"/api/repo/{pid}").json()
    assert st_before["upstream"] is None

    p = client.post(f"/api/repo/{pid}/push", json={"set_upstream": True}, headers=panel)
    assert p.status_code == 200, p.text
    assert p.json()["upstream"] == "origin/feat/ui-push"

    st_after = client.get(f"/api/repo/{pid}").json()
    assert st_after["upstream"] == "origin/feat/ui-push" and st_after["ahead"] == 0
    assert c.json()["hash"] in _git(remote, "rev-parse", "refs/heads/feat/ui-push")


def test_push_rejects_non_fast_forward_without_force(client, panel, git_proj, tmp_path: Path) -> None:
    """CA-06: si el remoto avanzó, push responde 409 non-fast-forward y nunca fuerza."""
    pid, local, remote = git_proj
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(remote), str(other)], check=True)
    _git(other, "config", "user.email", "other@spec2ship.test")
    _git(other, "config", "user.name", "Other")
    (other / "remote_change.txt").write_text("from remote\n", encoding="utf-8")
    _git(other, "add", "remote_change.txt")
    _git(other, "commit", "-q", "-m", "feat: remote commit")
    _git(other, "push", "-q", "origin", "main")

    (local / "local_change.txt").write_text("from local\n", encoding="utf-8")
    c = client.post(f"/api/repo/{pid}/commit", json={"message": "feat: local commit", "paths": ["local_change.txt"]}, headers=panel)
    assert c.status_code == 200

    p = client.post(f"/api/repo/{pid}/push", json={}, headers=panel)
    assert p.status_code == 409
    assert "non-fast-forward" in p.json()["detail"].lower()


def test_push_uses_egress_env_for_git_connection(client, panel, git_proj, monkeypatch: pytest.MonkeyPatch) -> None:
    """CA-04: git push construye el entorno con egress.git_env(conn_id) para la conexión del proyecto."""
    pid, local, _ = git_proj
    conn = gc.create("gitlab", "GitLab Push Test", "https://gitlab.push.test")
    try:
        gc.set_egress(conn["id"], {"mode": "proxy", "proxy": {"host": "127.0.0.1", "port": 3128, "auth": "none"}})
        client.patch(f"/api/projects/{pid}", json={"repo_connection": conn["id"]})

        seen_envs: list[dict[str, str]] = []
        orig_run = subprocess.run

        def spy_run(cmd, *args, **kwargs):
            if isinstance(cmd, list) and "push" in cmd:
                seen_envs.append(dict(kwargs.get("env") or {}))
                return subprocess.CompletedProcess(cmd, 0, "", "Everything up-to-date\n")
            return orig_run(cmd, *args, **kwargs)

        monkeypatch.setattr("app.modules.integrations.repo_service.subprocess.run", spy_run)
        r = client.post(f"/api/repo/{pid}/push", json={}, headers=panel)
        assert r.status_code == 200, r.text
        assert len(seen_envs) == 1
        assert seen_envs[0].get("https_proxy", "").startswith("http://s2s:")
        assert "127.0.0.1:" in seen_envs[0]["https_proxy"]
    finally:
        gw._reset_for_tests()
        gc.remove(conn["id"])
