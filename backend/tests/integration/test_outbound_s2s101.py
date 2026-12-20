"""S2S-101: pruebas de integración del motor de integraciones de salida (sin red)."""
from __future__ import annotations

import urllib.error
from pathlib import Path

import pytest

from app.core import events, secrets
from app.modules.integrations import outbound, providers

PANEL = {"X-Orchestrator-Client": "mission-control"}


def _make_task(client, title: str = "Tarea vinculada") -> dict:
    r = client.post("/api/tasks", json={"project_id": "alpha", "title": title, "agent": "Antigravity"}, headers=PANEL)
    assert r.status_code == 201, r.text
    return r.json()


def test_ca01_ca02_task_link_and_jira_status_sync(client, monkeypatch: pytest.MonkeyPatch) -> None:
    """CA-01 / CA-02: guardar vínculo externo y reflejar cambios de estado en Jira según la regla del proyecto."""
    t = _make_task(client, "Sincronizar estado con Jira")

    # Crear vínculo tarea ↔ issue Jira
    lr = client.post(f"/api/integrations/tasks/{t['id']}/links", json={
        "provider": "jira",
        "external_id": "ENG-42",
        "url": "https://demo.atlassian.net/browse/ENG-42",
        "title": "ENG-42",
    })
    assert lr.status_code == 201, lr.text
    link = lr.json()
    assert link["provider"] == "jira" and link["external_id"] == "ENG-42"

    links = client.get(f"/api/integrations/tasks/{t['id']}/links").json()["links"]
    assert len(links) == 1 and links[0]["external_id"] == "ENG-42"

    # Crear regla task.updated → jira
    rr = client.post("/api/integrations/outbound/rules", json={
        "project_id": "alpha",
        "event": "task.updated",
        "provider": "jira",
        "config": {"status_map": {"in_progress": "In Progress", "done": "Done"}},
    })
    assert rr.status_code == 201, rr.text

    called: list[tuple[str, str, str]] = []

    def fake_update(iid: str, external_id: str, target_status: str, *, note: str = "", target: str = ""):
        called.append((iid, external_id, target_status))
        return {"provider": iid, "external_id": external_id, "status": target_status, "ok": True}

    monkeypatch.setattr(providers, "update_issue_status", fake_update)

    deliveries = outbound.process_event("task.updated", {**t, "status": "in_progress"})
    assert len(deliveries) == 1
    assert deliveries[0]["status"] == "ok"
    assert called == [("jira", "ENG-42", "In Progress")]

    updated_links = client.get(f"/api/integrations/tasks/{t['id']}/links").json()["links"]
    assert updated_links[0]["external_status"] == "In Progress"


def test_ca03_slack_alerts_for_plan_handoff_and_qa_blocked(client, monkeypatch: pytest.MonkeyPatch) -> None:
    """CA-03: avisos opcionales por Slack ante plan aprobado, relevo y QA bloqueado."""
    t = _make_task(client, "Revisar flujo de pagos")
    for ev in ("plan.approved", "handoff", "qa.blocked"):
        r = client.post("/api/integrations/outbound/rules", json={
            "project_id": "alpha",
            "event": ev,
            "provider": "slack",
        })
        assert r.status_code == 201

    sent: list[str] = []

    def fake_update(iid: str, external_id: str, target_status: str, *, note: str = "", target: str = ""):
        if iid == "slack":
            sent.append(note)
        return {"provider": iid, "ok": True}

    monkeypatch.setattr(providers, "update_issue_status", fake_update)

    outbound.process_event("message.created", {"project_id": "alpha", "task_id": t["id"], "kind": "approval", "title": t["title"]})
    outbound.process_event("message.created", {"project_id": "alpha", "task_id": t["id"], "kind": "handoff", "title": t["title"], "recipient": "Antigravity"})
    outbound.process_event("qa.reported", {"project_id": "alpha", "task_id": t["id"], "verdict": "blocked", "title": t["title"]})

    assert len(sent) == 3
    assert any("Plan aprobado" in m for m in sent)
    assert any("Relevo" in m for m in sent)
    assert any("QA bloqueado" in m for m in sent)


def test_ca04_ca05_retries_never_block_local_update_and_redact_secrets(client, monkeypatch: pytest.MonkeyPatch) -> None:
    """CA-04 / CA-05: proveedor caído reintenta, registra error visible en el panel sin secretos y no bloquea el cambio local."""
    for existing in client.get("/api/integrations/outbound/rules", params={"project_id": "alpha"}).json()["rules"]:
        client.delete(f"/api/integrations/outbound/rules/{existing['id']}")
    secret_tok = "SUPER-SECRET-JIRA-TOKEN-998877"
    secrets.put("jira_token", secret_tok)
    try:
        t = _make_task(client, "Resiliencia outbound")
        client.post(f"/api/integrations/tasks/{t['id']}/links", json={
            "provider": "jira",
            "external_id": "ENG-99",
        })
        client.post("/api/integrations/outbound/rules", json={
            "project_id": "alpha",
            "event": "task.updated",
            "provider": "jira",
        })

        attempts = {"n": 0}

        def failing_update(iid: str, external_id: str, target_status: str, *, note: str = "", target: str = ""):
            attempts["n"] += 1
            raise urllib.error.URLError(f"Connection refused with Bearer {secret_tok} and raw {secret_tok}")

        monkeypatch.setattr(providers, "update_issue_status", failing_update)

        # Procesar evento con 3 reintentos
        deliveries = outbound.process_event("task.updated", {**t, "status": "done"}, max_attempts=3, retry_delay=0.0)
        assert attempts["n"] == 3
        assert len(deliveries) == 1
        assert deliveries[0]["status"] == "failed"
        assert deliveries[0]["attempts"] == 3
        # CA-05: el secreto nunca aparece en el registro de entregas
        assert secret_tok not in deliveries[0]["detail"]
        assert "[REDACTED]" in deliveries[0]["detail"]

        # CA-04: el endpoint de entregas expone el error saneado y un cambio local de estado nunca se bloquea
        listed = client.get("/api/integrations/outbound/deliveries", params={"project_id": "alpha"}).json()["deliveries"]
        assert any(d["id"] == deliveries[0]["id"] and secret_tok not in d["detail"] for d in listed)

        # Un listener roto en events.publish tampoco bloquea el cambio de estado local
        def broken_listener(ev, payload):
            raise RuntimeError("boom")

        events.add_listener(broken_listener)
        try:
            r_patch = client.patch(f"/api/tasks/{t['id']}", json={"status": "in_progress"}, headers=PANEL)
            assert r_patch.status_code == 200 and r_patch.json()["status"] == "in_progress"
        finally:
            events.remove_listener(broken_listener)
    finally:
        secrets.put("jira_token", "")
