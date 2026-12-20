"""S2S-108: asignación automática por rol y estado, reservas de archivos, relevo de agentes deshabilitados y orden."""
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.core import settings
from app.modules.agents.assignment import infer_role
from app.modules.tasks.repository import session

PANEL = {"X-Orchestrator-Client": "mission-control"}
ORCH = Path(__file__).resolve().parents[3] / "bin" / "orch"


def _seen(name: str, minutes_ago: float) -> None:
    ts = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()
    with session() as conn:
        conn.execute("INSERT INTO agents(name,last_seen,requests) VALUES(?,?,1) ON CONFLICT(name) DO UPDATE SET "
                     "last_seen=excluded.last_seen", (name, ts))


@pytest.fixture()
def team(client):
    """Equipo controlado: los agentes de la sesión quedan deshabilitados (sin reasignar sus tareas) y se restauran."""
    prev = settings.load()
    settings.update({"auto_assign": True, "disabled_agents": ["Claude Code", "Antigravity", "OpenCode"]})
    made: list[str] = []

    def add(name, roles, *, active=True, disabled=False):
        r = client.post("/api/agents/config", json={"name": name, "roles": roles, "delivery": "manual"})
        assert r.status_code == 201, r.text
        made.append(name)
        _seen(name, 1 if active else 240)
        if disabled:
            settings.update({"disabled_agents": [*settings.load()["disabled_agents"], name]})
        return name

    yield add
    for n in made:
        client.delete(f"/api/agents/config/{n}")
    settings.update({"auto_assign": prev.get("auto_assign", False), "disabled_agents": prev.get("disabled_agents", [])})


def _task(client, title, **extra):
    r = client.post("/api/tasks", json={"project_id": "alpha", "title": title, **extra}, headers=PANEL)
    assert r.status_code == 201, r.text
    return r.json()


def _logs(client, tid):
    return client.get(f"/api/tasks/{tid}").json()["logs"]


def test_infer_role_from_files_and_title():
    assert infer_role("feature", "x", ["README.md", "docs/guia.md"]) == "docs"
    assert infer_role("feature", "x", [".github/workflows/ci.yml", "start.sh"]) == "devops"
    assert infer_role("bugfix", "x", ["backend/tests/test_a.py"]) == "tester"
    assert infer_role("feature", "x", ["backend/app/a.py", "README.md"]) == "developer"
    assert infer_role("feature", "Alinear README y documentación", []) == "docs"
    assert infer_role("bugfix", "Arreglar el login", []) == "developer"


def test_ca01_assigns_to_active_agent_with_role_and_least_load(client, team):
    dev1, dev2 = team("Dev1-108", ["developer"]), team("Dev2-108", ["developer"])
    for i in range(2):
        _task(client, f"carga {i}", agent=dev1)
    t = _task(client, "Paginar pedidos")
    assert (t["agent"], t["required_role"]) == (dev2, "developer")
    assert any(lg["kind"] == "decision" and f"Asignada a {dev2}" in lg["message"] for lg in _logs(client, t["id"]))
    inbox = client.get("/api/inbox", params={"agent": dev2, "task_id": t["id"]}).json()
    assert inbox and "Te he asignado" in inbox[0]["body"] and inbox[0]["sender"] == "Spec2Ship"


def test_ca02_role_inactive_goes_to_available_active_agent(client, team):
    team("Docs1-108", ["docs"], active=False)
    busy, free = team("Busy-108", ["developer"]), team("Free-108", ["developer"])
    _task(client, "en curso", agent=busy, status="in_progress")
    t = _task(client, "Guía de instalación", required_role="docs")
    assert t["agent"] == free
    assert "inactivos" in next(lg["message"] for lg in _logs(client, t["id"]) if lg["kind"] == "decision")


def test_ca03_no_active_agents_goes_to_inactive_with_role_never_disabled(client, team):
    team("DisabledDev-108", ["developer"], active=True, disabled=True)
    sleepy = team("Sleepy-108", ["developer"], active=False)
    assert _task(client, "Arreglar el login")["agent"] == sleepy
    nobody = _task(client, "Pipeline nuevo", required_role="devops")
    assert nobody["agent"] == ""
    assert any(lg["level"] == "warn" and "Sin asignar" in lg["message"] for lg in _logs(client, nobody["id"]))


def test_ca04_explicit_agent_and_auto_assign_off_are_respected(client, team):
    team("Dev5-108", ["developer"])
    assert _task(client, "Explícita", agent="Antigravity")["agent"] == "Antigravity"
    settings.update({"auto_assign": False})
    assert _task(client, "Sin asignación")["agent"] == ""
    r = client.post("/api/tasks", json={"project_id": "alpha", "title": "Rol raro", "required_role": "astronauta"}, headers=PANEL)
    assert r.status_code == 422 and "Rol" in r.json()["detail"]


def test_ca05_file_locks_conflict_for_other_agents_only_and_release(client, root):
    plan = "## 2. Alcance Técnico e Impacto\n\n- **Archivos a crear / modificar:**\n  - `lib/feature/` y `lib/main.dart`\n"
    t1 = _task(client, "Reserva", agent="LockA-108", status="in_progress", plan=plan)
    repo = root / "repos" / "alpha"
    check = lambda agent, files: client.post("/api/tasks/file-locks/check", json={  # noqa: E731
        "project_id": "alpha", "agent": agent, "files": files}).json()
    r = check("LockB-108", ["lib/main.dart", str(repo / "lib" / "feature" / "x.dart"), "lib/otro.dart"])
    assert not r["ok"] and {c["path"] for c in r["conflicts"]} == {"lib/main.dart", "lib/feature/x.dart"}
    assert all(c["agent"] == "LockA-108" and c["task_id"] == t1["id"] for c in r["conflicts"])
    assert check("LockA-108", ["lib/main.dart"])["ok"]  # sus propios archivos no son conflicto
    claimed = client.post(f"/api/tasks/{t1['id']}/files", json={"files": ["lib/extra.dart"]}).json()
    assert "lib/extra.dart" in claimed["files"]
    locks = client.get("/api/tasks/file-locks", params={"project_id": "alpha", "exclude_agent": "LockB-108"}).json()["locks"]
    assert {"lib/feature/", "lib/main.dart", "lib/extra.dart"} <= {lk["path"] for lk in locks if lk["task_id"] == t1["id"]}
    # Al empezar otra tarea cuyo plan toca esos archivos, claim avisa
    t2 = _task(client, "Otra", complexity="low")
    client.post(f"/api/tasks/{t2['id']}/plan", json={"plan": plan.replace("lib/feature/", "lib/b.dart")})
    r = client.post("/api/actions/claim", json={"task_id": t2["id"], "agent": "LockB-108"})
    assert r.status_code == 200 and any("lib/main.dart" in w for w in r.json()["warnings"])
    client.patch(f"/api/tasks/{t2['id']}", json={"status": "done"}, headers=PANEL)
    client.patch(f"/api/tasks/{t1['id']}", json={"status": "done"}, headers=PANEL)
    assert check("LockB-108", ["lib/main.dart"])["ok"]  # la reserva se libera al salir de implementación


def test_ca06_git_guard_is_global_respects_foreign_hooks_and_never_blocks_without_backend(client, root):
    beta_hook = root / "repos" / "beta" / ".git" / "hooks" / "pre-commit"
    beta_hook.write_text("#!/bin/sh\necho mio\n")
    r = client.put("/api/git-guard", json={"enabled": True})
    assert r.status_code == 200 and r.json()["enabled"], r.text
    by_id = {s["id"]: s for s in r.json()["projects"]}
    assert by_id["alpha"]["enabled"] and not by_id["beta"]["enabled"]  # el hook ajeno de beta no se toca
    assert r.json()["foreign_hooks"] == ["Beta"] and "files check --staged" in r.json()["manual_line"]
    assert beta_hook.read_text() == "#!/bin/sh\necho mio\n"
    alpha_hook = Path(by_id["alpha"]["hook"])
    hook_text = alpha_hook.read_text()
    assert "spec2ship-git-guard" in hook_text and os.access(alpha_hook, os.X_OK)
    # Llama al CLI real (no al lanzador), sin -p (detecta el proyecto por la carpeta) y solo bloquea con la salida 3
    from app.modules.tasks import git_guard
    assert f'"{git_guard.ORCH_CLI.as_posix()}" files check --staged' in hook_text
    assert git_guard.ORCH_CLI.read_text(encoding="utf-8").startswith("#!/usr/bin/env python3")  # el CLI, no un lanzador bash
    assert " -p " not in hook_text and "-eq 3 ] && exit 1" in hook_text
    alpha = root / "repos" / "alpha"
    env_down = {**os.environ, "ORCH_API": "http://127.0.0.1:9", "ORCH_AGENT": "LockB-108", "ORCH_ROOT": str(root)}
    res = subprocess.run(["sh", str(alpha_hook)], cwd=alpha, env=env_down, capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stdout + res.stderr  # sin backend, el commit no se bloquea
    # Un proyecto registrado con la protección activada también la recibe
    repo = root / "repos" / "gamma-108"
    repo.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    assert client.post("/api/projects", json={"id": "gamma-108", "name": "Gamma", "path": str(repo)}).status_code == 201
    assert "spec2ship-git-guard" in (repo / ".git" / "hooks" / "pre-commit").read_text()
    assert client.get("/api/git-guard").json()["enabled"] is True
    # Al desactivarla se quitan los suyos y el ajeno sigue igual
    off = client.put("/api/git-guard", json={"enabled": False}).json()
    assert off["enabled"] is False and not alpha_hook.exists() and not (repo / ".git" / "hooks" / "pre-commit").exists()
    assert beta_hook.read_text() == "#!/bin/sh\necho mio\n"
    beta_hook.unlink()
    # Con el backend parado, el hook no bloquea el commit
    beta = root / "repos" / "beta"
    (beta / "lib" / "main.dart").write_text("void main() { print(1); }\n")
    subprocess.run(["git", "-C", str(beta), "add", "lib/main.dart"], check=True)
    env = {**os.environ, "ORCH_API": "http://127.0.0.1:9", "ORCH_AGENT": "LockB-108", "ORCH_ROOT": str(root)}
    res = subprocess.run([sys.executable, str(ORCH), "-p", "beta", "files", "check", "--staged"], cwd=beta, env=env,
                         capture_output=True, text=True, timeout=60)
    assert res.returncode == 0 and "el commit sigue" in res.stdout, res.stdout + res.stderr
    subprocess.run(["git", "-C", str(beta), "reset", "-q", "lib/main.dart"], check=True)
    subprocess.run(["git", "-C", str(beta), "checkout", "-q", "lib/main.dart"], check=True)


def test_ca07_disabled_agent_tasks_go_to_available_agent_with_handoff(client, team):
    old, new = team("Old-108", ["developer"]), team("New-108", ["developer"])
    t = _task(client, "Implementación a medias", agent=old, status="in_progress", files=["lib/x.dart"],
              plan="1. Paso uno\n2. Paso dos")
    sub = client.post(f"/api/tasks/{t['id']}/subtasks", json={"title": "Paso 2", "agent": old}).json()
    r = client.patch(f"/api/agents/{old}", json={"enabled": False})
    # también se mueven las tareas sin asignar de otros tests que Old-108 recogió al añadirse con el rol (CA-10)
    assert r.status_code == 200 and t["id"] in [m["id"] for m in r.json()["reassigned"]]
    after = client.get(f"/api/tasks/{t['id']}").json()
    assert (after["agent"], after["status"], after["plan"], after["files"]) == (new, "in_progress", t["plan"], ["lib/x.dart"])
    assert client.get(f"/api/tasks/{sub['id']}").json()["agent"] == new
    h = next(lg for lg in after["logs"] if lg["kind"] == "handoff")
    assert h["data"]["from"] == old and h["data"]["to"] == new and h["data"]["reason"] == "agente deshabilitado"
    inbox = client.get("/api/inbox", params={"agent": new, "task_id": t["id"]}).json()
    assert inbox and "Heredas" in inbox[0]["body"]
    assert client.get("/api/agents").json()["agents"] and next(
        a for a in client.get("/api/agents").json()["agents"] if a["name"] == old)["state"] == "disabled"


def test_ca08_next_prefers_blocker_then_task_in_progress(client):
    client.post("/api/projects", json={"id": "nx-108", "name": "nx108", "path": "/tmp/nx-108-s2s108"})

    def mk(title, **extra):
        t = client.post("/api/tasks", json={"project_id": "nx-108", "title": title, "priority": "medium",
                                            "complexity": "medium", "agent": "NB-108", "plan": "1. Hacer", **extra}).json()
        return t

    inherited = mk("heredada", status="in_progress")
    blocker = mk("bloqueante")
    other = client.post("/api/tasks", json={"project_id": "nx-108", "title": "bloqueada", "agent": "Otro-108"}).json()
    client.post(f"/api/tasks/{other['id']}/deps", json={"depends_on_id": blocker["id"]})
    r = client.get("/api/tasks/next", params={"project_id": "nx-108", "agent": "NB-108"}).json()
    assert r["task"]["id"] == blocker["id"] and "desbloquea" in r["reason"]
    client.delete(f"/api/tasks/{other['id']}/deps/{blocker['id']}")
    r = client.get("/api/tasks/next", params={"project_id": "nx-108", "agent": "NB-108"}).json()
    assert r["task"]["id"] == inherited["id"] and "ya estaba en curso" in r["reason"]


def test_ca09_missing_required_role_is_added_and_backfilled(tmp_path):
    import sqlite3

    from sqlalchemy import MetaData, create_engine

    from app.db.models import Base
    from app.db.upgrade import add_missing_columns

    md = MetaData()
    for table in Base.metadata.sorted_tables:
        table.to_metadata(md)
    md.tables["tasks"]._columns.remove(md.tables["tasks"].c.required_role)
    db = tmp_path / "old.db"
    eng = create_engine(f"sqlite:///{db}")
    md.create_all(eng)
    con = sqlite3.connect(db)
    con.execute("INSERT INTO projects(id,name,path,created_at,updated_at) VALUES('p','p','/tmp/p','x','x')")
    for title, files, agent in (("Revisar la documentación", "[]", "OpenCode"), ("API", '["README.md"]', ""),
                                ("Login", '["app/login.py"]', "Claude Code")):
        con.execute("INSERT INTO tasks(project_id,title,files,agent,created_at,updated_at) VALUES('p',?,?,?,'x','x')",
                    (title, files, agent))
    con.commit()
    con.close()
    with eng.begin() as conn:
        assert add_missing_columns(conn) == ["tasks.required_role"]
    got = list(sqlite3.connect(db).execute("SELECT required_role, agent FROM tasks ORDER BY id"))
    assert got == [("docs", "OpenCode"), ("docs", ""), ("developer", "Claude Code")]


def test_ca06_startup_turns_global_on_if_hooks_were_installed_per_project(client, root):
    from app.modules.tasks import git_guard

    settings.update({"git_guard": False})
    alpha = {"id": "alpha", "name": "Alpha", "path": str(root / "repos" / "alpha")}
    hook = root / "repos" / "alpha" / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\n# spec2ship-git-guard versión antigua\nexit 1\n")
    git_guard.refresh_on_startup()
    assert settings.load()["git_guard"] is True
    assert "-eq 3 ] && exit 1" in hook.read_text()  # reescrito con la versión actual
    assert client.put("/api/git-guard", json={"enabled": False}).json()["enabled"] is False
    assert not hook.exists() and git_guard._status(alpha)["enabled"] is False
    git_guard.refresh_on_startup()  # apagado y sin hooks: sigue apagado
    assert settings.load()["git_guard"] is False


def test_ca10_role_change_assigns_pending_tasks_the_new_role_covers(client, team):
    """Al dar a un agente un rol, recibe las tareas sin empezar de ese rol que estaban sin asignar o que la asignación
    automática había dado a otro agente sin el rol; las asignadas a mano y las que están en curso no se mueven. Al quitarle
    el rol, las suyas sin empezar pasan a otro agente que lo tenga."""
    dev = team("DevA-108", ["developer"])
    writer = team("Writer-108", ["developer"], active=False)
    auto = _task(client, "Documentar la API de pagos", required_role="docs")
    assert auto["agent"] == dev  # nadie tenía el rol docs: fue al agente activo disponible
    manual = _task(client, "Guía de instalación", required_role="docs", agent=dev)
    settings.update({"auto_assign": False})
    loose = _task(client, "README del módulo de pedidos", required_role="docs")
    settings.update({"auto_assign": True})
    assert loose["agent"] == ""
    busy = _task(client, "Changelog de diciembre", required_role="docs")
    with session() as conn:
        conn.execute("UPDATE tasks SET status='in_progress' WHERE id=?", (busy["id"],))
    code = _task(client, "Paginar pedidos", required_role="developer")

    r = client.put(f"/api/agents/config/{writer}", json={"roles": ["docs"]})
    assert r.status_code == 200, r.text
    moved = {t["id"] for t in r.json()["reassigned"]}  # (y las de docs sin asignar que dejaron otros tests)
    assert {auto["id"], loose["id"]} <= moved and not moved & {manual["id"], busy["id"], code["id"]}
    agent_of = lambda t: client.get(f"/api/tasks/{t['id']}").json()["agent"]  # noqa: E731
    assert (agent_of(auto), agent_of(loose)) == (writer, writer)
    assert (agent_of(manual), agent_of(busy), agent_of(code)) == (dev, dev, code["agent"])
    assert any(f"Asignada a {writer}: {writer} ahora tiene el rol docs" in lg["message"] for lg in _logs(client, auto["id"]))
    assert client.get("/api/inbox", params={"agent": writer, "task_id": auto["id"]}).json()

    # Pierde el rol: sus tareas sin empezar pasan a otro agente con el rol; sin nadie más con él, se quedan.
    docs2 = team("Docs2-108", ["docs"])
    r = client.put(f"/api/agents/config/{writer}", json={"roles": ["developer"]})
    assert {auto["id"], loose["id"]} <= {t["id"] for t in r.json()["reassigned"]}
    assert (agent_of(auto), agent_of(loose)) == (docs2, docs2)
    client.put(f"/api/agents/config/{docs2}", json={"roles": ["developer"]})  # nadie más con docs: se quedan con docs2
    assert agent_of(auto) == docs2


def test_disabled_agent_falls_back_to_any_enabled_agent_regardless_of_role(client, team):
    """Al deshabilitar un agente, si ningún habilitado tiene el rol (aunque esté inactivo), se asigna al disponible."""
    ops = team("Ops-108", ["devops"], active=True)
    sleepy = team("SleepyOther-108", ["designer"], active=False)
    t = _task(client, "Pipeline de despliegue", required_role="devops", agent=ops, status="in_progress")

    r = client.patch(f"/api/agents/{ops}", json={"enabled": False})
    assert r.status_code == 200
    assert t["id"] in [m["id"] for m in r.json()["reassigned"]]
    after = client.get(f"/api/tasks/{t['id']}").json()
    assert after["agent"] == sleepy
    assert any(lg["kind"] == "handoff" and lg["data"]["to"] == sleepy for lg in after["logs"])


def test_disabled_tasks_stay_until_an_agent_is_reenabled_then_reassign(client, team):
    """Si no hay ningún agente habilitado, las tareas se quedan como están; al habilitar uno, pasan a él."""
    a1 = team("SoloA-108", ["devops"], active=True)
    a2 = team("SoloB-108", ["designer"], active=False, disabled=True)
    t = _task(client, "Script de despliegue", required_role="devops", agent=a1, status="in_progress")

    # Se deshabilita el único agente disponible: no hay nadie más, la tarea se queda con a1
    r_off = client.patch(f"/api/agents/{a1}", json={"enabled": False})
    assert r_off.status_code == 200
    assert r_off.json()["reassigned"] == []
    assert client.get(f"/api/tasks/{t['id']}").json()["agent"] == a1

    # Al habilitar a2 (aunque tenga otro rol y esté inactivo), recoge automáticamente la tarea de a1
    r_on = client.patch(f"/api/agents/{a2}", json={"enabled": True})
    assert r_on.status_code == 200
    assert t["id"] in [m["id"] for m in r_on.json()["reassigned"]]
    after = client.get(f"/api/tasks/{t['id']}").json()
    assert after["agent"] == a2
    assert any(lg["kind"] == "handoff" and lg["data"]["from"] == a1 and lg["data"]["to"] == a2 for lg in after["logs"])


def test_reenabling_agent_with_matching_role_reclaims_fallback_tasks(client, team):
    """Al reactivar un agente que cubre el rol, recupera las tareas que pasaron por respaldo a un agente sin ese rol."""
    ops = team("OpsBack-108", ["devops"], active=True)
    backup = team("Backup-108", ["designer"], active=True)
    t_prog = _task(client, "Deploy prod", required_role="devops", agent=ops, status="in_progress")
    t_test = _task(client, "Verificar CI", required_role="devops", agent=ops, status="testing")
    t_manual = _task(client, "Manual en backup", required_role="devops", agent=backup, status="pending")

    # 1. Al deshabilitar ops, sus tareas pasan a backup por respaldo
    r_off = client.patch(f"/api/agents/{ops}", json={"enabled": False})
    assert r_off.status_code == 200
    assert client.get(f"/api/tasks/{t_prog['id']}").json()["agent"] == backup
    assert client.get(f"/api/tasks/{t_test['id']}").json()["agent"] == backup

    # 2. Al volver a habilitar ops, recupera las tareas de su rol que backup tenía como respaldo (no la manual)
    r_on = client.patch(f"/api/agents/{ops}", json={"enabled": True})
    assert r_on.status_code == 200
    moved_ids = {m["id"] for m in r_on.json()["reassigned"]}
    assert {t_prog["id"], t_test["id"]} <= moved_ids
    assert t_manual["id"] not in moved_ids
    assert client.get(f"/api/tasks/{t_prog['id']}").json()["agent"] == ops
    assert client.get(f"/api/tasks/{t_test['id']}").json()["agent"] == ops
    assert client.get(f"/api/tasks/{t_manual['id']}").json()["agent"] == backup
