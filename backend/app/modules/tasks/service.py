import json
import re
import shutil
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from .repository import session, now, row, rows
from app.core.events import calling_agent, publish
from app.db.upgrade import COMPLEXITY_HOURS, complexity_for
from app.modules.agents.assignment import auto_assign, task_role
from app.shared.schemas import LogIn, PlanIn, QaReportIn, SubtaskIn, TaskIn, TaskPatch, TestRunIn
from app.modules.tasks import qa_standards as standards
from app.modules.projects.service import get_project_or_404
from app.modules.integrations.repo_service import SEP, _git



def get_task_or_404(conn, task_id: int, include_deleted: bool = False) -> dict:
    sql = "SELECT * FROM tasks WHERE id=?" + ("" if include_deleted else " AND deleted_at IS NULL")
    t = row(conn.execute(sql, (task_id,)).fetchone())
    if not t:
        raise HTTPException(404, f"Tarea {task_id} no existe")
    return t


def add_log(conn, *, project_id, task_id, message, kind="log", level="info", agent="", data=None,
            source="api", created_at=None) -> dict:
    cur = conn.execute(
        "INSERT INTO task_logs(project_id,task_id,kind,level,agent,message,data,source,created_at)"
        " VALUES(?,?,?,?,?,?,?,?,?)",
        (project_id, task_id, kind, level, agent, message, json.dumps(data or {}, ensure_ascii=False),
         source, created_at or now()))
    return row(conn.execute("SELECT * FROM task_logs WHERE id=?", (cur.lastrowid,)).fetchone()) or {}


def insert_task(conn, body: dict) -> dict:
    ts = now()
    scope = body.get("technical_scope") or []
    files = list(body.get("files") or [])
    if not files and scope:
        files = [s["path"] for s in scope if isinstance(s, dict) and s.get("path")]
    plan_txt = body.get("plan", "") or ""
    if not plan_txt and (scope or body.get("acceptance_criteria") or body.get("validation_strategy")):
        plan_txt = standards.render_task_plan_markdown({**body, "files": files})
    cur = conn.execute(
        "INSERT INTO tasks(project_id,parent_id,code,title,description,status,priority,complexity,required_role,task_type,agent,plan,"
        "prerequisites,technical_scope,out_of_scope,acceptance_criteria,validation_strategy,validation,"
        "tags,files,sprint,estimated_hours,position,created_at,updated_at,completed_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (body["project_id"], body.get("parent_id"), body.get("code") or None, body["title"],
         body.get("description", ""), body.get("status", "pending"), body.get("priority") or "medium",
         body.get("complexity") or complexity_for(body.get("estimated_hours")),
         body.get("required_role") or task_role({**body, "files": files}),
         standards.normalize_task_type(body.get("task_type")), body.get("agent", ""), plan_txt,
         body.get("prerequisites", ""), json.dumps(scope, ensure_ascii=False),
         body.get("out_of_scope", ""), json.dumps(body.get("acceptance_criteria") or [], ensure_ascii=False),
         body.get("validation_strategy", ""), body.get("validation", ""),
         json.dumps(body.get("tags", []), ensure_ascii=False), json.dumps(files, ensure_ascii=False),
         (body.get("sprint") or "").strip(), body.get("estimated_hours"), body.get("position", 0),
         ts, ts, ts if body.get("status") == "done" else None))
    return get_task_or_404(conn, cur.lastrowid)


def _deps_for(conn, task_id: int) -> dict:
    blocked_by = rows(conn.execute(
        """SELECT t.id, t.code, t.title, t.status, t.project_id
           FROM task_deps d JOIN tasks t ON t.id=d.depends_on_id
           WHERE d.task_id=? AND t.deleted_at IS NULL
           ORDER BY t.status='done', t.id""", (task_id,)))
    blocks = rows(conn.execute(
        """SELECT t.id, t.code, t.title, t.status, t.project_id
           FROM task_deps d JOIN tasks t ON t.id=d.task_id
           WHERE d.depends_on_id=? AND t.deleted_at IS NULL
           ORDER BY t.status='done', t.id""", (task_id,)))
    return {"blocked_by": blocked_by, "blocks": blocks}


def _open_blockers(conn, task_id: int) -> list[dict]:
    """Dependencias de la tarea que aún no están cerradas."""
    return rows(conn.execute(
        """SELECT t.id, t.code, t.title, t.status FROM task_deps d JOIN tasks t ON t.id=d.depends_on_id
           WHERE d.task_id=? AND t.deleted_at IS NULL AND t.status!='done' ORDER BY t.id""", (task_id,)))


def _refs(tasks: list[dict]) -> str:
    return ", ".join(f"{t['code'] or '#' + str(t['id'])} ({t['status']})" for t in tasks)


def _creates_cycle(conn, task_id: int, depends_on_id: int) -> bool:
    seen, stack = {task_id}, [depends_on_id]
    while stack:
        cur = stack.pop()
        if cur in seen:
            return True
        seen.add(cur)
        for r in conn.execute("SELECT depends_on_id FROM task_deps WHERE task_id=?", (cur,)):
            stack.append(r[0])
    return False


def _with_children(conn, t: dict) -> dict:
    t["subtasks"] = rows(conn.execute("SELECT * FROM tasks WHERE parent_id=? AND deleted_at IS NULL ORDER BY position, id", (t["id"],)))
    return t


_LEVEL_RANK = "CASE {col} WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END"
# S2S-107: orden de implementación. Manda la prioridad; a igual prioridad, primero la de mayor complejidad
_PRIORITY_ORDER = f"{_LEVEL_RANK.format(col='priority')}, {_LEVEL_RANK.format(col='complexity')}"


_LEVEL_ES = {"critical": "crítica", "high": "alta", "medium": "media", "low": "baja"}


def next_task(project_id: Optional[str] = None, agent: Optional[str] = None):
    """Siguiente tarea a implementar. Manda la prioridad y, a igual prioridad, la complejidad (S2S-107 · CA-05). Si
    coinciden las dos (S2S-108 · CA-08): primero la que desbloquea otras tareas abiertas (de ella depende otra), después
    la que ya estaba en curso (p. ej. heredada de un agente deshabilitado) y por último la más antigua. Salta las que
    dependen de tareas abiertas y las que esperan tu aprobación o tienen cambios pedidos. Con `agent`, solo las suyas o
    sin asignar. `reason` explica la elección."""
    where = ["deleted_at IS NULL", "parent_id IS NULL", "status IN ('pending','planning','in_progress')"]
    args: list[Any] = []
    if project_id:
        where.append("project_id=?"); args.append(project_id)
    if agent:
        where.append("(agent='' OR agent=?)"); args.append(agent)
    skipped: dict[str, list[str]] = {"blocked": [], "awaiting_review": [], "changes_requested": []}
    with session() as conn:
        ready: list[dict] = []
        for t in rows(conn.execute("SELECT * FROM tasks WHERE " + " AND ".join(where) +
                                   f" ORDER BY {_PRIORITY_ORDER}, created_at ASC, id ASC", args)):
            ref = t["code"] or f"#{t['id']}"
            if ready and (t["priority"], t["complexity"]) != (ready[0]["priority"], ready[0]["complexity"]):
                break  # ya está el grupo de mayor prioridad y complejidad
            if _open_blockers(conn, t["id"]):
                skipped["blocked"].append(ref)
            elif t.get("review_state") == "pending_review":
                skipped["awaiting_review"].append(ref)
            elif t.get("review_state") == "changes_requested":
                skipped["changes_requested"].append(ref)
            else:
                ready.append(t)
        if not ready:
            return {"task": None, "skipped": skipped, "reason": ""}
        unblocks = {t["id"]: [d["code"] or f"#{d['id']}" for d in _deps_for(conn, t["id"])["blocks"] if d["status"] != "done"]
                    for t in ready}
    ready.sort(key=lambda t: (-len(unblocks[t["id"]]), t["status"] != "in_progress", t["created_at"], t["id"]))
    best = ready[0]
    reason = f"prioridad {_LEVEL_ES.get(best['priority'], best['priority'])} · complejidad {_LEVEL_ES.get(best['complexity'], best['complexity'])}"
    if len(ready) > 1:
        if unblocks[best["id"]] and len(unblocks[best["id"]]) > len(unblocks[ready[1]["id"]]):
            reason += f"; desbloquea {', '.join(unblocks[best['id']])}"
        elif best["status"] == "in_progress" and ready[1]["status"] != "in_progress":
            reason += "; ya estaba en curso"
        else:
            reason += "; la más antigua"
    return {"task": best, "skipped": skipped, "reason": reason}


def list_tasks(project_id: Optional[str] = None, status: Optional[str] = None, agent: Optional[str] = None,
               sprint: Optional[str] = None, q: Optional[str] = None, parent_id: Optional[int] = None,
               top_level: bool = Query(True, description="solo tareas raíz (sin parent)"),
               include_subtasks: bool = False, limit: int = Query(500, le=5000),
               order: Literal["recent", "priority"] = Query("recent", description="recent | priority (S2S-107: "
                                                            "prioridad, luego complejidad, luego la más antigua)")):
    where, args = ["deleted_at IS NULL"], []
    if project_id:
        where.append("project_id=?"); args.append(project_id)
    if status:
        statuses = status.split(",")
        where.append(f"status IN ({','.join('?' * len(statuses))})"); args += statuses
    if agent:
        where.append("agent LIKE ?"); args.append(f"%{agent}%")
    if sprint is not None:
        where.append("sprint=?"); args.append(sprint)
    if q:
        where.append("(title LIKE ? OR code LIKE ? OR description LIKE ?)"); args += [f"%{q}%"] * 3
    if parent_id is not None:
        where.append("parent_id=?"); args.append(parent_id)
    elif top_level:
        where.append("parent_id IS NULL")
    sql = "SELECT * FROM tasks WHERE " + " AND ".join(where)
    sql += f" ORDER BY {_PRIORITY_ORDER}, created_at ASC, id ASC LIMIT ?" if order == "priority" else \
        " ORDER BY updated_at DESC, id DESC LIMIT ?"
    with session() as conn:
        result = rows(conn.execute(sql, (*args, limit)))
        if result:
            ids = [t["id"] for t in result]
            counts = {r["parent_id"]: (r["total"], r["done"]) for r in conn.execute(
                f"SELECT parent_id, COUNT(*) total, SUM(CASE WHEN status='done' THEN 1 ELSE 0 END) done FROM tasks "
                f"WHERE deleted_at IS NULL AND parent_id IN ({','.join('?' * len(ids))}) GROUP BY parent_id", ids)}
            open_blockers: dict[int, list[dict]] = {}
            for r in rows(conn.execute(
                f"""SELECT d.task_id, t.id, t.code, t.title, t.status
                    FROM task_deps d JOIN tasks t ON t.id=d.depends_on_id
                    WHERE d.task_id IN ({','.join('?' * len(ids))}) AND t.deleted_at IS NULL AND t.status!='done'
                    ORDER BY t.id""", ids)):
                open_blockers.setdefault(r["task_id"], []).append({k: r[k] for k in ("id", "code", "title", "status")})
            for t in result:
                total, done = counts.get(t["id"], (0, 0))
                t["subtask_total"], t["subtask_done"] = total, done or 0
                # Una tarea cerrada no está «bloqueada»: sus dependencias abiertas se informan aparte
                if t["status"] == "done":
                    t["blocked_by"], t["reopened_deps"] = [], open_blockers.get(t["id"], [])
                else:
                    t["blocked_by"], t["reopened_deps"] = open_blockers.get(t["id"], []), []
                if include_subtasks:
                    _with_children(conn, t)
        return result


def _check_role(role: Optional[str]) -> None:
    """S2S-108: el rol requerido es uno del catálogo de Agentes."""
    from app.modules.agents import roles as agent_roles
    if role and not agent_roles.get_role(role):
        raise HTTPException(422, f"Rol «{role}» desconocido. Roles válidos: {', '.join(agent_roles.valid_role_ids())}")


def create_task(body: TaskIn):
    caller = calling_agent()
    _check_role(body.required_role)
    # S2S-107: lo que redacta un agente llega con plan, complejidad y prioridad (las subtareas son pasos del plan)
    if caller and not body.parent_id:
        missing = [name for name, ok in (("plan", bool(body.plan.strip())), ("complejidad", bool(body.complexity)),
                                         ("prioridad", "priority" in body.model_fields_set)) if not ok]
        if missing:
            raise HTTPException(422, "Las tareas que redacta un agente llegan con plan de implementación, complejidad y "
                                     f"prioridad ({CLASSIFICATION_RULE}). Falta: {', '.join(missing)}")
    data = body.model_dump()
    plan_text = data.pop("plan", "") if caller and not body.parent_id else None
    warnings: list[str] = []
    with session() as conn:
        get_project_or_404(conn, body.project_id)
        if body.parent_id:
            get_task_or_404(conn, body.parent_id)
        if body.code and conn.execute("SELECT 1 FROM tasks WHERE project_id=? AND code=? AND deleted_at IS NULL",
                                      (body.project_id, body.code)).fetchone():
            raise HTTPException(409, f"Ya existe la tarea {body.code} en {body.project_id}")
        t = insert_task(conn, data)
        add_log(conn, project_id=t["project_id"], task_id=t["id"], kind="status", agent=body.agent or caller,
                message=f"Tarea creada en estado {t['status']}")
        if not body.agent and not body.parent_id:
            t = auto_assign(conn, t, actor=caller)  # S2S-108
        if not plan_text:
            warnings = _warn(conn, t, body.agent or caller, hours_warning(t.get("complexity"), t.get("estimated_hours")))
        similar = (
            find_similar_tasks(conn, q=f"{body.title} {body.description}", project_id=body.project_id, exclude_id=t["id"])
            if not body.parent_id else []
        )
    publish("task.created", t)
    if plan_text:
        # El plan pasa por set_plan: ficha, revisión según complejidad, artefacto y estado planning
        res = set_plan(t["id"], PlanIn(plan=plan_text, agent=body.agent or caller, estimated_hours=body.estimated_hours,
                                       complexity=body.complexity, priority=body.priority,
                                       required_role=body.required_role))
        return {**res, "similar": similar} if similar else res
    out = {**t, "warnings": warnings} if warnings else dict(t)
    if similar:
        out["similar"] = similar
    return out


def list_sprints(project_id: Optional[str] = None):
    where = ["deleted_at IS NULL", "sprint != ''"]
    args = []
    if project_id:
        where.append("project_id=?"); args.append(project_id)
    with session() as conn:
        return [r[0] for r in conn.execute(
            "SELECT DISTINCT sprint FROM tasks WHERE " + " AND ".join(where) + " ORDER BY sprint DESC", args
        )]


def next_code(project_id: str):
    """Siguiente código libre del proyecto (prefijo de la última tarea + número más alto + 1), p. ej. NP-041."""
    with session() as conn:
        get_project_or_404(conn, project_id)
        codes = [r[0] for r in conn.execute(
            "SELECT code FROM tasks WHERE project_id=? AND parent_id IS NULL AND deleted_at IS NULL AND code IS NOT NULL AND code!='' "
            "ORDER BY created_at DESC, id DESC", (project_id,))]
    parsed = [m.groups() for c in codes if (m := re.fullmatch(r"([A-Za-z0-9]+-)(\d+)", c))]
    if not parsed:
        prefix = re.sub(r"[^A-Z]", "", project_id.upper())[:3] or "T"
        return {"code": f"{prefix}-001", "prefix": f"{prefix}-"}
    prefix = parsed[0][0]
    nums = [n for p, n in parsed if p == prefix]
    width = max(len(n) for n in nums)
    return {"code": f"{prefix}{int(max(nums, key=int)) + 1:0{width}d}", "prefix": prefix}


def get_task_by_code(project_id: str, code: str):
    with session() as conn:
        t = row(conn.execute("SELECT * FROM tasks WHERE project_id=? AND code=? AND deleted_at IS NULL", (project_id, code)).fetchone())
        if not t:
            raise HTTPException(404, f"No existe {code} en {project_id}")
        return get_task(t["id"])


def get_task(task_id: int):
    with session() as conn:
        t = _with_children(conn, get_task_or_404(conn, task_id))
        t["logs"] = rows(conn.execute(
            "SELECT * FROM task_logs WHERE task_id=? OR task_id IN (SELECT id FROM tasks WHERE parent_id=?)"
            " ORDER BY created_at DESC, id DESC LIMIT 300", (task_id, task_id)))
        t["messages"] = rows(conn.execute(
            "SELECT m.*, rp.sender reply_sender, rp.body reply_body, rp.kind reply_kind FROM messages m "
            "LEFT JOIN messages rp ON rp.id=m.reply_to WHERE m.task_id=? ORDER BY m.created_at, m.id", (task_id,)))
        t["tests"] = rows(conn.execute(
            "SELECT * FROM test_runs WHERE task_id=? OR task_id IN (SELECT id FROM tasks WHERE parent_id=?)"
            " ORDER BY created_at DESC", (task_id, task_id)))
        t["qa_report"] = row(conn.execute("SELECT * FROM qa_reports WHERE task_id=?", (task_id,)).fetchone())
        t.update(_deps_for(conn, task_id))
        return t


class DepIn(BaseModel):
    depends_on_id: int


def get_task_deps(task_id: int):
    with session() as conn:
        get_task_or_404(conn, task_id)
        return _deps_for(conn, task_id)


def add_task_dep(task_id: int, body: DepIn):
    if task_id == body.depends_on_id:
        raise HTTPException(400, "Una tarea no puede depender de sí misma")
    with session() as conn:
        t = get_task_or_404(conn, task_id)
        dep = get_task_or_404(conn, body.depends_on_id)
        if _creates_cycle(conn, task_id, body.depends_on_id):
            raise HTTPException(409, "Esa dependencia crearía un ciclo")
        conn.execute("INSERT INTO task_deps(task_id, depends_on_id, created_at) VALUES(?,?,?) ON CONFLICT (task_id, depends_on_id) DO NOTHING",
                     (task_id, body.depends_on_id, now()))
        conn.execute("UPDATE tasks SET updated_at=? WHERE id=?", (now(), task_id))
        out = _deps_for(conn, task_id)
    publish("task.updated", {"id": task_id, "project_id": t["project_id"], "depends_on_id": dep["id"]})
    return out


def remove_task_dep(task_id: int, depends_on_id: int):
    with session() as conn:
        t = get_task_or_404(conn, task_id)
        conn.execute("DELETE FROM task_deps WHERE task_id=? AND depends_on_id=?", (task_id, depends_on_id))
        conn.execute("UPDATE tasks SET updated_at=? WHERE id=?", (now(), task_id))
        out = _deps_for(conn, task_id)
    publish("task.updated", {"id": task_id, "project_id": t["project_id"]})
    return out


COMPLEXITY_NAMES = {"low": "baja", "medium": "media", "high": "alta", "critical": "crítica"}
CLASSIFICATION_RULE = "core-rules/05-task-classification-standard.md"


def hours_warning(complexity: str | None, hours: float | None) -> str | None:
    """Aviso si las horas estimadas no caben en el rango de la complejidad (S2S-107 · CA-06). Se acepta igualmente."""
    if hours is None or complexity not in COMPLEXITY_HOURS:
        return None
    low, high = COMPLEXITY_HOURS[complexity]
    if low <= hours <= high:
        return None
    tip = "divide la tarea" if hours > COMPLEXITY_HOURS["critical"][1] else "revisa la complejidad o la estimación"
    return (f"Estimación de {hours:g} h fuera del rango de complejidad {COMPLEXITY_NAMES[complexity]} "
            f"({low:g}–{high:g} h): {tip}")


def _warn(conn, t: dict, agent: str, text: str | None) -> list[str]:
    if not text:
        return []
    add_log(conn, project_id=t["project_id"], task_id=t["id"], kind="note", level="warn", agent=agent, message=text)
    return [text]


# S2S-098: tabla de transiciones válidas de estado para tareas principales
_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"planning", "in_progress", "blocked"},
    "planning": {"pending", "in_progress", "blocked"},
    "in_progress": {"pending", "planning", "testing", "blocked", "done"},
    "testing": {"in_progress", "planning", "blocked", "done"},
    "blocked": {"pending", "planning", "in_progress", "testing"},
    "done": {"pending", "planning", "in_progress", "testing"},
}
_SIMILAR_STOP = {"de", "la", "el", "los", "las", "en", "con", "por", "para", "del", "al", "un", "una", "y", "o", "a",
                 "the", "of", "in", "to", "for", "and", "or", "with", "on", "from", "by", "an", "is"}


def _sim_tokens(text: str) -> set[str]:
    import unicodedata
    norm = unicodedata.normalize("NFKD", (text or "").lower())
    norm = "".join(ch for ch in norm if not unicodedata.combining(ch))
    return {w for w in re.findall(r"[a-z0-9]{2,}", norm) if w not in _SIMILAR_STOP}


def find_similar_tasks(
    conn,
    *,
    q: str,
    project_id: Optional[str] = None,
    exclude_id: Optional[int] = None,
    limit: int = 5,
    recent_days: int = 30,
) -> list[dict[str, Any]]:
    """S2S-098 · CA-03: detecta tareas abiertas o cerradas recientemente parecidas (título, descripción y alcance)."""
    from datetime import datetime, timedelta, timezone
    q_clean = (q or "").strip()
    q_toks = _sim_tokens(q_clean)
    if not q_toks:
        return []
    cutoff = (datetime.now(timezone.utc) - timedelta(days=recent_days)).isoformat()
    where = ["parent_id IS NULL", "deleted_at IS NULL", "(status != 'done' OR COALESCE(completed_at, updated_at) >= ?)"]
    args: list[Any] = [cutoff]
    if project_id:
        where.append("project_id=?")
        args.append(project_id)
    if exclude_id is not None:
        where.append("id!=?")
        args.append(exclude_id)
    cand_rows = rows(conn.execute(
        f"SELECT id, project_id, code, title, description, status, technical_scope FROM tasks "
        f"WHERE {' AND '.join(where)} ORDER BY updated_at DESC LIMIT 300",
        args,
    ))
    scored: list[dict[str, Any]] = []
    q_low = q_clean.lower()
    for r in cand_rows:
        scope_txt = " ".join(
            f"{s.get('path', '')} {s.get('responsibility', '')}"
            for s in (r.get("technical_scope") or []) if isinstance(s, dict)
        )
        title_toks = _sim_tokens(r.get("title") or "")
        all_toks = title_toks | _sim_tokens(f"{r.get('description') or ''} {scope_txt}")
        if not all_toks:
            continue
        inter_title = len(q_toks & title_toks)
        inter_all = len(q_toks & all_toks)
        if not inter_all:
            continue
        cov_q = inter_all / len(q_toks)
        cov_title = (inter_title / len(title_toks)) if title_toks else 0.0
        jacc = inter_title / len(q_toks | title_toks) if title_toks else 0.0
        sub_bonus = 0.25 if len(q_low) >= 5 and q_low in (r.get("title") or "").lower() else 0.0
        score = min(1.0, round(0.45 * cov_q + 0.35 * cov_title + 0.20 * jacc + sub_bonus, 3))
        if score >= 0.4 or (inter_title >= 2 and cov_title >= 0.45):
            scored.append({
                "id": r["id"],
                "project_id": r["project_id"],
                "code": r["code"] or f"#{r['id']}",
                "title": r["title"],
                "status": r["status"],
                "score": score,
            })
    scored.sort(key=lambda x: (-x["score"], x["id"]))
    return scored[:max(1, min(int(limit or 5), 15))]


def similar_tasks(q: str = "", project_id: Optional[str] = None, limit: int = 5):
    """Endpoint GET /api/tasks/similar?q= (S2S-098 · CA-03)."""
    if not (q or "").strip():
        return {"items": []}
    with session() as conn:
        return {"items": find_similar_tasks(conn, q=q, project_id=project_id, limit=limit)}


def _patch(conn, task_id: int, changes: dict, note: Optional[str] = None, agent: str = "", commits: Optional[list[str]] = None,
           force_reason: Optional[str] = None) -> dict:
    before = get_task_or_404(conn, task_id)
    raw_files = list(changes["files"]) if "files" in changes and isinstance(changes["files"], list) else None
    if not changes and not commits and not note:
        return before
    new_status = changes.get("status")
    forced_transition = False
    if new_status and before["status"] != new_status and not before["parent_id"]:
        # S2S-098 · CA-01: no avanzar a in_progress/testing/done si el plan espera aprobación o tiene cambios pedidos
        if new_status in ("in_progress", "testing", "done"):
            rstate = changes.get("review_state") if "review_state" in changes else (before.get("review_state") or "")
            if rstate == "pending_review":
                raise HTTPException(409, "El plan espera aprobación del usuario antes de avanzar.")
            if rstate == "changes_requested":
                raise HTTPException(409, "El plan tiene cambios pedidos: actualiza el plan y espera aprobación.")
        # S2S-098 · CA-02: validar transición permitida salvo force_reason explícito
        allowed = _TRANSITIONS.get(before["status"], set())
        if new_status not in allowed:
            if not (force_reason or "").strip():
                valid_list = ", ".join(sorted(allowed))
                raise HTTPException(
                    409,
                    f"Transición no permitida: {before['status']} → {new_status}. "
                    f"Transiciones válidas desde {before['status']}: {valid_list}. Indica force_reason para forzarla.",
                )
            forced_transition = True
    # S2S-097: no se cierra una tarea con dependencias abiertas salvo que se indique el motivo
    forced_over: list[dict] = []
    if new_status == "done" and before["status"] != "done":
        forced_over = _open_blockers(conn, task_id)
        if forced_over and not (force_reason or "").strip():
            raise HTTPException(409, f"No se puede cerrar: depende de tareas abiertas ({_refs(forced_over)}). "
                                     "Ciérralas antes o indica el motivo para cerrarla igualmente.")
    if changes:
        for k in ("tags", "files", "technical_scope", "acceptance_criteria"):
            if k in changes:
                changes[k] = json.dumps(changes[k], ensure_ascii=False)
        if "status" in changes:
            changes["completed_at"] = now() if changes["status"] == "done" else None
        sets = ", ".join(f"{k}=?" for k in changes)
        conn.execute(f"UPDATE tasks SET {sets}, updated_at=? WHERE id=?", (*changes.values(), now(), task_id))
    after = get_task_or_404(conn, task_id)
    if "status" in changes and before["status"] != after["status"]:
        log_data: dict[str, Any] = {"from": before["status"], "to": after["status"]}
        if raw_files:
            log_data["files"] = raw_files
        if commits:
            log_data["commits"] = commits
        add_log(conn, project_id=after["project_id"], task_id=task_id, kind="status",
                level="success" if after["status"] == "done" else "info", agent=agent or after["agent"],
                message=f"Estado: {before['status']} → {after['status']}" + (f" — {note}" if note else ""),
                data=log_data)
        from app.modules.system import notifications as _notif
        who = agent or after["agent"] or "Agente"
        ref = after["code"] or f"#{task_id}"
        status_names = {
            "pending": "Pendiente",
            "planning": "Planificación",
            "in_progress": "Implementación",
            "testing": "Pruebas / QA",
            "done": "Completada",
        }
        if after["status"] == "done":
            _notif.create(
                f"{who} completó {ref}",
                after["title"],
                kind="task_done",
                agent=who,
                project_id=after["project_id"],
                task_id=task_id,
                link=f"tasks:{task_id}",
                level="success",
                conn=conn,
            )
        else:
            st_lbl = status_names.get(after["status"], after["status"])
            _notif.create(
                f"{ref} → {st_lbl}",
                f"{after['title']} ({who})",
                kind="task_status",
                agent=who,
                project_id=after["project_id"],
                task_id=task_id,
                link=f"tasks:{task_id}",
                level="info",
                conn=conn,
            )
    elif note or commits or raw_files:
        extra_data: dict[str, Any] = {}
        if raw_files:
            extra_data["files"] = raw_files
        if commits:
            extra_data["commits"] = commits
        add_log(conn, project_id=after["project_id"], task_id=task_id, kind="note", agent=agent,
                message=note or "Archivos y commits vinculados", data=extra_data)
    if forced_transition and "status" in changes:
        add_log(conn, project_id=after["project_id"], task_id=task_id, kind="decision", level="warn",
                agent=agent or after["agent"],
                message=f"Transición forzada ({before['status']} → {after['status']}). Motivo: {(force_reason or '').strip()}",
                data={"from": before["status"], "to": after["status"], "forced": True, "reason": (force_reason or "").strip()})
    if forced_over and after["status"] == "done":
        add_log(conn, project_id=after["project_id"], task_id=task_id, kind="decision", level="warn",
                agent=agent or after["agent"],
                message=f"Cerrada con dependencias abiertas: {_refs(forced_over)}. Motivo: {(force_reason or '').strip()}",
                data={"open_deps": [d["id"] for d in forced_over], "reason": (force_reason or "").strip()})
    if before["status"] == "done" and after["status"] != "done":
        _warn_closed_dependents(conn, after, agent)
    if after["status"] == "done" and before["status"] != "done":
        try:
            from app.modules.memory_graph.task_memory import record_task_lessons
            record_task_lessons(conn, after["parent_id"] or after["id"])
        except Exception:
            pass
    if after["parent_id"] and "status" in changes:
        _rollup_parent(conn, after["parent_id"])
    return after


def _warn_closed_dependents(conn, reopened: dict, agent: str) -> None:
    """S2S-097: al reabrir una tarea, avisa a las tareas cerradas que dependen de ella."""
    from app.modules.system import notifications as _notif
    ref = reopened["code"] or f"#{reopened['id']}"
    for d in rows(conn.execute(
            """SELECT t.id, t.code, t.title, t.project_id FROM task_deps dep JOIN tasks t ON t.id=dep.task_id
               WHERE dep.depends_on_id=? AND t.deleted_at IS NULL AND t.status='done' ORDER BY t.id""", (reopened["id"],))):
        dref = d["code"] or f"#{d['id']}"
        add_log(conn, project_id=d["project_id"], task_id=d["id"], kind="decision", level="warn", agent=agent or "Sistema",
                message=f"Su dependencia {ref} se ha reabierto ({reopened['status']}): revisa si este cierre sigue siendo válido.",
                data={"reopened_dep": reopened["id"]})
        _notif.create(f"{dref} está cerrada pero {ref} se reabrió", d["title"], kind="task_status",
                      agent=agent or "", project_id=d["project_id"], task_id=d["id"], link=f"tasks:{d['id']}",
                      level="warn", conn=conn)


def _rollup_parent(conn, parent_id: int) -> None:
    """Si todas las subtareas están done, la tarea padre pasa a testing (no a done: el cierre lo decide QA)."""
    stats = conn.execute("SELECT COUNT(*) n, SUM(CASE WHEN status='done' THEN 1 ELSE 0 END) d, SUM(CASE WHEN status!='pending' THEN 1 ELSE 0 END) s FROM tasks "
                         "WHERE parent_id=? AND deleted_at IS NULL", (parent_id,)).fetchone()
    parent = get_task_or_404(conn, parent_id)
    if parent["status"] == "pending" and stats["s"]:
        _patch(conn, parent_id, {"status": "in_progress"}, note="Arranca la primera subtarea")
    elif stats["n"] and stats["n"] == stats["d"] and parent["status"] in ("pending", "planning", "in_progress"):
        _patch(conn, parent_id, {"status": "testing"}, note="Todas las subtareas completadas")


class BulkTaskPatch(BaseModel):
    ids: list[int]
    status: Optional[Literal["pending", "planning", "in_progress", "testing", "done"]] = None
    agent: Optional[str] = None
    sprint: Optional[str] = None
    note: Optional[str] = None
    force_reason: Optional[str] = None


def bulk_update_tasks(body: BulkTaskPatch):
    """Mueve de fase o reasigna varias tareas a la vez desde la selección múltiple del tablero."""
    if not body.ids:
        raise HTTPException(400, "Selecciona al menos una tarea")
    changes = body.model_dump(exclude_none=True, exclude={"ids", "note", "force_reason"})
    if not changes:
        raise HTTPException(400, "Indica qué cambio aplicar")
    updated, skipped = [], []
    with session() as conn:
        for tid in dict.fromkeys(body.ids):
            cur = conn.execute("SELECT id, code, status FROM tasks WHERE id=? AND deleted_at IS NULL", (tid,)).fetchone()
            if not cur:
                continue
            try:
                t = _patch(conn, tid, dict(changes), note=body.note or "Cambio en lote desde el tablero",
                           force_reason=body.force_reason)
                updated.append(t["id"])
            except HTTPException as exc:
                if exc.status_code != 409:
                    raise
                skipped.append({
                    "id": tid,
                    "code": cur["code"],
                    "reason": str(exc.detail),
                    "open_deps": _open_blockers(conn, tid) if changes.get("status") == "done" else [],
                })
    if not updated and skipped:
        raise HTTPException(409, skipped[0]["reason"])
    if updated:
        publish("task.updated", {"bulk": True, "ids": updated, **changes})
    return {"updated": len(updated), "ids": updated, "skipped": skipped}


def update_task(task_id: int, body: TaskPatch):
    from app.modules.actions.handlers_service import notify_if_closed
    changes = body.model_dump(exclude_none=True)
    note = changes.pop("note", None)
    commits = changes.pop("commits", None)
    force_reason = changes.pop("force_reason", None)
    _check_role(changes.get("required_role"))
    warnings: list[str] = []
    with session() as conn:
        before = get_task_or_404(conn, task_id)
        if changes.get("status") == "in_progress" and before["status"] != "in_progress" and calling_agent():
            _require_plan(before)
        t = _patch(conn, task_id, changes, note=note, agent=body.agent or "", commits=commits, force_reason=force_reason)
        if "complexity" in changes or "estimated_hours" in changes:
            warnings = _warn(conn, t, body.agent or "", hours_warning(t.get("complexity"), t.get("estimated_hours")))
    publish("task.updated", t)
    if before["status"] != "done" and t["status"] == "done" and not t["parent_id"]:
        notify_if_closed("done", "Tarea completada", f"{t['code'] or '#' + str(t['id'])} · {t['title']}")
    out = {**t, "warnings": warnings} if warnings else t
    # S2S-099 · CA-05: el agente que empieza la tarea recibe su contexto en la misma respuesta
    if t["status"] == "in_progress" and before["status"] != "in_progress":
        ctx = context_for_agent(t, calling_agent(), "in_progress")
        if ctx:
            out = {**out, "context": ctx}
    return out


def endpoints_classification(n_endpoints: int) -> tuple[str, float]:
    """Complejidad y horas de una tarea generada para integrar `n` endpoints (OpenAPI / API Managers): ≈1,5 h por
    endpoint dentro del rango del nivel (1 → baja, ≤3 → media, ≤8 → alta, más → crítica)."""
    n = max(1, int(n_endpoints))
    level = "low" if n == 1 else "medium" if n <= 3 else "high" if n <= 8 else "critical"
    low, high = COMPLEXITY_HOURS[level]
    return level, round(min(high, max(low, n * 1.5)), 1)


def attach_generated_plan(conn, t: dict, subtasks: list[dict], *, complexity: str, hours: float,
                          agent: str = "Spec2Ship Project Assistant") -> dict:
    """S2S-107: las tareas que genera Spec2Ship (OpenAPI, API Managers) llegan con plan de plantilla, complejidad y
    horas; quedan en planificación y, si su complejidad lo pide, esperando tu aprobación. Sin artefacto por tarea
    (una importación puede crear decenas): el plan está en la propia tarea."""
    merged = {**t, "complexity": complexity, "estimated_hours": hours}
    plan_text = standards.render_task_plan_markdown(merged, subtasks, [])
    t = _patch(conn, t["id"], {"complexity": complexity, "estimated_hours": hours, "plan": plan_text, "status": "planning",
                               "review_state": "pending_review" if needs_review(merged) else ""}, agent=agent)
    add_log(conn, project_id=t["project_id"], task_id=t["id"], kind="plan", agent=agent,
            message=f"Plan generado ({hours:g} h · complejidad {COMPLEXITY_NAMES[complexity]})",
            data={"plan": plan_text, "estimated_hours": hours, "complexity": complexity})
    return auto_assign(conn, t, actor=agent) if not t.get("agent") else t  # S2S-108


def context_for_agent(t: dict, agent: str, via: str) -> dict | None:
    """S2S-099: contexto de la memoria para el agente que toma o empieza la tarea (o «sin cambios» si ya recibió esta
    versión). Si la memoria falla, la operación sigue: el contexto es una ayuda, no un requisito para cambiar la tarea."""
    if not agent:
        return None
    from app.modules.memory_graph.task_context import deliver_task_context
    try:
        return deliver_task_context(str(t["id"]), agent=agent, via=via, since_version="last")
    except Exception:  # noqa: BLE001
        return None


def _require_plan(t: dict) -> None:
    """S2S-107 · CA-04: ninguna tarea se empieza sin plan (sea cual sea su prioridad o complejidad)."""
    if not t.get("parent_id") and not (t.get("plan") or "").strip():
        ref = t.get("code") or f"#{t['id']}"
        raise HTTPException(409, f"{ref} no tiene plan de implementación: regístralo con `orch plan {ref} -f plan.md` "
                                 "(y espera la aprobación si su complejidad lo pide) antes de empezar.")


def delete_task(task_id: int):
    ts = now()
    with session() as conn:
        t = get_task_or_404(conn, task_id)
        conn.execute("UPDATE tasks SET deleted_at=?, updated_at=? WHERE id=?", (ts, ts, task_id))
        conn.execute("UPDATE tasks SET deleted_at=?, updated_at=? WHERE parent_id=? AND deleted_at IS NULL",
                     (ts, ts, task_id))
    publish("task.deleted", {"id": task_id, "project_id": t["project_id"], "deleted_at": ts})
    return {"deleted": task_id, "deleted_at": ts}


def create_subtask(task_id: int, body: SubtaskIn):
    with session() as conn:
        parent = get_task_or_404(conn, task_id)
        pos = conn.execute("SELECT COALESCE(MAX(position),0)+1 FROM tasks WHERE parent_id=?", (task_id,)).fetchone()[0]
        data = body.model_dump()
        data.update(project_id=parent["project_id"], parent_id=task_id, position=pos,
                    priority=body.priority or parent["priority"])
        t = insert_task(conn, data)
        add_log(conn, project_id=t["project_id"], task_id=task_id, kind="log", agent=body.agent,
                message=f"Subtarea registrada: {t['code'] or ''} {t['title']}".strip())
    publish("task.created", t)
    return t


def set_plan(task_id: int, body: PlanIn):
    from app.modules.actions.handlers_service import notify_if_closed
    with session() as conn:
        t = get_task_or_404(conn, task_id)
        parsed = standards.parse_plan_markdown(body.plan) if body.plan else {}
        caller = calling_agent()
        # S2S-107: complejidad, prioridad y horas del cuerpo o, si no, de la ficha del plan. Un agente clasifica siempre.
        complexity = body.complexity or parsed.get("complexity")
        if caller and not t.get("parent_id") and not complexity:
            raise HTTPException(422, "El plan debe indicar la complejidad en la ficha («**Estimación, Complejidad y "
                                     f"Prioridad:** 6 h · Complejidad **Alta** · Prioridad **Media**») ({CLASSIFICATION_RULE})")
        changes: dict[str, Any] = {}
        if complexity:
            changes["complexity"] = complexity
        if body.priority or parsed.get("priority"):
            changes["priority"] = body.priority or parsed["priority"]
        hours = body.estimated_hours if body.estimated_hours is not None else parsed.get("estimated_hours")
        if hours is not None:
            changes["estimated_hours"] = hours
        role = body.required_role or parsed.get("required_role")
        _check_role(role)
        if role:
            changes["required_role"] = role
        changes["review_state"] = "pending_review" if needs_review({**t, **changes}) else ""
        for field_name in ("task_type", "prerequisites", "technical_scope", "out_of_scope", "acceptance_criteria", "validation_strategy"):
            explicit = getattr(body, field_name)
            if explicit is not None:
                if field_name in ("technical_scope", "acceptance_criteria"):
                    changes[field_name] = [x.model_dump() for x in explicit]
                else:
                    changes[field_name] = explicit
            elif field_name in parsed:
                changes[field_name] = parsed[field_name]
        merged = {**t, **changes}
        plan_text = body.plan.strip() if body.plan and body.plan.strip() else standards.render_task_plan_markdown(
            merged,
            rows(conn.execute("SELECT * FROM tasks WHERE parent_id=? AND deleted_at IS NULL ORDER BY position, id", (task_id,))),
            _deps_for(conn, task_id)["blocked_by"],
        )
        changes["plan"] = plan_text
        if changes.get("technical_scope") and not t.get("files"):
            changes["files"] = [s["path"] for s in changes["technical_scope"] if isinstance(s, dict) and s.get("path")]
        if "estimated_hours" in changes:
            pass
        elif t.get("estimated_hours") is None:
            m = re.search(r"(?:estimad[oa]|duraci[oó]n|tiempo|effort|estimate)[^0-9]{0,20}(\d+(?:[.,]\d+)?)\s*h\b", plan_text, re.I)
            if m:
                changes["estimated_hours"] = float(m.group(1).replace(",", "."))
        if body.set_status and t["status"] == "pending":
            changes["status"] = "planning"
        t = _patch(conn, task_id, changes, agent=body.agent)
        add_log(conn, project_id=t["project_id"], task_id=task_id, kind="plan", agent=body.agent,
                message="Plan de implementación actualizado" + (f" ({t['estimated_hours']:g} h)" if t.get("estimated_hours") else ""),
                data={"plan": plan_text, "estimated_hours": t.get("estimated_hours")})
        _plan_artifact(conn, t, body.agent)
        warnings = _warn(conn, t, body.agent, hours_warning(t.get("complexity"), t.get("estimated_hours")))
        if not t.get("agent"):
            t = auto_assign(conn, t, actor=body.agent or caller)  # S2S-108
    publish("task.updated", t)
    if t.get("review_state") == "pending_review":
        who = f" — {body.agent}" if body.agent else ""
        notify_if_closed("reviews", "Plan listo para aprobar", f"{t['code'] or '#' + str(t['id'])} · {t['title']}{who}")
    return {**t, "warnings": warnings} if warnings else t


# ---------- artefactos automáticos (diseño: «aparecen en cuanto una tarea cierra una fase») ----------
STATUS_ES = {"pending": "Pendiente", "planning": "Planificación", "in_progress": "Implementación", "testing": "Pruebas / QA", "done": "Completada"}


def _art_name(prefix: str, t: dict) -> str:
    from app.modules.artifacts.service import project_prefix
    code_ref = t.get("code") or f"{project_prefix(t['project_id'])}-{t['id']}"
    if prefix == "plan":
        return standards.standard_artifact_name(code_ref, "spec", "plan-tecnico", "md")
    if prefix == "qa":
        return standards.standard_artifact_name(code_ref, "qa", "reporte-qa", "md")
    return standards.standard_artifact_name(code_ref, prefix, t.get("title") or prefix, "md")


def _plan_artifact(conn, t: dict, agent: str) -> None:
    from app.modules.artifacts.service import upsert
    subs = rows(conn.execute("SELECT title, status, agent, validation FROM tasks WHERE parent_id=? AND deleted_at IS NULL ORDER BY position, id", (t["id"],)))
    blocked = _deps_for(conn, t["id"])["blocked_by"]
    raw_plan = (t.get("plan") or "").strip()
    if "## 1. Ficha de la Tarea" in raw_plan:
        body_md = f"# Plan técnico · {t['title']}\n\n{raw_plan}\n"
    else:
        body_md = f"# Plan técnico · {t['title']}\n\n" + standards.render_task_plan_markdown(
            t, subs, blocked, extra_notes=raw_plan
        )
    upsert(t["project_id"], _art_name("plan", t), f"Plan técnico · {t['title']}", "plan", body_md,
           task=t["code"] or f"#{t['id']}", task_id=t["id"], author=agent or t["agent"] or "")


def _extract_fix_snippets_from_git(repo_path: str, commits: list[dict], max_items: int = 3) -> list[dict[str, Any]]:
    """Extrae de solo lectura fragmentos antes/después (error_snippet / fix_snippet) de commits `fix` vinculados."""
    if not repo_path or not commits or not (Path(repo_path) / ".git").exists():
        return []
    fix_commits = [c for c in commits if re.match(r"^(fix|bugfix)\b", str(c.get("subject") or ""), re.I)]
    findings: list[dict[str, Any]] = []
    for cm in fix_commits[:max_items]:
        diff_txt = _git(repo_path, "show", "-U2", "--no-color", "--format=", cm["hash"])
        if not diff_txt:
            continue
        cur_file = ""
        cur_lines = ""
        before: list[str] = []
        after: list[str] = []

        def _flush() -> None:
            if cur_file and (before or after) and len(findings) < max_items:
                findings.append({
                    "defect": cm.get("subject") or "Corrección aplicada en commit fix",
                    "file": cur_file,
                    "lines": cur_lines,
                    "error_snippet": "\n".join(before[:20]),
                    "fix_snippet": "\n".join(after[:20]),
                    "commit": cm.get("short") or cm["hash"][:7],
                })

        for ln in diff_txt.splitlines():
            if ln.startswith("diff --git "):
                _flush()
                before, after, cur_lines = [], [], ""
                m_f = re.search(r" b/(.+)$", ln)
                cur_file = m_f.group(1).strip() if m_f else ""
                continue
            if ln.startswith("Binary files ") or ln.startswith(("--- ", "+++ ")):
                if ln.startswith("Binary files "):
                    cur_file = ""
                continue
            if ln.startswith("@@"):
                if before or after:
                    _flush()
                    before, after = [], []
                m_h = re.search(r"@@\s*-(\d+)(?:,\d+)?\s+\+(\d+)(?:,(\d+))?\s*@@", ln)
                if m_h:
                    start = int(m_h.group(2))
                    span = max(1, int(m_h.group(3) or "1"))
                    cur_lines = f"L{start}-L{start + span - 1}" if span > 1 else f"L{start}"
                continue
            if cur_file and cur_lines:
                if ln.startswith("-") and not ln.startswith("---"):
                    before.append(ln[1:])
                elif ln.startswith("+") and not ln.startswith("+++"):
                    after.append(ln[1:])
                elif ln.startswith(" "):
                    if len(before) < 20:
                        before.append(ln[1:])
                    if len(after) < 20:
                        after.append(ln[1:])
        _flush()
        if len(findings) >= max_items:
            break
    return findings


def _ingest_task_screenshots(project_id: str, folder_key: str, raw_paths: list[str], repo_path: str = "") -> list[str]:
    """Copia capturas externas a projects/<id>/artifacts/media/<folder_key>/ y normaliza sus rutas relativas."""
    from app.modules.artifacts.service import MEDIA_EXTS, _dir as _art_dir

    if not raw_paths:
        return []
    safe_folder = standards.slugify_kebab(str(folder_key or ""), max_len=32, fallback="qa")
    art_dir = _art_dir(project_id, create=True)
    mroot = (art_dir / "media").resolve()
    out: list[str] = []
    seen: set[str] = set()

    for raw in raw_paths:
        s = str(raw or "").strip()
        if not s:
            continue
        norm = s.replace("\\", "/")
        if norm.startswith("./"):
            norm = norm[2:]
        if norm.startswith("media/") and ".." not in Path(norm).parts:
            existing = (art_dir / norm).resolve()
            if existing.is_file() and mroot in existing.parents and existing.suffix.lower() in MEDIA_EXTS:
                rel = "media/" + existing.relative_to(mroot).as_posix()
                if rel not in seen:
                    seen.add(rel)
                    out.append(rel)
                continue

        candidates: list[Path] = []
        p_raw = Path(s).expanduser()
        candidates.append(p_raw)
        if repo_path and not p_raw.is_absolute():
            candidates.append(Path(repo_path) / s)
        if not p_raw.is_absolute():
            candidates.append(art_dir / norm)

        copied = False
        for cand in candidates:
            try:
                resolved = cand.resolve()
            except OSError:
                continue
            if not resolved.is_file() or resolved.suffix.lower() not in MEDIA_EXTS:
                continue
            if mroot in resolved.parents:
                rel = "media/" + resolved.relative_to(mroot).as_posix()
            else:
                dest_dir = art_dir / "media" / safe_folder
                dest_dir.mkdir(parents=True, exist_ok=True)
                ext = resolved.suffix.lower().lstrip(".") or "png"
                safe_name = (
                    resolved.name
                    if standards.is_standard_artifact_stem(resolved.stem)
                    else standards.standard_artifact_name(safe_folder, "qa", resolved.stem, ext)
                )
                dest = dest_dir / safe_name
                if dest.resolve() != resolved:
                    shutil.copy2(resolved, dest)
                rel = f"media/{safe_folder}/{safe_name}"
            if rel not in seen:
                seen.add(rel)
                out.append(rel)
            copied = True
            break

        if not copied and norm.startswith("media/") and ".." not in Path(norm).parts:
            if norm not in seen:
                seen.add(norm)
                out.append(norm)
    return out


def _discover_task_media(project_id: str, code: str | None, task_id: int) -> list[str]:
    """Descubre automáticamente capturas QA guardadas en artifacts/media/<CODE>* o task-<id>*."""
    from app.modules.artifacts.service import MEDIA_EXTS, _dir as _art_dir

    mroot = _art_dir(project_id) / "media"
    if not mroot.is_dir():
        return []
    tokens = [f"task-{task_id}"]
    if code and code.strip():
        tokens.insert(0, code.strip())
    rx = re.compile(r"^(?:" + "|".join(rf"{re.escape(tok)}(?:[-_.].*)?" for tok in tokens) + r")$", re.IGNORECASE)
    found: list[str] = []
    seen: set[str] = set()
    for entry in sorted(mroot.iterdir(), key=lambda p: p.name.lower()):
        if entry.is_dir() and rx.match(entry.name):
            for f in sorted(entry.rglob("*"), key=lambda p: p.as_posix().lower()):
                if f.is_file() and f.suffix.lower() in MEDIA_EXTS:
                    rel = "media/" + f.relative_to(mroot).as_posix()
                    if rel not in seen:
                        seen.add(rel)
                        found.append(rel)
        elif entry.is_file() and entry.suffix.lower() in MEDIA_EXTS and rx.match(entry.stem):
            rel = "media/" + entry.name
            if rel not in seen:
                seen.add(rel)
                found.append(rel)
    return found


def _qa_artifact(conn, t: dict, agent: str) -> None:
    from app.modules.artifacts.service import media_dir, upsert
    runs = rows(conn.execute(
        "SELECT * FROM test_runs WHERE task_id=? OR task_id IN (SELECT id FROM tasks WHERE parent_id=?) ORDER BY created_at DESC",
        (t["id"], t["id"])))
    qa = row(conn.execute("SELECT * FROM qa_reports WHERE task_id=?", (t["id"],)).fetchone())
    if not runs and not qa:
        return
    commits: list[dict] = []
    auto_findings: list[dict[str, Any]] = []
    try:
        proj = row(conn.execute("SELECT path FROM projects WHERE id=?", (t["project_id"],)).fetchone())
        cinfo = list_task_commits(t["id"], limit=15)
        commits = cinfo.get("commits") or []
        if proj and not (qa or {}).get("findings_resolved") and commits:
            auto_findings = _extract_fix_snippets_from_git(proj["path"], commits)
    except Exception:
        pass
    discovered = _discover_task_media(t["project_id"], t.get("code"), t["id"])
    body_md = standards.render_qa_report_markdown(
        t, qa, runs, commits=commits, auto_findings=auto_findings,
        discovered_screenshots=discovered, media_root=media_dir(t["project_id"]),
    )
    author = (qa or {}).get("agent") or (runs[0]["agent"] if runs else "") or agent or ""
    upsert(t["project_id"], _art_name("qa", t), f"Reporte QA · {t['title']}", "qa", body_md,
           task=t["code"] or f"#{t['id']}", task_id=t["id"], author=author)


def get_qa_report(task_id: int):
    with session() as conn:
        get_task_or_404(conn, task_id)
        return row(conn.execute("SELECT * FROM qa_reports WHERE task_id=?", (task_id,)).fetchone())


def upsert_qa_report(task_id: int, body: QaReportIn):
    with session() as conn:
        t = get_task_or_404(conn, task_id)
        root = get_task_or_404(conn, t["parent_id"]) if t["parent_id"] else t
        ts = now()
        existing = conn.execute("SELECT created_at FROM qa_reports WHERE task_id=?", (root["id"],)).fetchone()
        created_at = existing["created_at"] if existing else ts
        proj = row(conn.execute("SELECT path FROM projects WHERE id=?", (root["project_id"],)).fetchone())
        shots = _ingest_task_screenshots(
            root["project_id"], root.get("code") or f"task-{root['id']}", body.screenshots, repo_path=(proj or {}).get("path", "")
        )
        conn.execute(
            """INSERT INTO qa_reports(
                 task_id, project_id, intervention_type, environment, verdict, summary,
                 changes_trace, test_matrix, findings_resolved, findings_pending,
                 commands_output, evidence_links, screenshots, agent, created_at, updated_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(task_id) DO UPDATE SET
                 intervention_type=excluded.intervention_type,
                 environment=excluded.environment,
                 verdict=excluded.verdict,
                 summary=excluded.summary,
                 changes_trace=excluded.changes_trace,
                 test_matrix=excluded.test_matrix,
                 findings_resolved=excluded.findings_resolved,
                 findings_pending=excluded.findings_pending,
                 commands_output=excluded.commands_output,
                 evidence_links=excluded.evidence_links,
                 screenshots=excluded.screenshots,
                 agent=excluded.agent,
                 updated_at=excluded.updated_at""",
            (
                root["id"], root["project_id"], body.intervention_type, body.environment, body.verdict, body.summary,
                json.dumps([x.model_dump() for x in body.changes_trace], ensure_ascii=False),
                json.dumps([x.model_dump() for x in body.test_matrix], ensure_ascii=False),
                json.dumps([x.model_dump() if hasattr(x, "model_dump") else x for x in body.findings_resolved], ensure_ascii=False),
                json.dumps([x.model_dump() if hasattr(x, "model_dump") else x for x in body.findings_pending], ensure_ascii=False),
                body.commands_output,
                json.dumps(body.evidence_links, ensure_ascii=False),
                json.dumps(shots, ensure_ascii=False),
                body.agent or root["agent"] or "",
                created_at, ts,
            ),
        )
        qa = row(conn.execute("SELECT * FROM qa_reports WHERE task_id=?", (root["id"],)).fetchone())
        add_log(
            conn, project_id=root["project_id"], task_id=root["id"], kind="test",
            level="success" if body.verdict == "APROBADO" else ("warn" if body.verdict == "APROBADO CON OBSERVACIONES" else "error"),
            agent=body.agent or root["agent"] or "",
            message=f"Reporte QA actualizado ({body.verdict})",
            data={"verdict": body.verdict, "intervention_type": body.intervention_type},
        )
        _qa_artifact(conn, root, body.agent or root["agent"] or "")
        _advance_on_evidence(
            conn,
            root["id"],
            event="qa_report",
            verdict=body.verdict,
            findings_pending=[x.model_dump() if hasattr(x, "model_dump") else x for x in body.findings_pending],
            agent=body.agent or root["agent"] or "",
        )
        try:
            from app.modules.memory_graph.task_memory import record_task_lessons
            record_task_lessons(conn, root["id"], repo_path=(proj or {}).get("path", ""))
        except Exception:
            pass
    publish("qa.reported", {"id": root["id"], "task_id": root["id"], "project_id": root["project_id"],
                            "title": root["title"], "code": root.get("code"), "verdict": body.verdict})
    publish("task.updated", {"id": root["id"], "project_id": root["project_id"], "qa_verdict": body.verdict})
    return qa


VALID_PHASE_POLICIES = ("manual", "propose", "auto")


def _phase_policy(conn, project_id: str) -> str:
    """S2S-100 · CA-04: política de avance por evidencia del proyecto (manual / propose / auto; defecto: propose)."""
    rec = conn.execute("SELECT methodology_config FROM projects WHERE id=?", (project_id,)).fetchone()
    if not rec:
        return "propose"
    raw = rec["methodology_config"] if hasattr(rec, "keys") else rec[0]
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = {}
    pol = (raw or {}).get("phase_policy", "propose") if isinstance(raw, dict) else "propose"
    return pol if pol in VALID_PHASE_POLICIES else "propose"


def _all_latest_tests_passed(conn, task_id: int) -> bool:
    """True si existe al menos una ejecución de tests para la tarea (o sus subtareas) y la última de cada suite pasó."""
    runs = rows(conn.execute(
        "SELECT suite, status, failed FROM test_runs "
        "WHERE task_id=? OR task_id IN (SELECT id FROM tasks WHERE parent_id=?) "
        "ORDER BY id DESC",
        (task_id, task_id),
    ))
    if not runs:
        return False
    seen_suites: set[str] = set()
    for r in runs:
        suite = (r.get("suite") or "").strip().lower()
        if suite in seen_suites:
            continue
        seen_suites.add(suite)
        if r.get("status") != "passed" or int(r.get("failed") or 0) > 0:
            return False
    return True


def _advance_on_evidence(
    conn,
    task_id: int,
    *,
    event: str,
    verdict: str = "",
    findings_pending: list[Any] | None = None,
    agent: str = "",
) -> dict[str, Any] | None:
    """S2S-100: avanza o reabre fases según pruebas en verde y veredicto QA respetando `phase_policy` del proyecto."""
    from app.modules.agents.service import create_message
    from app.modules.system import notifications as _notif

    t = get_task_or_404(conn, task_id)
    policy = _phase_policy(conn, t["project_id"])
    if policy == "manual":  # CA-04: en manual nunca cambia de estado automáticamente
        return None
    ref = t.get("code") or f"#{t['id']}"

    if event == "test_run":  # CA-01: in_progress + todas las pruebas en verde → testing
        if t["status"] == "in_progress" and _all_latest_tests_passed(conn, t["id"]):
            return _patch(
                conn,
                t["id"],
                {"status": "testing"},
                note="Todas las pruebas registradas están en verde (avance automático por evidencia)",
                agent=agent or t["agent"],
            )
        return None

    if event == "qa_report":
        v = (verdict or "").strip().upper()
        if v == "APROBADO":
            if policy == "auto" and t["status"] in ("in_progress", "testing"):
                return _patch(
                    conn,
                    t["id"],
                    {"status": "done"},
                    note="Cerrada automáticamente por veredicto QA APROBADO (política auto)",
                    agent=agent or t["agent"],
                )
            # CA-02: política propose → notificación con botón «Cerrar» (no cierra sola)
            _notif.create(
                f"QA aprobado · ¿Cerrar {ref}?",
                f"{t['title']} — todas las comprobaciones aprobadas. Pulsa «Cerrar» para completarla.",
                kind="qa_approve_close",
                agent=agent or t["agent"],
                project_id=t["project_id"],
                task_id=t["id"],
                link=f"tasks:{t['id']}",
                level="success",
                conn=conn,
            )
            return None

        if v == "BLOQUEADO":  # CA-03: vuelve a in_progress y avisa al agente con hallazgos pendientes
            moved = t
            if t["status"] != "in_progress":
                moved = _patch(
                    conn,
                    t["id"],
                    {"status": "in_progress"},
                    note="Devuelta a implementación por veredicto QA BLOQUEADO",
                    agent=agent or t["agent"],
                )
            findings = findings_pending or []
            lines = []
            for item in findings[:8]:
                if isinstance(item, dict):
                    lines.append(f"- {item.get('title') or item.get('description') or item.get('detail') or str(item)}")
                elif str(item).strip():
                    lines.append(f"- {str(item).strip()}")
            summary_txt = "\n".join(lines) if lines else "- Revisa el reporte QA para ver los hallazgos pendientes."
            target_agent = t.get("agent") or "*"
            create_message(
                conn,
                body=f"QA BLOQUEADO en {ref} · {t['title']}. La tarea vuelve a implementación. Hallazgos pendientes:\n{summary_txt}",
                sender=agent or "QA",
                recipient=target_agent,
                task_id=t["id"],
                project_id=t["project_id"],
                kind="changes",
            )
            _notif.create(
                f"QA bloqueado en {ref}",
                f"{t['title']} vuelve a implementación ({len(findings)} hallazgo(s) pendiente(s)).",
                kind="test",
                agent=agent or t["agent"],
                project_id=t["project_id"],
                task_id=t["id"],
                link=f"tasks:{t['id']}",
                level="warn",
                conn=conn,
            )
            return moved
    return None


def needs_review(t: dict) -> bool:
    from app.core import settings
    policy = settings.load().get("plan_review", "high")
    # S2S-107: lo decide la complejidad (cuánto cuesta), no la prioridad (cuándo se hace)
    return policy == "always" or (policy == "high" and (t.get("complexity") or "medium") in ("high", "critical"))


class ReviewIn(BaseModel):
    decision: Literal["approve", "changes"]
    comment: str = ""
    reviewer: str = "Usuario"


def review_plan(task_id: int, body: ReviewIn):
    """Aprobar el plan (la tarea pasa a Implementación) o pedir cambios (vuelve al agente con el comentario)."""
    from app.modules.agents.service import create_message
    with session() as conn:
        t = get_task_or_404(conn, task_id)
        if not t["plan"]:
            raise HTTPException(409, "La tarea no tiene plan que revisar")
        if body.decision == "changes" and not body.comment.strip():
            raise HTTPException(400, "Explica qué cambios pides")
        target = t["agent"] or "*"
        if body.decision == "approve":
            changes = {"review_state": "approved", "reviewed_at": now()}
            if t["status"] in ("pending", "planning"):
                changes["status"] = "in_progress"
            t = _patch(conn, task_id, changes, agent=body.reviewer)
            add_log(conn, project_id=t["project_id"], task_id=task_id, kind="decision", level="success", agent=body.reviewer,
                    message="Plan aprobado" + (f": {body.comment}" if body.comment.strip() else ""))
            msg = create_message(conn, body="Plan aprobado. Puedes implementar." + (f"\n\n{body.comment}" if body.comment.strip() else ""),
                                 sender=body.reviewer, recipient=target, task_id=task_id, kind="approval")
        else:
            t = _patch(conn, task_id, {"review_state": "changes_requested", "reviewed_at": now(),
                                       **({"status": "planning"} if t["status"] == "pending" else {})}, agent=body.reviewer)
            add_log(conn, project_id=t["project_id"], task_id=task_id, kind="decision", level="warn", agent=body.reviewer,
                    message=f"Cambios pedidos en el plan: {body.comment}")
            msg = create_message(conn, body=body.comment, sender=body.reviewer, recipient=target, task_id=task_id, kind="changes")
    publish("task.updated", t)
    publish("message.created", msg)
    return {"task": t, "message": msg}


def list_logs(task_id: int, limit: int = 200):
    with session() as conn:
        get_task_or_404(conn, task_id)
        return rows(conn.execute("SELECT * FROM task_logs WHERE task_id=? ORDER BY created_at DESC, id DESC LIMIT ?",
                                 (task_id, limit)))


def list_task_commits(task_id: int, limit: int = Query(50, le=200)):
    """Commits del repositorio del proyecto vinculados a la tarea (por código, #id o hashes registrados)."""
    with session() as conn:
        t = get_task_or_404(conn, task_id)
        p = get_project_or_404(conn, t["project_id"])
        logs = rows(conn.execute("SELECT data FROM task_logs WHERE task_id=?", (task_id,)))
    code = (t.get("code") or "").strip()
    is_git = (Path(p["path"]) / ".git").exists()
    if not is_git:
        return {"task_id": task_id, "code": code or None, "is_git": False, "commits": [], "files": []}

    # 1. Buscar en git commits cuyo mensaje mencione el código (ej. S2S-025) o #<id> (ej. #779)
    patterns: list[tuple[str, re.Pattern[str]]] = []
    if code:
        ere_code = re.sub(r"([\\.^$*+?()[\]{}|])", r"\\\1", code)
        patterns.append((f"(^|[^A-Za-z0-9]){ere_code}([^A-Za-z0-9]|$)",
                         re.compile(rf"(?<![A-Za-z0-9]){re.escape(code)}(?![A-Za-z0-9])", re.IGNORECASE)))
    id_tok = f"#{task_id}"
    patterns.append((rf"(^|[^A-Za-z0-9])#{task_id}([^0-9]|$)",
                     re.compile(rf"(?<![A-Za-z0-9]){re.escape(id_tok)}(?![0-9])")))

    ere_grep = "|".join(f"({ere})" for ere, _ in patterns)
    raw = _git(
        p["path"], "log", "--all", "-n", str(limit), "-i", "-E", f"--grep={ere_grep}",
        f"--pretty=format:%H{SEP}%h{SEP}%s{SEP}%an{SEP}%aI{SEP}%D{SEP}%b\x1e",
    )
    commits: list[dict[str, Any]] = []
    seen_hashes: set[str] = set()
    for rec in raw.split("\x1e"):
        rec = rec.strip("\r\n")
        if not rec:
            continue
        h, short, subject, author, date, refs, body = (rec.split(SEP, 6) + [""] * 7)[:7]
        full_msg = f"{subject}\n{body}"
        if not any(rx.search(full_msg) for _, rx in patterns):
            continue
        seen_hashes.add(h)
        commits.append({
            "hash": h, "short": short, "subject": subject, "author": author, "date": date,
            "refs": [r.strip() for r in refs.split(",") if r.strip()],
        })
        if len(commits) >= limit:
            break

    # 2. Sumar hashes de commits explícitamente registrados en los logs de la tarea
    extra_refs: list[str] = []
    for lg in logs:
        c_list = (lg.get("data") or {}).get("commits")
        if isinstance(c_list, list):
            for h in c_list:
                hs = str(h).strip()
                if hs and re.fullmatch(r"[0-9a-fA-F]{6,40}", hs):
                    extra_refs.append(hs)
    for ref_hash in extra_refs:
        if len(commits) >= limit:
            break
        rec = _git(p["path"], "show", "-s", f"--pretty=format:%H{SEP}%h{SEP}%s{SEP}%an{SEP}%aI{SEP}%D", ref_hash).strip()
        if not rec or SEP not in rec:
            continue
        h, short, subject, author, date, refs = (rec.split(SEP, 5) + [""] * 6)[:6]
        if h in seen_hashes:
            continue
        seen_hashes.add(h)
        commits.append({
            "hash": h, "short": short, "subject": subject, "author": author, "date": date,
            "refs": [r.strip() for r in refs.split(",") if r.strip()],
        })

    commits.sort(key=lambda c: c.get("date") or "", reverse=True)

    # 3. Extraer lista deduplicada de archivos modificados por estos commits
    commit_files: list[str] = []
    if commits:
        hashes = [c["hash"] for c in commits[:limit]]
        raw_files = _git(p["path"], "show", "--no-commit-id", "--name-only", "--pretty=format:", *hashes)
        seen_f: set[str] = set()
        for ln in raw_files.splitlines():
            f = ln.strip()
            if f and f not in seen_f:
                seen_f.add(f)
                commit_files.append(f)

    return {"task_id": task_id, "code": code or None, "is_git": True, "commits": commits, "files": commit_files}


def create_log(task_id: int, body: LogIn):
    with session() as conn:
        t = get_task_or_404(conn, task_id)
        log = add_log(conn, project_id=t["project_id"], task_id=task_id, **body.model_dump())
        conn.execute("UPDATE tasks SET updated_at=? WHERE id=?", (now(), task_id))
    publish("log.created", log)
    return log


def create_test_run(task_id: int, body: TestRunIn):
    from app.modules.actions.handlers_service import notify_if_closed
    with session() as conn:
        t = get_task_or_404(conn, task_id)
        root = get_task_or_404(conn, t["parent_id"]) if t["parent_id"] else t
        proj = row(conn.execute("SELECT path FROM projects WHERE id=?", (root["project_id"],)).fetchone())
        shots = _ingest_task_screenshots(
            root["project_id"], root.get("code") or f"task-{root['id']}", body.screenshots, repo_path=(proj or {}).get("path", "")
        )
        cur = conn.execute(
            "INSERT INTO test_runs(task_id,suite,command,status,passed,failed,skipped,duration_ms,output,screenshots,agent,"
            "created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (task_id, body.suite, body.command, body.status, body.passed, body.failed, body.skipped,
             body.duration_ms, body.output[-20000:], json.dumps(shots, ensure_ascii=False), body.agent, now()))
        run = row(conn.execute("SELECT * FROM test_runs WHERE id=?", (cur.lastrowid,)).fetchone())
        assert run is not None
        log_data: dict[str, Any] = {"test_run_id": run["id"], "command": body.command}
        if shots:
            log_data["screenshots"] = shots
        add_log(conn, project_id=t["project_id"], task_id=task_id, kind="test", agent=body.agent,
                level="success" if body.status == "passed" else ("warn" if body.status == "skipped" else "error"),
                message=f"Tests {body.suite or ''} {body.status}: {body.passed}✓ {body.failed}✗ {body.skipped}⊘".strip(),
                data=log_data)
        _advance_on_evidence(conn, root["id"], event="test_run", agent=body.agent)
        root = get_task_or_404(conn, t["parent_id"]) if t["parent_id"] else get_task_or_404(conn, task_id)
        _qa_artifact(conn, root, body.agent)
    publish("test.created", run)
    if body.status in ("failed", "error"):
        n_txt = f"Fallan {body.failed} tests" if body.failed else "Fallan los tests"
        suite = f" — {body.suite}" if body.suite else ""
        notify_if_closed("tests", n_txt, f"{root['code'] or '#' + str(root['id'])} · {root['title']}{suite}")
    return run


def recent_activity(project_id: Optional[str] = None, kind: Optional[str] = None, limit: int = Query(100, le=1000)):
    where, args = [], []
    if project_id:
        where.append("l.project_id=?"); args.append(project_id)
    if kind:
        where.append("l.kind=?"); args.append(kind)
    sql = ("SELECT l.*, t.code task_code, t.title task_title FROM task_logs l LEFT JOIN tasks t ON t.id=l.task_id"
           + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY l.created_at DESC, l.id DESC LIMIT ?")
    with session() as conn:
        return rows(conn.execute(sql, (*args, limit)))


def stats():
    with session() as conn:
        by_status = {r["status"]: r["n"] for r in conn.execute(
            "SELECT status, COUNT(*) n FROM tasks WHERE parent_id IS NULL AND deleted_at IS NULL GROUP BY status")}
        by_agent = {r["agent"] or "—": r["n"] for r in conn.execute(
            "SELECT agent, COUNT(*) n FROM tasks WHERE status NOT IN ('done') AND parent_id IS NOT NULL AND deleted_at IS NULL "
            "GROUP BY agent ORDER BY n DESC")}
        tests = row(conn.execute("SELECT COUNT(*) runs, SUM(CASE WHEN status='passed' THEN 1 ELSE 0 END) passed, SUM(CASE WHEN status!='passed' THEN 1 ELSE 0 END) failed "
                                 "FROM test_runs").fetchone())
        return {"tasks_by_status": by_status, "open_subtasks_by_agent": by_agent, "tests": tests,
                "projects": conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]}
