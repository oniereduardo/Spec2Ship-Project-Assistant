"""S2S-100: pruebas de integración de cierre de fases por evidencia (pruebas en verde y veredicto QA)."""
from __future__ import annotations

PANEL = {"X-Orchestrator-Client": "mission-control"}


def _set_policy(client, policy: str) -> None:
    r = client.patch("/api/projects/alpha", json={"phase_policy": policy})
    assert r.status_code == 200, r.text
    assert r.json()["methodology_config"]["phase_policy"] == policy


def _make_task(client, title: str, status: str = "in_progress") -> dict:
    r = client.post(
        "/api/tasks",
        json={"project_id": "alpha", "title": title, "agent": "Antigravity", "status": status},
        headers=PANEL,
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_ca01_all_tests_passed_advances_to_testing_with_log(client) -> None:
    """CA-01: en propose/auto, una tarea in_progress con todas las pruebas en verde pasa a testing con log."""
    _set_policy(client, "propose")
    t = _make_task(client, "Avance por pruebas en verde", status="in_progress")

    # Si falla una suite, NO avanza a testing
    r_fail = client.post(
        f"/api/tasks/{t['id']}/tests",
        json={"suite": "unit", "status": "failed", "passed": 5, "failed": 1, "agent": "Antigravity"},
    )
    assert r_fail.status_code == 201
    assert client.get(f"/api/tasks/{t['id']}").json()["status"] == "in_progress"

    # Cuando la misma suite pasa en verde, todas las últimas suites están en verde → pasa a testing
    r_ok = client.post(
        f"/api/tasks/{t['id']}/tests",
        json={"suite": "unit", "status": "passed", "passed": 6, "failed": 0, "agent": "Antigravity"},
    )
    assert r_ok.status_code == 201
    after = client.get(f"/api/tasks/{t['id']}").json()
    assert after["status"] == "testing"
    assert any(lg["kind"] == "status" and "in_progress → testing" in lg["message"] for lg in after["logs"])


def test_ca02_qa_approved_proposes_close_and_auto_closes_when_configured(client) -> None:
    """CA-02: QA APROBADO en propose crea notificación con botón Cerrar sin cerrar sola; en auto cierra."""
    _set_policy(client, "propose")
    t = _make_task(client, "QA aprobado en propose", status="testing")

    qa = client.put(
        f"/api/tasks/{t['id']}/qa-report",
        json={"verdict": "APROBADO", "summary": "Todo verificado", "agent": "Antigravity"},
    )
    assert qa.status_code == 200, qa.text
    assert client.get(f"/api/tasks/{t['id']}").json()["status"] == "testing"

    notifs = client.get("/api/notifications", params={"limit": 30}).json()["notifications"]
    assert any(n["kind"] == "qa_approve_close" and n["task_id"] == t["id"] for n in notifs)

    # Política auto sí cierra automáticamente al registrar QA APROBADO
    _set_policy(client, "auto")
    t2 = _make_task(client, "QA aprobado en auto", status="testing")
    qa2 = client.put(
        f"/api/tasks/{t2['id']}/qa-report",
        json={"verdict": "APROBADO", "summary": "Listo", "agent": "Antigravity"},
    )
    assert qa2.status_code == 200
    assert client.get(f"/api/tasks/{t2['id']}").json()["status"] == "done"


def test_ca03_qa_blocked_reopens_to_in_progress_and_notifies_agent(client) -> None:
    """CA-03: QA BLOQUEADO devuelve la tarea a in_progress y avisa al agente con los hallazgos pendientes."""
    _set_policy(client, "propose")
    t = _make_task(client, "QA bloqueado", status="testing")

    qa = client.put(
        f"/api/tasks/{t['id']}/qa-report",
        json={
            "verdict": "BLOQUEADO",
            "summary": "Falla en validación",
            "findings_pending": ["Falta validar campos vacíos en el formulario"],
            "agent": "QA-Bot",
        },
    )
    assert qa.status_code == 200, qa.text
    assert client.get(f"/api/tasks/{t['id']}").json()["status"] == "in_progress"

    inbox = client.get("/api/inbox", params={"agent": "Antigravity", "task_id": t["id"]}).json()
    assert inbox and any("Falta validar campos vacíos" in m["body"] for m in inbox)


def test_ca04_manual_policy_never_changes_task_status(client) -> None:
    """CA-04: con política manual, ni las pruebas en verde ni el veredicto QA cambian el estado de la tarea."""
    _set_policy(client, "manual")
    t = _make_task(client, "Proyecto en modo manual", status="in_progress")

    client.post(
        f"/api/tasks/{t['id']}/tests",
        json={"suite": "unit", "status": "passed", "passed": 10, "failed": 0, "agent": "Antigravity"},
    )
    assert client.get(f"/api/tasks/{t['id']}").json()["status"] == "in_progress"

    client.put(
        f"/api/tasks/{t['id']}/qa-report",
        json={"verdict": "BLOQUEADO", "summary": "Hallazgo", "findings_pending": ["X"], "agent": "QA"},
    )
    assert client.get(f"/api/tasks/{t['id']}").json()["status"] == "in_progress"
    _set_policy(client, "propose")
