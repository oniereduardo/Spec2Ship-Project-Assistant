"""Capa HTTP (logical_projects): CRUD de proyectos lógicos, match de repos y vinculación."""
from fastapi import APIRouter

from . import logical_service as _service

router = APIRouter(prefix="/api", tags=["logical-projects"])

router.get("/logical-projects")(_service.list_logical_projects)
router.post("/logical-projects", status_code=201)(_service.create_logical_project)
router.post("/logical-projects/match")(_service.match_repos_to_logical_projects)
router.get("/logical-projects/{logical_project_id}")(_service.get_logical_project)
router.get("/logical-projects/{logical_project_id}/methodology-preview")(_service.preview_methodology_change)
router.patch("/logical-projects/{logical_project_id}")(_service.update_logical_project)
router.delete("/logical-projects/{logical_project_id}")(_service.delete_logical_project)
router.put("/projects/{project_id}/link")(_service.link_project_repo)
