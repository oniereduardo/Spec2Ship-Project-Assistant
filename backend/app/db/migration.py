"""Importador transaccional, idempotente y con dry-run de SQLite -> PostgreSQL 16 (S2S-059).

Garantías:
- Nunca escribe secretos ni tokens de config.json en PostgreSQL (CA-10).
- Preserva IDs, relaciones y columnas JSON/JSONB (CA-02).
- Idempotente por ID / clave natural (CA-03).
- Restaura secuencias PostgreSQL >= MAX(id) vía setval (CA-04).
- Transacción atómica con validación de FK: falla sin publicar corte ante datos inválidos (CA-05).
- Soporta restauración desde pg_dump (CA-08) y rollback a SQLite/config (CA-09).
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import text

from app.db.upgrade import _paths, backfill_logical_projects, compute_repo_key, initial_complexity
from app.modules.agents.assignment import infer_role
from app.core.config import DEFAULT_METHODOLOGY_KEY, DEFAULT_USER_ID, DEFAULT_VISIBILITY, DEFAULT_WORKSPACE_ID
from app.db.helpers import JSON_COLUMNS, JSON_LIST_COLUMNS, now
from app.db.models import Base, normalize_canonical_key
from app.db.session import get_engine

SERIAL_TABLES = (
    "tasks",
    "task_logs",
    "test_runs",
    "qa_reports",
    "messages",
    "notifications",
    "graph_edges",
    "project_members",
)

SECRET_CONFIG_KEYS = {
    "token",
    "password",
    "secret",
    "api_key",
    "refresh_token",
    "client_secret",
    "pg_password",
    "database_password",
}


@dataclass
class MigrationReport:
    dry_run: bool
    source_counts: dict[str, int] = field(default_factory=dict)
    target_counts: dict[str, int] = field(default_factory=dict)
    sequences: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    non_secret_settings_keys: list[str] = field(default_factory=list)
    ok: bool = True


def _read_sqlite_table(src: sqlite3.Connection, table: str) -> list[dict[str, Any]]:
    exists = src.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    if not exists:
        return []
    cur = src.execute(f"SELECT * FROM {table}")
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _json_val(col: str, val: Any) -> str:
    if isinstance(val, (dict, list)):
        return json.dumps(val, ensure_ascii=False)
    if val is None or val == "":
        return "[]" if col in JSON_LIST_COLUMNS else "{}"
    try:
        parsed = json.loads(val)
        return json.dumps(parsed, ensure_ascii=False)
    except (TypeError, json.JSONDecodeError):
        return "[]" if col in JSON_LIST_COLUMNS else "{}"


def _extract_non_secret_settings(config_path: Path | None) -> dict[str, Any]:
    """Filtra exclusivamente ajustes no secretos de config.json (CA-10)."""
    if not config_path or not config_path.is_file():
        return {}
    raw = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return {}
    clean: dict[str, Any] = {}
    for k, v in raw.items():
        kl = k.lower()
        if any(s in kl for s in SECRET_CONFIG_KEYS):
            continue
        clean[k] = v
    return clean


def _validate_referential_integrity(data: dict[str, list[dict[str, Any]]]) -> list[str]:
    errors: list[str] = []
    logical_ids = {lp["id"] for lp in data.get("logical_projects", []) if lp.get("id")}
    project_ids = {p["id"] for p in data.get("projects", []) if p.get("id")}
    task_ids = {t["id"] for t in data.get("tasks", []) if t.get("id") is not None}
    node_ids = {n["id"] for n in data.get("graph_nodes", []) if n.get("id")}

    for p in data.get("projects", []):
        lpid = p.get("logical_project_id")
        if lpid is not None and lpid != "" and lpid not in logical_ids:
            errors.append(f"projects.id={p.get('id')}: logical_project_id '{lpid}' inexistente")

    for pm in data.get("project_members", []):
        if pm.get("project_id") not in project_ids:
            errors.append(f"project_members.id={pm.get('id')}: project_id '{pm.get('project_id')}' inexistente")

    for t in data.get("tasks", []):
        if t.get("project_id") not in project_ids:
            errors.append(f"tasks.id={t.get('id')}: project_id '{t.get('project_id')}' inexistente")
        if t.get("parent_id") is not None and t["parent_id"] not in task_ids:
            errors.append(f"tasks.id={t.get('id')}: parent_id '{t.get('parent_id')}' inexistente")

    for d in data.get("task_deps", []):
        if d.get("task_id") not in task_ids or d.get("depends_on_id") not in task_ids:
            errors.append(f"task_deps({d.get('task_id')}->{d.get('depends_on_id')}): tarea inexistente")
        if d.get("task_id") == d.get("depends_on_id"):
            errors.append(f"task_deps: auto-dependencia inválida en task_id={d.get('task_id')}")

    for tr in data.get("test_runs", []):
        if tr.get("task_id") not in task_ids:
            errors.append(f"test_runs.id={tr.get('id')}: task_id '{tr.get('task_id')}' inexistente")

    for qa in data.get("qa_reports", []):
        if qa.get("task_id") not in task_ids or qa.get("project_id") not in project_ids:
            errors.append(f"qa_reports.id={qa.get('id')}: referencia inválida task/project")

    for e in data.get("graph_edges", []):
        if e.get("source") not in node_ids or e.get("target") not in node_ids:
            errors.append(f"graph_edges.id={e.get('id')}: nodo origen/destino inexistente")

    return errors


def migrate_sqlite_to_postgres(
    sqlite_path: Path,
    pg_url: str,
    *,
    config_path: Path | None = None,
    dry_run: bool = False,
) -> MigrationReport:
    """Migra todos los datos desde SQLite a PostgreSQL 16 en una transacción atómica e idempotente."""
    report = MigrationReport(dry_run=dry_run)
    sqlite_path = Path(sqlite_path)
    if not sqlite_path.is_file():
        report.ok = False
        report.errors.append(f"No existe el archivo SQLite origen: {sqlite_path}")
        return report

    non_secret = _extract_non_secret_settings(config_path)
    report.non_secret_settings_keys = sorted(non_secret.keys())

    tables = (
        "logical_projects",
        "projects",
        "project_members",
        "tasks",
        "task_deps",
        "task_logs",
        "test_runs",
        "qa_reports",
        "agents",
        "messages",
        "notifications",
        "graph_nodes",
        "graph_edges",
    )
    src = sqlite3.connect(sqlite_path)
    try:
        data = {tbl: _read_sqlite_table(src, tbl) for tbl in tables}
    finally:
        src.close()

    for tbl, rows_list in data.items():
        report.source_counts[tbl] = len(rows_list)

    fk_errors = _validate_referential_integrity(data)
    if fk_errors:
        report.ok = False
        report.errors.extend(fk_errors)
        return report

    if dry_run:
        return report

    eng = get_engine(pg_url)
    Base.metadata.create_all(bind=eng, checkfirst=True)
    ts = now()

    with eng.begin() as conn:
        # 1. Seed usuario local 'default'
        conn.execute(
            text(
                "INSERT INTO users(id, name, email, created_at, updated_at) "
                "VALUES (:id, :name, :email, :ts, :ts) ON CONFLICT (id) DO NOTHING"
            ),
            {"id": DEFAULT_USER_ID, "name": "Usuario local", "email": "", "ts": ts},
        )

        # 1b. Logical projects (antes que projects por FK logical_project_id)
        for lp in data["logical_projects"]:
            conn.execute(
                text(
                    "INSERT INTO logical_projects(id, workspace_id, name, project_type, layers, methodology_key, "
                    "methodology_config, domain_context, color, created_by, created_at, updated_at) "
                    "VALUES (:id, :workspace_id, :name, :project_type, CAST(:layers AS JSONB), :methodology_key, "
                    "CAST(:methodology_config AS JSONB), :domain_context, :color, :created_by, :created_at, :updated_at) "
                    "ON CONFLICT (id) DO NOTHING"
                ),
                {
                    "id": lp["id"],
                    "workspace_id": lp.get("workspace_id") or DEFAULT_WORKSPACE_ID,
                    "name": lp["name"],
                    "project_type": lp.get("project_type") or "other",
                    "layers": _json_val("layers", lp.get("layers")),
                    "methodology_key": lp.get("methodology_key") or DEFAULT_METHODOLOGY_KEY,
                    "methodology_config": _json_val("methodology_config", lp.get("methodology_config")),
                    "domain_context": lp.get("domain_context") or "",
                    "color": lp.get("color") or "",
                    "created_by": lp.get("created_by") or DEFAULT_USER_ID,
                    "created_at": lp.get("created_at") or ts,
                    "updated_at": lp.get("updated_at") or ts,
                },
            )

        # 2. Projects (+ defaults workspace_id, visibility, methodology_key, methodology_config, logical_project_id, layer_kind, repo_key, linked_by)
        for p in data["projects"]:
            lpid = p.get("logical_project_id") or None
            conn.execute(
                text(
                    "INSERT INTO projects(id, workspace_id, visibility, name, path, description, stack, color, "
                    "analyzer, repo_connection, methodology_key, methodology_config, "
                    "logical_project_id, layer_kind, repo_key, linked_by, created_at, updated_at) "
                    "VALUES (:id, :workspace_id, :visibility, :name, :path, :description, :stack, :color, "
                    ":analyzer, :repo_connection, :methodology_key, CAST(:methodology_config AS JSONB), "
                    ":logical_project_id, :layer_kind, :repo_key, :linked_by, :created_at, :updated_at) "
                    "ON CONFLICT (id) DO NOTHING"
                ),
                {
                    "id": p["id"],
                    "workspace_id": p.get("workspace_id") or DEFAULT_WORKSPACE_ID,
                    "visibility": p.get("visibility") or DEFAULT_VISIBILITY,
                    "name": p["name"],
                    "path": p["path"],
                    "description": p.get("description") or "",
                    "stack": p.get("stack") or "",
                    "color": p.get("color") or "",
                    "analyzer": p.get("analyzer") or "auto",
                    "repo_connection": p.get("repo_connection") or "",
                    "methodology_key": p.get("methodology_key") or DEFAULT_METHODOLOGY_KEY,
                    "methodology_config": _json_val("methodology_config", p.get("methodology_config")),
                    "logical_project_id": lpid,
                    "layer_kind": p.get("layer_kind") or "",
                    "repo_key": p.get("repo_key") or compute_repo_key(p.get("path")),
                    "linked_by": p.get("linked_by") or DEFAULT_USER_ID,
                    "created_at": p.get("created_at") or ts,
                    "updated_at": p.get("updated_at") or ts,
                },
            )

        # 2b. Project members (evita pérdida de membresías al migrar a PostgreSQL)
        for pm in data["project_members"]:
            uid = pm.get("user_id") or DEFAULT_USER_ID
            conn.execute(
                text(
                    "INSERT INTO users(id, name, email, created_at, updated_at) "
                    "VALUES (:id, :name, '', :ts, :ts) ON CONFLICT (id) DO NOTHING"
                ),
                {"id": uid, "name": uid, "ts": ts},
            )
            conn.execute(
                text(
                    "INSERT INTO project_members(id, workspace_id, project_id, user_id, role, role_preferences, created_at, updated_at) "
                    "VALUES (:id, :workspace_id, :project_id, :user_id, :role, CAST(:role_preferences AS JSONB), :created_at, :updated_at) "
                    "ON CONFLICT (id) DO NOTHING"
                ),
                {
                    "id": pm["id"],
                    "workspace_id": pm.get("workspace_id") or DEFAULT_WORKSPACE_ID,
                    "project_id": pm["project_id"],
                    "user_id": uid,
                    "role": pm.get("role") or "architect",
                    "role_preferences": _json_val("role_preferences", pm.get("role_preferences")),
                    "created_at": pm.get("created_at") or ts,
                    "updated_at": pm.get("updated_at") or ts,
                },
            )

        # 3. Tasks (padres primero, luego subtareas)
        ordered_tasks = [t for t in data["tasks"] if t.get("parent_id") is None] + [
            t for t in data["tasks"] if t.get("parent_id") is not None
        ]
        for t in ordered_tasks:
            conn.execute(
                text(
                    "INSERT INTO tasks(id, workspace_id, visibility, project_id, parent_id, code, title, description, "
                    "status, priority, complexity, required_role, task_type, agent, plan, prerequisites, technical_scope, out_of_scope, "
                    "acceptance_criteria, validation_strategy, validation, tags, files, position, review_state, "
                    "reviewed_at, deleted_at, sprint, estimated_hours, created_at, updated_at, completed_at) "
                    "VALUES (:id, :workspace_id, :visibility, :project_id, :parent_id, :code, :title, :description, "
                    ":status, :priority, :complexity, :required_role, :task_type, :agent, :plan, :prerequisites, CAST(:technical_scope AS JSONB), :out_of_scope, "
                    "CAST(:acceptance_criteria AS JSONB), :validation_strategy, :validation, CAST(:tags AS JSONB), CAST(:files AS JSONB), "
                    ":position, :review_state, :reviewed_at, :deleted_at, :sprint, :estimated_hours, :created_at, :updated_at, :completed_at) "
                    "ON CONFLICT (id) DO NOTHING"
                ),
                {
                    "id": t["id"],
                    "workspace_id": t.get("workspace_id") or DEFAULT_WORKSPACE_ID,
                    "visibility": t.get("visibility") or DEFAULT_VISIBILITY,
                    "project_id": t["project_id"],
                    "parent_id": t.get("parent_id"),
                    "code": t.get("code"),
                    "title": t["title"],
                    "description": t.get("description") or "",
                    "status": t.get("status") or "pending",
                    "priority": t.get("priority") or "medium",
                    "complexity": t.get("complexity") or initial_complexity(t.get("status"), t.get("priority"), t.get("estimated_hours")),
                    "required_role": t.get("required_role") or infer_role(
                        t.get("task_type"), t.get("title") or "", _paths(t.get("files"), t.get("technical_scope"))),
                    "task_type": t.get("task_type") or "feature",
                    "agent": t.get("agent") or "",
                    "plan": t.get("plan") or "",
                    "prerequisites": t.get("prerequisites") or "",
                    "technical_scope": _json_val("technical_scope", t.get("technical_scope")),
                    "out_of_scope": t.get("out_of_scope") or "",
                    "acceptance_criteria": _json_val("acceptance_criteria", t.get("acceptance_criteria")),
                    "validation_strategy": t.get("validation_strategy") or "",
                    "validation": t.get("validation") or "",
                    "tags": _json_val("tags", t.get("tags")),
                    "files": _json_val("files", t.get("files")),
                    "position": t.get("position") or 0,
                    "review_state": t.get("review_state") or "",
                    "reviewed_at": t.get("reviewed_at"),
                    "deleted_at": t.get("deleted_at"),
                    "sprint": t.get("sprint") or "",
                    "estimated_hours": t.get("estimated_hours"),
                    "created_at": t.get("created_at") or ts,
                    "updated_at": t.get("updated_at") or ts,
                    "completed_at": t.get("completed_at"),
                },
            )

        # 4. Task deps
        for d in data["task_deps"]:
            conn.execute(
                text(
                    "INSERT INTO task_deps(task_id, depends_on_id, created_at) "
                    "VALUES (:task_id, :depends_on_id, :created_at) ON CONFLICT (task_id, depends_on_id) DO NOTHING"
                ),
                {"task_id": d["task_id"], "depends_on_id": d["depends_on_id"], "created_at": d.get("created_at") or ts},
            )

        # 5. Task logs
        for lg in data["task_logs"]:
            conn.execute(
                text(
                    "INSERT INTO task_logs(id, project_id, task_id, kind, level, agent, message, data, source, created_at) "
                    "VALUES (:id, :project_id, :task_id, :kind, :level, :agent, :message, CAST(:data AS JSONB), :source, :created_at) "
                    "ON CONFLICT (id) DO NOTHING"
                ),
                {
                    "id": lg["id"],
                    "project_id": lg.get("project_id"),
                    "task_id": lg.get("task_id"),
                    "kind": lg.get("kind") or "log",
                    "level": lg.get("level") or "info",
                    "agent": lg.get("agent") or "",
                    "message": lg.get("message") or "",
                    "data": _json_val("data", lg.get("data")),
                    "source": lg.get("source") or "",
                    "created_at": lg.get("created_at") or ts,
                },
            )

        # 6. Test runs
        for tr in data["test_runs"]:
            conn.execute(
                text(
                    "INSERT INTO test_runs(id, task_id, suite, command, status, passed, failed, skipped, duration_ms, output, screenshots, agent, created_at) "
                    "VALUES (:id, :task_id, :suite, :command, :status, :passed, :failed, :skipped, :duration_ms, :output, CAST(:screenshots AS JSONB), :agent, :created_at) "
                    "ON CONFLICT (id) DO NOTHING"
                ),
                {
                    "id": tr["id"],
                    "task_id": tr["task_id"],
                    "suite": tr.get("suite") or "",
                    "command": tr.get("command") or "",
                    "status": tr.get("status") or "passed",
                    "passed": tr.get("passed") or 0,
                    "failed": tr.get("failed") or 0,
                    "skipped": tr.get("skipped") or 0,
                    "duration_ms": tr.get("duration_ms"),
                    "output": tr.get("output") or "",
                    "screenshots": _json_val("screenshots", tr.get("screenshots")),
                    "agent": tr.get("agent") or "",
                    "created_at": tr.get("created_at") or ts,
                },
            )

        # 7. QA reports
        for qa in data["qa_reports"]:
            conn.execute(
                text(
                    "INSERT INTO qa_reports(id, task_id, project_id, intervention_type, environment, verdict, summary, "
                    "changes_trace, test_matrix, findings_resolved, findings_pending, commands_output, evidence_links, "
                    "screenshots, agent, created_at, updated_at) "
                    "VALUES (:id, :task_id, :project_id, :intervention_type, :environment, :verdict, :summary, "
                    "CAST(:changes_trace AS JSONB), CAST(:test_matrix AS JSONB), CAST(:findings_resolved AS JSONB), "
                    "CAST(:findings_pending AS JSONB), :commands_output, CAST(:evidence_links AS JSONB), "
                    "CAST(:screenshots AS JSONB), :agent, :created_at, :updated_at) "
                    "ON CONFLICT (id) DO NOTHING"
                ),
                {
                    "id": qa["id"],
                    "task_id": qa["task_id"],
                    "project_id": qa["project_id"],
                    "intervention_type": qa.get("intervention_type") or "Nueva Funcionalidad",
                    "environment": qa.get("environment") or "",
                    "verdict": qa.get("verdict") or "APROBADO",
                    "summary": qa.get("summary") or "",
                    "changes_trace": _json_val("changes_trace", qa.get("changes_trace")),
                    "test_matrix": _json_val("test_matrix", qa.get("test_matrix")),
                    "findings_resolved": _json_val("findings_resolved", qa.get("findings_resolved")),
                    "findings_pending": _json_val("findings_pending", qa.get("findings_pending")),
                    "commands_output": qa.get("commands_output") or "",
                    "evidence_links": _json_val("evidence_links", qa.get("evidence_links")),
                    "screenshots": _json_val("screenshots", qa.get("screenshots")),
                    "agent": qa.get("agent") or "",
                    "created_at": qa.get("created_at") or ts,
                    "updated_at": qa.get("updated_at") or ts,
                },
            )

        # 8. Agents
        for ag in data["agents"]:
            conn.execute(
                text(
                    "INSERT INTO agents(name, last_seen, last_project, requests) "
                    "VALUES (:name, :last_seen, :last_project, :requests) ON CONFLICT (name) DO NOTHING"
                ),
                {
                    "name": ag["name"],
                    "last_seen": ag.get("last_seen"),
                    "last_project": ag.get("last_project"),
                    "requests": ag.get("requests") or 0,
                },
            )

        # 9. Messages (sin reply_to primero, luego respuestas para respetar FK)
        ordered_msgs = [m for m in data["messages"] if m.get("reply_to") is None] + [
            m for m in data["messages"] if m.get("reply_to") is not None
        ]
        for m in ordered_msgs:
            conn.execute(
                text(
                    "INSERT INTO messages(id, project_id, task_id, sender, recipient, kind, body, reply_to, created_at, read_at, read_by) "
                    "VALUES (:id, :project_id, :task_id, :sender, :recipient, :kind, :body, :reply_to, :created_at, :read_at, :read_by) "
                    "ON CONFLICT (id) DO NOTHING"
                ),
                {
                    "id": m["id"],
                    "project_id": m.get("project_id"),
                    "task_id": m.get("task_id"),
                    "sender": m["sender"],
                    "recipient": m.get("recipient") or "*",
                    "kind": m.get("kind") or "comment",
                    "body": m["body"],
                    "reply_to": m.get("reply_to"),
                    "created_at": m.get("created_at") or ts,
                    "read_at": m.get("read_at"),
                    "read_by": m.get("read_by"),
                },
            )

        # 10. Notifications
        for n in data["notifications"]:
            conn.execute(
                text(
                    "INSERT INTO notifications(id, kind, title, body, agent, project_id, task_id, link, level, read_at, created_at) "
                    "VALUES (:id, :kind, :title, :body, :agent, :project_id, :task_id, :link, :level, :read_at, :created_at) "
                    "ON CONFLICT (id) DO NOTHING"
                ),
                {
                    "id": n["id"],
                    "kind": n.get("kind") or "info",
                    "title": n["title"],
                    "body": n.get("body") or "",
                    "agent": n.get("agent") or "",
                    "project_id": n.get("project_id") or "",
                    "task_id": n.get("task_id"),
                    "link": n.get("link") or "",
                    "level": n.get("level") or "info",
                    "read_at": n.get("read_at"),
                    "created_at": n.get("created_at") or ts,
                },
            )

        # 11. Graph nodes (con canonical_key normalizada y defaults empresariales)
        for gn in data["graph_nodes"]:
            nkind = gn.get("node_kind") or ("project" if gn.get("type") == "project" else "use_case")
            ckey = normalize_canonical_key(
                gn.get("canonical_key"),
                node_id=gn["id"],
                node_kind=nkind,
                project_id=gn.get("project_id"),
            )
            conn.execute(
                text(
                    "INSERT INTO graph_nodes(id, workspace_id, visibility, canonical_key, type, node_kind, direction, env, branch, "
                    "project_id, label, description, status, tags, meta, source, updated_at) "
                    "VALUES (:id, :workspace_id, :visibility, :canonical_key, :type, :node_kind, :direction, :env, :branch, "
                    ":project_id, :label, :description, :status, CAST(:tags AS JSONB), CAST(:meta AS JSONB), :source, :updated_at) "
                    "ON CONFLICT (id) DO NOTHING"
                ),
                {
                    "id": gn["id"],
                    "workspace_id": gn.get("workspace_id") or DEFAULT_WORKSPACE_ID,
                    "visibility": gn.get("visibility") or DEFAULT_VISIBILITY,
                    "canonical_key": ckey,
                    "type": gn.get("type") or "use_case",
                    "node_kind": nkind,
                    "direction": gn.get("direction") or "internal",
                    "env": gn.get("env") or "",
                    "branch": gn.get("branch") or "",
                    "project_id": gn.get("project_id"),
                    "label": gn["label"],
                    "description": gn.get("description") or "",
                    "status": gn.get("status") or "planned",
                    "tags": _json_val("tags", gn.get("tags")),
                    "meta": _json_val("meta", gn.get("meta")),
                    "source": gn.get("source") or "manual",
                    "updated_at": gn.get("updated_at") or ts,
                },
            )

        # 12. Graph edges
        for ge in data["graph_edges"]:
            conn.execute(
                text(
                    "INSERT INTO graph_edges(id, workspace_id, visibility, source, target, type, relation_label, description, origin, props, updated_at) "
                    "VALUES (:id, :workspace_id, :visibility, :source, :target, :type, :relation_label, :description, :origin, CAST(:props AS JSONB), :updated_at) "
                    "ON CONFLICT (id) DO NOTHING"
                ),
                {
                    "id": ge["id"],
                    "workspace_id": ge.get("workspace_id") or DEFAULT_WORKSPACE_ID,
                    "visibility": ge.get("visibility") or DEFAULT_VISIBILITY,
                    "source": ge["source"],
                    "target": ge["target"],
                    "type": ge["type"],
                    "relation_label": ge.get("relation_label") or "",
                    "description": ge.get("description") or "",
                    "origin": ge.get("origin") or "manual",
                    "props": _json_val("props", ge.get("props")),
                    "updated_at": ge.get("updated_at") or ts,
                },
            )

        # 12b. Backfill 1 a 1 para repos antiguos que llegaron desde SQLite sin logical_project_id
        backfill_logical_projects(conn)

        # 13. Restaurar secuencias >= MAX(id) en PostgreSQL (CA-04)
        for tbl in SERIAL_TABLES:
            max_id = conn.execute(text(f"SELECT COALESCE(MAX(id), 0) FROM {tbl}")).scalar() or 0
            next_val = max(int(max_id), 1)
            conn.execute(
                text("SELECT setval(pg_get_serial_sequence(:tbl, 'id'), :val, :is_called)"),
                {"tbl": tbl, "val": next_val, "is_called": max_id > 0},
            )
            report.sequences[tbl] = next_val

        # 14. Verificar conteos finales
        for tbl in tables:
            report.target_counts[tbl] = int(conn.execute(text(f"SELECT COUNT(*) FROM {tbl}")).scalar() or 0)

    return report


def restore_pg_backup(sql_file: Path, pg_url: str) -> None:
    """Restaura un dump generado por pg_dump sobre una base PostgreSQL limpia (CA-08)."""
    psql_bin = shutil.which("psql")
    if not psql_bin:
        raise RuntimeError("No se encontró `psql` en PATH para restaurar el respaldo PostgreSQL")
    clean_url = pg_url.replace("postgresql+psycopg://", "postgresql://")
    proc = subprocess.run(
        [psql_bin, "-v", "ON_ERROR_STOP=1", "-d", clean_url, "-f", str(sql_file)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Fallo al restaurar respaldo PostgreSQL: {proc.stderr.strip()}")


def rollback_to_sqlite(backup_dir: Path, target_db_path: Path, target_config_path: Path | None = None) -> dict[str, Any]:
    """Revierte a un respaldo SQLite/config conservado durante la ventana de rollback de 7 días (CA-09)."""
    src_db = Path(backup_dir) / "orchestrator.db"
    if not src_db.is_file():
        raise FileNotFoundError(f"No existe orchestrator.db en el respaldo {backup_dir}")
    target_db_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_db, target_db_path)
    restored_cfg = False
    src_cfg = Path(backup_dir) / "config.json"
    if target_config_path and src_cfg.is_file():
        shutil.copy2(src_cfg, target_config_path)
        restored_cfg = True
    return {"restored_db": str(target_db_path), "restored_config": restored_cfg}


# ---------------------------------------------------------------- línea de comandos para el instalador (S2S-113)

def sqlite_counts(sqlite_path: Path) -> dict[str, int]:
    """Proyectos y tareas en la base SQLite (0 si no existe o no tiene esas tablas)."""
    out = {"projects": 0, "tasks": 0}
    if not Path(sqlite_path).is_file():
        return out
    src = sqlite3.connect(f"file:{Path(sqlite_path).as_posix()}?mode=ro", uri=True)
    try:
        for tbl in out:
            try:
                out[tbl] = int(src.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
            except sqlite3.Error:
                pass
    finally:
        src.close()
    return out


def postgres_project_count(pg_url: str) -> int:
    """Proyectos en la base PostgreSQL (0 si aún no tiene tablas)."""
    from sqlalchemy import inspect
    eng = get_engine(pg_url)
    if not inspect(eng).has_table("projects"):
        return 0
    with eng.connect() as conn:
        return int(conn.execute(text("SELECT COUNT(*) FROM projects")).scalar() or 0)


def _cli(argv: list[str] | None = None) -> int:
    """`python -m app.db.migration status|migrate --sqlite <archivo> --pg <url> [--config config.json]`.

    Lo usa el instalador de Windows para ofrecer la copia de SQLite a PostgreSQL al configurar PostgreSQL. Escribe
    una sola línea JSON (sin secretos) y sale con 0 si todo fue bien.
    """
    import argparse
    ap = argparse.ArgumentParser(prog="python -m app.db.migration")
    ap.add_argument("action", choices=["status", "migrate", "auto"])
    ap.add_argument("--sqlite")
    ap.add_argument("--pg")
    ap.add_argument("--config")
    ap.add_argument("--state-dir", help="carpeta de db_state.json (auto; por defecto ORCH_ROOT)")
    ap.add_argument("--no-migrate", action="store_true", help="auto: solo decide, no copia datos")
    a = ap.parse_args(argv)
    if a.action == "auto":
        return _cli_auto(a)
    if not a.sqlite or not a.pg:
        ap.error("status y migrate necesitan --sqlite y --pg")
    try:
        if a.action == "status":
            src = sqlite_counts(Path(a.sqlite))
            print(json.dumps({"ok": True, "sqlite_projects": src["projects"], "sqlite_tasks": src["tasks"],
                              "postgres_projects": postgres_project_count(a.pg)}))
            return 0
        rep = migrate_sqlite_to_postgres(Path(a.sqlite), a.pg, config_path=Path(a.config) if a.config else None)
        print(json.dumps({"ok": rep.ok, "source_counts": rep.source_counts, "target_counts": rep.target_counts,
                          "errors": rep.errors}, ensure_ascii=False))
        return 0 if rep.ok else 1
    except Exception as e:  # sin traza: el instalador muestra el mensaje tal cual
        print(json.dumps({"ok": False, "errors": [f"{type(e).__name__}: {e}"]}, ensure_ascii=False))
        return 1


def _cli_auto(a: Any) -> int:
    """S2S-117: lo ejecutan start.sh y start.ps1 con el backend parado. Escribe una línea JSON con engine y url."""
    from app.core.config import DB_PATH, ORCH_ROOT
    from app.db import autoselect
    try:
        res = autoselect.decide(
            Path(a.sqlite) if a.sqlite else DB_PATH,
            orch_root=Path(a.state_dir) if a.state_dir else ORCH_ROOT,
            pg_url=a.pg,
            config_path=Path(a.config) if a.config else ORCH_ROOT / "config.json",
            migrate=not a.no_migrate,
        )
    except Exception as e:  # noqa: BLE001 — el arranque sigue con SQLite
        res = {"engine": "sqlite", "url": "", "reason": "error", "message": "no se pudo comprobar PostgreSQL",
               "detail": f"{type(e).__name__}: {e}"}
    print(json.dumps({k: res.get(k) for k in ("engine", "url", "reason", "message", "detail", "needs_credentials",
                                              "migrated")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(_cli())
