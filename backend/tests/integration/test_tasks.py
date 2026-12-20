"""Tareas: alta, código sugerido, edición, subtareas, revisión del plan y bloqueo de `claim`."""


def _new(client, **kw):
    body = {"project_id": "alpha", "title": "Tarea de prueba", **kw}
    r = client.post("/api/tasks", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_next_code_follows_latest_prefix(client):
    assert client.get("/api/tasks/next-code", params={"project_id": "beta"}).json()["code"] == "BET-001"
    _new(client, code="AL-009")
    _new(client, code="AL-010")
    assert client.get("/api/tasks/next-code", params={"project_id": "alpha"}).json()["code"] == "AL-011"


def test_next_code_supports_digits_in_prefix(client):
    _new(client, code="S2S-001")
    _new(client, code="S2S-025")
    r = client.get("/api/tasks/next-code", params={"project_id": "alpha"}).json()
    assert r["code"] == "S2S-026" and r["prefix"] == "S2S-"


def test_duplicate_code_is_rejected(client):
    _new(client, code="DUP-001")
    assert client.post("/api/tasks", json={"project_id": "alpha", "title": "x", "code": "DUP-001"}).status_code == 409


def test_edit_and_subtasks(client):
    t = _new(client, title="Original")
    r = client.patch(f"/api/tasks/{t['id']}", json={"title": "Editada", "priority": "low", "tags": ["ui"], "note": "desde test"})
    assert r.json()["title"] == "Editada" and r.json()["tags"] == ["ui"]
    s = client.post(f"/api/tasks/{t['id']}/subtasks", json={"title": "Sub A"}).json()
    client.patch(f"/api/tasks/{s['id']}", json={"status": "done"})
    full = client.get(f"/api/tasks/{t['id']}").json()
    assert [x["status"] for x in full["subtasks"]] == ["done"]


def test_plan_review_gate(client):
    client.patch("/api/settings", json={"plan_review": "high"})
    # S2S-107: la aprobación la decide la complejidad, no la prioridad
    t = _new(client, priority="low", complexity="high")
    client.post(f"/api/tasks/{t['id']}/plan", json={"plan": "1. Dominio", "agent": "Claude Code"})
    assert client.get(f"/api/tasks/{t['id']}").json()["review_state"] == "pending_review"
    assert client.post("/api/actions/claim", json={"task_id": t["id"], "agent": "Claude Code"}).status_code == 409
    client.post(f"/api/tasks/{t['id']}/review", json={"decision": "changes", "comment": "Añade caché"})
    assert client.post("/api/actions/claim", json={"task_id": t["id"], "agent": "Claude Code"}).status_code == 409
    inbox = client.get("/api/inbox", params={"agent": "Claude Code"}).json()
    assert any(m["kind"] == "changes" and "caché" in m["body"] for m in inbox)
    client.post(f"/api/tasks/{t['id']}/plan", json={"plan": "1. Dominio\n2. Caché", "agent": "Claude Code"})
    client.post(f"/api/tasks/{t['id']}/review", json={"decision": "approve"})
    r = client.post("/api/actions/claim", json={"task_id": t["id"], "agent": "Claude Code"})
    assert r.status_code == 200 and r.json()["status"] == "in_progress"


def test_low_complexity_needs_no_review(client):
    t = _new(client, priority="critical", complexity="low")
    client.post(f"/api/tasks/{t['id']}/plan", json={"plan": "x", "agent": "Claude Code"})
    assert client.get(f"/api/tasks/{t['id']}").json()["review_state"] == ""


def test_delete(client):
    t = _new(client)
    assert client.delete(f"/api/tasks/{t['id']}").status_code == 200
    assert client.get(f"/api/tasks/{t['id']}").status_code == 404


def test_task_commits_and_repo_task_links(client, root):
    from conftest import _git

    repo = root / "repos" / "commits-demo"
    (repo / "lib").mkdir(parents=True)
    (repo / "lib" / "a.dart").write_text("void a() {}\n")
    _git(repo, "init", "-q", "-b", "dev")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "chore: inicio")
    (repo / "lib" / "b.dart").write_text("void b() {}\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "feat(CD-5): primer cambio")
    (repo / "lib" / "c.dart").write_text("void c() {}\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "fix: detalle menor\n\nRelacionado con cd-5 en el cuerpo")
    (repo / "lib" / "d.dart").write_text("void d() {}\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "feat(CD-50): otra tarea distinta")
    for idx in range(3):
        (repo / "lib" / f"extra_{idx}.dart").write_text(f"void e{idx}() {{}}\n")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", f"chore(CD-50): seguimiento {idx}")

    assert client.post("/api/projects", json={"id": "commits-demo", "name": "Commits Demo", "path": str(repo)}).status_code in (200, 201)
    t5 = _new(client, project_id="commits-demo", code="CD-5", title="Tarea 5")
    t50 = _new(client, project_id="commits-demo", code="CD-50", title="Tarea 50")
    t_no_code = _new(client, project_id="commits-demo", title="Sin código")

    # Incluso con limit=2 y 4 commits más recientes de CD-50, siguen saliendo los 2 de CD-5.
    r5 = client.get(f"/api/tasks/{t5['id']}/commits", params={"limit": 2})
    assert r5.status_code == 200
    body5 = r5.json()
    assert body5["code"] == "CD-5" and body5["is_git"] is True
    subjects5 = [c["subject"] for c in body5["commits"]]
    assert subjects5 == ["fix: detalle menor", "feat(CD-5): primer cambio"]

    r50 = client.get(f"/api/tasks/{t50['id']}/commits").json()
    assert len(r50["commits"]) == 4 and "feat(CD-50): otra tarea distinta" in [c["subject"] for c in r50["commits"]]

    r_none = client.get(f"/api/tasks/{t_no_code['id']}/commits").json()
    assert r_none["code"] is None and r_none["commits"] == []

    # Una tarea sin código sí vincula commits que mencionen #<id> o hashes explícitos en PATCH, junto con sus archivos.
    t_hash = _new(client, project_id="commits-demo", title="Por hash")
    (repo / "lib" / "by_id.dart").write_text("void id() {}\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", f"feat: cambio por id (#{t_hash['id']})")
    r_id = client.get(f"/api/tasks/{t_hash['id']}/commits").json()
    assert len(r_id["commits"]) == 1
    assert "lib/by_id.dart" in r_id["files"]

    assert client.get("/api/tasks/999999/commits").status_code == 404

    # En /api/repo/{id} los commits incluyen las tareas detectadas y el mapa task_codes.
    repo_data = client.get("/api/repo/commits-demo").json()
    assert repo_data["task_codes"]["CD-5"] == t5["id"]
    assert repo_data["task_codes"]["CD-50"] == t50["id"]
    by_subj = {c["subject"]: c["tasks"] for c in repo_data["commits"]}
    assert by_subj["feat(CD-5): primer cambio"] == [{"id": t5["id"], "code": "CD-5"}]
    assert by_subj["feat(CD-50): otra tarea distinta"] == [{"id": t50["id"], "code": "CD-50"}]
    assert by_subj["chore: inicio"] == []

    # Proyecto sin .git devuelve is_git=False y lista vacía.
    plain = root / "repos" / "nogit-demo"
    plain.mkdir(parents=True)
    assert client.post("/api/projects", json={"id": "nogit-demo", "name": "Sin Git", "path": str(plain)}).status_code in (200, 201)
    t_ng = _new(client, project_id="nogit-demo", code="NG-1", title="Sin repo")
    r_ng = client.get(f"/api/tasks/{t_ng['id']}/commits").json()
    assert r_ng["is_git"] is False and r_ng["commits"] == []


def test_bulk_update_tasks(client):
    a = _new(client, title="Lote A", status="pending", agent="")
    b = _new(client, title="Lote B", status="pending", agent="")
    r = client.post("/api/tasks/bulk", json={"ids": [a["id"], b["id"]], "status": "in_progress", "agent": "Antigravity"})
    assert r.status_code == 200 and r.json()["updated"] == 2
    for tid in (a["id"], b["id"]):
        t = client.get(f"/api/tasks/{tid}").json()
        assert t["status"] == "in_progress" and t["agent"] == "Antigravity"
    assert client.post("/api/tasks/bulk", json={"ids": [], "status": "done"}).status_code == 400


def test_task_dependencies_and_dashboard_attention(client):
    dep = _new(client, code="DP-001", title="Base de datos lista")
    blocked = _new(client, code="DP-002", title="Pantalla dependiente")

    # Auto-dependencia rechazada
    assert client.post(f"/api/tasks/{blocked['id']}/deps", json={"depends_on_id": blocked["id"]}).status_code == 400

    # Añadir dependencia
    r = client.post(f"/api/tasks/{blocked['id']}/deps", json={"depends_on_id": dep["id"]})
    assert r.status_code == 201 and [d["id"] for d in r.json()["blocked_by"]] == [dep["id"]]

    # Ciclo rechazado
    assert client.post(f"/api/tasks/{dep['id']}/deps", json={"depends_on_id": blocked["id"]}).status_code == 409

    # Aparece en /api/tasks, en detalle y en avisos del dashboard
    listed = next(x for x in client.get("/api/tasks", params={"project_id": "alpha"}).json() if x["id"] == blocked["id"])
    assert [d["code"] for d in listed["blocked_by"]] == ["DP-001"]
    detail = client.get(f"/api/tasks/{blocked['id']}").json()
    assert [d["code"] for d in detail["blocked_by"]] == ["DP-001"]
    dash = client.get("/api/dashboard", params={"projects": "alpha"}).json()
    assert any(a["kind"] == "BLOQUEADA" and a["task_id"] == blocked["id"] and "DP-001" in a["sub"] for a in dash["attention"])

    # Al completar la dependencia, deja de bloquear
    client.patch(f"/api/tasks/{dep['id']}", json={"status": "in_progress"})
    client.patch(f"/api/tasks/{dep['id']}", json={"status": "done"})
    listed2 = next(x for x in client.get("/api/tasks", params={"project_id": "alpha"}).json() if x["id"] == blocked["id"])
    assert listed2["blocked_by"] == []
    dash2 = client.get("/api/dashboard", params={"projects": "alpha"}).json()
    assert not any(a["kind"] == "BLOQUEADA" and a["task_id"] == blocked["id"] for a in dash2["attention"])

    # Eliminar dependencia
    d_del = client.delete(f"/api/tasks/{blocked['id']}/deps/{dep['id']}")
    assert d_del.status_code == 200 and d_del.json()["blocked_by"] == []


def test_closing_with_open_dependencies_requires_reason(client):
    # S2S-097 CA-02: no se cierra con dependencias abiertas sin motivo; con motivo queda en el log
    dep = _new(client, code="CD-001", title="Dependencia")
    task = _new(client, code="CD-002", title="Dependiente")
    client.post(f"/api/tasks/{task['id']}/deps", json={"depends_on_id": dep["id"]})
    # Pasar a in_progress para que la transición hacia done sea válida y dispare el bloqueo por dependencia abierta
    assert client.patch(f"/api/tasks/{task['id']}", json={"status": "in_progress"}).status_code == 200

    r = client.patch(f"/api/tasks/{task['id']}", json={"status": "done"})
    assert r.status_code == 409 and "CD-001 (pending)" in r.json()["detail"]
    assert client.get(f"/api/tasks/{task['id']}").json()["status"] == "in_progress"
    r_en = client.patch(f"/api/tasks/{task['id']}", json={"status": "done"}, headers={"X-Orchestrator-Lang": "en"})
    assert r_en.status_code == 409 and r_en.json()["detail"].startswith("Cannot close: it depends on open tasks (CD-001 (pending)). Close them")

    # Otros cambios de estado no se bloquean
    assert client.patch(f"/api/tasks/{task['id']}", json={"status": "testing"}).status_code == 200
    # El lote rechaza con 409 si todas las tareas quedan bloqueadas
    bulk_resp = client.post("/api/tasks/bulk", json={"ids": [task["id"]], "status": "done"})
    assert bulk_resp.status_code == 409 and "CD-001 (pending)" in bulk_resp.json()["detail"]

    forced = client.patch(f"/api/tasks/{task['id']}", json={"status": "done", "force_reason": "Solo falta una prueba manual"})
    assert forced.status_code == 200 and forced.json()["status"] == "done"
    logs = client.get(f"/api/tasks/{task['id']}").json()["logs"]
    assert any(lg["level"] == "warn" and "CD-001" in lg["message"] and "Solo falta una prueba manual" in lg["message"] for lg in logs)

    # Una vez cerrada la dependencia, se cierra sin motivo
    other = _new(client, code="CD-003", title="Otra dependiente")
    client.post(f"/api/tasks/{other['id']}/deps", json={"depends_on_id": dep["id"]})
    client.patch(f"/api/tasks/{dep['id']}", json={"status": "in_progress"})
    client.patch(f"/api/tasks/{dep['id']}", json={"status": "done"})
    client.patch(f"/api/tasks/{other['id']}", json={"status": "in_progress"})
    assert client.patch(f"/api/tasks/{other['id']}", json={"status": "done"}).status_code == 200


def test_reopening_a_task_warns_closed_dependents_and_list_splits_states(client):
    # S2S-097 CA-03/CA-04
    client.delete("/api/notifications")
    dep = _new(client, code="RO-001", title="Habilitadora", status="done")
    closed = _new(client, code="RO-002", title="Cerrada dependiente")
    client.post(f"/api/tasks/{closed['id']}/deps", json={"depends_on_id": dep["id"]})
    assert client.patch(f"/api/tasks/{closed['id']}", json={"status": "in_progress"}).status_code == 200
    assert client.patch(f"/api/tasks/{closed['id']}", json={"status": "done"}).status_code == 200

    client.patch(f"/api/tasks/{dep['id']}", json={"status": "testing", "note": "Reabierta por auditoría"})

    logs = client.get(f"/api/tasks/{closed['id']}").json()["logs"]
    assert any(lg["level"] == "warn" and "RO-001" in lg["message"] and "reabierto" in lg["message"] for lg in logs)
    notifs = client.get("/api/notifications").json()
    items = notifs["notifications"]
    assert any(n["task_id"] == closed["id"] and n["level"] == "warn" for n in items)

    listed = next(x for x in client.get("/api/tasks", params={"project_id": "alpha"}).json() if x["id"] == closed["id"])
    assert listed["blocked_by"] == []
    assert [d["code"] for d in listed["reopened_deps"]] == ["RO-001"]
    dash = client.get("/api/dashboard", params={"projects": "alpha"}).json()
    assert not any(a["kind"] == "BLOQUEADA" and a["task_id"] == closed["id"] for a in dash["attention"])
