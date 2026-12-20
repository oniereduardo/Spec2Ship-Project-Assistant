"""S2S-089: endpoints REST de auditoría de accesos de agentes en la Red Neuronal."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.modules.audit import service as _service

router = APIRouter(prefix="/api/graph", tags=["audit"])


class AuditExportIn(BaseModel):
    project_id: str = Field(default="", max_length=128)
    task_id: int | None = None
    agent: str = Field(default="", max_length=128)
    action: str = Field(default="", max_length=128)
    ok: bool | None = None
    q: str = Field(default="", max_length=200)
    limit: int = Field(default=150, ge=1, le=200)
    title: str = Field(default="", max_length=200)


@router.get("/agent-activity")
def list_agent_activity(
    project_id: str = "",
    task_id: int | None = None,
    agent: str = "",
    action: str = "",
    ok: bool | None = None,
    q: str = "",
    limit: int = 80,
    before: int | None = None,
):
    return _service.list_access(
        project_id=project_id,
        task_id=task_id,
        agent=agent,
        action=action,
        ok=ok,
        q=q,
        limit=limit,
        before=before,
    )


@router.post("/agent-activity/export", status_code=201)
def export_agent_activity(body: AuditExportIn):
    try:
        return _service.export_audit_artifact(
            project_id=body.project_id,
            task_id=body.task_id,
            agent=body.agent,
            action=body.action,
            ok=body.ok,
            q=body.q,
            limit=body.limit,
            title=body.title,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, str(exc))
