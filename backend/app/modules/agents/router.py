"""Capa HTTP (agents): define endpoints FastAPI y delega en `service`."""
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from . import commit_barrier as _barrier
from . import review_cycle as _review_cycle
from . import runner as _runner
from . import service as _service
from .service import (
    AgentConfig,
    AgentConfigPatch,
    AgentPatch,
    AgentProfileIn,
    DELIVERY_FILES,
    HookIn,
    InstructionsIn,
    MessageEditIn,
    MessageIn,
    ReadIn,
    USER,
    configured,
    create_message,
    known_names,
    touch,
)

router = APIRouter(prefix="/api", tags=["agents"])

router.get("/agents")(_service.list_agents)


# ── S2S-105: ejecutor de agentes sin interfaz (desactivado por defecto) ──────

class RunnerConfigIn(BaseModel):
    project_id: str = Field(min_length=1, max_length=128)
    agent: str = Field(min_length=1, max_length=128)
    enabled: bool = False
    timeout_s: int | None = Field(default=None, ge=1, le=1800)
    command: list[str] | None = None


class RunnerStartIn(BaseModel):
    project_id: str = Field(min_length=1, max_length=128)
    agent: str = Field(min_length=1, max_length=128)
    prompt: str = Field(default="", max_length=16000)
    task_id: int | None = None
    trigger: str = Field(default="manual", max_length=64)
    timeout_s: int | None = Field(default=None, ge=1, le=1800)


@router.get("/agents/runner/config")
def get_runner_config(project_id: str = ""):
    return _runner.get_runner_config(project_id)


@router.put("/agents/runner/config")
def save_runner_config(body: RunnerConfigIn):
    try:
        return _runner.set_runner_permission(
            project_id=body.project_id,
            agent=body.agent,
            enabled=body.enabled,
            timeout_s=body.timeout_s,
            command=body.command,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/agents/runner/runs")
def list_runner_runs(project_id: str = ""):
    return {"runs": _runner.list_runs(project_id)}


@router.get("/agents/runner/runs/{run_id}")
def get_runner_run(run_id: str):
    rec = _runner.get_run(run_id)
    if not rec:
        raise HTTPException(404, "Ejecución no encontrada")
    return rec


@router.post("/agents/runner/runs", status_code=201)
def start_runner_run(body: RunnerStartIn):
    try:
        return _runner.start_run(
            project_id=body.project_id,
            agent=body.agent,
            prompt=body.prompt,
            task_id=body.task_id,
            trigger=body.trigger,
            timeout_s=body.timeout_s,
        )
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(500, str(e))


@router.post("/agents/runner/runs/{run_id}/stop")
def stop_runner_run(run_id: str):
    try:
        return _runner.stop_run(run_id)
    except KeyError as e:
        raise HTTPException(404, str(e))


@router.get("/agents/runner/{run_id}/stream")
async def stream_runner_run(run_id: str, heartbeat_s: float = 15.0, stop_on_disconnect: bool = False):
    """#1177 CA-01: stream SSE tipado por ejecución con heartbeat cada 15 s y killpg opcional al desconectar."""
    if not _runner.get_run(run_id):
        raise HTTPException(404, "Ejecución no encontrada")
    return StreamingResponse(
        _runner.stream_run_events(run_id, heartbeat_s=heartbeat_s, stop_on_disconnect=stop_on_disconnect),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ── #1177 Fase 3: ciclo de revisión cruzada entre agentes ───────────────────

class ReviewCycleCreateIn(BaseModel):
    project_id: str
    author: str
    reviewer: str
    task_id: int | None = None
    batch_id: str = ""
    max_iterations: int = _review_cycle.MAX_REVIEW_ITERATIONS


class ReviewNoteIn(BaseModel):
    notes: str = ""


class ReviewVerdictIn(BaseModel):
    decision: Literal["APPROVED", "CHANGES_REQUESTED"]
    notes: str = ""


@router.get("/agents/review-cycles")
def list_review_cycles(project_id: str = "", batch_id: str = ""):
    return {"cycles": _review_cycle.list_cycles(project_id=project_id, batch_id=batch_id)}


@router.post("/agents/review-cycles", status_code=201)
def create_review_cycle(body: ReviewCycleCreateIn):
    try:
        return _review_cycle.create_cycle(**body.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/agents/review-cycles/{cycle_id}/submit")
def submit_review_cycle(cycle_id: str, body: ReviewNoteIn | None = None):
    try:
        return _review_cycle.submit_for_review(cycle_id, notes=(body.notes if body else ""))
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.post("/agents/review-cycles/{cycle_id}/start-review")
def start_review_cycle(cycle_id: str):
    try:
        return _review_cycle.start_review(cycle_id)
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.post("/agents/review-cycles/{cycle_id}/resume")
def resume_review_cycle(cycle_id: str, body: ReviewNoteIn | None = None):
    try:
        return _review_cycle.resume_working(cycle_id, notes=(body.notes if body else ""))
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.post("/agents/review-cycles/{cycle_id}/verdict")
def verdict_review_cycle(cycle_id: str, body: ReviewVerdictIn):
    try:
        return _review_cycle.record_verdict(cycle_id, decision=body.decision, notes=body.notes)
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))


# ── #1177 Fase 4: barrera de commit compartida ──────────────────────────────

class CommitBarrierCreateIn(BaseModel):
    project_id: str
    batch_id: str = ""
    commit_message: str = Field(min_length=1, max_length=500)
    agent: str = "Antigravity"
    task_id: int | None = None
    test_command: list[str] = Field(default_factory=list)
    files: list[str] = Field(default_factory=list)
    require_human_confirmation: bool = False
    repo_path: str = ""


@router.get("/agents/commit-barriers")
def list_commit_barriers(project_id: str = ""):
    return {"barriers": _barrier.list_barriers(project_id=project_id)}


@router.post("/agents/commit-barriers", status_code=201)
def create_commit_barrier(body: CommitBarrierCreateIn):
    try:
        return _barrier.create_barrier(**body.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/agents/commit-barriers/{barrier_id}/execute")
def execute_commit_barrier(barrier_id: str):
    try:
        return _barrier.execute_barrier(barrier_id, confirm=False)
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.post("/agents/commit-barriers/{barrier_id}/confirm")
def confirm_commit_barrier(barrier_id: str):
    try:
        return _barrier.execute_barrier(barrier_id, confirm=True)
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.post("/agents/commit-barriers/{barrier_id}/stop")
def stop_commit_barrier(barrier_id: str):
    try:
        return _barrier.stop_barrier(barrier_id)
    except KeyError as e:
        raise HTTPException(404, str(e))


class MemoryFirstApplyIn(BaseModel):
    agents: list[str] | None = None
    force: bool = False


def _normalize_mf_status(raw: str) -> str:
    if raw == "installed":
        return "ok"
    if raw in ("outdated", "missing", "manual", "error"):
        return raw
    if raw == "none":
        return "manual"
    return "missing"


@router.get("/agents/memory-first/status")
def memory_first_status():
    """Fase 1: estado de las instrucciones Memory-First por agente (`ok`, `outdated`, `missing`, `manual`, `error`)."""
    from app.modules.agents import instructions as _inst

    cfg = _service.get_agents_config()
    items = []
    for ag in cfg.get("agents", []):
        name = ag.get("name") or ""
        delivery = ag.get("delivery") or "none"
        target_p = _inst.target(delivery)
        try:
            raw = _inst.status(delivery, name)
            st = _normalize_mf_status(raw)
            detail = ""
        except Exception as exc:
            st = "error"
            detail = str(exc)
        items.append({
            "agent": name,
            "delivery": delivery,
            "status": st,
            "path": str(target_p) if target_p else "",
            "detail": detail,
        })
    return {"agents": items}


@router.post("/agents/memory-first/apply")
def memory_first_apply(body: MemoryFirstApplyIn | None = None):
    """Fase 1: aplica las instrucciones Memory-First a los agentes indicados (o todos los habilitados)."""
    from app.modules.agents import instructions as _inst

    req = body or MemoryFirstApplyIn()
    wanted = {n.strip().lower() for n in (req.agents or []) if n.strip()}
    cfg = _service.get_agents_config()
    results = []
    for ag in cfg.get("agents", []):
        name = ag.get("name") or ""
        if wanted and name.lower() not in wanted:
            continue
        if not wanted and not ag.get("enabled", True):
            continue
        delivery = ag.get("delivery") or "none"
        target_p = _inst.target(delivery)
        if not target_p:
            results.append({"agent": name, "delivery": delivery, "status": "manual", "path": "", "detail": "Entrega manual"})
            continue
        try:
            res = _inst.apply(delivery, name, install=True, force=req.force)
            st = _normalize_mf_status(_inst.status(delivery, name))
            results.append({
                "agent": name,
                "delivery": delivery,
                "status": st,
                "path": str(target_p),
                "changed": bool(res.get("changed")),
                "detail": "",
            })
        except Exception as exc:
            results.append({"agent": name, "delivery": delivery, "status": "error", "path": str(target_p), "detail": str(exc)})
    return {"results": results}


class AutoconfigApplyIn(BaseModel):
    agent: str
    piece: Literal["instructions", "hook", "mcp"]


@router.get("/agents/autoconfig/status")
def agents_autoconfig_status():
    """Fase 2/3: estado real por agente de instrucciones Memory-First, hook y MCP del orquestador."""
    from app.modules.agents import autoconfig as _auto
    return _auto.get_autoconfig_status()


@router.post("/agents/autoconfig/apply")
def agents_autoconfig_apply(body: AutoconfigApplyIn):
    """Fase 2/3: reaplica una pieza concreta (instructions | hook | mcp) para un agente."""
    from app.modules.agents import autoconfig as _auto
    return _auto.reapply_autoconfig_piece(body.agent, body.piece)


router.get("/agents/profiles")(_service.list_agent_profiles)
router.post("/agents/profiles", status_code=201)(_service.create_agent_profile)
router.delete("/agents/profiles/{profile_id}")(_service.delete_agent_profile)
router.get("/agents/config")(_service.get_agents_config)
router.post("/agents/config", status_code=201)(_service.add_agent)
router.put("/agents/config/{name}")(_service.edit_agent)
router.delete("/agents/config/{name}")(_service.remove_agent)
router.get("/agents/roles")(_service.list_agent_roles)
router.post("/agents/roles", status_code=201)(_service.create_agent_role)
router.put("/agents/roles/{role_id}")(_service.edit_agent_role)
router.delete("/agents/roles/{role_id}")(_service.remove_agent_role)
router.get("/agents/config/{name}/hook")(_service.preview_hook)
router.post("/agents/config/{name}/hook")(_service.apply_hook)
router.get("/agents/config/{name}/instructions")(_service.preview_instructions)
router.post("/agents/config/{name}/instructions")(_service.apply_instructions)
router.patch("/agents/{name}")(_service.patch_agent)
router.post("/messages", status_code=201)(_service.post_message)
router.patch("/messages/{message_id}")(_service.edit_message)
router.delete("/messages/{message_id}")(_service.delete_message)
router.post("/messages/{message_id}/convert-to-task")(_service.convert_message_to_task)
router.get("/inbox")(_service.inbox)
router.get("/messages")(_service.conversation)
router.post("/inbox/read")(_service.mark_read)

# Referencias a handlers del servicio
list_agents = _service.list_agents
list_agent_profiles = _service.list_agent_profiles
create_agent_profile = _service.create_agent_profile
delete_agent_profile = _service.delete_agent_profile
get_agents_config = _service.get_agents_config
add_agent = _service.add_agent
edit_agent = _service.edit_agent
remove_agent = _service.remove_agent
list_agent_roles = _service.list_agent_roles
create_agent_role = _service.create_agent_role
edit_agent_role = _service.edit_agent_role
remove_agent_role = _service.remove_agent_role
preview_hook = _service.preview_hook
apply_hook = _service.apply_hook
preview_instructions = _service.preview_instructions
apply_instructions = _service.apply_instructions
patch_agent = _service.patch_agent
post_message = _service.post_message
edit_message = _service.edit_message
delete_message = _service.delete_message
inbox = _service.inbox
conversation = _service.conversation
mark_read = _service.mark_read
