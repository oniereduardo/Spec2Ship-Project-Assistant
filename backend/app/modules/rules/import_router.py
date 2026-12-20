"""Capa HTTP (rules/import): descubrimiento e importación local de guías y reglas."""
from fastapi import APIRouter

from . import import_service as _service

router = APIRouter(prefix="/api/rules", tags=["rules-import"])

router.get("/import-sources")(_service.list_rule_import_sources)
router.post("/import-local", status_code=201)(_service.import_local_rules)
