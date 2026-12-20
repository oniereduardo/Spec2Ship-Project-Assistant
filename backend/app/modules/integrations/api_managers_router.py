"""Capa HTTP (integrations · API Managers & Swaggers): delega en `api_managers_service`."""
from fastapi import APIRouter, Request

from . import api_managers_service as _service

router = APIRouter(prefix="/api/api-managers", tags=["api-managers"])

router.get("")(_service.list_managers)
router.post("", status_code=201)(_service.create_manager)
router.post("/migrate-legacy")(_service.migrate_legacy)
router.get("/{mid}")(_service.get_manager)
router.put("/{mid}")(_service.update_manager)
router.delete("/{mid}")(_service.delete_manager)
router.post("/{mid}/test")(_service.test_manager)
router.post("/{mid}/sync")(_service.sync_manager)
router.post("/{mid}/plan")(_service.plan_manager)
router.post("/{mid}/egress/test")(_service.test_egress)
router.post("/{mid}/tls/trust")(_service.trust_tls)
router.post("/{mid}/tls/import")(_service.import_tls)
router.delete("/{mid}/tls/trust")(_service.untrust_tls)


@router.post("/{mid}/probe-endpoint")
def probe_endpoint(mid: str, body: _service.ProbeEndpointIn, request: Request):
    """Los métodos de escritura solo se confirman desde un navegador emparejado con el panel (cookie HttpOnly):
    un agente tiene el token Bearer, pero no esa cookie."""
    from app.core import panel_session
    human = panel_session.valid(request.cookies.get(panel_session.COOKIE))
    return _service.probe_endpoint(mid, body, human_confirmed=human)
