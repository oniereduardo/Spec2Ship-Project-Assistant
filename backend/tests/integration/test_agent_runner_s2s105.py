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


def test_resolve_agy_skips_electron_ide_shim(tmp_path) -> None:
    """Si /usr/local/bin/agy apunta al IDE Electron (antigravity-ide), debe elegir el CLI real."""
    import os
    import stat
    from app.modules.agents.runner import _resolve_binary

    ide_bin = tmp_path / "Antigravity IDE.app" / "Contents" / "Resources" / "app" / "bin" / "antigravity-ide"
    ide_bin.parent.mkdir(parents=True)
    ide_bin.write_text("#!/bin/sh\necho ide\n")
    ide_bin.chmod(ide_bin.stat().st_mode | stat.S_IXUSR)

    usr_local = tmp_path / "usr_local_bin"
    usr_local.mkdir()
    ide_shim = usr_local / "agy"
    ide_shim.symlink_to(ide_bin)

    cli_dir = tmp_path / "gemini_bin"
    cli_dir.mkdir()
    real_cli = cli_dir / "agy"
    real_cli.write_text("#!/bin/sh\necho cli\n")
    real_cli.chmod(real_cli.stat().st_mode | stat.S_IXUSR)

    search_path = os.pathsep.join([str(usr_local), str(cli_dir)])
    assert _resolve_binary("agy", search_path) == str(real_cli)
    # Si solo existe el shim del IDE Electron, no debe seleccionarlo como CLI headless
    assert _resolve_binary("agy", str(usr_local)) is None


def test_inject_opencode_model_uses_tui_recent_model(tmp_path) -> None:
    """`opencode run` sin `--model` debe heredar el modelo reciente de `~/.local/state/opencode/model.json`."""
    import json
    from app.modules.agents.runner import _inject_opencode_model

    state_file = tmp_path / ".local" / "state" / "opencode" / "model.json"
    state_file.parent.mkdir(parents=True)
    state_file.write_text(json.dumps({
        "recent": [{"providerID": "opencode", "modelID": "big-pickle"}]
    }), encoding="utf-8")

    assert _inject_opencode_model(["opencode", "run", "hola"], home=tmp_path) == [
        "opencode", "run", "--model", "opencode/big-pickle", "hola"
    ]
    # Si ya trae --model o -m, no lo duplica
    assert _inject_opencode_model(["opencode", "run", "-m", "foo/bar", "hola"], home=tmp_path) == [
        "opencode", "run", "-m", "foo/bar", "hola"
    ]
    # Si opencode.json fija `model`, se respeta el config del usuario
    cfg_file = tmp_path / ".config" / "opencode" / "opencode.json"
    cfg_file.parent.mkdir(parents=True)
    cfg_file.write_text(json.dumps({"model": "custom/model"}), encoding="utf-8")
    assert _inject_opencode_model(["opencode", "run", "hola"], home=tmp_path) == [
        "opencode", "run", "hola"
    ]


def test_publish_chat_reply_skips_duplicate_and_strips_cli_banner(client) -> None:
    """Si el agente ya respondió vía `orch reply`/MCP, no publica un segundo mensaje con stdout crudo."""
    from app.modules.tasks.repository import session
    from app.modules.agents.runner import _clean_runner_reply_lines, _publish_chat_reply
    from app.modules.agents.service import USER, create_message

    assert _clean_runner_reply_lines([
        "",
        "> build · big-pickle",
        "¡Hola! ¿En qué puedo ayudarte hoy?",
    ]) == "¡Hola! ¿En qué puedo ayudarte hoy?"

    with session() as conn:
        user_msg = create_message(conn, body="hola", sender=USER, recipient="OpenCode", project_id="alpha")
        create_message(
            conn,
            body="Respuesta limpia vía orch reply",
            sender="OpenCode",
            recipient=USER,
            project_id="alpha",
            reply_to=user_msg["id"],
            kind="answer",
        )

    _publish_chat_reply({
        "agent": "OpenCode",
        "project_id": "alpha",
        "task_id": None,
        "reply_to_message_id": user_msg["id"],
        "status": "completed",
        "exit_code": 0,
        "output": ["> build · big-pickle", "$ orch reply ...", "Respuesta duplicada"],
    })

    with session() as conn:
        replies = conn.execute(
            "SELECT body FROM messages WHERE reply_to=? AND sender='OpenCode'",
            (user_msg["id"],),
        ).fetchall()
    assert len(replies) == 1
    assert replies[0][0] == "Respuesta limpia vía orch reply"


def test_clean_runner_reply_lines_handles_opencode_json_pty_and_agy_error() -> None:
    """OpenCode NDJSON extrae solo texto, PTY no vuelca ASCII art y AGY_ERROR devuelve mensaje legible."""
    from app.modules.agents.runner import _clean_runner_reply_lines

    opencode_ndjson = [
        '{"type":"step_start","part":{"type":"step-start"}}',
        '{"type":"tool_use","part":{"type":"tool","tool":"bash","state":{"output":"{big json}"}}}',
        '{"type":"text","part":{"type":"text","text":"No tienes tareas asignadas actualmente."}}',
        '{"type":"step_finish","part":{"type":"step-finish","reason":"stop"}}',
    ]
    assert _clean_runner_reply_lines(opencode_ndjson) == "No tienes tareas asignadas actualmente."

    # En modo PTY (Freebuff), nunca publicar el framebuffer TUI crudo
    assert _clean_runner_reply_lines(["███████████ Freebuff", "╭────╮"], mode="pty") == ""

    # AGY_ERROR devuelve el error legible sin volcar el JSON interno
    agy_err = [
        'error: failed to construct executor: plan model not specified',
        'AGY_ERROR: {"short_error":"failed to construct executor: plan model not specified","code_kind":"grpc"}',
    ]
    assert _clean_runner_reply_lines(agy_err) == (
        "Error de conexión o ejecución en Antigravity: failed to construct executor: plan model not specified"
    )
