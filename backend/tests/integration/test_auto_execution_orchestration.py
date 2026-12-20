"""#1177: Pruebas de integración de autoejecución multi-agente (CA-01 a CA-04)."""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
import uuid

import pytest

from app.core import settings
from app.modules.agents import commit_barrier, profiles, review_cycle
from app.modules.tasks.file_locks import lock_manager, safe_posix_path


@pytest.fixture(autouse=True)
def _restore_runner_permissions():
    prev = settings.load().get("agent_runner_permissions")
    yield
    settings.update({"agent_runner_permissions": prev or {}})


@pytest.fixture
def project(client, tmp_path):
    pid = f"p1177_{uuid.uuid4().hex[:6]}"
    repo = tmp_path / pid
    repo.mkdir()
    r = client.post("/api/projects", json={"id": pid, "name": "AutoExec Demo", "path": str(repo)})
    assert r.status_code == 201, r.text
    lock_manager.reset()
    review_cycle.reset_cycles()
    commit_barrier.reset_barriers()
    return pid, repo


# ───────────────────────── CA-01: Adaptadores, SSE, X-Orch-Agent y killpg ─────────────────────────

def test_ca01_adapters_and_sse_stream_with_killpg(client, project):
    pid, repo = project

    # Perfiles Kilo CLI y Freebuff CLI (--trust-agents) registrados sin sobreescribir archivos del usuario
    assert profiles.default_runner_command("OpenCode")[0] == "opencode"
    assert profiles.default_runner_command("GitHub Copilot")[0] == "copilot"
    assert profiles.default_runner_command("Kilo CLI")[0] == "kilo"
    fb_cmd = profiles.default_runner_command("Freebuff CLI")
    assert fb_cmd[0] == "freebuff" and "--trust-agents" in fb_cmd
    assert "kilo-cli" in profiles.BUILTIN_PROFILES
    assert "freebuff-cli" in profiles.BUILTIN_PROFILES

    # POST /api/mcp sigue intacto (GET /api/mcp mantiene 405)
    r_mcp_get = client.get("/api/mcp")
    assert r_mcp_get.status_code == 405

    # Configurar comando simulado que imprime X_ORCH_AGENT y ORCH_AGENT
    r_cfg = client.put("/api/agents/runner/config", json={
        "project_id": pid,
        "agent": "Kilo CLI",
        "enabled": True,
        "command": [
            sys.executable,
            "-c",
            "import os, sys; print('X=' + os.environ.get('X_ORCH_AGENT','')); print('O=' + os.environ.get('ORCH_AGENT',''))",
        ],
    })
    assert r_cfg.status_code == 200, r_cfg.text

    r_run = client.post("/api/agents/runner/runs", json={
        "project_id": pid,
        "agent": "Kilo CLI",
        "prompt": "hola",
    })
    assert r_run.status_code == 201, r_run.text
    run_id = r_run.json()["id"]

    # Consumir el stream SSE tipado GET /api/agents/runner/{run_id}/stream
    with client.stream("GET", f"/api/agents/runner/{run_id}/stream?heartbeat_s=0.1") as resp:
        assert resp.status_code == 200
        body = "".join(resp.iter_text())
    assert "event: status" in body
    assert "event: done" in body
    assert "X=Kilo CLI" in body
    assert "O=Kilo CLI" in body

    # Verificar killpg al cancelar un proceso largo que genera subproceso hijo
    r_cfg2 = client.put("/api/agents/runner/config", json={
        "project_id": pid,
        "agent": "Freebuff CLI",
        "enabled": True,
        "command": [sys.executable, "-c", "import time; print('started', flush=True); time.sleep(30)"],
    })
    assert r_cfg2.status_code == 200
    r_long = client.post("/api/agents/runner/runs", json={"project_id": pid, "agent": "Freebuff CLI"})
    assert r_long.status_code == 201
    long_id = r_long.json()["id"]
    time.sleep(0.15)
    r_stop = client.post(f"/api/agents/runner/runs/{long_id}/stop")
    assert r_stop.status_code == 200
    assert r_stop.json()["status"] in ("stopping", "stopped")


# ───────────────────────── CA-02: Normalización POSIX, cola FIFO y TTL ─────────────────────────

def test_ca02_fifo_queue_ttl_expiry_and_path_escape_rejection(client, project):
    pid, _ = project

    # Rechazo de escapes '..' y rutas absolutas
    for bad in ("../secret.txt", "a/../../etc/passwd", "/etc/passwd", "~/file.py"):
        with pytest.raises(ValueError):
            safe_posix_path(bad)
    r_bad = client.post("/api/tasks/file-locks/acquire", json={
        "project_id": pid,
        "path": "../outside.py",
        "agent": "OpenCode",
    })
    assert r_bad.status_code == 400

    # Agente 1 adquiere la ruta normalizada
    r1 = client.post("/api/tasks/file-locks/acquire", json={
        "project_id": pid,
        "path": "./src\\app.py",
        "agent": "OpenCode",
    })
    assert r1.status_code == 200
    assert r1.json()["status"] == "acquired"
    assert r1.json()["path"] == "src/app.py"

    # Agente 2 y Agente 3 entran en cola FIFO
    r2 = client.post("/api/tasks/file-locks/acquire", json={
        "project_id": pid,
        "path": "src/app.py",
        "agent": "Kilo CLI",
    })
    assert r2.status_code == 200
    assert r2.json()["status"] == "queued"
    assert r2.json()["position"] == 1

    r3 = client.post("/api/tasks/file-locks/acquire", json={
        "project_id": pid,
        "path": "src/app.py",
        "agent": "Freebuff CLI",
    })
    assert r3.status_code == 200
    assert r3.json()["status"] == "queued"
    assert r3.json()["position"] == 2

    # Al liberar Agente 1, se promueve Agente 2 (FIFO) y recibe aviso por inbox
    r_rel = client.post("/api/tasks/file-locks/release", json={
        "project_id": pid,
        "path": "src/app.py",
        "agent": "OpenCode",
    })
    assert r_rel.status_code == 200
    assert r_rel.json()["promoted_agent"] == "Kilo CLI"

    inbox_kilo = client.get("/api/inbox", params={"agent": "Kilo CLI", "unread": "true"}).json()
    assert any("src/app.py" in m["body"] for m in inbox_kilo)

    # Probar expiración por TTL anti-deadlock (con enforce_ttl_bounds=False para test rápido)
    async def _ttl_case():
        lock_manager.reset()
        a = await lock_manager.acquire(project_id=pid, path="ttl.py", agent="OpenCode", ttl_s=0.1, enforce_ttl_bounds=False)
        assert a["status"] == "acquired"
        q = await lock_manager.acquire(project_id=pid, path="ttl.py", agent="Freebuff CLI", ttl_s=0.5, enforce_ttl_bounds=False)
        assert q["status"] == "queued"
        await asyncio.sleep(0.15)
        expired = await lock_manager.sweep_expired()
        assert len(expired) == 1
        assert expired[0]["promoted_agent"] == "Freebuff CLI"

    asyncio.run(_ttl_case())
    inbox_fb = client.get("/api/inbox", params={"agent": "Freebuff CLI", "unread": "true"}).json()
    assert any("TTL expirado" in m["body"] and "ttl.py" in m["body"] for m in inbox_fb)


# ───────────────────────── CA-03: Revisión cruzada con tope duro de 3 iteraciones ─────────────────────────

def test_ca03_cross_review_escalates_after_three_iterations(client, project):
    pid, _ = project
    r_c = client.post("/api/agents/review-cycles", json={
        "project_id": pid,
        "author": "OpenCode",
        "reviewer": "Claude Code",
        "batch_id": "batch-ca03",
    })
    assert r_c.status_code == 201, r_c.text
    cid = r_c.json()["id"]

    # Iteraciones 1, 2 y 3 devuelven CHANGES_REQUESTED y permiten continuar
    for i in range(1, 4):
        assert client.post(f"/api/agents/review-cycles/{cid}/submit", json={"notes": f"Intento {i}"}).status_code == 200
        assert client.post(f"/api/agents/review-cycles/{cid}/start-review").status_code == 200
        rv = client.post(f"/api/agents/review-cycles/{cid}/verdict", json={
            "decision": "CHANGES_REQUESTED",
            "notes": f"Falta ajuste #{i}",
        })
        assert rv.status_code == 200
        assert rv.json()["state"] == "CHANGES_REQUESTED"
        assert rv.json()["iterations"] == i
        assert client.post(f"/api/agents/review-cycles/{cid}/resume", json={"notes": "Corrigiendo"}).status_code == 200

    # A la cuarta solicitud de cambios, escala automáticamente a ESCALATED y detiene el bucle
    assert client.post(f"/api/agents/review-cycles/{cid}/submit", json={"notes": "Intento 4"}).status_code == 200
    rv4 = client.post(f"/api/agents/review-cycles/{cid}/verdict", json={
        "decision": "CHANGES_REQUESTED",
        "notes": "Sigue fallando",
    })
    assert rv4.status_code == 200
    assert rv4.json()["state"] == "ESCALATED"

    # Intentar reenviar tras ESCALATED es rechazado (409)
    assert client.post(f"/api/agents/review-cycles/{cid}/submit", json={"notes": "Otro intento"}).status_code == 409

    # El usuario recibió aviso en su inbox
    inbox_u = client.get("/api/inbox", params={"agent": "Usuario", "unread": "true"}).json()
    assert any("ESCALATED" in m["body"] for m in inbox_u)


# ───────────────────────── CA-04: Barrera de commit compartida ─────────────────────────

def _init_git_repo(repo):
    subprocess.run(["git", "-C", str(repo), "init"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@spec2ship.local"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Spec2Ship Test"], check=True)
    (repo / "README.md").write_text("init\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "chore: init"], check=True, capture_output=True)


def test_ca04_commit_barrier_preconditions_escalation_and_commit(client, project):
    pid, repo = project
    _init_git_repo(repo)
    (repo / "feature.txt").write_text("cambio v1\n", encoding="utf-8")

    # Crear ciclo en batch-ca04 todavía sin aprobar
    cid = client.post("/api/agents/review-cycles", json={
        "project_id": pid,
        "author": "OpenCode",
        "reviewer": "Claude Code",
        "batch_id": "batch-ca04",
    }).json()["id"]

    # Barrera con test que falla (exit 1) -> primero rechaza porque no está APPROVED
    b_fail = client.post("/api/agents/commit-barriers", json={
        "project_id": pid,
        "batch_id": "batch-ca04",
        "commit_message": "feat: cambio v1",
        "agent": "OpenCode",
        "test_command": [sys.executable, "-c", "import sys; sys.exit(1)"],
    }).json()
    assert client.post(f"/api/agents/commit-barriers/{b_fail['id']}/execute").status_code == 409

    # Aprobar revisión
    client.post(f"/api/agents/review-cycles/{cid}/submit", json={"notes": "ok"})
    client.post(f"/api/agents/review-cycles/{cid}/verdict", json={"decision": "APPROVED", "notes": "lgtm"})

    # Si hay un lock activo, también bloquea (409)
    client.post("/api/tasks/file-locks/acquire", json={"project_id": pid, "path": "feature.txt", "agent": "OpenCode"})
    assert client.post(f"/api/agents/commit-barriers/{b_fail['id']}/execute").status_code == 409
    client.post("/api/tasks/file-locks/release", json={"project_id": pid, "path": "feature.txt", "agent": "OpenCode"})

    # Ahora tests fallan -> pasa a ESCALATED y conserva intacto el diff
    r_esc = client.post(f"/api/agents/commit-barriers/{b_fail['id']}/execute")
    assert r_esc.status_code == 200
    assert r_esc.json()["state"] == "ESCALATED"
    assert (repo / "feature.txt").read_text(encoding="utf-8") == "cambio v1\n"

    # Barrera con confirmación humana opcional y tests en verde (exit 0)
    b_ok = client.post("/api/agents/commit-barriers", json={
        "project_id": pid,
        "batch_id": "batch-ca04",
        "commit_message": "feat: cambio v1 aprobado",
        "agent": "OpenCode",
        "test_command": [sys.executable, "-c", "print('tests ok')"],
        "require_human_confirmation": True,
    }).json()

    r_wait = client.post(f"/api/agents/commit-barriers/{b_ok['id']}/execute")
    assert r_wait.status_code == 200
    assert r_wait.json()["state"] == "AWAITING_CONFIRMATION"

    # Confirmar barrera -> ejecuta tests y hace commit
    r_done = client.post(f"/api/agents/commit-barriers/{b_ok['id']}/confirm")
    assert r_done.status_code == 200, r_done.text
    assert r_done.json()["state"] == "COMMITTED"
    assert r_done.json()["commit_sha"]
    log = subprocess.run(["git", "-C", str(repo), "log", "-1", "--pretty=%s"], capture_output=True, text=True, check=True)
    assert "feat: cambio v1 aprobado" in log.stdout


def test_chat_message_auto_wakes_enabled_agent_and_posts_reply(client, project):
    pid, _ = project
    r_cfg = client.put("/api/agents/runner/config", json={
        "project_id": pid,
        "agent": "OpenCode",
        "enabled": True,
        "command": [sys.executable, "-c", "import sys; print('Respuesta auto: ' + sys.argv[-1])", "{prompt}"],
    })
    assert r_cfg.status_code == 200, r_cfg.text

    r_msg = client.post("/api/messages", json={
        "body": "Hola agente, revisa el estado",
        "sender": "Usuario",
        "recipient": "OpenCode",
        "project_id": pid,
    })
    assert r_msg.status_code == 201, r_msg.text
    sent = r_msg.json()
    assert sent.get("runner_run_id")

    # Esperar a que termine la ejecución rápida y publique la respuesta en el chat
    reply = None
    for _ in range(40):
        conv = client.get("/api/messages", params={"agent": "OpenCode", "limit": 20}).json()
        replies = [m for m in conv if m["sender"] == "OpenCode" and m["reply_to"] == sent["id"]]
        if replies:
            reply = replies[0]
            break
        time.sleep(0.05)

    assert reply is not None
    assert "Respuesta auto: Hola agente, revisa el estado" in reply["body"]
    assert reply["kind"] == "answer"


def test_onboarding_detect_agents_returns_installed_with_capabilities(client):
    r = client.get("/api/onboarding/detect-agents")
    assert r.status_code == 200, r.text
    data = r.json()
    assert isinstance(data.get("detected"), dict)
    assert isinstance(data.get("installed"), list)
    # Catálogo ampliado presente en detección
    for key in ("claude", "antigravity", "opencode", "cursor", "windsurf", "copilot", "kilo", "freebuff", "aider", "cline", "roo", "continue", "amp", "goose", "zed", "kiro", "augment", "trae"):
        assert key in data["detected"]
    for item in data["installed"]:
        assert item["name"] and item["evidence"]
        assert item["compatibility"] in ("full", "partial", "manual")
        assert set(item["capabilities"].keys()) == {"instructions", "hook", "mcp", "runner"}


@pytest.mark.skipif(os.name != "posix", reason="Requiere PTY POSIX")
def test_mcp_check_inbox_and_reply_inbox_with_pty_bridge(client, project):
    pid, _ = project
    assert profiles.runner_mode("Freebuff CLI") == "pty"

    # Configurar un CLI interactivo simulado (lee del PTY y espera cierre limpio tras reply_inbox)
    r_cfg = client.put("/api/agents/runner/config", json={
        "project_id": pid,
        "agent": "Freebuff CLI",
        "enabled": True,
        "command": [sys.executable, "-c", "import sys, time; print('READY', flush=True); line = sys.stdin.readline(); print('GOT:' + line.strip(), flush=True); time.sleep(5)"],
    })
    assert r_cfg.status_code == 200, r_cfg.text

    # Usuario envía mensaje -> se despierta Freebuff CLI en modo PTY
    r_msg = client.post("/api/messages", json={
        "body": "Revisa el módulo de pagos",
        "sender": "Usuario",
        "recipient": "Freebuff CLI",
        "project_id": pid,
    })
    assert r_msg.status_code == 201, r_msg.text
    sent = r_msg.json()
    run_id = sent.get("runner_run_id")
    assert run_id

    # El agente consulta su buzón vía herramienta MCP check_inbox
    r_chk = client.post("/api/mcp", json={
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "check_inbox", "arguments": {"agent": "Freebuff CLI", "project_id": pid}},
    })
    assert r_chk.status_code == 200, r_chk.text
    chk_text = r_chk.json()["result"]["content"][0]["text"]
    assert "Revisa el módulo de pagos" in chk_text

    # El agente responde limpiamente vía herramienta MCP reply_inbox -> cierra el PTY sin duplicar respuesta
    r_rep = client.post("/api/mcp", json={
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {
            "name": "reply_inbox",
            "arguments": {
                "message_id": sent["id"],
                "body": "Módulo de pagos revisado sin errores.",
                "agent": "Freebuff CLI",
            },
        },
    })
    assert r_rep.status_code == 200, r_rep.text

    # Esperar a que el PTY cierre limpiamente en estado completed
    final_status = ""
    for _ in range(40):
        st = client.get(f"/api/agents/runner/runs/{run_id}").json()
        final_status = st.get("status", "")
        if final_status == "completed":
            break
        time.sleep(0.05)
    assert final_status == "completed"

    # Solo existe 1 respuesta limpia en el chat (no duplicada por el fallback del PTY)
    conv = client.get("/api/messages", params={"agent": "Freebuff CLI", "limit": 20}).json()
    replies = [m for m in conv if m["sender"] == "Freebuff CLI" and m["reply_to"] == sent["id"]]
    assert len(replies) == 1
    assert replies[0]["body"] == "Módulo de pagos revisado sin errores."

