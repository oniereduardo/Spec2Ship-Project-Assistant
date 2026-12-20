"""Capa HTTP (integrations): define endpoints FastAPI y delega en `service`."""
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import outbound as _outbound
from . import service as _service
from .service import (
    CATALOG,
    ConnectionIn,
    GIT_OPT_DEFAULTS,
    ImportBatchIn,
    ImportItemIn,
    IntegrationIn,
    PublishIn,
    UA,
    basecamp_credentials,
)

router = APIRouter(prefix="/api/integrations", tags=["integrations"])

router.get("")(_service.list_integrations)
router.get("/network/interfaces")(_service.list_network_interfaces)
router.get("/network/routes")(_service.network_routes)
router.post("/network/routes")(_service.allow_network_route)
router.delete("/network/routes")(_service.remove_network_routes)


# ── S2S-101: reglas de salida, vínculos de tareas y registro de envíos ─────────

class OutboundRuleIn(BaseModel):
    project_id: str = Field(min_length=1, max_length=128)
    event: str = Field(min_length=1, max_length=64)
    provider: str = Field(min_length=1, max_length=64)
    enabled: bool = True
    config: dict[str, Any] = Field(default_factory=dict)


class OutboundRulePatch(BaseModel):
    enabled: bool | None = None
    config: dict[str, Any] | None = None


class TaskLinkIn(BaseModel):
    provider: str = Field(min_length=1, max_length=64)
    external_id: str = Field(min_length=1, max_length=255)
    external_key: str = Field(default="", max_length=255)
    url: str = Field(default="", max_length=2048)
    title: str = Field(default="", max_length=500)
    external_status: str = Field(default="", max_length=128)


@router.get("/outbound/rules")
def list_outbound_rules(project_id: str = ""):
    return {"rules": _outbound.list_rules(project_id)}


@router.post("/outbound/rules", status_code=201)
def create_outbound_rule(body: OutboundRuleIn):
    try:
        return _outbound.create_rule(
            project_id=body.project_id, event=body.event, provider=body.provider,
            enabled=body.enabled, config=body.config,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.patch("/outbound/rules/{rule_id}")
def patch_outbound_rule(rule_id: int, body: OutboundRulePatch):
    updated = _outbound.update_rule(rule_id, enabled=body.enabled, config=body.config)
    if not updated:
        raise HTTPException(404, "Regla no encontrada")
    return updated


@router.delete("/outbound/rules/{rule_id}")
def delete_outbound_rule(rule_id: int):
    if not _outbound.delete_rule(rule_id):
        raise HTTPException(404, "Regla no encontrada")
    return {"ok": True}


@router.get("/outbound/deliveries")
def list_outbound_deliveries(project_id: str = "", limit: int = 50):
    return {"deliveries": _outbound.list_deliveries(project_id, limit)}


@router.get("/tasks/{task_id}/links")
def list_task_links(task_id: int):
    return {"links": _outbound.list_links(task_id)}


@router.post("/tasks/{task_id}/links", status_code=201)
def create_task_link(task_id: int, body: TaskLinkIn):
    try:
        return _outbound.create_link(
            task_id, provider=body.provider, external_id=body.external_id,
            external_key=body.external_key, url=body.url, title=body.title,
            external_status=body.external_status,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/links/{link_id}")
def delete_task_link(link_id: int):
    if not _outbound.delete_link(link_id):
        raise HTTPException(404, "Vínculo no encontrado")
    return {"ok": True}


router.put("/{iid}")(_service.save_integration)
router.post("", status_code=201)(_service.add_connection)
router.delete("/{iid}")(_service.remove_integration)
router.post("/{iid}/test")(_service.test_integration)
router.post("/{iid}/egress/test")(_service.test_egress)
router.post("/{iid}/tls/trust")(_service.trust_tls)
router.post("/{iid}/tls/import")(_service.import_tls)
router.delete("/{iid}/tls/trust")(_service.untrust_tls)
router.get("/{iid}/items")(_service.list_provider_items)
router.post("/{iid}/import", status_code=201)(_service.import_provider_items)
router.post("/{iid}/publish")(_service.publish_to_provider)

# Referencias a handlers del servicio
list_integrations = _service.list_integrations
save_integration = _service.save_integration
add_connection = _service.add_connection
remove_integration = _service.remove_integration
test_integration = _service.test_integration
test_egress = _service.test_egress
trust_tls = _service.trust_tls
import_tls = _service.import_tls
untrust_tls = _service.untrust_tls
list_network_interfaces = _service.list_network_interfaces
list_provider_items = _service.list_provider_items
import_provider_items = _service.import_provider_items
publish_to_provider = _service.publish_to_provider
