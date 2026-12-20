"""Contexto por tarea (S2S-088 · CA-03, CA-04 y CA-06): lo justo para hacer una tarea concreta.

- Parte de los módulos que toca la tarea (alcance técnico, archivos de la tarea y de sus subtareas); si no tiene,
  de los nodos del proyecto que mejor encajan con su título y descripción.
- Ordena por relevancia para la tarea (búsqueda híbrida con su texto) y cabe en `max_tokens` (1.500 por defecto).
- Añade la memoria de las tareas anteriores que tocaron esos módulos (`task_memory`).
- Devuelve `version`: si el agente la envía en `since_version` y nada cambió, recibe solo «sin cambios».
- S2S-099: cada entrega a un agente queda en el log de la tarea (`kind=context`, con versión, tokens y vía) cuando su
  versión cambia; `since_version="last"` compara con la última versión entregada a ese agente. Así Spec2Ship puede
  entregar el contexto solo (buzón, claim, paso a in_progress, commit) y comprobar si un agente lo recibió.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import HTTPException

from app.core.context import current_workspace_id
from app.core import events
from app.db import rows

from . import repository
from .context_builder import ContextRequest, build_context_from_db, count_tokens
from .task_memory import _norm, _touches, module_history

DEFAULT_TASK_MAX_TOKENS = 1500
_QUERY_DESC_CHARS = 400
_FALLBACK_SEEDS = 4
_MIN_GRAPH_BUDGET = 400


def _load_task(conn, task: str, project_id: str | None) -> dict[str, Any]:
    ref = str(task).strip().lstrip("#")
    if not ref:
        raise HTTPException(400, "Indica la tarea (código o id)")
    q = "SELECT * FROM tasks WHERE deleted_at IS NULL AND " + ("id=?" if ref.isdigit() else "code=?")
    params: tuple[Any, ...] = (int(ref) if ref.isdigit() else ref,)
    if project_id:
        q += " AND project_id=?"
        params += (project_id,)
    found = rows(conn.execute(q + " ORDER BY id DESC", params).fetchall())
    if not found:
        raise HTTPException(404, f"Tarea '{ref}' no encontrada")
    t = found[0]
    # Una subtarea se trabaja con el contexto de su tarea principal (mismo alcance), pero se informa la subtarea
    if t.get("parent_id"):
        parent = rows(conn.execute("SELECT * FROM tasks WHERE id=?", (t["parent_id"],)).fetchall())
        if parent:
            return {**parent[0], "_subtask": t}
    return t


def _task_paths(conn, t: dict[str, Any]) -> tuple[set[str], set[int]]:
    ids = {t["id"]}
    paths = {_norm(f) for f in t.get("files") or [] if isinstance(f, str)}
    for s in t.get("technical_scope") or []:
        if isinstance(s, dict) and s.get("path"):
            paths.add(_norm(s["path"]))
    for sub in rows(conn.execute("SELECT id, files FROM tasks WHERE parent_id=? AND deleted_at IS NULL", (t["id"],)).fetchall()):
        ids.add(sub["id"])
        paths |= {_norm(f) for f in sub.get("files") or [] if isinstance(f, str)}
    return {p for p in paths if p}, ids


_GENERIC_STEMS = {"index", "main", "app", "router", "routers", "service", "services", "schemas", "models", "utils",
                  "views", "pages", "components", "src", "backend", "frontend", "tests", "test", "api", "__init__"}


def _by_name(paths: set[str], by_path: dict[str, dict[str, Any]]) -> list[str]:
    """Rutas antiguas que ya no existen (backend/app/routers/tasks.py, frontend/src/views/Actions.jsx): el módulo cuyo
    nombre coincide con el del archivo o su carpeta (tasks, actions). Ignora nombres genéricos (router, index…)."""
    names: dict[str, list[str]] = {}
    for mp in by_path:
        names.setdefault(mp.rsplit("/", 1)[-1].lower().replace("-", "_"), []).append(mp)
    hit: list[str] = []
    for p in sorted(paths):
        parts = p.split("/")
        stem = parts[-1].split(".")[0].lower().replace("-", "_")
        for cand in (stem, *(x.lower().replace("-", "_") for x in reversed(parts[:-1]))):
            if cand in _GENERIC_STEMS:
                continue
            if cand in names:
                hit.extend(m for m in names[cand] if m not in hit)
                break
    return hit


def _task_query(t: dict[str, Any]) -> str:
    scope = " ".join(str(s.get("responsibility") or "") for s in t.get("technical_scope") or [] if isinstance(s, dict))
    sub = t.get("_subtask") or {}
    parts = [sub.get("title") or "", t.get("title") or "", scope, (t.get("description") or "")[:_QUERY_DESC_CHARS]]
    return " ".join(p for p in parts if p).strip()


def _version(payload: dict[str, Any]) -> str:
    stable = {k: v for k, v in payload.items() if k not in ("estimated_tokens", "version")}
    return hashlib.sha1(json.dumps(stable, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


VIAS = {"consulta", "buzon", "claim", "in_progress", "commit"}


def get_task_context(
    task: str,
    project_id: str | None = None,
    role: str | None = None,
    max_tokens: int = DEFAULT_TASK_MAX_TOKENS,
    known_rules: str | None = "*",
    since_version: str | None = None,
    detail: str = "compact",
    via: str = "consulta",
) -> dict[str, Any]:
    """Contexto de la memoria para una tarea concreta (código como S2S-088 o id).

    - `known_rules`: por defecto `*` (las reglas obligatorias ya están en las instrucciones del agente: llegan como
      referencia); vacío para recibir su extracto.
    - `since_version`: la `version` de una respuesta anterior; si nada cambió, la respuesta es solo
      `{"unchanged": true, "version": …}`. Con `last`, la última versión entregada a este agente (S2S-099).
    - `via`: cómo llega al agente (consulta, buzon, claim, in_progress, commit); queda en el log de la tarea.
    """
    return deliver_task_context(task, agent=events.calling_agent(), via=via, project_id=project_id, role=role,
                                max_tokens=max_tokens, known_rules=known_rules, since_version=since_version,
                                detail=detail)


def _last_delivery(conn, task_id: int, agent: str) -> dict[str, Any] | None:
    """Última entrega del contexto de la tarea a `agent` (log `kind=context`), o None."""
    found = rows(conn.execute(
        "SELECT data, created_at FROM task_logs WHERE task_id=? AND kind='context' AND agent=? ORDER BY id DESC LIMIT 1",
        (task_id, agent)).fetchall())
    if not found:
        return None
    data = found[0].get("data") or {}
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            data = {}
    return {**data, "at": found[0].get("created_at")}


def task_context_delivered(task: str, agent: str, project_id: str | None = None) -> dict[str, Any]:
    """¿Recibió `agent` alguna vez el contexto de esta tarea? (lo consulta el hook commit-msg, S2S-099 · CA-06).
    Una subtarea cuenta como su tarea principal, que es la que tiene el contexto."""
    with repository.session() as conn:
        t = _load_task(conn, task, project_id)
        last = _last_delivery(conn, t["id"], agent) if agent else None
    return {"task": t.get("code") or f"#{t['id']}", "agent": agent, "delivered": bool(last),
            "version": (last or {}).get("version"), "at": (last or {}).get("at")}


def deliver_task_context(
    task: str,
    *,
    agent: str = "",
    via: str = "consulta",
    project_id: str | None = None,
    role: str | None = None,
    max_tokens: int = DEFAULT_TASK_MAX_TOKENS,
    known_rules: str | None = "*",
    since_version: str | None = None,
    detail: str = "compact",
) -> dict[str, Any]:
    """Construye el contexto de la tarea y, si va para un agente, registra la entrega y anima la Red Neuronal."""
    via = via if via in VIAS else "consulta"
    ws = current_workspace_id()
    with repository.session() as conn:
        t = _load_task(conn, task, project_id)
        pid = t["project_id"]
        paths, task_ids = _task_paths(conn, t)
        proj = next(iter(rows(conn.execute("SELECT path FROM projects WHERE id=?", (pid,)).fetchall())), {})
        modules = rows(conn.execute(
            "SELECT id, label, meta FROM graph_nodes WHERE workspace_id=? AND project_id=? AND type='use_case'"
            " AND node_kind='use_case'", (ws, pid)).fetchall())
        by_path = {_norm((m.get("meta") or {}).get("path") or ""): m for m in modules}
        by_path.pop("", None)
        hit = _touches(paths, sorted(by_path)) if paths else []
        if paths and not hit:
            hit = _by_name(paths, by_path)
        # Los módulos más específicos (rutas más largas) primero; un alcance amplio (backend/**) no arrastra todos
        hit = sorted(hit, key=lambda p: -len(p.split("/")))[:6]
        memory = module_history(conn, pid, hit, repo_path=proj.get("path"), exclude_task_ids=task_ids, max_lines=6)

    query = _task_query(t)
    seeds = [by_path[p]["id"] for p in hit]
    if not seeds and query:
        from .hybrid_search import hybrid_search_nodes

        with repository.session() as conn:
            nodes = rows(conn.execute(
                "SELECT id, project_id, label, description, node_kind, canonical_key, tags, meta FROM graph_nodes"
                " WHERE workspace_id=? AND project_id=? AND node_kind IN ('use_case','contract','event')", (ws, pid)).fetchall())
        hs = hybrid_search_nodes(nodes, [], query, project_id=pid, role=role, limit=_FALLBACK_SEEDS)
        seeds = [it["id"] for it in hs.get("items", [])]

    sub = t.get("_subtask")
    header: dict[str, Any] = {"code": t.get("code") or f"#{t['id']}", "title": t["title"], "status": t["status"]}
    if sub:
        header["subtask"] = sub["title"]
    if hit:
        header["modules"] = hit
    elif paths:
        header["files"] = sorted(paths)[:8]

    # S2S-102 · CA-02: resumen corto de la issue/MR vinculada dentro del presupuesto de tokens
    linked_issues = _linked_issues_summary(t["id"], pid, agent)

    fixed_payload: dict[str, Any] = {"task": header, "memory": memory, "version": "x" * 12}
    if linked_issues:
        fixed_payload["linked_issues"] = linked_issues
    fixed = count_tokens(fixed_payload) + 4
    req = ContextRequest(
        project_id=pid,
        workspace_id=ws,
        role=role,
        query=query or None,
        max_depth=2,
        max_nodes=24,
        max_tokens=max(_MIN_GRAPH_BUDGET, int(max_tokens) - fixed),
        known_rules=[r.strip() for r in (known_rules or "").split(",") if r.strip()],
        seed_ids=seeds,
    )
    res = build_context_from_db(req)
    data = res.model_dump(mode="json", context={"full": detail == "full", "project_id": pid})
    data.pop("workspace_id", None)
    data.pop("methodology", None)  # el agente ya sigue el protocolo; basta methodology_key
    out: dict[str, Any] = {"task": header, **data, "memory": memory}
    if linked_issues:
        out["linked_issues"] = linked_issues
    out["version"] = _version(out)
    out["estimated_tokens"] = count_tokens(out)
    out["estimated_tokens"] = count_tokens(out)  # segunda pasada: el número de tokens también ocupa

    if not agent:
        # S2S-089: el panel (vista previa del contexto) no es un agente: ni log ni tráfico en la Red Neuronal
        return {"task": header["code"], "unchanged": True, "version": out["version"]} \
            if since_version and since_version == out["version"] else out

    # Solo hay tráfico si un agente usa esas conexiones (S2S-089); aquí con el agente explícito, porque claim o un
    # cambio de estado pueden entregar el contexto a un agente distinto del que hace la petición.
    events.publish("graph.activity", {
        "action": "task_context",
        "via": via,
        "project_id": pid,
        "node_ids": [f"project:{pid}", *seeds[:6], *[it["node"]["id"] for it in data.get("items", [])[:8]]],
        "agent": agent,
    })
    from app.modules.tasks.service import add_log

    with repository.session() as conn:
        last = _last_delivery(conn, t["id"], agent)
        if since_version == "last":
            since_version = (last or {}).get("version")
        if (last or {}).get("version") != out["version"]:
            add_log(conn, project_id=pid, task_id=t["id"], kind="context", agent=agent, source="memory",
                    message=f"Contexto de la memoria entregado a {agent} ({_VIA_LABEL[via]}) · versión {out['version']}"
                            f" · ~{out['estimated_tokens']} tokens",
                    data={"agent": agent, "version": out["version"], "tokens": out["estimated_tokens"], "via": via})
    if since_version and since_version == out["version"]:
        return {"task": header["code"], "unchanged": True, "version": out["version"]}
    return out


def _linked_issues_summary(task_id: int, project_id: str, agent: str) -> list[dict[str, Any]]:
    """S2S-102 · CA-02: resumen corto de la(s) issue(s) vinculadas (título, estado, últimos comentarios) en presupuesto."""
    from app.modules.integrations import connector_access, outbound, providers as _providers

    links = outbound.list_links(task_id)
    if not links:
        return []
    out: list[dict[str, Any]] = []
    for lk in links[:2]:
        prov = lk["provider"]
        ok, _ = connector_access.is_connector_allowed(project_id, prov, agent)
        if not ok:
            continue
        item: dict[str, Any] = {
            "provider": prov,
            "external_id": lk["external_id"],
            "title": (lk.get("title") or lk["external_id"])[:140],
            "status": lk.get("external_status") or "",
        }
        if lk.get("url"):
            item["url"] = lk["url"]
        try:
            live = _providers.read_issue(prov, lk["external_id"])
            if live.get("title"):
                item["title"] = str(live["title"])[:140]
            if live.get("status"):
                item["status"] = str(live["status"])[:60]
            comments = live.get("comments") or []
            if comments:
                item["recent_comments"] = [
                    f"{c.get('author') or 'user'}: {str(c.get('body') or '')[:120]}"
                    for c in comments[-2:]
                ]
        except Exception:  # noqa: BLE001 — sin conexión o sin credenciales: usar metadatos locales del vínculo
            pass
        out.append(item)
    return out


_VIA_LABEL = {"consulta": "lo pidió", "buzon": "con un mensaje del buzón", "claim": "al tomar la tarea",
              "in_progress": "al pasarla a en curso", "commit": "en un commit sin contexto"}
