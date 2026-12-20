"""Capa HTTP (integrations): define endpoints FastAPI y delega en `mcps_service`."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import connector_access as _access
from . import mcps_service as _service
from .mcps_service import (
    BootstrapMemoryMcpIn,
    ImportAgentMcpsIn,
    InstallAgentMcpIn,
    MCP_INIT,
    McpEdit,
    McpNew,
    RUN_LOG,
    SECRET_KEY,
    probe_http,
    probe_stdio,
    redact,
    run_external,
)

router = APIRouter(prefix="/api/mcps", tags=["mcps"])

router.get("")(_service.list_mcps)
router.get("/agent-sources")(_service.list_agent_mcp_sources)
router.post("/import-from-agent", status_code=201)(_service.import_mcps_from_agent)
router.post("/bootstrap-memory-graph")(_service.ensure_memory_graph_mcp)


# ── S2S-102: permisos de conectores por proyecto/agente y confirmación de escrituras externas ──

class ConnectorPermissionIn(BaseModel):
    project_id: str = Field(min_length=1, max_length=128)
    provider: str = Field(min_length=1, max_length=64)
    agents: list[str] | None = None


class ResolveExternalWriteIn(BaseModel):
    approved: bool
    actor: str = Field(default="Usuario", max_length=120)


@router.get("/connector-permissions")
def list_connector_permissions(project_id: str = ""):
    return {
        "permissions": _access.list_connector_permissions(project_id),
        "providers": list(_access.CONNECTOR_PROVIDERS),
    }


@router.put("/connector-permissions")
def save_connector_permissions(body: ConnectorPermissionIn):
    try:
        return _access.set_connector_permissions(body.project_id, body.provider, body.agents)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/external-writes")
def list_external_writes(status: str = ""):
    return {"writes": _access.list_external_writes(status)}


@router.post("/external-writes/{write_id}/resolve")
def resolve_external_write(write_id: str, body: ResolveExternalWriteIn):
    try:
        return _access.resolve_external_write(write_id, approved=body.approved, actor=body.actor)
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


router.get("/{mcp_id}")(_service.get_mcp)
router.patch("/{mcp_id}")(_service.toggle_mcp)
router.put("/{mcp_id}")(_service.edit_mcp)
router.post("", status_code=201)(_service.create_mcp)
router.delete("/{mcp_id}")(_service.delete_mcp)
router.post("/{mcp_id}/run")(_service.run_mcp)
router.post("/{mcp_id}/install-agent")(_service.install_mcp_to_agent)
router.delete("/{mcp_id}/install-agent/{agent}")(_service.uninstall_mcp_from_agent)

# Referencias a handlers del servicio
list_mcps = _service.list_mcps
list_agent_mcp_sources = _service.list_agent_mcp_sources
import_mcps_from_agent = _service.import_mcps_from_agent
ensure_memory_graph_mcp = _service.ensure_memory_graph_mcp
install_mcp_to_agent = _service.install_mcp_to_agent
uninstall_mcp_from_agent = _service.uninstall_mcp_from_agent
get_mcp = _service.get_mcp
toggle_mcp = _service.toggle_mcp
edit_mcp = _service.edit_mcp
create_mcp = _service.create_mcp
delete_mcp = _service.delete_mcp
run_mcp = _service.run_mcp
