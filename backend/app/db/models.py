"""Modelos declarativos SQLAlchemy 2 para PostgreSQL 16 (y compatibilidad JSON/JSONB).

Incluye todas las tablas activas de Spec2Ship más los cimientos empresariales
del 1er MVP (S2S-059):
- Identidad canónica cross-project (`canonical_key`, `node_kind`, `direction`, `env`, `branch`).
- Metodologías de proyecto (`methodology_key`, `methodology_config` JSONB).
- Multi-tenant y perfiles por rol (`workspace_id`, `visibility`, `users`, `project_members`).
"""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# JSONB nativo en PostgreSQL 16; JSON estándar en otros dialectos.
JSONType = JSON().with_variant(JSONB(), "postgresql")

CANONICAL_URI_RE = re.compile(
    r"^(?:api:[a-z0-9_-]+:[A-Z]+:[^\s]+|event:[a-z0-9_-]+:[^\s]+|pkg:[a-z0-9_-]+:[^\s]+|uc:[^\s]+|rule:[^\s]+|proj:[^\s]+|cap:[^\s]+|node:[^\s]+)$"
)


def normalize_canonical_key(
    raw_key: str | None = None,
    *,
    node_id: str = "",
    node_kind: str = "use_case",
    project_id: str | None = None,
) -> str:
    """Normaliza o genera una URI canónica determinista para `graph_nodes.canonical_key`."""
    cleaned = str(raw_key or "").strip()
    if cleaned:
        if CANONICAL_URI_RE.match(cleaned):
            return cleaned
        slug = re.sub(r"[^a-zA-Z0-9._:/@-]+", "-", cleaned).strip("-").lower()
        return slug if ":" in slug else f"node:{slug}"

    base = re.sub(r"[^a-zA-Z0-9._:/@-]+", "-", (node_id or "unnamed").strip()).strip("-").lower()
    if node_kind == "project":
        return f"proj:{base}"
    if node_kind == "use_case":
        return f"uc:{base}"
    if node_kind == "business_rule":
        return f"rule:{base}"
    if node_kind == "capability":
        return f"cap:{base}"
    if node_kind == "package":
        return f"pkg:generic:{base}"
    if node_kind == "event":
        return f"event:topic:{base}"
    if node_kind == "contract":
        prefix = f"{project_id}:" if project_id else ""
        return f"api:rest:GET:/{prefix}{base}"
    return f"node:{base}"


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, default="Usuario local")
    email: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)


class LogicalProject(Base):
    """Capa organizativa de producto: agrupa 0..N repositorios (`projects`) bajo un mismo proyecto lógico."""
    __tablename__ = "logical_projects"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        String(128), nullable=False, default="default", server_default="default", index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    project_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="other", server_default="other"
    )
    layers: Mapped[list[Any]] = mapped_column(
        JSONType, nullable=False, default=list, server_default=text("'[]'")
    )
    methodology_key: Mapped[str] = mapped_column(
        String(64), nullable=False, default="spec_driven", server_default="spec_driven"
    )
    methodology_config: Mapped[dict[str, Any]] = mapped_column(
        JSONType, nullable=False, default=dict, server_default=text("'{}'")
    )
    domain_context: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    color: Mapped[str] = mapped_column(String(32), nullable=False, default="", server_default="")
    created_by: Mapped[str] = mapped_column(
        String(128), nullable=False, default="default", server_default="default"
    )
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "project_type IN ('mobile_app','web_app','rest_api','distributed_system','library','other')",
            name="ck_logical_projects_type",
        ),
    )


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        String(128), nullable=False, default="default", server_default="default", index=True
    )
    visibility: Mapped[str] = mapped_column(
        String(32), nullable=False, default="workspace", server_default="workspace"
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    stack: Mapped[str] = mapped_column(String(128), nullable=False, default="", server_default="")
    color: Mapped[str] = mapped_column(String(32), nullable=False, default="", server_default="")
    analyzer: Mapped[str] = mapped_column(String(64), nullable=False, default="auto", server_default="auto")
    repo_connection: Mapped[str] = mapped_column(String(128), nullable=False, default="", server_default="")
    methodology_key: Mapped[str] = mapped_column(
        String(64), nullable=False, default="spec_driven", server_default="spec_driven"
    )
    methodology_config: Mapped[dict[str, Any]] = mapped_column(
        JSONType, nullable=False, default=dict, server_default=text("'{}'")
    )
    logical_project_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("logical_projects.id", ondelete="SET NULL"), nullable=True, index=True
    )
    layer_kind: Mapped[str] = mapped_column(String(32), nullable=False, default="", server_default="")
    repo_key: Mapped[str] = mapped_column(String(255), nullable=False, default="", server_default="", index=True)
    linked_by: Mapped[str] = mapped_column(
        String(128), nullable=False, default="default", server_default="default"
    )
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        CheckConstraint("visibility IN ('workspace','public_org')", name="ck_projects_visibility"),
    )


class ProjectMember(Base):
    __tablename__ = "project_members"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str] = mapped_column(
        String(128), nullable=False, default="default", server_default="default", index=True
    )
    project_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, default="default", server_default="default"
    )
    role: Mapped[str] = mapped_column(String(64), nullable=False, default="architect", server_default="architect")
    role_preferences: Mapped[dict[str, Any]] = mapped_column(
        JSONType, nullable=False, default=dict, server_default=text("'{}'")
    )
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        UniqueConstraint("workspace_id", "project_id", "user_id", name="ux_project_members_ws_proj_user"),
        CheckConstraint(
            "role IN ('architect','pm','backend_dev','frontend_dev','mobile_dev','qa_engineer','devops','analyst')",
            name="ck_project_members_role",
        ),
    )


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str] = mapped_column(
        String(128), nullable=False, default="default", server_default="default", index=True
    )
    visibility: Mapped[str] = mapped_column(
        String(32), nullable=False, default="workspace", server_default="workspace"
    )
    project_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    parent_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=True
    )
    code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", server_default="pending")
    priority: Mapped[str] = mapped_column(String(32), nullable=False, default="medium", server_default="medium")
    # S2S-107: cuánto cuesta (rango de horas y si el plan necesita aprobación); la prioridad decide el orden
    complexity: Mapped[str] = mapped_column(String(32), nullable=False, default="medium", server_default="medium")
    # S2S-108: rol del catálogo de Agentes que necesita la tarea (decide a quién se asigna)
    required_role: Mapped[str] = mapped_column(String(64), nullable=False, default="developer", server_default="developer")
    task_type: Mapped[str] = mapped_column(String(32), nullable=False, default="feature", server_default="feature")
    agent: Mapped[str] = mapped_column(String(128), nullable=False, default="", server_default="")
    plan: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    prerequisites: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    technical_scope: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list, server_default=text("'[]'"))
    out_of_scope: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    acceptance_criteria: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list, server_default=text("'[]'"))
    validation_strategy: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    validation: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    tags: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list, server_default=text("'[]'"))
    files: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list, server_default=text("'[]'"))
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    review_state: Mapped[str] = mapped_column(String(32), nullable=False, default="", server_default="")
    reviewed_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    deleted_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sprint: Mapped[str] = mapped_column(String(128), nullable=False, default="", server_default="")
    estimated_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)
    completed_at: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        CheckConstraint("status IN ('pending','planning','in_progress','testing','done')", name="ck_tasks_status"),
        CheckConstraint("priority IN ('low','medium','high','critical')", name="ck_tasks_priority"),
        CheckConstraint("complexity IN ('low','medium','high','critical')", name="ck_tasks_complexity"),
        CheckConstraint("task_type IN ('feature','modification','bugfix','refactor')", name="ck_tasks_type"),
        CheckConstraint("visibility IN ('workspace','public_org')", name="ck_tasks_visibility"),
        Index(
            "ux_tasks_code",
            "project_id",
            "code",
            unique=True,
            postgresql_where=text("code IS NOT NULL AND deleted_at IS NULL"),
            sqlite_where=text("code IS NOT NULL AND deleted_at IS NULL"),
        ),
        Index("ix_tasks_project", "project_id", "status"),
        Index("ix_tasks_parent", "parent_id"),
        Index("ix_tasks_deleted", "deleted_at"),
        Index("ix_tasks_sprint", "sprint"),
    )


class TaskDep(Base):
    __tablename__ = "task_deps"

    task_id: Mapped[int] = mapped_column(Integer, ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True)
    depends_on_id: Mapped[int] = mapped_column(Integer, ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True)
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        CheckConstraint("task_id != depends_on_id", name="ck_task_deps_no_self"),
        Index("ix_task_deps_target", "depends_on_id"),
    )


class TaskLog(Base):
    __tablename__ = "task_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str | None] = mapped_column(String(128), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True)
    task_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=True)
    kind: Mapped[str] = mapped_column(String(64), nullable=False, default="log", server_default="log")
    level: Mapped[str] = mapped_column(String(32), nullable=False, default="info", server_default="info")
    agent: Mapped[str] = mapped_column(String(128), nullable=False, default="", server_default="")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict, server_default=text("'{}'"))
    source: Mapped[str] = mapped_column(String(128), nullable=False, default="", server_default="")
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        Index("ix_logs_task", "task_id", "created_at"),
        Index("ix_logs_created", "created_at"),
    )


class TestRun(Base):
    __tablename__ = "test_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(Integer, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False)
    suite: Mapped[str] = mapped_column(String(128), nullable=False, default="", server_default="")
    command: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    passed: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    screenshots: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list, server_default=text("'[]'"))
    agent: Mapped[str] = mapped_column(String(128), nullable=False, default="", server_default="")
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        CheckConstraint("status IN ('passed','failed','error','skipped')", name="ck_test_runs_status"),
    )


class QaReport(Base):
    __tablename__ = "qa_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(Integer, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, unique=True)
    project_id: Mapped[str] = mapped_column(String(128), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    intervention_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="Nueva Funcionalidad", server_default="Nueva Funcionalidad"
    )
    environment: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    verdict: Mapped[str] = mapped_column(String(64), nullable=False, default="APROBADO", server_default="APROBADO")
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    changes_trace: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list, server_default=text("'[]'"))
    test_matrix: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list, server_default=text("'[]'"))
    findings_resolved: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list, server_default=text("'[]'"))
    findings_pending: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list, server_default=text("'[]'"))
    commands_output: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    evidence_links: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list, server_default=text("'[]'"))
    screenshots: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list, server_default=text("'[]'"))
    agent: Mapped[str] = mapped_column(String(128), nullable=False, default="", server_default="")
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "verdict IN ('APROBADO','APROBADO CON OBSERVACIONES','BLOQUEADO')",
            name="ck_qa_reports_verdict",
        ),
        Index("ix_qa_reports_project", "project_id", "updated_at"),
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str | None] = mapped_column(String(128), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True)
    task_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=True)
    sender: Mapped[str] = mapped_column(String(128), nullable=False)
    recipient: Mapped[str] = mapped_column(String(128), nullable=False, default="*", server_default="*")
    kind: Mapped[str] = mapped_column(String(64), nullable=False, default="comment", server_default="comment")
    body: Mapped[str] = mapped_column(Text, nullable=False)
    reply_to: Mapped[int | None] = mapped_column(Integer, ForeignKey("messages.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)
    read_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    read_by: Mapped[str | None] = mapped_column(String(128), nullable=True)

    __table_args__ = (
        Index("ix_messages_inbox", "recipient", "read_at"),
        Index("ix_messages_task", "task_id", "created_at"),
    )


class Agent(Base):
    __tablename__ = "agents"

    name: Mapped[str] = mapped_column(String(128), primary_key=True)
    last_seen: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_project: Mapped[str | None] = mapped_column(String(128), nullable=True)
    requests: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(64), nullable=False, default="info", server_default="info")
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    agent: Mapped[str] = mapped_column(String(128), nullable=False, default="", server_default="")
    project_id: Mapped[str] = mapped_column(String(128), nullable=False, default="", server_default="")
    task_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    link: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    level: Mapped[str] = mapped_column(String(32), nullable=False, default="info", server_default="info")
    read_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        Index("ix_notifications_created", "created_at"),
        Index("ix_notifications_unread", "read_at"),
    )


class GraphNode(Base):
    __tablename__ = "graph_nodes"

    id: Mapped[str] = mapped_column(String(255), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        String(128), nullable=False, default="default", server_default="default", index=True
    )
    visibility: Mapped[str] = mapped_column(
        String(32), nullable=False, default="workspace", server_default="workspace"
    )
    canonical_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    type: Mapped[str] = mapped_column(String(32), nullable=False, default="use_case", server_default="use_case")
    node_kind: Mapped[str] = mapped_column(String(64), nullable=False, default="use_case", server_default="use_case")
    direction: Mapped[str] = mapped_column(String(32), nullable=False, default="internal", server_default="internal")
    env: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="")
    branch: Mapped[str] = mapped_column(String(128), nullable=False, default="", server_default="")
    project_id: Mapped[str | None] = mapped_column(String(128), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="planned", server_default="planned")
    tags: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list, server_default=text("'[]'"))
    meta: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict, server_default=text("'{}'"))
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="manual", server_default="manual")
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        CheckConstraint("type IN ('project','use_case')", name="ck_graph_nodes_type"),
        CheckConstraint(
            "node_kind IN ('project','logical_project','capability','contract','event','package','use_case','business_rule')",
            name="ck_graph_nodes_kind",
        ),
        CheckConstraint("direction IN ('exposes','consumes','internal')", name="ck_graph_nodes_direction"),
        CheckConstraint("status IN ('planned','implemented','tested')", name="ck_graph_nodes_status"),
        CheckConstraint("visibility IN ('workspace','public_org')", name="ck_graph_nodes_visibility"),
        Index(
            "ux_graph_nodes_ws_canonical",
            "workspace_id",
            "canonical_key",
            unique=True,
            postgresql_where=text("canonical_key IS NOT NULL"),
            sqlite_where=text("canonical_key IS NOT NULL"),
        ),
    )


class GraphEdge(Base):
    __tablename__ = "graph_edges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str] = mapped_column(
        String(128), nullable=False, default="default", server_default="default", index=True
    )
    visibility: Mapped[str] = mapped_column(
        String(32), nullable=False, default="workspace", server_default="workspace"
    )
    source: Mapped[str] = mapped_column(String(255), ForeignKey("graph_nodes.id", ondelete="CASCADE"), nullable=False)
    target: Mapped[str] = mapped_column(String(255), ForeignKey("graph_nodes.id", ondelete="CASCADE"), nullable=False)
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    relation_label: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    origin: Mapped[str] = mapped_column(String(64), nullable=False, default="manual", server_default="manual")
    props: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict, server_default=text("'{}'"))
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        UniqueConstraint("workspace_id", "source", "target", "type", name="ux_graph_edges_ws_src_tgt_type"),
        CheckConstraint(
            "type IN ('belongs_to','depends_on','triggers','cross_project_link','EXPOSES','CONSUMES','IMPLEMENTS','GOVERNED_BY','DEPENDS_ON','PART_OF')",
            name="ck_graph_edges_type",
        ),
        CheckConstraint("visibility IN ('workspace','public_org')", name="ck_graph_edges_visibility"),
    )


class TaskLink(Base):
    """S2S-101 / S2S-102: vínculo persistente entre una tarea local y una issue/tarjeta externa."""
    __tablename__ = "task_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str] = mapped_column(
        String(128), nullable=False, default="default", server_default="default", index=True
    )
    project_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    task_id: Mapped[int] = mapped_column(Integer, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    external_key: Mapped[str] = mapped_column(String(255), nullable=False, default="", server_default="")
    url: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    title: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    external_status: Mapped[str] = mapped_column(String(128), nullable=False, default="", server_default="")
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        UniqueConstraint("workspace_id", "task_id", "provider", "external_id", name="ux_task_links_ws_task_prov_ext"),
    )


class OutboundRule(Base):
    """S2S-101: regla por proyecto para publicar cambios de fase o avisos hacia proveedores externos."""
    __tablename__ = "outbound_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str] = mapped_column(
        String(128), nullable=False, default="default", server_default="default", index=True
    )
    project_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    event: Mapped[str] = mapped_column(String(64), nullable=False)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    enabled: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    config: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict, server_default=text("'{}'"))
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)


class OutboundDelivery(Base):
    """S2S-101: registro de envíos y reintentos de integraciones de salida (sin secretos)."""
    __tablename__ = "outbound_deliveries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str] = mapped_column(
        String(128), nullable=False, default="default", server_default="default", index=True
    )
    project_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    task_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    rule_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    event: Mapped[str] = mapped_column(String(64), nullable=False)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ok", server_default="ok")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)


class AgentAccessLog(Base):
    """S2S-089: auditoría en tiempo real de accesos de agentes (lecturas y escrituras, sin cuerpos ni secretos)."""
    __tablename__ = "agent_access_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(String(128), nullable=False, default="", server_default="", index=True)
    task_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    agent: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    client: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="")
    action: Mapped[str] = mapped_column(String(128), nullable=False, default="", server_default="")
    method: Mapped[str] = mapped_column(String(16), nullable=False, default="GET", server_default="GET")
    path: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    status: Mapped[int] = mapped_column(Integer, nullable=False, default=200, server_default="200")
    ok: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    data: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict, server_default=text("'{}'"))
    created_at: Mapped[str] = mapped_column(String(64), nullable=False, index=True)


class TaskLesson(Base):
    """S2S-104: lecciones consolidadas e índice de búsqueda de tareas cerradas o con QA."""
    __tablename__ = "task_lessons"

    task_id: Mapped[int] = mapped_column(Integer, ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        String(128), nullable=False, default="default", server_default="default", index=True
    )
    project_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="", index=True)
    title: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="done", server_default="done")
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    lessons: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list, server_default=text("'[]'"))
    modules: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list, server_default=text("'[]'"))
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)


__all__ = [
    "Base",
    "JSONType",
    "User",
    "LogicalProject",
    "Project",
    "ProjectMember",
    "Task",
    "TaskDep",
    "TaskLog",
    "TaskLink",
    "TaskLesson",
    "OutboundRule",
    "OutboundDelivery",
    "AgentAccessLog",
    "TestRun",
    "QaReport",
    "Message",
    "Agent",
    "Notification",
    "GraphNode",
    "GraphEdge",
    "normalize_canonical_key",
]
