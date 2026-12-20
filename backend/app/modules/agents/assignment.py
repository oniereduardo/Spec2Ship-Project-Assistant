"""S2S-108: asignación automática de tareas por rol y estado del agente, y relevo de agentes deshabilitados.

Estados (GLOBAL_MULTI_AGENT_COORDINATION_STANDARD, core-rules/06):
- activo: habilitado y con actividad en los últimos `ACTIVE_WINDOW_S` segundos (cualquier llamada a Spec2Ship);
- inactivo: habilitado, sin actividad reciente;
- deshabilitado: en `disabled_agents` (Agentes → desactivar). Nunca recibe tareas.

Elección (`choose_agent`): (1) activo con el rol requerido y menos tareas abiertas; (2) si los del rol están inactivos,
el activo disponible (sin tarea en curso; si no hay, el de menos carga); (3) sin ninguno activo, el inactivo con el rol;
(4) si no, sin asignar.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

ACTIVE_WINDOW_S = 1800
DEFAULT_ROLE = "developer"
SENDER = "Spec2Ship"

_DOC = re.compile(r"(^|/)(docs?/|readme|changelog|contributing|license)|\.(md|mdx|rst|txt)$", re.I)
_OPS = re.compile(r"(^|/)(\.github/|\.gitlab-ci|dockerfile|docker-compose|helm/|k8s/|deploy|install|start\.|stop\.)"
                  r"|\.(ps1|sh|bat|ya?ml)$", re.I)
_TEST = re.compile(r"(^|/)(tests?/|__tests__/|e2e/|test_[^/]+$)|[._-](test|spec)\.[a-z]+$", re.I)
_TITLE = [
    ("docs", re.compile(r"\b(documentaci[oó]n|documentation|readme|changelog|gu[ií]a de usuario)\b", re.I)),
    ("devops", re.compile(r"\b(ci|cd|pipeline|despliegue|deploy\w*|instalador\w*|installer\w*|workflow de github)\b", re.I)),
    ("tester", re.compile(r"\b(qa|regresi[oó]n|pruebas e2e|plan de pruebas|test plan)\b", re.I)),
    ("researcher", re.compile(r"\b(investiga\w*|research|spike|decisi[oó]n de producto)\b", re.I)),
    ("designer", re.compile(r"\b(maqueta\w*|mockup|dise[nñ]o (de )?ui|ux)\b", re.I)),
]


def infer_role(task_type: Optional[str], title: str = "", paths: Iterable[str] = ()) -> str:
    """Rol que necesita una tarea cuando nadie lo indicó. Los archivos mandan: si todos son de un área (documentación,
    CI/instalación o pruebas), ese rol; si no hay archivos, el título; si no, `developer` (todos los tipos de tarea
    actuales —feature, modification, bugfix, refactor— son de implementación)."""
    paths = [p.strip().strip("`") for p in paths if p and p.strip()]
    if paths:
        for role, rx in (("docs", _DOC), ("devops", _OPS), ("tester", _TEST)):
            if all(rx.search(p) for p in paths):
                return role
        return DEFAULT_ROLE
    for role, rx in _TITLE:
        if rx.search(title or ""):
            return role
    return DEFAULT_ROLE


def task_role(t: dict) -> str:
    if t.get("required_role"):
        return t["required_role"]
    scope = [s.get("path", "") for s in (t.get("technical_scope") or []) if isinstance(s, dict)]
    return infer_role(t.get("task_type"), t.get("title") or "", [*(t.get("files") or []), *scope])


def _age_s(iso: Optional[str]) -> Optional[int]:
    if not iso:
        return None
    try:
        return int((datetime.now(timezone.utc) - datetime.fromisoformat(iso)).total_seconds())
    except ValueError:
        return None


def agent_states(conn) -> list[dict[str, Any]]:
    """Agentes configurados con su estado, roles y carga (tareas raíz abiertas; `busy` si tiene alguna en curso)."""
    from app.core import settings
    from app.modules.agents.service import INTERNAL_AGENTS, configured
    from app.modules.tasks.repository import rows

    disabled = set(settings.load().get("disabled_agents", []))
    seen = {r["name"]: r for r in rows(conn.execute("SELECT name, last_seen FROM agents"))}
    load = {r["agent"]: r for r in rows(conn.execute(
        "SELECT agent, COUNT(*) n, SUM(CASE WHEN status='in_progress' THEN 1 ELSE 0 END) busy FROM tasks "
        "WHERE agent!='' AND parent_id IS NULL AND deleted_at IS NULL AND status!='done' GROUP BY agent"))}
    out = []
    for a in configured():
        name = a["name"]
        if name in INTERNAL_AGENTS:  # S2S-111: identidades internas, nunca reciben tareas
            continue
        age = _age_s((seen.get(name) or {}).get("last_seen"))
        state = "disabled" if name in disabled else ("active" if age is not None and age < ACTIVE_WINDOW_S else "inactive")
        lr = load.get(name) or {}
        out.append({"name": name, "roles": list(a.get("roles") or []), "state": state, "age_s": age,
                    "load": int(lr.get("n") or 0), "busy": bool(lr.get("busy"))})
    return out


def agent_state(conn, name: str) -> str:
    return next((a["state"] for a in agent_states(conn) if a["name"] == name), "inactive")


def choose_agent(conn, role: str, exclude: Iterable[str] = (), *, allow_any_enabled: bool = False) -> tuple[Optional[str], str]:
    """Agente al que asignar una tarea que necesita `role`, y el motivo (para el log y el aviso)."""
    exclude = set(exclude)
    cands = [a for a in agent_states(conn) if a["state"] != "disabled" and a["name"] not in exclude]
    by_load = lambda a: (a["load"], a["busy"], a["age_s"] if a["age_s"] is not None else 10**9, a["name"])  # noqa: E731
    with_role = [a for a in cands if role in a["roles"]]
    active_role = [a for a in with_role if a["state"] == "active"]
    if active_role:
        a = min(active_role, key=by_load)
        return a["name"], f"agente activo con el rol {role} y menos carga ({a['load']} tareas abiertas)"
    active = [a for a in cands if a["state"] == "active"]
    if active:
        free = [a for a in active if not a["busy"]]
        a = min(free or active, key=by_load)
        why = "sin tarea en curso" if free else f"el de menos carga ({a['load']} tareas abiertas)"
        lead = (f"los agentes con el rol {role} están inactivos" if with_role else f"ningún agente tiene el rol {role}")
        return a["name"], f"{lead}; asignada al agente activo disponible ({why})"
    if with_role:
        a = min(with_role, key=by_load)
        return a["name"], f"no hay agentes activos; asignada al agente inactivo con el rol {role} (la verá en su siguiente turno)"
    if allow_any_enabled and cands:
        a = min(cands, key=by_load)
        return a["name"], f"ningún agente habilitado tiene el rol {role}; asignada al agente disponible ({a['load']} tareas abiertas)"
    if not cands:
        return None, "no hay ningún agente habilitado disponible"
    return None, f"no hay ningún agente habilitado activo ni con el rol {role}"


def auto_assign_enabled() -> bool:
    from app.core import settings
    return bool(settings.load().get("auto_assign", True))


def auto_assign(conn, t: dict, actor: str = "") -> dict:
    """Asigna `t` si no tiene agente (S2S-108 · CA-01 a CA-04). Deja log del motivo y avisa al agente por su buzón."""
    if t.get("agent") or t.get("parent_id") or t.get("status") == "done" or not auto_assign_enabled():
        return t
    from app.modules.tasks.service import add_log, get_task_or_404
    role = task_role(t)
    name, reason = choose_agent(conn, role)
    ref = t.get("code") or f"#{t['id']}"
    if not name:
        add_log(conn, project_id=t["project_id"], task_id=t["id"], kind="note", level="warn", agent=actor,
                message=f"Sin asignar: {reason}", data={"auto_assign": True, "role": role})
        return t
    conn.execute("UPDATE tasks SET agent=? WHERE id=?", (name, t["id"]))
    add_log(conn, project_id=t["project_id"], task_id=t["id"], kind="decision", agent=actor or SENDER,
            message=f"Asignada a {name}: {reason}", data={"auto_assign": True, "to": name, "role": role, "reason": reason})
    _notify(conn, name, t, f"Te he asignado {ref} · {t['title']} ({reason}). Cuando te toque según `orch next`, "
                           f"revisa su plan y, si está aprobado, empiézala con `orch claim {ref}`.")
    return get_task_or_404(conn, t["id"])


def _notify(conn, name: str, t: dict, body: str) -> None:
    from app.modules.agents.service import create_message
    create_message(conn, body=body, sender=SENDER, recipient=name, task_id=t["id"], project_id=t["project_id"])


def reassign_from_disabled(names: Optional[Iterable[str]] = None, actor: str = "") -> list[dict]:
    """Reasigna las tareas sin terminar de los agentes deshabilitados (S2S-108 · CA-07). Con `names`, solo las de esos.
    El plan, la aprobación, las subtareas y las reservas de archivos pasan con la tarea. Devuelve las reasignadas."""
    from app.core import settings
    from app.core.events import publish
    from app.modules.tasks.repository import rows, session
    from app.modules.tasks.service import add_log, get_task_or_404

    disabled = set(settings.load().get("disabled_agents", []))
    targets = disabled & set(names) if names is not None else disabled
    if not targets:
        return []
    moved: list[dict] = []
    with session() as conn:
        marks = ",".join("?" * len(targets))
        found = rows(conn.execute(
            f"SELECT * FROM tasks WHERE agent IN ({marks}) AND parent_id IS NULL AND deleted_at IS NULL AND status!='done' "
            "ORDER BY id", tuple(sorted(targets))))
        for t in found:
            old, role = t["agent"], task_role(t)
            ref = t.get("code") or f"#{t['id']}"
            name, reason = choose_agent(conn, role, exclude=disabled, allow_any_enabled=True)
            if not name:
                add_log(conn, project_id=t["project_id"], task_id=t["id"], kind="note", level="warn", agent=actor or SENDER,
                        message=f"{old} está deshabilitado y la tarea no se pudo reasignar: {reason}")
                continue
            conn.execute("UPDATE tasks SET agent=? WHERE id=?", (name, t["id"]))
            conn.execute("UPDATE tasks SET agent=? WHERE parent_id=? AND agent=? AND status!='done' AND deleted_at IS NULL",
                         (name, t["id"], old))
            add_log(conn, project_id=t["project_id"], task_id=t["id"], kind="handoff", agent=actor or SENDER,
                    message=f"{old} → {name}: {old} está deshabilitado; {reason}",
                    data={"from": old, "to": name, "reason": "agente deshabilitado", "auto_assign": True,
                          "files": t.get("files") or []})
            pending = conn.execute("SELECT COUNT(*) FROM tasks WHERE parent_id=? AND status!='done' AND deleted_at IS NULL",
                                   (t["id"],)).fetchone()[0]
            state = f"en estado {t['status']}" + (f", {pending} subtareas abiertas" if pending else "")
            _notify(conn, name, t, f"Heredas {ref} · {t['title']} de {old}, que está deshabilitado ({state}). Revisa su "
                                   "estado y su log: si está incompleta es tuya. Decide qué terminar primero con "
                                   "`orch next` (prioridad, complejidad y dependencias). Sus archivos siguen reservados "
                                   "para esta tarea.")
            moved.append(get_task_or_404(conn, t["id"]))
    for t in moved:
        publish("task.updated", t)
    return moved


NOT_STARTED = ("pending", "planning")  # tareas que todavía no ha empezado nadie


def _auto_assigned(conn, t: dict) -> bool:
    """¿El agente actual de `t` lo puso la asignación automática? Una asignación hecha a mano (panel o `--agent`) no se
    toca: solo cuenta como automática si el último log de asignación automática nombra al agente que la tiene ahora."""
    import json
    for (data,) in conn.execute("SELECT data FROM task_logs WHERE task_id=? ORDER BY id DESC", (t["id"],)).fetchall():
        d = data if isinstance(data, dict) else (json.loads(data) if data else {})
        if isinstance(d, dict) and d.get("auto_assign") and d.get("to"):
            return d["to"] == t.get("agent")
    return False


def assign_on_role_change(name: str, old_roles: Iterable[str], new_roles: Iterable[str], actor: str = "") -> list[dict]:
    """Al cambiar los roles de un agente (o al añadirlo), las tareas sin empezar que sus roles cubren pasan a él.

    - Gana un rol: recibe las tareas sin empezar con ese rol que están sin asignar o que la asignación automática dio a
      un agente que no tiene el rol (porque no había nadie con él) o que está deshabilitado.
    - Pierde un rol: sus tareas sin empezar con ese rol, si se las dio la asignación automática, pasan a otro agente
      que sí lo tenga (si no hay ninguno, se quedan con él).
    Las tareas en curso, terminadas o asignadas a mano no se mueven. Devuelve las tareas que cambiaron de agente."""
    from app.core import settings
    from app.core.events import publish
    from app.modules.tasks.repository import rows, session
    from app.modules.tasks.service import add_log, get_task_or_404

    old, new = set(old_roles or []), set(new_roles or [])
    gained, lost = new - old, old - new
    disabled = set(settings.load().get("disabled_agents", []))
    if not auto_assign_enabled() or (not gained and not lost) or name in disabled:
        return []
    moved: list[dict] = []
    with session() as conn:
        roles_of = {a["name"]: (set(a["roles"]), a["state"]) for a in agent_states(conn)}
        if name not in roles_of:
            return []
        open_tasks = rows(conn.execute(
            f"SELECT * FROM tasks WHERE parent_id IS NULL AND deleted_at IS NULL AND status IN ({','.join('?' * len(NOT_STARTED))}) "
            "ORDER BY id", NOT_STARTED))
        for t in open_tasks:
            role, holder = task_role(t), t.get("agent") or ""
            if role in gained and holder != name:
                h_roles, h_state = roles_of.get(holder, (set(), "disabled"))
                if holder and not (h_state == "disabled" or (role not in h_roles and _auto_assigned(conn, t))):
                    continue
                to = name
                reason = f"{name} ahora tiene el rol {role}" + (f" (lo tenía {holder}, que no lo tiene)" if holder else "")
            elif role in lost and holder == name and _auto_assigned(conn, t):
                to, why = choose_agent(conn, role, exclude={name})
                if not to or role not in roles_of.get(to, (set(), ""))[0]:
                    continue  # nadie más tiene el rol: se queda con él
                reason = f"{name} ya no tiene el rol {role}; {why}"
            else:
                continue
            conn.execute("UPDATE tasks SET agent=? WHERE id=?", (to, t["id"]))
            conn.execute("UPDATE tasks SET agent=? WHERE parent_id=? AND agent=? AND status!='done' AND deleted_at IS NULL",
                         (to, t["id"], holder))
            add_log(conn, project_id=t["project_id"], task_id=t["id"], kind="decision", agent=actor or SENDER,
                    message=f"Asignada a {to}: {reason}",
                    data={"auto_assign": True, "from": holder, "to": to, "role": role, "reason": reason})
            ref = t.get("code") or f"#{t['id']}"
            _notify(conn, to, t, f"Te he asignado {ref} · {t['title']} ({reason}). Cuando te toque según `orch next`, "
                                 f"revisa su plan y, si está aprobado, empiézala con `orch claim {ref}`.")
            moved.append(get_task_or_404(conn, t["id"]))
    for t in moved:
        publish("task.updated", t)
    return moved


def reassign_on_enable(names: Iterable[str], actor: str = "") -> list[dict]:
    """Al habilitar uno o más agentes, las tareas abiertas cuyo rol cubren y que estaban sin asignar o asignadas
    automáticamente a un agente que no tiene ese rol (por respaldo) pasan al agente recién habilitado."""
    from app.core import settings
    from app.core.events import publish
    from app.modules.tasks.repository import rows, session
    from app.modules.tasks.service import add_log, get_task_or_404

    disabled = set(settings.load().get("disabled_agents", []))
    enabled_now = [n for n in names if n and n not in disabled]
    if not enabled_now:
        return []
    moved: list[dict] = []
    with session() as conn:
        states = {a["name"]: a for a in agent_states(conn)}
        candidates = [states[n] for n in enabled_now if n in states]
        if not candidates:
            return []
        open_tasks = rows(conn.execute(
            "SELECT * FROM tasks WHERE parent_id IS NULL AND deleted_at IS NULL AND status!='done' ORDER BY id"
        ))
        for t in open_tasks:
            role, holder = task_role(t), t.get("agent") or ""
            matching = [a for a in candidates if role in a["roles"]]
            if not matching or holder in {a["name"] for a in matching}:
                continue
            h_info = states.get(holder)
            h_roles = set(h_info["roles"]) if h_info else set()
            h_state = h_info["state"] if h_info else "disabled"
            if holder and not (h_state == "disabled" or (role not in h_roles and _auto_assigned(conn, t))):
                continue
            target = min(matching, key=lambda a: (a["load"], a["busy"], a["name"]))
            to = target["name"]
            target["load"] += 1
            reason = (
                f"{to} habilitado con el rol {role}"
                + (f" (la tenía {holder} como respaldo sin ese rol)" if holder and h_state != "disabled" else "")
            )
            conn.execute("UPDATE tasks SET agent=? WHERE id=?", (to, t["id"]))
            if holder:
                conn.execute(
                    "UPDATE tasks SET agent=? WHERE parent_id=? AND agent=? AND status!='done' AND deleted_at IS NULL",
                    (to, t["id"], holder),
                )
            add_log(
                conn, project_id=t["project_id"], task_id=t["id"], kind="handoff", agent=actor or SENDER,
                message=f"{holder or 'Sin asignar'} → {to}: {reason}",
                data={"auto_assign": True, "from": holder, "to": to, "role": role,
                      "reason": "agente habilitado", "files": t.get("files") or []},
            )
            ref = t.get("code") or f"#{t['id']}"
            _notify(
                conn, to, t,
                f"Te he asignado {ref} · {t['title']} ({reason}). Revisa su estado y decide el orden con `orch next`.",
            )
            moved.append(get_task_or_404(conn, t["id"]))
    for t in moved:
        publish("task.updated", t)
    return moved
