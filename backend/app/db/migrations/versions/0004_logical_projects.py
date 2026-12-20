"""Proyectos lógicos, vinculación de repositorios y rol analyst (Fase 1).

Revision ID: 0004_logical_projects
Revises: 0003_task_required_role
Create Date: 2026-12-20
"""
from __future__ import annotations

from alembic import op

from app.db.models import Base
from app.db.upgrade import add_missing_columns

revision = "0004_logical_projects"
down_revision = "0003_task_required_role"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, checkfirst=True)
    add_missing_columns(bind)


def downgrade() -> None:
    for col in ("linked_by", "repo_key", "layer_kind", "logical_project_id"):
        op.drop_column("projects", col)
    op.drop_table("logical_projects")
