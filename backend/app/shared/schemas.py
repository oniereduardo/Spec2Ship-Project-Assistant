"""Modelos Pydantic de entrada."""
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.modules.tasks.qa_standards import normalize_level, normalize_task_type

Status = Literal["pending", "planning", "in_progress", "testing", "done"]
Priority = Literal["low", "medium", "high", "critical"]
# S2S-107: cuánto cuesta la tarea (rango de horas y aprobación del plan); la prioridad decide el orden
Complexity = Literal["low", "medium", "high", "critical"]
TaskType = Literal["feature", "modification", "bugfix", "refactor"]
QaVerdict = Literal["APROBADO", "APROBADO CON OBSERVACIONES", "BLOQUEADO"]


class ScopeItem(BaseModel):
    path: str
    responsibility: str = ""


class AcceptanceCriterion(BaseModel):
    id: str = ""
    kind: str = "Flujo Principal"
    given: str = ""
    when: str = ""
    then: str = ""
    text: str = ""


class QaChangeItem(BaseModel):
    commit: str = "—"
    file: str
    change_type: str = "Modificado"
    description: str = ""


class QaTestMatrixItem(BaseModel):
    ca_id: str
    scenario: str
    precondition: str = ""
    expected: str = ""
    status: Literal["PASS", "FAIL", "SKIP"] = "PASS"
    evidence: str = ""


class QaEvidenceItem(BaseModel):
    ca_id: str
    artifact: str
    note: str = ""


class QaFindingItem(BaseModel):
    defect: str
    file: str = ""
    lines: str = ""
    language: str = ""
    error_snippet: str = ""
    fix_snippet: str = ""
    regression_test: str = ""
    commit: str = ""


class QaReportIn(BaseModel):
    intervention_type: str = "Nueva Funcionalidad"
    environment: str = ""
    verdict: QaVerdict = "APROBADO"
    summary: str = ""
    changes_trace: list[QaChangeItem] = []
    test_matrix: list[QaTestMatrixItem] = []
    findings_resolved: list[QaFindingItem | str | dict[str, Any]] = []
    findings_pending: list[QaFindingItem | str | dict[str, Any]] = []
    commands_output: str = ""
    evidence_links: list[Any] = []
    screenshots: list[str] = []
    agent: str = ""


class ProjectIn(BaseModel):
    id: Optional[str] = Field(None, description="slug; si falta se deriva del nombre")
    name: str
    path: str
    description: str = ""
    stack: str = ""
    color: str = ""
    analyzer: str = Field("auto", pattern=r"^[a-z0-9][a-z0-9-]{0,39}$", description="auto, manual o el id de un analizador")
    repo_connection: str = Field("", pattern=r"^([a-z0-9][a-z0-9-]{0,59})?$",
                                 description="'' = automática; o el id de una conexión de GitLab/GitHub")
    methodology_key: str = Field("spec_driven", pattern=r"^[a-z0-9_]{2,40}$")
    methodology_config: dict[str, Any] = Field(default_factory=dict)


class ProjectPatch(BaseModel):
    name: Optional[str] = None
    path: Optional[str] = None
    description: Optional[str] = None
    stack: Optional[str] = None
    color: Optional[str] = None
    analyzer: Optional[str] = Field(None, pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")
    repo_connection: Optional[str] = Field(None, pattern=r"^([a-z0-9][a-z0-9-]{0,59})?$")
    methodology_key: Optional[str] = Field(None, pattern=r"^[a-z0-9_]{2,40}$")
    methodology_config: Optional[dict[str, Any]] = None
    phase_policy: Optional[Literal["manual", "propose", "auto"]] = None


class TaskIn(BaseModel):
    project_id: str
    title: str
    code: Optional[str] = None
    parent_id: Optional[int] = None
    description: str = ""
    status: Status = "pending"
    priority: Priority = "medium"
    complexity: Optional[Complexity] = None  # sin indicar: según las horas estimadas o `medium`
    task_type: TaskType = "feature"
    required_role: Optional[str] = Field(None, max_length=64, description="rol del catálogo de Agentes; sin indicar, se deduce")
    agent: str = ""
    plan: str = ""
    prerequisites: str = ""
    technical_scope: list[ScopeItem] = []
    out_of_scope: str = ""
    acceptance_criteria: list[AcceptanceCriterion] = []
    validation_strategy: str = ""
    validation: str = ""
    tags: list[str] = []
    files: list[str] = []
    sprint: str = ""
    estimated_hours: Optional[float] = Field(None, ge=0, le=2000)

    @field_validator("task_type", mode="before")
    @classmethod
    def _norm_type(cls, v: Any) -> str:
        return normalize_task_type(v)

    @field_validator('priority', 'complexity', mode="before")
    @classmethod
    def _norm_level(cls, v: Any) -> Any:
        return v if v is None else (normalize_level(v) or v)


class SubtaskIn(BaseModel):
    title: str
    code: Optional[str] = None
    description: str = ""
    validation: str = ""
    status: Status = "pending"
    priority: Optional[Priority] = None
    agent: str = ""
    tags: list[str] = []
    estimated_hours: Optional[float] = Field(None, ge=0, le=2000)


class TaskPatch(BaseModel):
    title: Optional[str] = None
    code: Optional[str] = None
    description: Optional[str] = None
    status: Optional[Status] = None
    priority: Optional[Priority] = None
    complexity: Optional[Complexity] = None
    task_type: Optional[TaskType] = None
    required_role: Optional[str] = Field(None, max_length=64)
    agent: Optional[str] = None
    plan: Optional[str] = None
    prerequisites: Optional[str] = None
    technical_scope: Optional[list[ScopeItem]] = None
    out_of_scope: Optional[str] = None
    acceptance_criteria: Optional[list[AcceptanceCriterion]] = None
    validation_strategy: Optional[str] = None
    validation: Optional[str] = None
    tags: Optional[list[str]] = None
    files: Optional[list[str]] = None
    sprint: Optional[str] = None
    parent_id: Optional[int] = None
    estimated_hours: Optional[float] = Field(None, ge=0, le=2000)
    commits: Optional[list[str]] = None
    note: Optional[str] = Field(None, description="mensaje que se guarda en el log junto al cambio")
    force_reason: Optional[str] = Field(None, max_length=1000,
                                        description="motivo para cerrar (done) con dependencias abiertas; queda en el log")

    @field_validator("task_type", mode="before")
    @classmethod
    def _norm_type(cls, v: Any) -> Any:
        return None if v is None else normalize_task_type(v)

    @field_validator('priority', 'complexity', mode="before")
    @classmethod
    def _norm_level(cls, v: Any) -> Any:
        return v if v is None else (normalize_level(v) or v)


class LogIn(BaseModel):
    message: str
    kind: Literal["log", "status", "plan", "test", "handoff", "note", "decision"] = "log"
    level: Literal["info", "warn", "error", "success"] = "info"
    agent: str = ""
    data: dict[str, Any] = {}


class PlanIn(BaseModel):
    plan: str = ""
    agent: str = ""
    set_status: bool = True
    estimated_hours: Optional[float] = Field(None, ge=0, le=2000)
    complexity: Optional[Complexity] = None
    priority: Optional[Priority] = None
    task_type: Optional[TaskType] = None
    required_role: Optional[str] = Field(None, max_length=64)
    prerequisites: Optional[str] = None
    technical_scope: Optional[list[ScopeItem]] = None
    out_of_scope: Optional[str] = None
    acceptance_criteria: Optional[list[AcceptanceCriterion]] = None
    validation_strategy: Optional[str] = None

    @field_validator("task_type", mode="before")
    @classmethod
    def _norm_type(cls, v: Any) -> Any:
        return None if v is None else normalize_task_type(v)
    @field_validator('priority', 'complexity', mode="before")
    @classmethod
    def _norm_level(cls, v: Any) -> Any:
        return v if v is None else (normalize_level(v) or v)


class TestRunIn(BaseModel):
    status: Literal["passed", "failed", "error", "skipped"]
    suite: str = ""
    command: str = ""
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    duration_ms: Optional[int] = None
    output: str = ""
    screenshots: list[str] = []
    agent: str = ""


class DocWrite(BaseModel):
    path: str
    content: str


class McpRun(BaseModel):
    args: list[str] = []
    confirm: bool = False
    timeout: int = Field(60, ge=1, le=900)
    project_id: Optional[str] = None


class McpPatch(BaseModel):
    enabled: bool


class NodeIn(BaseModel):
    id: Optional[str] = None
    type: Literal["project", "use_case"] = "use_case"
    project_id: Optional[str] = None
    label: str
    description: str = ""
    status: Literal["planned", "implemented", "tested"] = "planned"
    tags: list[str] = []
    meta: dict[str, Any] = {}


class NodePatch(BaseModel):
    label: Optional[str] = None
    description: Optional[str] = None
    status: Optional[Literal["planned", "implemented", "tested"]] = None
    tags: Optional[list[str]] = None
    meta: Optional[dict[str, Any]] = None


class EdgeIn(BaseModel):
    source: str
    target: str
    type: Literal["belongs_to", "depends_on", "triggers", "cross_project_link"]
    relation_label: str = ""
    description: str = ""


class GraphSyncIn(BaseModel):
    project_id: Optional[str] = None


class ProjectRef(BaseModel):
    project_id: str


class ProjectMapIn(BaseModel):
    project_id: str
    write_to_repo: bool = Field(False, description="también escribe PROJECT_MAP.md en la raíz del repo")


class ClaimIn(BaseModel):
    task_id: int
    agent: str


class HandoffIn(BaseModel):
    task_id: int
    from_agent: str
    to_agent: str
    summary: str
    files: list[str] = []
    status: Optional[Status] = None
    notify: bool = True


class MonthlyReportIn(BaseModel):
    month: str = Field(..., pattern=r"^\d{4}-\d{2}$")
    project_id: Optional[str] = None
    project_ids: list[str] = []


class NotifyIn(BaseModel):
    title: str
    message: str
    store: bool = True
