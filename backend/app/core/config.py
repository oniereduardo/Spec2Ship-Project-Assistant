"""Rutas y constantes globales de Spec2Ship."""
import os
from pathlib import Path

HOME = Path.home()
# Código del producto (este repositorio) y datos del usuario (config, base de datos, proyectos…) van por separado.
APP_ROOT = Path(__file__).resolve().parents[3]
ORCH_ROOT = Path(os.environ.get("ORCH_ROOT", HOME / ".ai-orchestrator")).resolve()


def port() -> int:
    """Puerto del backend: ORCH_PORT, «port» en config.json o 8000."""
    env = os.environ.get("ORCH_PORT", "").strip()
    if env.isdigit():
        return int(env)
    try:
        import json
        value = json.loads((ORCH_ROOT / "config.json").read_text(encoding="utf-8")).get("port")
        return int(value) if value else 8000
    except (OSError, ValueError, TypeError):
        return 8000


def pg_port() -> int:
    """Puerto del PostgreSQL de Spec2Ship: ORCH_PG_PORT, «pg_port» en config.json o 5432 (S2S-123).

    El instalador guarda otro puerto cuando el 5432 lo ocupa otro PostgreSQL (por ejemplo, un 14 de otra aplicación).
    """
    env = os.environ.get("ORCH_PG_PORT", "").strip()
    if env.isdigit():
        return int(env)
    try:
        import json
        value = json.loads((ORCH_ROOT / "config.json").read_text(encoding="utf-8-sig")).get("pg_port")
        return int(value) if value else 5432
    except (OSError, ValueError, TypeError, AttributeError):
        return 5432


def app_version() -> str:
    """Versión instalada (archivo VERSION del repositorio)."""
    try:
        return (APP_ROOT / "VERSION").read_text(encoding="utf-8").strip() or "?"
    except OSError:
        return "?"

CORE_RULES_DIR = ORCH_ROOT / "core-rules"
SKILLS_DIR = ORCH_ROOT / "skills"
MCPS_DIR = ORCH_ROOT / "mcps"
ADAPTERS_DIR = MCPS_DIR / "adapters"
MCPS_REGISTRY = MCPS_DIR / "mcps.json"
PROJECTS_DIR = ORCH_ROOT / "projects"
DB_PATH = Path(os.environ.get("ORCH_DB", PROJECTS_DIR / "orchestrator.db"))
DATABASE_URL = os.environ.get("ORCH_DATABASE_URL", "").strip()

DEFAULT_WORKSPACE_ID = "default"
DEFAULT_USER_ID = "default"
DEFAULT_VISIBILITY = "workspace"
DEFAULT_METHODOLOGY_KEY = "spec_driven"

EDITIONS = ("community", "enterprise")


def edition() -> str:
    """Edición activa de Spec2Ship: ORCH_EDITION ('community' por defecto | 'enterprise')."""
    raw = os.environ.get("ORCH_EDITION", "community").strip().lower()
    return "enterprise" if raw == "enterprise" else "community"

METHODOLOGY_CATALOG = {
    "spec_driven": {
        "key": "spec_driven",
        "name": "Spec-Driven (Spec2Ship)",
        "stages": ["pending", "planning", "in_progress", "testing", "done"],
        "required_artifacts": ["spec", "cun", "cus", "qa"],
        "artifacts_by_stage": {
            "planning": ["spec", "cun", "cus"],
            "testing": ["qa"],
        },
        "recommended_skills": ["task-classification", "global-workflow-standards"],
        "planning_guide": "Definir especificación, criterios de aceptación verificables (CA) y estrategia de validación antes de implementar.",
        "require_plan_review": True,
        "require_qa_report": True,
    },
    "scrum": {
        "key": "scrum",
        "name": "Scrum",
        "stages": ["pending", "planning", "in_progress", "testing", "done"],
        "required_artifacts": ["user_story", "sprint_backlog", "qa"],
        "artifacts_by_stage": {
            "planning": ["user_story", "sprint_backlog"],
            "testing": ["qa"],
            "done": ["sprint_review"],
        },
        "recommended_skills": ["task-classification", "global-workflow-standards"],
        "planning_guide": "Estructurar como historias de usuario con criterios de aceptación y estimación asignada a sprint.",
        "require_plan_review": True,
        "require_qa_report": True,
        "sprint_driven": True,
    },
    "kanban": {
        "key": "kanban",
        "name": "Kanban Continuo",
        "stages": ["pending", "in_progress", "testing", "done"],
        "required_artifacts": ["qa"],
        "artifacts_by_stage": {
            "in_progress": ["checklist"],
            "testing": ["qa"],
        },
        "recommended_skills": ["task-classification"],
        "planning_guide": "Flujo continuo con alcance ligero, límites WIP y validación rápida antes de mover a hecho.",
        "require_plan_review": False,
        "require_qa_report": True,
    },
    "enterprise_hybrid": {
        "key": "enterprise_hybrid",
        "name": "Enterprise Hybrid",
        "stages": ["pending", "planning", "in_progress", "testing", "done"],
        "required_artifacts": ["spec", "cun", "cus", "diag-seq", "qa"],
        "artifacts_by_stage": {
            "planning": ["spec", "cun", "cus", "diag-seq"],
            "testing": ["qa"],
        },
        "recommended_skills": ["task-classification", "global-workflow-standards", "clean-architecture"],
        "planning_guide": "Combinar contratos cross-project, diagramas de secuencia y revisión formal de plan y QA.",
        "require_plan_review": True,
        "require_qa_report": True,
        "cross_project_contracts": True,
    },
    "rup": {
        "key": "rup",
        "name": "RUP (Rational Unified Process)",
        "stages": ["pending", "planning", "in_progress", "testing", "done"],
        "required_artifacts": ["use_case", "architecture_diagram", "spec", "qa"],
        "artifacts_by_stage": {
            "planning": ["use_case", "architecture_diagram", "spec"],
            "in_progress": ["component_design"],
            "testing": ["qa", "test_plan"],
        },
        "recommended_skills": ["task-classification", "clean-architecture", "global-workflow-standards"],
        "planning_guide": "Iterativo centrado en casos de uso, vista de arquitectura (4+1) y trazabilidad requisitos-pruebas.",
        "require_plan_review": True,
        "require_qa_report": True,
    },
    "waterfall": {
        "key": "waterfall",
        "name": "Cascada (Waterfall)",
        "stages": ["pending", "planning", "in_progress", "testing", "done"],
        "required_artifacts": ["srs", "design_doc", "test_plan", "qa"],
        "artifacts_by_stage": {
            "planning": ["srs", "design_doc"],
            "testing": ["test_plan", "qa"],
            "done": ["release_signoff"],
        },
        "recommended_skills": ["task-classification", "global-workflow-standards"],
        "planning_guide": "Fases secuenciales con especificación de requisitos (SRS) y diseño aprobados antes de iniciar desarrollo.",
        "require_plan_review": True,
        "require_qa_report": True,
    },
}

MEMBER_ROLES = (
    "architect",
    "pm",
    "backend_dev",
    "frontend_dev",
    "mobile_dev",
    "qa_engineer",
    "devops",
    "analyst",
)
NODE_KINDS = (
    "project",
    "logical_project",
    "capability",
    "contract",
    "event",
    "package",
    "use_case",
    "business_rule",
)
NODE_DIRECTIONS = ("exposes", "consumes", "internal")
ECOSYSTEM_EDGE_TYPES = (
    "belongs_to",
    "depends_on",
    "triggers",
    "cross_project_link",
    "EXPOSES",
    "CONSUMES",
    "IMPLEMENTS",
    "GOVERNED_BY",
    "DEPENDS_ON",
    "PART_OF",
)

# Fuentes de skills del sistema (solo lectura) además de las globales.
SYSTEM_SKILL_DIRS = {
    "agents-home": HOME / ".agents" / "skills",
    "claude-home": HOME / ".claude" / "skills",
}
# Configuraciones MCP estándar de cada cliente (se leen, nunca se copian sus secretos).
MCP_CLIENT_CONFIGS = {
    "antigravity": HOME / ".gemini" / "config" / "mcp_config.json",
    "claude-code": HOME / ".claude.json",
    "opencode": HOME / ".config" / "opencode" / "opencode.json",
}

TASK_STATUSES = ("pending", "planning", "in_progress", "testing", "done")
TASK_PRIORITIES = ("low", "medium", "high", "critical")
NODE_TYPES = ("project", "use_case")
NODE_STATUSES = ("planned", "implemented", "tested")
EDGE_TYPES = ("belongs_to", "depends_on", "triggers", "cross_project_link")

CORS_ORIGINS = [
    "http://localhost:5173", "http://127.0.0.1:5173",
    "http://localhost:4173", "http://127.0.0.1:4173",
    f"http://localhost:{port()}", f"http://127.0.0.1:{port()}",
]
