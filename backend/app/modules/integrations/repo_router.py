"""Capa HTTP (integrations): define endpoints FastAPI y delega en `repo_service`."""
from fastapi import APIRouter

from . import repo_service as _service
from .repo_service import (
    PR_STATUS,
    SEP,
    parse_remote,
    provider_of,
)

router = APIRouter(prefix="/api/repo", tags=["repo"])

router.get("/{project_id}")(_service.repo_status)
router.get("/{project_id}/diff")(_service.repo_diff)
router.post("/{project_id}/fetch")(_service.repo_fetch)
router.post("/{project_id}/commit")(_service.repo_commit)
router.post("/{project_id}/push")(_service.repo_push)
router.get("/{project_id}/gitlab")(_service.repo_gitlab)
router.get("/{project_id}/github")(_service.repo_github)
router.get("/{project_id}/hosting")(_service.repo_hosting)

# Referencias a handlers del servicio
repo_status = _service.repo_status
repo_diff = _service.repo_diff
repo_fetch = _service.repo_fetch
repo_commit = _service.repo_commit
repo_push = _service.repo_push
repo_gitlab = _service.repo_gitlab
repo_github = _service.repo_github
repo_hosting = _service.repo_hosting
