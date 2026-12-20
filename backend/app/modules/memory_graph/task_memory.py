"""Memoria de tareas (S2S-088 · CA-04): lo que ya se hizo en un módulo, en líneas cortas para el contexto del agente.

Una tarea anterior se liga a los módulos que tocó por:
- `tasks.files` (los relevos los acumulan) y las rutas de `tasks.technical_scope`;
- los archivos de los commits cuyo asunto lleva su código (`[S2S-088]`), leídos de `git log` del proyecto.

De cada tarea ligada se resumen las decisiones, los relevos, las reaperturas, las pruebas que fallaron, el veredicto QA
bloqueado y sus commits. Cada línea lleva `task` (el código) para leerla entera con `read_memory_node("task:<código>")`.
Solo lectura: no escribe en la base de datos ni en el repositorio.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from app.db import now, row, rows

_TEXT_MAX = 140
_GIT_LOG_COMMITS = 400
_BROAD_TASK_PATHS = 50
_CODE_RE = re.compile(r"\[([A-Z][A-Z0-9]*-\d+)\]")
_TRIVIAL_DECISIONS = {"plan aprobado"}
_OPEN = {"pending", "planning", "in_progress"}
_CLOSED = {"testing", "done"}
# Caché de `git log` por (repo, HEAD): evita releer el historial en cada consulta de contexto
_git_cache: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}


def _short(text: str, n: int = _TEXT_MAX) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def _norm(path: str) -> str:
    """Ruta relativa comparable: sin ./, sin barras finales y sin el comodín de los alcances (backend/tests/**)."""
    p = str(path or "").strip().replace("\\", "/").lstrip("./")
    p = re.sub(r"/?\*.*$", "", p)
    return p.rstrip("/")


def _touches(paths: set[str], modules: list[str]) -> list[str]:
    """Módulos (rutas) que contienen alguna de las rutas, o que están dentro de un alcance más amplio."""
    hit = []
    for m in modules:
        if any(p == m or p.startswith(m + "/") or (p and m.startswith(p + "/")) for p in paths):
            hit.append(m)
    return hit


def _run_git(repo: Path, *args: str) -> str:
    try:
        out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout if out.returncode == 0 else ""


def commits_by_task(repo_path: str | Path | None) -> dict[str, dict[str, Any]]:
    """{código: {"commits": [(hash corto, asunto)], "files": {rutas}}} a partir de los últimos commits del repo."""
    if not repo_path:
        return {}
    repo = Path(repo_path)
    if not (repo / ".git").exists():
        return {}
    head = _run_git(repo, "rev-parse", "HEAD").strip()
    if not head:
        return {}
    key = (str(repo.resolve()), head)
    if key in _git_cache:
        return _git_cache[key]
    log = _run_git(repo, "log", f"-n{_GIT_LOG_COMMITS}", "--no-merges", "--format=@@%h\t%s", "--name-only")
    out: dict[str, dict[str, Any]] = {}
    codes: list[str] = []
    for line in log.splitlines():
        if line.startswith("@@"):
            short, _, subject = line[2:].partition("\t")
            codes = _CODE_RE.findall(subject)
            for c in codes:
                out.setdefault(c, {"commits": [], "files": set()})["commits"].append((short, subject))
        elif line.strip():
            for c in codes:
                out[c]["files"].add(line.strip())
    _git_cache.clear()  # solo la última versión de cada repo cuenta; basta con una entrada
    _git_cache[key] = out
    return out


def _task_paths(task: dict[str, Any], git: dict[str, dict[str, Any]]) -> set[str]:
    paths = {_norm(f) for f in (task.get("files") or []) if isinstance(f, str)}
    for s in task.get("technical_scope") or []:
        if isinstance(s, dict) and s.get("path"):
            paths.add(_norm(s["path"]))
        elif isinstance(s, str):
            paths.add(_norm(s))
    paths |= {_norm(f) for f in git.get(task.get("code") or "", {}).get("files", set())}
    return {p for p in paths if p}


def _status_change(log: dict[str, Any]) -> tuple[str, str]:
    data = log.get("data") if isinstance(log.get("data"), dict) else {}
    return str(data.get("from") or ""), str(data.get("to") or "")


def _lines_for(task: dict[str, Any], logs: list[dict], tests: list[dict], qa: dict | None,
               git: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    code = task.get("code") or f"#{task['id']}"
    out: list[dict[str, Any]] = []

    def add(kind: str, text: str, at: str = "") -> None:
        out.append({"task": code, "kind": kind, "text": _short(text), "at": (at or "")[:10]})

    for lg in logs:
        k = lg.get("kind")
        msg = str(lg.get("message") or "")
        if k == "decision" and msg.strip().lower() not in _TRIVIAL_DECISIONS:
            add("decision", msg, lg.get("created_at"))
        elif k == "handoff":
            add("handoff", msg, lg.get("created_at"))
        elif k == "status":
            frm, to = _status_change(lg)
            if frm in _CLOSED and to in _OPEN:
                note = msg.split("—", 1)[1].strip() if "—" in msg else ""
                add("reopened", f"{frm} → {to}" + (f": {note}" if note else ""), lg.get("created_at"))
    for tr in tests:
        if tr.get("status") in ("failed", "error"):
            first = next((ln.strip() for ln in str(tr.get("output") or "").splitlines()
                          if re.search(r"(FAILED|Error|assert|✗|fail)", ln)), "")
            add("test_failed", f"{tr.get('suite') or 'tests'}: {tr.get('failed') or 0} fallos" + (f" — {first}" if first else ""),
                tr.get("created_at"))
    if qa and qa.get("verdict") == "BLOQUEADO":
        pend = qa.get("findings_pending") or []
        first = pend[0] if pend else {}
        detail = first.get("defect") or first.get("description") or first.get("text") if isinstance(first, dict) else str(first)
        add("qa_blocked", "QA bloqueado" + (f": {detail}" if detail else (f": {qa.get('summary')}" if qa.get("summary") else "")),
            qa.get("updated_at"))
    for short, subject in git.get(task.get("code") or "", {}).get("commits", [])[:3]:
        add("commit", f"{short} {subject}")
    return out


def _day(at: str) -> int:
    digits = re.sub(r"\D", "", at or "")[:8]
    return int(digits) if digits else 0


# Prioridad de lo que más ayuda a no repetir errores: fallos y reaperturas primero, luego decisiones
_KIND_ORDER = {"qa_blocked": 0, "test_failed": 1, "reopened": 2, "decision": 3, "handoff": 4, "commit": 5}


def _json_list(val: Any) -> list[Any]:
    if isinstance(val, list):
        return val
    if isinstance(val, str):
        try:
            parsed = json.loads(val)
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return []
    return []


def _collect_task_lines(conn, t: dict[str, Any], git: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Recopila y ordena las líneas de memoria de una tarea (incluyendo subtareas, tests y QA)."""
    ids = [t["id"], *[r["id"] for r in rows(conn.execute(
        "SELECT id FROM tasks WHERE parent_id=? AND deleted_at IS NULL", (t["id"],)).fetchall())]]
    marks = ",".join("?" * len(ids))
    logs = rows(conn.execute(
        f"SELECT kind, message, data, created_at FROM task_logs WHERE task_id IN ({marks})"
        " AND kind IN ('decision','handoff','status') ORDER BY created_at DESC, id DESC", tuple(ids)).fetchall())
    tests = rows(conn.execute(
        f"SELECT suite, status, failed, output, created_at FROM test_runs WHERE task_id IN ({marks})"
        " AND status IN ('failed','error') ORDER BY created_at DESC, id DESC LIMIT 4", tuple(ids)).fetchall())
    qa = next(iter(rows(conn.execute(
        "SELECT verdict, summary, findings_pending, updated_at FROM qa_reports WHERE task_id=?", (t["id"],)).fetchall())), None)
    lines = _lines_for(t, logs, tests, qa, git)
    lines.sort(key=lambda ln: (_KIND_ORDER.get(ln["kind"], 9), -_day(ln["at"])))
    return lines, qa


def record_task_lessons(
    conn,
    task_id: int,
    *,
    repo_path: str | None = None,
) -> dict[str, Any] | None:
    """S2S-104 · CA-01/CA-03: consolida y persiste las lecciones de una tarea al cerrar (`done`) o registrar QA."""
    t = row(conn.execute("SELECT * FROM tasks WHERE id=? AND deleted_at IS NULL", (task_id,)).fetchone())
    if not t:
        return None
    if t.get("parent_id"):
        parent = row(conn.execute("SELECT * FROM tasks WHERE id=? AND deleted_at IS NULL", (t["parent_id"],)).fetchone())
        if parent:
            t = parent
    if repo_path is None:
        proj = row(conn.execute("SELECT path FROM projects WHERE id=?", (t["project_id"],)).fetchone())
        repo_path = (proj or {}).get("path") or ""
    git = commits_by_task(repo_path)
    paths = sorted(_task_paths(t, git))
    if len(paths) > _BROAD_TASK_PATHS:
        paths = paths[:_BROAD_TASK_PATHS]
    lines, qa = _collect_task_lines(conn, t, git)
    lessons = lines[:12]

    parts: list[str] = []
    if t.get("description"):
        parts.append(_short(t["description"], 360))
    if qa and qa.get("summary"):
        parts.append(f"QA ({qa.get('verdict') or ''}): {_short(qa['summary'], 220)}")
    for ln in lessons[:6]:
        parts.append(f"[{ln['kind']}] {ln['text']}")
    summary = " · ".join(p for p in parts if p)
    ws = t.get("workspace_id") or "default"
    code = t.get("code") or f"#{t['id']}"
    ts = now()

    conn.execute(
        """INSERT INTO task_lessons(
             task_id, workspace_id, project_id, code, title, status, summary, lessons, modules, updated_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(task_id) DO UPDATE SET
             workspace_id=excluded.workspace_id,
             code=excluded.code,
             title=excluded.title,
             status=excluded.status,
             summary=excluded.summary,
             lessons=excluded.lessons,
             modules=excluded.modules,
             updated_at=excluded.updated_at""",
        (
            t["id"],
            ws,
            t["project_id"],
            code,
            t.get("title") or "",
            t.get("status") or "done",
            summary,
            json.dumps(lessons, ensure_ascii=False),
            json.dumps(paths, ensure_ascii=False),
            ts,
        ),
    )
    return {
        "task_id": t["id"],
        "workspace_id": ws,
        "project_id": t["project_id"],
        "code": code,
        "title": t.get("title") or "",
        "status": t.get("status") or "done",
        "summary": summary,
        "lessons": lessons,
        "modules": paths,
        "updated_at": ts,
    }


def _persisted_lessons_map(conn, project_id: str) -> dict[int, dict[str, Any]]:
    try:
        recs = rows(conn.execute(
            "SELECT task_id, code, title, status, summary, lessons, modules, updated_at"
            " FROM task_lessons WHERE project_id=?",
            (project_id,),
        ).fetchall())
    except Exception:
        return {}
    out: dict[int, dict[str, Any]] = {}
    for r in recs:
        r["lessons"] = _json_list(r.get("lessons"))
        r["modules"] = _json_list(r.get("modules"))
        out[int(r["task_id"])] = r
    return out


def module_history(
    conn,
    project_id: str,
    module_paths: list[str],
    *,
    repo_path: str | None = None,
    exclude_task_ids: set[int] | None = None,
    max_tasks: int = 4,
    max_lines: int = 8,
) -> list[dict[str, Any]]:
    """Líneas de memoria de las tareas anteriores que tocaron estos módulos (rutas relativas al proyecto).

    Devuelve como mucho `max_lines` líneas de las `max_tasks` tareas más recientes, cada una con `task`, `kind`
    (decision | handoff | reopened | test_failed | qa_blocked | commit), `text`, `at` y `modules`.
    Reutiliza las lecciones persistidas en `task_lessons` (S2S-104 · CA-03) cuando existen."""
    modules = sorted({_norm(m) for m in module_paths if _norm(m)})
    if not modules:
        return []
    exclude = exclude_task_ids or set()
    git = commits_by_task(repo_path)
    persisted = _persisted_lessons_map(conn, project_id)
    tasks = rows(conn.execute(
        "SELECT id, code, title, status, files, technical_scope, updated_at FROM tasks"
        " WHERE project_id=? AND deleted_at IS NULL AND parent_id IS NULL ORDER BY updated_at DESC",
        (project_id,),
    ).fetchall())
    related: list[tuple[dict[str, Any], list[str]]] = []
    for t in tasks:
        if t["id"] in exclude:
            continue
        saved = persisted.get(int(t["id"]))
        paths = _task_paths(t, git) | {_norm(m) for m in (saved.get("modules") if saved else []) if _norm(m)}
        if len(paths) > _BROAD_TASK_PATHS:
            continue  # refactor o renombrado que tocó medio repo: no dice nada concreto de este módulo
        hit = _touches(paths, modules)
        if hit:
            related.append((t, hit))
        if len(related) >= max_tasks:
            break
    out: list[dict[str, Any]] = []
    for t, hit in related:
        saved = persisted.get(int(t["id"]))
        if saved and t.get("status") == "done" and saved.get("lessons"):
            lines = [dict(ln) for ln in saved["lessons"] if isinstance(ln, dict)]
        else:
            lines, _ = _collect_task_lines(conn, t, git)
        for ln in lines:
            ln["modules"] = hit
        out.extend(lines[: max(2, max_lines // max(1, len(related)))])
    return out[:max_lines]


def task_summary(conn, ref: str, project_id: str | None = None) -> dict[str, Any] | None:
    """Tarea completa para `read_memory_node("task:<código o id>")`: ficha, alcance, decisiones y pruebas."""
    ref = ref.strip()
    q = "SELECT * FROM tasks WHERE deleted_at IS NULL AND " + ("id=?" if ref.isdigit() else "code=?")
    params: tuple[Any, ...] = (int(ref) if ref.isdigit() else ref,)
    if project_id:
        q += " AND project_id=?"
        params += (project_id,)
    t = next(iter(rows(conn.execute(q, params).fetchall())), None)
    if not t:
        return None
    logs = rows(conn.execute(
        "SELECT kind, agent, message, created_at FROM task_logs WHERE task_id=? AND kind IN ('decision','handoff','status','test')"
        " ORDER BY created_at, id", (t["id"],)).fetchall())
    content = [f"# {t.get('code') or '#' + str(t['id'])} · {t['title']}", "",
               f"Estado: {t['status']} · Tipo: {t.get('task_type')} · Agente: {t.get('agent') or '—'}", ""]
    if t.get("description"):
        content += [t["description"].strip(), ""]
    scope = [s.get("path") for s in t.get("technical_scope") or [] if isinstance(s, dict) and s.get("path")]
    if scope or t.get("files"):
        content += ["## Archivos", *[f"- {p}" for p in dict.fromkeys([*scope, *(t.get("files") or [])])], ""]
    if logs:
        content += ["## Historial", *[f"- {lg['created_at'][:16]} [{lg['kind']}] {lg.get('agent') or ''}: {lg['message']}" for lg in logs]]
    lessons: list[dict[str, Any]] = []
    try:
        saved = row(conn.execute("SELECT lessons FROM task_lessons WHERE task_id=?", (t["id"],)).fetchone())
        if saved:
            lessons = _json_list(saved.get("lessons"))
    except Exception:
        lessons = []
    if lessons:
        content += ["", "## Lecciones", *[f"- [{ln.get('kind', '')}] {ln.get('text', '')}" for ln in lessons if isinstance(ln, dict)]]
    return {
        "id": f"task:{t.get('code') or t['id']}",
        "node_kind": "task",
        "project_id": t["project_id"],
        "label": t["title"],
        "description": _short(t.get("description") or "", 300),
        "status": t["status"],
        "lessons": lessons,
        "content": "\n".join(content).strip() + "\n",
    }


def searchable_task_nodes(conn, workspace_id: str = "default") -> list[dict[str, Any]]:
    """S2S-104 · CA-02/CA-04: DTOs virtuales de tareas cerradas o con lecciones para `hybrid_search_graph`.

    No escribe en `graph_nodes`, por lo que nunca satura el lienzo visual del grafo."""
    out: list[dict[str, Any]] = []
    seen_ids: set[int] = set()
    try:
        saved = rows(conn.execute(
            """SELECT tl.task_id, tl.project_id, tl.code, tl.title, tl.status, tl.summary, tl.lessons, tl.modules
               FROM task_lessons tl
               JOIN tasks t ON t.id = tl.task_id
               WHERE tl.workspace_id=? AND t.deleted_at IS NULL AND t.parent_id IS NULL""",
            (workspace_id,),
        ).fetchall())
    except Exception:
        saved = []

    for r in saved:
        tid = int(r["task_id"])
        seen_ids.add(tid)
        code = r.get("code") or f"#{tid}"
        lessons = _json_list(r.get("lessons"))
        modules = _json_list(r.get("modules"))
        out.append({
            "id": f"task:{code}",
            "canonical_key": f"task:{code}",
            "type": "use_case",
            "node_kind": "task",
            "direction": "internal",
            "project_id": r.get("project_id") or "",
            "label": f"{code} · {r.get('title') or ''}".strip(" ·"),
            "description": r.get("summary") or "",
            "meta": {
                "task_id": tid,
                "status": r.get("status") or "done",
                "modules": modules,
                "lessons": [ln.get("text", "") for ln in lessons[:6] if isinstance(ln, dict)],
            },
        })

    # Respaldo para tareas ya cerradas (`done`) previas a la tabla `task_lessons`
    try:
        legacy = rows(conn.execute(
            """SELECT id, project_id, code, title, description, status, files
               FROM tasks
               WHERE workspace_id=? AND deleted_at IS NULL AND parent_id IS NULL AND status='done'""",
            (workspace_id,),
        ).fetchall())
    except Exception:
        legacy = []

    for t in legacy:
        tid = int(t["id"])
        if tid in seen_ids:
            continue
        code = t.get("code") or f"#{tid}"
        out.append({
            "id": f"task:{code}",
            "canonical_key": f"task:{code}",
            "type": "use_case",
            "node_kind": "task",
            "direction": "internal",
            "project_id": t.get("project_id") or "",
            "label": f"{code} · {t.get('title') or ''}".strip(" ·"),
            "description": _short(t.get("description") or "", 360),
            "meta": {
                "task_id": tid,
                "status": "done",
                "modules": _json_list(t.get("files"))[:10],
            },
        })
    return out
