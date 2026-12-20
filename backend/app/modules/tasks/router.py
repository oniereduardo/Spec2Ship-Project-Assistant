"""Capa HTTP (tasks): define endpoints FastAPI y delega en `service`."""
from fastapi import APIRouter

from . import file_locks as _locks
from . import git_guard as _guard
from . import service as _service
from .service import (
    BulkTaskPatch,
    DepIn,
    ReviewIn,
    STATUS_ES,
    add_log,
    get_task_or_404,
    insert_task,
    needs_review,
)

router = APIRouter(prefix="/api", tags=["tasks"])

router.get("/tasks")(_service.list_tasks)
router.post("/tasks", status_code=201)(_service.create_task)
router.get("/tasks/sprints")(_service.list_sprints)
router.get("/tasks/next-code")(_service.next_code)
router.get("/tasks/next")(_service.next_task)
router.get("/tasks/similar")(_service.similar_tasks)
router.get("/tasks/file-locks")(_locks.list_file_locks)
router.post("/tasks/file-locks/check")(_locks.check_files)
router.get("/tasks/file-locks/queue")(_locks.file_locks_queue)
router.post("/tasks/file-locks/acquire")(_locks.acquire_file_lock)
router.post("/tasks/file-locks/renew")(_locks.renew_file_lock)
router.post("/tasks/file-locks/release")(_locks.release_file_lock)
router.get("/tasks/by-code/{project_id}/{code}")(_service.get_task_by_code)
router.get("/tasks/{task_id}")(_service.get_task)
router.get("/tasks/{task_id}/deps")(_service.get_task_deps)
router.post("/tasks/{task_id}/deps", status_code=201)(_service.add_task_dep)
router.delete("/tasks/{task_id}/deps/{depends_on_id}")(_service.remove_task_dep)
router.post("/tasks/bulk")(_service.bulk_update_tasks)
router.patch("/tasks/{task_id}")(_service.update_task)
router.delete("/tasks/{task_id}")(_service.delete_task)
router.post("/tasks/{task_id}/subtasks", status_code=201)(_service.create_subtask)
router.post("/tasks/{task_id}/plan")(_service.set_plan)
router.post("/tasks/{task_id}/files")(_locks.claim_files)
router.get("/tasks/{task_id}/qa-report")(_service.get_qa_report)
router.put("/tasks/{task_id}/qa-report")(_service.upsert_qa_report)
router.post("/tasks/{task_id}/qa-report")(_service.upsert_qa_report)
router.post("/tasks/{task_id}/review")(_service.review_plan)
router.get("/tasks/{task_id}/logs")(_service.list_logs)
router.get("/tasks/{task_id}/commits")(_service.list_task_commits)
router.post("/tasks/{task_id}/logs", status_code=201)(_service.create_log)
router.post("/tasks/{task_id}/tests", status_code=201)(_service.create_test_run)
router.get("/logs")(_service.recent_activity)
router.get("/git-guard")(_guard.get_git_guard)  # S2S-108: protección de commits (global)
router.put("/git-guard")(_guard.set_git_guard)
router.get("/stats")(_service.stats)

# Referencias a handlers del servicio
list_tasks = _service.list_tasks
create_task = _service.create_task
list_sprints = _service.list_sprints
next_code = _service.next_code
get_task_by_code = _service.get_task_by_code
get_task = _service.get_task
get_task_deps = _service.get_task_deps
add_task_dep = _service.add_task_dep
remove_task_dep = _service.remove_task_dep
bulk_update_tasks = _service.bulk_update_tasks
update_task = _service.update_task
delete_task = _service.delete_task
create_subtask = _service.create_subtask
set_plan = _service.set_plan
get_qa_report = _service.get_qa_report
upsert_qa_report = _service.upsert_qa_report
upsert_qa_report = _service.upsert_qa_report
review_plan = _service.review_plan
list_logs = _service.list_logs
list_task_commits = _service.list_task_commits
create_log = _service.create_log
create_test_run = _service.create_test_run
recent_activity = _service.recent_activity
stats = _service.stats
