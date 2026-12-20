"""S2S-105: pruebas de integración del ejecutor de agentes sin interfaz (con comando local simulado)."""
from __future__ import annotations

import sys
import time

from app.core import events, settings


def _wait_until_done(client, run_id: str, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        r = client.get(f"/api/agents/runner/runs/{run_id}").json()
        if r["status"] not in ("running", "stopping"):
            return r
        time.sleep(0.05)
    return client.get(f"/api/agents/runner/runs/{run_id}").json()


def test_ca03_runner_disabled_by_default(client) -> None:
    """CA-03: desactivado por defecto para todos los proyectos y agentes."""
    prev = settings.load().get("agent_runner_permissions")
    settings.update({"agent_runner_permissions": {}})
    try:
        r = client.post("/api/agents/runner/runs", json={
            "project_id": "alpha",
            "agent": "Claude Code",
            "prompt": "hola",
        })
        assert r.status_code == 403
        assert "desactivado" in r.json()["detail"].lower()
    finally:
        settings.update({"agent_runner_permissions": prev or {}})


def test_ca01_ca02_launch_live_output_stop_and_timeout(client) -> None:
    """CA-01 / CA-02: lanzar en carpeta del proyecto, capturar salida SSE en vivo, parar y respetar timeout."""
    prev = settings.load().get("agent_runner_permissions")
    seen_lines: list[str] = []

    def listener(ev, payload):
        if ev == "agent_run.output":
            seen_lines.append(payload.get("line", ""))

    events.add_listener(listener)
    try:
        # 1. Activar ejecutor con un agente simulado en Python
        cfg = client.put("/api/agents/runner/config", json={
            "project_id": "alpha",
            "agent": "Claude Code",
            "enabled": True,
            "timeout_s": 30,
            "command": [
                sys.executable, "-c",
                "import os, sys; print('AGENT=' + os.environ.get('ORCH_AGENT', '')); print('PROMPT=' + sys.argv[1])",
                "{prompt}",
            ],
        })
        assert cfg.status_code == 200 and cfg.json()["enabled"] is True

        r = client.post("/api/agents/runner/runs", json={
            "project_id": "alpha",
            "agent": "Claude Code",
            "prompt": "Implementar S2S-105",
        })
        assert r.status_code == 201, r.text
        done = _wait_until_done(client, r.json()["id"])
        assert done["status"] == "completed" and done["exit_code"] == 0
        assert "AGENT=Claude Code" in done["output"]
        assert any("PROMPT=Implementar S2S-105" in line for line in done["output"])
        assert any("AGENT=Claude Code" in line for line in seen_lines)

        # 2. Botón de parar (stop)
        client.put("/api/agents/runner/config", json={
            "project_id": "alpha",
            "agent": "Claude Code",
            "enabled": True,
            "timeout_s": 30,
            "command": [sys.executable, "-c", "import time; print('started', flush=True); time.sleep(20)"],
        })
        r_stop = client.post("/api/agents/runner/runs", json={"project_id": "alpha", "agent": "Claude Code"})
        assert r_stop.status_code == 201
        time.sleep(0.15)
        stopped = client.post(f"/api/agents/runner/runs/{r_stop.json()['id']}/stop").json()
        final_stop = _wait_until_done(client, stopped["id"])
        assert final_stop["status"] == "stopped"

        # 3. Límite de tiempo (timeout)
        r_to = client.post("/api/agents/runner/runs", json={
            "project_id": "alpha",
            "agent": "Claude Code",
            "timeout_s": 1,
        })
        assert r_to.status_code == 201
        final_to = _wait_until_done(client, r_to.json()["id"], timeout=6.0)
        assert final_to["status"] == "timeout"
    finally:
        events.remove_listener(listener)
        settings.update({"agent_runner_permissions": prev or {}})
