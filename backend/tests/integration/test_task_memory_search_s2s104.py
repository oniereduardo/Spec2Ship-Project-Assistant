"""S2S-104: pruebas de integración de búsqueda de tareas cerradas en hybrid_search y lecciones persistidas."""
from __future__ import annotations

from app.db import row
from app.modules.memory_graph import repository
from app.modules.memory_graph.hybrid_search import hybrid_search_graph
from app.modules.memory_graph.task_memory import module_history, task_summary

PANEL = {"X-Orchestrator-Client": "mission-control"}


def _make_task(client, title: str, *, code: str | None = None, description: str = "", files: list[str] | None = None, status: str = "testing") -> dict:
    payload = {
        "project_id": "alpha",
        "title": title,
        "description": description,
        "files": files or [],
        "agent": "Antigravity",
        "status": status,
    }
    if code:
        payload["code"] = code
    r = client.post("/api/tasks", json=payload, headers=PANEL)
    assert r.status_code == 201, r.text
    return r.json()


def test_ca01_persists_lessons_on_qa_and_done(client) -> None:
    """CA-01: al registrar QA o cerrar (done) se persiste un resumen consolidado en task_lessons."""
    t = _make_task(
        client,
        "Corregir captura SSO de WSO2 DevPortal",
        code="ALP-101",
        description="Evitar concatenación duplicada de cookies AM_ACC_TOKEN_DEFAULT_P2.",
        files=["backend/app/modules/integrations/openapi_sync.py"],
        status="testing",
    )
    client.post(
        f"/api/tasks/{t['id']}/logs",
        json={"kind": "decision", "message": "Enviar Bearer sin Cookie P2 para evitar 401 en WSO2", "agent": "Antigravity"},
    )
    client.post(
        f"/api/tasks/{t['id']}/tests",
        json={"suite": "unit", "status": "failed", "passed": 2, "failed": 1, "output": "FAILED test_sso_cookie", "agent": "Antigravity"},
    )

    qa = client.put(
        f"/api/tasks/{t['id']}/qa-report",
        json={
            "verdict": "BLOQUEADO",
            "summary": "Falla cuando la cookie P2 va duplicada",
            "findings_pending": [{"defect": "Cookie P2 duplicada devuelve 401"}],
            "agent": "Antigravity",
        },
    )
    assert qa.status_code == 200, qa.text

    with repository.session() as conn:
        saved = row(conn.execute("SELECT * FROM task_lessons WHERE task_id=?", (t["id"],)).fetchone())
        assert saved is not None
        assert "Cookie P2 duplicada" in saved["summary"]

    # Cerrar a done actualiza el registro persistido
    r_done = client.patch(f"/api/tasks/{t['id']}", json={"status": "done", "force_reason": "verificado"}, headers=PANEL)
    assert r_done.status_code == 200, r_done.text

    with repository.session() as conn:
        saved_done = row(conn.execute("SELECT * FROM task_lessons WHERE task_id=?", (t["id"],)).fetchone())
        assert saved_done is not None
        assert saved_done["status"] == "done"
        doc = task_summary(conn, t["code"], project_id="alpha")
        assert doc is not None
        assert "## Lecciones" in doc["content"]
        assert len(doc["lessons"]) >= 1


def test_ca02_hybrid_search_finds_closed_task_by_lesson_and_title(client) -> None:
    """CA-02: search_memory_graph (hybrid_search_graph) encuentra tareas cerradas por texto/tema."""
    t = _make_task(
        client,
        "Soportar proxy Basic corporativo en egresos",
        code="ALP-102",
        description="Túnel HTTPS con autenticación Proxy-Authorization Basic.",
        files=["backend/app/modules/integrations/egress.py"],
        status="testing",
    )
    client.post(
        f"/api/tasks/{t['id']}/logs",
        json={"kind": "decision", "message": "Usar SSLContext con CA corporativa para túnel proxy Basic", "agent": "Antigravity"},
    )
    r_done = client.patch(f"/api/tasks/{t['id']}", json={"status": "done", "force_reason": "ok"}, headers=PANEL)
    assert r_done.status_code == 200, r_done.text

    res = hybrid_search_graph("túnel proxy Basic corporativo", project_id="alpha", limit=10)
    ids = [item["id"] for item in res["items"]]
    expected_id = f"task:{t['code']}"
    assert expected_id in ids, f"Esperaba {expected_id} en {ids}"
    hit = next(item for item in res["items"] if item["id"] == expected_id)
    assert hit["node_kind"] == "task"
    assert hit["canonical_key"] == expected_id
    assert hit["score"] > 0


def test_ca03_module_history_reuses_persisted_lessons(client) -> None:
    """CA-03: module_history reutiliza las lecciones persistidas aunque los logs originales ya no estén."""
    t = _make_task(
        client,
        "Rotación de secretos en Keychain",
        code="ALP-103",
        files=["backend/app/modules/security/keychain.py"],
        status="testing",
    )
    client.post(
        f"/api/tasks/{t['id']}/logs",
        json={"kind": "decision", "message": "Nunca persistir tokens en texto plano en config.json", "agent": "Antigravity"},
    )
    r_done = client.patch(f"/api/tasks/{t['id']}", json={"status": "done", "force_reason": "ok"}, headers=PANEL)
    assert r_done.status_code == 200, r_done.text

    # Borramos los logs crudos para comprobar que module_history reutiliza task_lessons
    with repository.session() as conn:
        conn.execute("DELETE FROM task_logs WHERE task_id=?", (t["id"],))
        history = module_history(conn, "alpha", ["backend/app/modules/security"])
    assert any(h["task"] == t["code"] and "Nunca persistir tokens" in h["text"] for h in history), history


def test_ca04_visual_topology_does_not_include_task_nodes(client) -> None:
    """CA-04: las tareas indexadas para búsqueda no aparecen como nodos en el grafo visual."""
    t = _make_task(
        client,
        "Tarea cerrada invisible en lienzo",
        files=["backend/app/modules/tasks/service.py"],
        status="testing",
    )
    r_done = client.patch(f"/api/tasks/{t['id']}", json={"status": "done", "force_reason": "ok"}, headers=PANEL)
    assert r_done.status_code == 200, r_done.text

    topo = client.get("/api/graph/topology")
    assert topo.status_code == 200, topo.text
    nodes = topo.json().get("nodes") or []
    assert all(n.get("node_kind") != "task" for n in nodes)
    assert all(not str(n.get("id", "")).startswith("task:") for n in nodes)
