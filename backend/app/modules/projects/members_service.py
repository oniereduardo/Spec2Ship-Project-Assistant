"""Gestión de usuarios, membresías por proyecto y perfiles dinámicos por rol (S2S-079)."""
from __future__ import annotations

import json
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, Field

from app.core.config import MEMBER_ROLES
from app.core.context import current_user_id, current_workspace_id
from app.core.events import publish
from app.modules.projects import repository
from app.modules.projects.service import get_project_or_404

ROLE_PROFILES: dict[str, dict[str, Any]] = {
    "architect": {
        "role": "architect",
        "label": "Arquitecto de Software",
        "recommended_views": ["network", "docs", "artifacts", "tasks"],
        "recommended_skills": ["global-workflow-standards", "clean-architecture"],
        "context_focus": ["contract", "capability", "event", "business_rule"],
    },
    "pm": {
        "role": "pm",
        "label": "Product Manager",
        "recommended_views": ["dashboard", "tasks", "artifacts"],
        "recommended_skills": ["global-workflow-standards"],
        "context_focus": ["business_rule", "use_case", "capability"],
    },
    "backend_dev": {
        "role": "backend_dev",
        "label": "Backend Developer",
        "recommended_views": ["tasks", "repo", "network", "actions"],
        "recommended_skills": ["global-workflow-standards", "fastapi-module"],
        "context_focus": ["contract", "event", "package", "use_case"],
    },
    "frontend_dev": {
        "role": "frontend_dev",
        "label": "Frontend Developer",
        "recommended_views": ["tasks", "repo", "network", "artifacts"],
        "recommended_skills": ["global-workflow-standards", "react-vite-feature"],
        "context_focus": ["contract", "use_case", "package"],
    },
    "mobile_dev": {
        "role": "mobile_dev",
        "label": "Mobile Developer",
        "recommended_views": ["tasks", "repo", "network", "actions"],
        "recommended_skills": ["global-workflow-standards", "flutter-ui-ux"],
        "context_focus": ["contract", "use_case", "package"],
    },
    "qa_engineer": {
        "role": "qa_engineer",
        "label": "QA Engineer",
        "recommended_views": ["tasks", "artifacts", "actions", "network"],
        "recommended_skills": ["global-workflow-standards"],
        "context_focus": ["use_case", "business_rule", "contract"],
    },
    "devops": {
        "role": "devops",
        "label": "DevOps / SRE",
        "recommended_views": ["repo", "actions", "settings", "network"],
        "recommended_skills": ["global-workflow-standards"],
        "context_focus": ["project", "package", "event", "contract"],
    },
    "analyst": {
        "role": "analyst",
        "label": "Analista Funcional / Negocio",
        "recommended_views": ["docs", "artifacts", "tasks", "network"],
        "recommended_skills": ["task-classification", "global-workflow-standards"],
        "context_focus": ["business_rule", "use_case", "contract"],
    },
}


class UserIn(BaseModel):
    id: str = Field(..., pattern=r"^[a-zA-Z0-9._@-]{2,64}$")
    name: str = Field(..., min_length=1, max_length=120)
    email: str = ""


class MemberIn(BaseModel):
    user_id: str = Field(default="default", pattern=r"^[a-zA-Z0-9._@-]{2,64}$")
    role: str = Field(default="architect")
    role_preferences: dict[str, Any] = Field(default_factory=dict)


def list_role_profiles() -> dict[str, Any]:
    return {"roles": list(ROLE_PROFILES.values())}


def list_users() -> dict[str, Any]:
    with repository.session() as conn:
        items = repository.rows(conn.execute("SELECT id, name, email, created_at, updated_at FROM users ORDER BY id"))
    return {"users": items}


def create_user(body: UserIn) -> dict[str, Any]:
    ts = repository.now()
    with repository.session() as conn:
        conn.execute(
            "INSERT INTO users(id, name, email, created_at, updated_at) VALUES(?,?,?,?,?) "
            "ON CONFLICT (id) DO UPDATE SET name=excluded.name, email=excluded.email, updated_at=excluded.updated_at",
            (body.id, body.name, body.email, ts, ts),
        )
        u = repository.row(conn.execute("SELECT id, name, email, created_at, updated_at FROM users WHERE id=?", (body.id,)).fetchone())
    publish("user.updated", u)
    return u or {}


def list_project_members(project_id: str) -> dict[str, Any]:
    ws = current_workspace_id()
    with repository.session() as conn:
        get_project_or_404(conn, project_id)
        items = repository.rows(
            conn.execute(
                "SELECT pm.id, pm.workspace_id, pm.project_id, pm.user_id, pm.role, pm.role_preferences, "
                "u.name AS user_name, u.email AS user_email "
                "FROM project_members pm JOIN users u ON u.id = pm.user_id "
                "WHERE pm.workspace_id=? AND pm.project_id=? ORDER BY pm.user_id",
                (ws, project_id),
            )
        )
    for it in items:
        it["profile"] = ROLE_PROFILES.get(it["role"], ROLE_PROFILES["architect"])
    return {"project_id": project_id, "workspace_id": ws, "members": items}


def upsert_project_member(project_id: str, body: MemberIn) -> dict[str, Any]:
    if body.role not in MEMBER_ROLES:
        raise HTTPException(400, f"Rol no válido: {body.role}")
    ws = current_workspace_id()
    ts = repository.now()
    prefs_json = json.dumps(body.role_preferences or {}, ensure_ascii=False)
    with repository.session() as conn:
        get_project_or_404(conn, project_id)
        if not conn.execute("SELECT 1 FROM users WHERE id=?", (body.user_id,)).fetchone():
            raise HTTPException(404, f"Usuario '{body.user_id}' no existe")
        conn.execute(
            "INSERT INTO project_members(workspace_id, project_id, user_id, role, role_preferences, created_at, updated_at) "
            "VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT (workspace_id, project_id, user_id) DO UPDATE SET "
            "role=excluded.role, role_preferences=excluded.role_preferences, updated_at=excluded.updated_at",
            (ws, project_id, body.user_id, body.role, prefs_json, ts, ts),
        )
        m = repository.row(
            conn.execute(
                "SELECT id, workspace_id, project_id, user_id, role, role_preferences, created_at, updated_at "
                "FROM project_members WHERE workspace_id=? AND project_id=? AND user_id=?",
                (ws, project_id, body.user_id),
            ).fetchone()
        )
    assert m is not None
    m["profile"] = ROLE_PROFILES[body.role]
    publish("project.member.updated", {"project_id": project_id, "user_id": body.user_id, "role": body.role})
    return m


def get_active_project_profile(project_id: str, user_id: str | None = None) -> dict[str, Any]:
    ws = current_workspace_id()
    uid = user_id or current_user_id()
    with repository.session() as conn:
        p = get_project_or_404(conn, project_id)
        m = repository.row(
            conn.execute(
                "SELECT role, role_preferences FROM project_members WHERE workspace_id=? AND project_id=? AND user_id=?",
                (ws, project_id, uid),
            ).fetchone()
        )
    role = (m or {}).get("role") or "architect"
    prefs = (m or {}).get("role_preferences") or {}
    return {
        "project_id": project_id,
        "workspace_id": ws,
        "user_id": uid,
        "methodology_key": p.get("methodology_key") or "spec_driven",
        "role": role,
        "role_preferences": prefs,
        "profile": ROLE_PROFILES.get(role, ROLE_PROFILES["architect"]),
    }
