"""S2S-098: pruebas de integración de cumplimiento del flujo en el backend (aprobación, transiciones y duplicados)."""
from __future__ import annotations

import pytest

PANEL = {"X-Orchestrator-Client": "mission-control"}


def _make_task(client, title: str, **extra) -> dict:
    r = client.post("/api/tasks", json={"project_id": "alpha", "title": title, "agent": "Antigravity", **extra}, headers=PANEL)
    assert r.status_code == 201, r.text
    return r.json()


def test_ca01_pending_review_blocks_patch_and_bulk_with_409(client) -> None:
    """CA-01: con review_state=pending_review, PATCH individual y en lote a in_progress/testing/done devuelve 409."""
    t = _make_task(client, "Tarea crítica con plan", complexity="high", priority="high")
    p = client.post(f"/api/tasks/{t['id']}/plan", json={"plan": "## 1. Plan\nPaso 1", "complexity": "high"})
    assert p.status_code == 200
    assert p.json()["review_state"] == "pending_review"

    for target in ("in_progress", "testing", "done"):
        r = client.patch(f"/api/tasks/{t['id']}", json={"status": target}, headers=PANEL)
        assert r.status_code == 409, f"Esperaba 409 para {target}, llegó {r.status_code}"
        assert "aprobación" in r.json()["detail"].lower()

        rb = client.post("/api/tasks/bulk", json={"ids": [t["id"]], "status": target}, headers=PANEL)
        assert rb.status_code == 409, f"Esperaba 409 en bulk para {target}, llegó {rb.status_code}"

    # Tras aprobar el plan, permite pasar a in_progress
    rev = client.post(f"/api/tasks/{t['id']}/review", json={"decision": "approve"}, headers=PANEL)
    assert rev.status_code == 200
    ok = client.patch(f"/api/tasks/{t['id']}", json={"status": "in_progress"}, headers=PANEL)
    assert ok.status_code == 200 and ok.json()["status"] == "in_progress"


def test_ca02_invalid_transition_returns_409_and_force_reason_logs_decision(client) -> None:
    """CA-02: pending → done sin force_reason devuelve 409 con transiciones válidas; con force_reason se acepta y loguea."""
    t = _make_task(client, "Salto de fase")
    assert t["status"] == "pending"

    r_deny = client.patch(f"/api/tasks/{t['id']}", json={"status": "done"}, headers=PANEL)
    assert r_deny.status_code == 409
    detail = r_deny.json()["detail"]
    assert "Transición no permitida" in detail and "planning" in detail

    r_force = client.patch(
        f"/api/tasks/{t['id']}",
        json={"status": "done", "force_reason": "Ya estaba resuelto en un hotfix previo"},
        headers=PANEL,
    )
    assert r_force.status_code == 200 and r_force.json()["status"] == "done"

    logs = client.get(f"/api/tasks/{t['id']}").json()["logs"]
    assert any(
        lg["kind"] == "decision" and "Transición forzada" in lg["message"] and "hotfix previo" in lg["message"]
        for lg in logs
    )


def test_ca03_similar_tasks_endpoint_and_create_task_warning(client) -> None:
    """CA-03: GET /api/tasks/similar y create_task avisan de tareas parecidas abiertas o cerradas recientemente sin bloquear."""
    t1 = _make_task(client, "Integrar pagos con tarjeta familiar en NovaWallet")

    sim_ep = client.get("/api/tasks/similar", params={"q": "pagos tarjeta familiar NovaWallet", "project_id": "alpha"})
    assert sim_ep.status_code == 200
    items = sim_ep.json()["items"]
    assert any(it["id"] == t1["id"] for it in items)

    # Crear una tarea parecida NO se bloquea, pero devuelve `similar`
    t2 = _make_task(client, "Pagos con tarjeta familiar en NovaWallet")
    assert t2["id"] != t1["id"]
    assert "similar" in t2 and any(s["id"] == t1["id"] for s in t2["similar"])
