"""Tests para el módulo de notificaciones locales (API + triggers en tareas/relevos/avisos)."""


def test_notifications_crud_and_task_done_trigger(client):
    # Limpiar estado inicial
    client.delete("/api/notifications")

    # 1. Crear una tarea y marcarla como completada -> genera notificación automática
    t = client.post("/api/tasks", json={
        "project_id": "alpha",
        "title": "Implementar notificaciones locales",
        "agent": "Antigravity",
        "estimated_hours": 3.0,
    }).json()
    client.patch(f"/api/tasks/{t['id']}", json={"status": "in_progress", "agent": "Antigravity"})
    client.patch(f"/api/tasks/{t['id']}", json={"status": "done", "agent": "Antigravity"})

    res = client.get("/api/notifications").json()
    assert res["unread"] >= 1
    assert any(n["kind"] == "task_done" and n["task_id"] == t["id"] for n in res["notifications"])

    nid = res["notifications"][0]["id"]

    # 2. Marcar como leída
    r_read = client.post(f"/api/notifications/{nid}/read")
    assert r_read.status_code == 200
    assert r_read.json()["read_at"] is not None

    # 3. Crear notificación manual vía API y marcar todas como leídas
    c = client.post("/api/notifications", json={
        "title": "Aviso web",
        "body": "Build completado",
        "kind": "web",
        "level": "success",
    })
    assert c.status_code == 201
    assert client.post("/api/notifications/read-all").json()["marked"] >= 1
    assert client.get("/api/notifications").json()["unread"] == 0

    # 4. Eliminar una y limpiar todas
    assert client.delete(f"/api/notifications/{c.json()['id']}").status_code == 200
    assert client.delete("/api/notifications").status_code == 200
    assert client.get("/api/notifications").json()["notifications"] == []
