"""Mejora aditiva del esquema al arrancar (S2S-107).

`Base.metadata.create_all` crea las tablas que faltan, pero no añade columnas nuevas a tablas que ya existen. Aquí se
añaden (siempre de forma aditiva e idempotente, en SQLite y PostgreSQL) y se rellenan los datos de las que lo necesitan.
Lo usan `init_db` al arrancar y las migraciones de Alembic `0002_task_complexity` y `0003_task_required_role`.
"""
from __future__ import annotations

from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection

from .models import Base

# Rango de horas por complejidad (GLOBAL_TASK_CLASSIFICATION_STANDARD): límite superior de cada nivel
COMPLEXITY_HOURS: dict[str, tuple[float, float]] = {
    "low": (0.0, 2.0),
    "medium": (2.0, 6.0),
    "high": (6.0, 16.0),
    "critical": (16.0, 40.0),
}

_LEVELS = ["low", "medium", "high", "critical"]


def _backfill_complexity(conn: Connection) -> None:
    """Relleno al añadir la columna: la complejidad sale de las horas (o de la prioridad si no las hay). En las tareas
    abiertas se ajusta para que ninguna cambie de golpe su necesidad de aprobación, que antes dependía de la prioridad:
    prioridad alta o crítica → al menos `high`; el resto → como mucho `medium`."""
    found = conn.execute(text("SELECT id, status, priority, estimated_hours FROM tasks")).mappings().all()
    for t in found:
        level = initial_complexity(t["status"], t["priority"], t["estimated_hours"])
        conn.execute(text("UPDATE tasks SET complexity=:c WHERE id=:id"), {"c": level, "id": t["id"]})


def initial_complexity(status: str | None, priority: str | None, hours: float | None) -> str:
    """Complejidad de una tarea que no la tenía (relleno e importación desde SQLite)."""
    level = complexity_for(hours, priority)
    if status == "done":
        return level
    idx = _LEVELS.index(level)
    idx = max(idx, 2) if priority in ("high", "critical") else min(idx, 1)
    return _LEVELS[idx]


def _backfill_required_role(conn: Connection) -> None:
    """S2S-108: rol requerido de las tareas existentes, según su tipo, título y archivos (sin cambiar su agente)."""
    import json

    from app.modules.agents.assignment import infer_role
    found = conn.execute(text("SELECT id, task_type, title, files, technical_scope FROM tasks")).mappings().all()
    for t in found:
        role = infer_role(t["task_type"], t["title"], _paths(t["files"], t["technical_scope"]))
        if role != "developer":
            conn.execute(text("UPDATE tasks SET required_role=:r WHERE id=:id"), {"r": role, "id": t["id"]})


def _paths(files, scope) -> list[str]:
    import json
    out: list[str] = []
    for raw in (files, scope):
        try:
            items = json.loads(raw) if isinstance(raw, str) else (raw or [])
        except ValueError:
            items = []
        out += [i if isinstance(i, str) else (i or {}).get("path", "") for i in items]
    return [p for p in out if p]


_BACKFILL = {("tasks", "complexity"): _backfill_complexity, ("tasks", "required_role"): _backfill_required_role}


def compute_repo_key(repo_path: str | None) -> str:
    """Identidad estable de un repositorio independiente de la máquina (nunca guarda credenciales/URL cruda).

    Usa `parse_remote()` sobre `origin` (o el primer remoto disponible); si no hay remoto git, usa hash de la ruta."""
    import hashlib
    import subprocess
    from pathlib import Path

    raw = str(repo_path or "").strip()
    if not raw:
        return ""
    p = Path(raw)
    if (p / ".git").exists():
        try:
            from app.modules.integrations.repo_service import parse_remote
            for remote_cmd in (["git", "-C", str(p), "remote", "get-url", "origin"],):
                out = subprocess.run(remote_cmd, capture_output=True, text=True, timeout=5, check=False)
                url = (out.stdout or "").strip() if out.returncode == 0 else ""
                if not url:
                    rlist = subprocess.run(["git", "-C", str(p), "remote"], capture_output=True, text=True, timeout=5, check=False)
                    first = next((ln.strip() for ln in (rlist.stdout or "").splitlines() if ln.strip()), "")
                    if first:
                        o2 = subprocess.run(["git", "-C", str(p), "remote", "get-url", first], capture_output=True, text=True, timeout=5, check=False)
                        url = (o2.stdout or "").strip() if o2.returncode == 0 else ""
                if url:
                    parsed = parse_remote(url)
                    if parsed:
                        host, path_part = parsed
                        return f"{host.lower()}/{path_part.strip('/').lower()}"
        except Exception:
            pass
    try:
        resolved = str(p.resolve())
    except OSError:
        resolved = raw
    digest = hashlib.sha256(resolved.encode("utf-8")).hexdigest()[:16]
    return f"local/{digest}"


def backfill_logical_projects(conn: Connection) -> int:
    """Relleno 1 a 1 idempotente: crea un `logical_projects` por cada `projects` sin `logical_project_id` y calcula `repo_key`."""
    import json
    from app.db.helpers import now

    ts = now()
    rows_found = conn.execute(
        text(
            "SELECT id, workspace_id, name, path, color, methodology_key, methodology_config, "
            "logical_project_id, repo_key, linked_by, created_at, updated_at FROM projects"
        )
    ).mappings().all()
    updated = 0
    is_pg = conn.dialect.name == "postgresql"
    for p in rows_found:
        lp_id = p.get("logical_project_id")
        rkey = (p.get("repo_key") or "").strip()
        new_rkey = rkey or compute_repo_key(p.get("path"))
        if not lp_id:
            lp_id = p["id"]
            exists = conn.execute(text("SELECT 1 FROM logical_projects WHERE id=:id"), {"id": lp_id}).fetchone()
            if not exists:
                mcfg = p.get("methodology_config")
                mcfg_str = mcfg if isinstance(mcfg, str) else json.dumps(mcfg or {}, ensure_ascii=False)
                cast_json = "CAST(:mcfg AS JSONB)" if is_pg else ":mcfg"
                cast_layers = "CAST(:layers AS JSONB)" if is_pg else ":layers"
                conn.execute(
                    text(
                        f"INSERT INTO logical_projects(id, workspace_id, name, project_type, layers, "
                        f"methodology_key, methodology_config, domain_context, color, created_by, created_at, updated_at) "
                        f"VALUES (:id, :ws, :name, 'other', {cast_layers}, :mkey, {cast_json}, '', :color, :cby, :cat, :uat)"
                    ),
                    {
                        "id": lp_id,
                        "ws": p.get("workspace_id") or "default",
                        "name": p["name"],
                        "layers": "[]",
                        "mkey": p.get("methodology_key") or "spec_driven",
                        "mcfg": mcfg_str,
                        "color": p.get("color") or "",
                        "cby": p.get("linked_by") or "default",
                        "cat": p.get("created_at") or ts,
                        "uat": p.get("updated_at") or ts,
                    },
                )
            conn.execute(
                text("UPDATE projects SET logical_project_id=:lp, repo_key=:rk WHERE id=:id"),
                {"lp": lp_id, "rk": new_rkey, "id": p["id"]},
            )
            updated += 1
        elif not rkey and new_rkey:
            conn.execute(text("UPDATE projects SET repo_key=:rk WHERE id=:id"), {"rk": new_rkey, "id": p["id"]})
            updated += 1
    return updated


def _sqlite_rebuild_table_for_check(conn: Connection, table_name: str, required_token: str) -> bool:
    """Reconstruye de forma segura una tabla SQLite cuando su CHECK constraint no incluye `required_token`."""
    row_sql = conn.execute(
        text("SELECT sql FROM sqlite_master WHERE type='table' AND name=:n"), {"n": table_name}
    ).fetchone()
    if not row_sql or not row_sql[0]:
        return False
    ddl = str(row_sql[0])
    if "CHECK" not in ddl.upper() or required_token in ddl:
        return False
    model_table = Base.metadata.tables.get(table_name)
    if model_table is None:
        return False
    insp = inspect(conn)
    old_cols = [c["name"] for c in insp.get_columns(table_name)]
    common = [c.name for c in model_table.columns if c.name in old_cols]
    if not common:
        return False
    tmp_name = f"__tmp_old_{table_name}"
    cols_csv = ", ".join(common)
    conn.execute(text("PRAGMA foreign_keys = OFF"))
    try:
        conn.execute(text(f"ALTER TABLE {table_name} RENAME TO {tmp_name}"))
        model_table.create(bind=conn, checkfirst=False)
        conn.execute(text(f"INSERT INTO {table_name} ({cols_csv}) SELECT {cols_csv} FROM {tmp_name}"))
        conn.execute(text(f"DROP TABLE {tmp_name}"))
    finally:
        conn.execute(text("PRAGMA foreign_keys = ON"))
    return True


def _ensure_check_constraints(conn: Connection) -> None:
    """Actualiza CHECK constraints aditivos en SQLite y PostgreSQL (rol analyst, logical_project, PART_OF)."""
    insp = inspect(conn)
    existing = set(insp.get_table_names())
    if conn.dialect.name == "sqlite":
        if "project_members" in existing:
            _sqlite_rebuild_table_for_check(conn, "project_members", "'analyst'")
        if "graph_nodes" in existing:
            _sqlite_rebuild_table_for_check(conn, "graph_nodes", "'logical_project'")
        if "graph_edges" in existing:
            _sqlite_rebuild_table_for_check(conn, "graph_edges", "'PART_OF'")
    elif conn.dialect.name == "postgresql":
        updates = [
            ("project_members", "ck_project_members_role",
             "role IN ('architect','pm','backend_dev','frontend_dev','mobile_dev','qa_engineer','devops','analyst')"),
            ("graph_nodes", "ck_graph_nodes_kind",
             "node_kind IN ('project','logical_project','capability','contract','event','package','use_case','business_rule')"),
            ("graph_edges", "ck_graph_edges_type",
             "type IN ('belongs_to','depends_on','triggers','cross_project_link','EXPOSES','CONSUMES','IMPLEMENTS','GOVERNED_BY','DEPENDS_ON','PART_OF')"),
        ]
        for tbl, cname, expr in updates:
            if tbl in existing:
                conn.execute(text(f"ALTER TABLE {tbl} DROP CONSTRAINT IF EXISTS {cname}"))
                conn.execute(text(f"ALTER TABLE {tbl} ADD CONSTRAINT {cname} CHECK ({expr})"))


def complexity_for(hours: float | None, priority: str | None = None) -> str:
    """Complejidad que corresponde a unas horas estimadas; sin horas, la prioridad (misma regla que el relleno)."""
    if hours is None:
        return priority if priority in COMPLEXITY_HOURS else "medium"
    for level, (_low, high) in COMPLEXITY_HOURS.items():
        if hours <= high:
            return level
    return "critical"


def _column_ddl(conn: Connection, column) -> str:
    ctype = column.type.compile(dialect=conn.dialect)
    ddl = f"{column.name} {ctype}"
    default = column.server_default.arg if column.server_default is not None else None
    if default is not None:
        value = default.text if hasattr(default, "text") else str(default)
        if not (value.startswith("'") or value.replace(".", "", 1).isdigit()):
            value = "'" + value.replace("'", "''") + "'"
        ddl += f" DEFAULT {value}"
        if not column.nullable:
            ddl += " NOT NULL"
    return ddl


def add_missing_columns(conn: Connection) -> list[str]:
    """Añade a las tablas existentes las columnas de los modelos que les faltan. Devuelve `tabla.columna` añadidas."""
    insp = inspect(conn)
    existing_tables = set(insp.get_table_names())
    added: list[str] = []
    for table in Base.metadata.sorted_tables:
        if table.name not in existing_tables:
            continue
        have = {c["name"] for c in insp.get_columns(table.name)}
        for column in table.columns:
            if column.name in have:
                continue
            conn.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {_column_ddl(conn, column)}"))
            added.append(f"{table.name}.{column.name}")
            backfill = _BACKFILL.get((table.name, column.name))
            if backfill:
                backfill(conn)
    _ensure_check_constraints(conn)
    if "projects.logical_project_id" in added or "projects.repo_key" in added:
        backfill_logical_projects(conn)
    return added
