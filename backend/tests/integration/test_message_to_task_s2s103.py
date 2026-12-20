"""Pruebas de integración para S2S-103: convertir una orientación del chat en tarea desde el panel."""
import uuid
import pytest


@pytest.fixture
def project(client, tmp_path):
    pid = f"p103_{uuid.uuid4().hex[:6]}"
    repo = tmp_path / pid
    repo.mkdir()
    r = client.post("/api/projects", json={"id": pid, "name": "Demo 103", "path": str(repo)})
    assert r.status_code == 201, r.text
    return pid


def test_convert_user_message_to_new_task_links_and_delivers(client, project):
    # Usuario envía orientación sin tarea a Antigravity
    r_msg = client.post("/api/messages", json={
        "body": "Agregar filtro por fecha en el historial de transferencias",
        "sender": "Usuario",
        "recipient": "Antigravity",
        "project_id": project,
    })
    assert r_msg.status_code == 201
    msg = r_msg.json()
    assert msg["task_id"] is None

    # Se marca como leído antes de convertir para comprobar que al vincularse se re-entrega con task_id
    client.post("/api/inbox/read", json={"reader": "Antigravity", "ids": [msg["id"]]})

    # CA-01 & CA-02: convertir mensaje en tarea nueva
    r_conv = client.post(f"/api/messages/{msg['id']}/convert-to-task", json={
        "mode": "create",
        "project_id": project,
        "title": "Filtro por fecha en historial de transferencias",
        "description": "Agregar filtro por fecha en el historial de transferencias",
        "priority": "high",
        "complexity": "medium",
        "agent": "Antigravity",
        "notify_agent": True,
    })
    assert r_conv.status_code == 200, r_conv.text
    data = r_conv.json()
    task = data["task"]
    assert task["project_id"] == project
    assert task["title"] == "Filtro por fecha en historial de transferencias"
    assert task["priority"] == "high"
    assert task["agent"] == "Antigravity"

    # El mensaje queda vinculado a la tarea creada
    updated_msg = data["message"]
    assert updated_msg["task_id"] == task["id"]

    # El agente destino recibe la orientación en su inbox ya con task_id
    r_inbox = client.get("/api/inbox", params={"agent": "Antigravity", "unread": "true"})
    assert r_inbox.status_code == 200
    inbox_items = r_inbox.json()
    matched = [m for m in inbox_items if m["id"] == msg["id"]]
    assert len(matched) == 1
    assert matched[0]["task_id"] == task["id"]


def test_convert_message_reopen_existing_and_add_subtask(client, project):
    # Crear tarea existente y cerrarla (done)
    r_t = client.post("/api/tasks", json={
        "project_id": project,
        "title": "Exportar comprobante PDF",
        "description": "Generar PDF de transferencia",
        "status": "done",
        "agent": "Antigravity",
    })
    assert r_t.status_code == 201
    existing = r_t.json()

    # CA-01: verificar que /api/tasks/similar detecta la tarea existente
    r_sim = client.get("/api/tasks/similar", params={"q": "Exportar comprobante PDF", "project_id": project})
    assert r_sim.status_code == 200
    assert any(it["id"] == existing["id"] for it in r_sim.json()["items"])

    # Reabrir desde un mensaje del chat
    msg1 = client.post("/api/messages", json={
        "body": "El PDF no muestra el número de referencia bancaria",
        "sender": "Usuario",
        "recipient": "Antigravity",
        "project_id": project,
    }).json()

    r_reopen = client.post(f"/api/messages/{msg1['id']}/convert-to-task", json={
        "mode": "reopen",
        "target_task_id": existing["id"],
        "notify_agent": True,
    })
    assert r_reopen.status_code == 200, r_reopen.text
    reopened = r_reopen.json()["task"]
    assert reopened["id"] == existing["id"]
    assert reopened["status"] in ("pending", "in_progress")
    assert r_reopen.json()["message"]["task_id"] == existing["id"]

    # Añadir subtarea desde otro mensaje
    msg2 = client.post("/api/messages", json={
        "body": "Añadir pie de página con sello digital",
        "sender": "Usuario",
        "recipient": "Antigravity",
        "project_id": project,
    }).json()

    r_sub = client.post(f"/api/messages/{msg2['id']}/convert-to-task", json={
        "mode": "subtask",
        "target_task_id": existing["id"],
        "title": "Pie de página con sello digital",
        "notify_agent": True,
    })
    assert r_sub.status_code == 200, r_sub.text
    sub = r_sub.json()["task"]
    assert sub["parent_id"] == existing["id"]
    assert r_sub.json()["message"]["task_id"] == sub["id"]


def test_agent_proposal_confirmed_creates_task_and_notifies_agent(client, project):
    # CA-03: el agente propone la tarea vía mensaje (como hace `orch ask --propose-task`)
    proposal_body = (
        "[Propuesta de tarea: Cachear catálogo de bancos | prioridad: medium | complejidad: low]\n"
        "Detecté llamadas repetidas a /api/v1/banks en cada pantalla."
    )
    msg = client.post("/api/messages", json={
        "body": proposal_body,
        "sender": "Antigravity",
        "recipient": "Usuario",
        "project_id": project,
        "kind": "question",
    }).json()

    r_conv = client.post(f"/api/messages/{msg['id']}/convert-to-task", json={
        "mode": "create",
        "project_id": project,
        "title": "Cachear catálogo de bancos",
        "description": "Detecté llamadas repetidas a /api/v1/banks en cada pantalla.",
        "priority": "medium",
        "complexity": "low",
        "notify_agent": True,
    })
    assert r_conv.status_code == 200, r_conv.text
    data = r_conv.json()
    task = data["task"]
    assert data["message"]["task_id"] == task["id"]
    # Se envía mensaje de confirmación al agente destino vinculado a la tarea
    delivery = data.get("delivery_message")
    assert delivery is not None
    assert delivery["recipient"] == "Antigravity"
    assert delivery["task_id"] == task["id"]
    assert delivery["kind"] == "approval"
    assert delivery["reply_to"] == msg["id"]


def test_wildcard_message_claimed_by_agent_on_read_and_reply(client, project):
    # Mensaje a cualquier agente ('*')
    m1 = client.post("/api/messages", json={
        "body": "Quien pueda, revise el linter",
        "sender": "Usuario",
        "recipient": "*",
        "project_id": project,
    }).json()
    assert m1["recipient"] == "*"

    # Al tomarlo/leerlo Antigravity, queda asignado exclusivamente a Antigravity
    r_read = client.post("/api/inbox/read", json={"reader": "Antigravity", "ids": [m1["id"]]})
    assert r_read.status_code == 200
    conv_ag = client.get("/api/messages", params={"agent": "Antigravity"}).json()
    conv_oc = client.get("/api/messages", params={"agent": "OpenCode"}).json()
    assert any(m["id"] == m1["id"] and m["recipient"] == "Antigravity" for m in conv_ag)
    assert not any(m["id"] == m1["id"] for m in conv_oc)

    # También si otro agente responde directamente a un mensaje '*' sin leerlo antes
    m2 = client.post("/api/messages", json={
        "body": "Revisar métricas de memoria",
        "sender": "Usuario",
        "recipient": "*",
        "project_id": project,
    }).json()
    r_rep = client.post("/api/messages", json={
        "body": "Me encargo yo",
        "sender": "OpenCode",
        "recipient": "Usuario",
        "reply_to": m2["id"],
        "kind": "answer",
    })
    assert r_rep.status_code == 201
    conv_oc2 = client.get("/api/messages", params={"agent": "OpenCode"}).json()
    conv_ag2 = client.get("/api/messages", params={"agent": "Antigravity"}).json()
    assert any(m["id"] == m2["id"] and m["recipient"] == "OpenCode" for m in conv_oc2)
    assert not any(m["id"] == m2["id"] for m in conv_ag2)
