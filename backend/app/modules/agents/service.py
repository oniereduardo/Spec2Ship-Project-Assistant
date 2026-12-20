"""Agentes (estado, tarea actual, relevos) y buzón de mensajes entre el usuario y los agentes."""
import json
import os
import time
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from app.core import settings
from .repository import session, now, row, rows
from app.core.events import publish
from app.modules.agents import profiles as agent_profiles
from app.modules.agents import roles as agent_roles
from app.modules.agents.assignment import ACTIVE_WINDOW_S

USER = "Usuario"
# Identidades internas de Spec2Ship, no agentes: el backend se presenta como «Spec2Ship Probe» al probar su propio
# servidor MCP (Integraciones → MCP → Probar) y firma como «Spec2Ship» sus avisos. Nunca se registran como agentes,
# no salen en Agentes ni reciben tareas (S2S-111).
PROBE_AGENT = "Spec2Ship Probe"
INTERNAL_AGENTS = frozenset({PROBE_AGENT, "Spec2Ship"})

def _delivery_files() -> dict[str, list[str]]:
    return agent_profiles.delivery_files_map()


DELIVERY_FILES = _delivery_files()


def configured() -> list[dict]:
    """Agentes configurados, normalizados (roles migrados y persistidos, `role` derivado)."""
    return agent_roles.migrate_agents_in_settings()


def known_names() -> list[str]:
    return [a["name"] for a in configured()]
_last_write: dict[str, float] = {}


def _canonical_agent_name(raw: str) -> str:
    """Resuelve alias cortos (ej. 'Kilo' -> 'Kilo CLI') al nombre configurado para evitar tarjetas duplicadas."""
    name = (raw or "").strip()[:60]
    if not name:
        return ""
    conf_names = known_names()
    low = name.lower()
    for c in conf_names:
        if c.lower() == low:
            return c
    # Coincidencia única por prefijo de palabra (ej. 'Kilo' <-> 'Kilo CLI', 'Freebuff' <-> 'Freebuff CLI')
    matches = [c for c in conf_names if c.lower().startswith(low + " ") or low.startswith(c.lower() + " ")]
    if len(matches) == 1:
        return matches[0]
    return name


def touch(agent: str, project_id: Optional[str] = None) -> None:
    """Registra la conexión de un agente (como mucho una escritura cada 10 s por agente)."""
    agent = _canonical_agent_name(agent)
    if not agent or agent == USER or agent in INTERNAL_AGENTS or time.monotonic() - _last_write.get(agent, 0) < 10:
        return
    _last_write[agent] = time.monotonic()
    with session() as conn:
        conn.execute(
            "INSERT INTO agents(name,last_seen,last_project,requests) VALUES(?,?,?,1) ON CONFLICT(name) DO UPDATE SET "
            "last_seen=excluded.last_seen, last_project=COALESCE(excluded.last_project, agents.last_project), requests=agents.requests+1",
            (agent, now(), project_id))


def _auto_delivery(name: str) -> bool:
    """True si el agente recibe los mensajes solo, sin ejecutar `orch inbox` (hook o plugin instalado)."""
    cfg = next((a for a in configured() if a["name"] == name), None)
    paths = [os.path.expanduser(p) for p in _delivery_files().get((cfg or {}).get("delivery", ""), [])]
    profile = agent_profiles.get_profile((cfg or {}).get("delivery", ""))
    for p in paths:
        try:
            with open(p, encoding="utf-8") as fh:
                txt = fh.read()
                if profile and profile.get("hook_strategy") == "copilot-json":
                    data = json.loads(txt)
                    hooks = data.get("hooks", {}) if isinstance(data, dict) else {}
                    entries = hooks.get("userPromptSubmitted", []) if isinstance(hooks, dict) else []
                    if isinstance(entries, list) and any(
                            isinstance(hook, dict)
                            and hook.get("type") == "command"
                            and isinstance(hook.get("command"), str)
                            and "inbox --hook=copilot" in hook["command"]
                            for hook in entries
                    ):
                        return True
                elif "inbox" in txt and "--hook" in txt:
                    return True
        except (OSError, json.JSONDecodeError):
            continue
    return False


def _age_s(iso: Optional[str]) -> Optional[int]:
    if not iso:
        return None
    return int((datetime.now(timezone.utc) - datetime.fromisoformat(iso)).total_seconds())


def _presence(age: Optional[int]) -> str:
    if age is None:
        return "never"
    if age < 120:
        return "online"
    if age < 1800:
        return "recent"
    return "idle"


# ---------------------------------------------------------------- agentes
def list_agents():
    from app.modules.agents import runner as _runner
    cfg = settings.load()
    disabled = set(cfg.get("disabled_agents", []))
    active_runs = _runner.active_runs_by_agent()
    runner_cfg = _runner.get_runner_config()
    runner_defaults = runner_cfg.get("defaults") or {}
    runner_perms = runner_cfg.get("permissions") or {}
    with session() as conn:
        seen: dict[str, dict] = {}
        for r in rows(conn.execute("SELECT * FROM agents")):
            canon = _canonical_agent_name(r["name"]) or r["name"]
            prev = seen.get(canon)
            if not prev:
                seen[canon] = {**r, "name": canon}
            else:
                if (r.get("last_seen") or "") > (prev.get("last_seen") or ""):
                    prev["last_seen"] = r["last_seen"]
                    if r.get("last_project"):
                        prev["last_project"] = r["last_project"]
                prev["requests"] = int(prev.get("requests") or 0) + int(r.get("requests") or 0)
        conf = {a["name"]: a for a in configured()}
        names = [n for n in dict.fromkeys(list(conf) + sorted(seen)) if n not in INTERNAL_AGENTS]
        last_handoff = row(conn.execute(
            "SELECT l.*, t.code task_code, t.title task_title FROM task_logs l LEFT JOIN tasks t ON t.id=l.task_id "
            "WHERE l.kind='handoff' ORDER BY l.created_at DESC, l.id DESC LIMIT 1").fetchone())
        holder = (last_handoff or {}).get("data", {}).get("to") if last_handoff else None
        out = []
        for name in names:
            s = seen.get(name)
            age = _age_s(s["last_seen"]) if s else None
            current = row(conn.execute(
                "SELECT id, code, title, status, project_id, updated_at FROM tasks WHERE agent=? AND parent_id IS NULL AND deleted_at IS NULL "
                "AND status IN ('in_progress','testing','planning') ORDER BY CASE status WHEN 'in_progress' THEN 0 "
                "WHEN 'testing' THEN 1 ELSE 2 END, updated_at DESC LIMIT 1", (name,)).fetchone())
            open_subs = conn.execute(
                "SELECT COUNT(*) FROM tasks WHERE agent=? AND parent_id IS NOT NULL AND deleted_at IS NULL AND status!='done'", (name,)).fetchone()[0]
            assigned = rows(conn.execute(
                "SELECT id, code, title, status, project_id FROM tasks WHERE agent=? AND parent_id IS NULL AND deleted_at IS NULL AND status!='done' "
                "ORDER BY updated_at DESC LIMIT 12", (name,)))
            # Relevos recibidos cuya tarea sigue asignada a este agente y sin tomar (no está en curso).
            pending = rows(conn.execute(
                """SELECT t.id, t.code, t.title, t.status, t.project_id, l.created_at, l.message
                   FROM tasks t JOIN task_logs l ON l.task_id=t.id AND l.kind='handoff'
                   WHERE t.agent=? AND t.deleted_at IS NULL AND t.status IN ('pending','planning','testing') AND l.id = (
                     SELECT MAX(id) FROM task_logs WHERE task_id=t.id AND kind='handoff')
                   ORDER BY l.created_at DESC LIMIT 10""", (name,)))
            unread = conn.execute(
                "SELECT COUNT(*) FROM messages WHERE read_at IS NULL AND (recipient=? OR recipient='*')", (name,)).fetchone()[0]
            # S2S-112: lo que el agente te ha escrito y no has leído (el contador del botón «Chat»)
            unread_for_user = conn.execute(
                "SELECT COUNT(*) FROM messages WHERE read_at IS NULL AND sender=? AND recipient=?", (name, USER)).fetchone()[0]
            recent = rows(conn.execute(
                "SELECT l.message, l.kind, l.level, l.created_at, l.project_id, t.code, t.id task_id FROM task_logs l "
                "LEFT JOIN tasks t ON t.id=l.task_id WHERE l.agent=? ORDER BY l.created_at DESC, l.id DESC LIMIT 6", (name,)))
            active_run = active_runs.get(name)
            runner_ready = bool((runner_defaults.get(name) or {}).get("available")) and any(
                bool((pmap or {}).get(name, {}).get("enabled"))
                for pmap in runner_perms.values()
                if isinstance(pmap, dict)
            )
            base_presence = _presence(age)
            eff_presence = "thinking" if active_run else ("online" if (base_presence == "online" or runner_ready) else base_presence)
            out.append({
                "name": name, "enabled": name not in disabled, "presence": eff_presence,
                "working": bool(active_run), "active_run": active_run, "runner_ready": runner_ready,
                "last_seen": s["last_seen"] if s else None,
                # S2S-108: estado para la asignación automática (activo · inactivo · deshabilitado)
                "state": "disabled" if name in disabled else ("active" if age is not None and age < ACTIVE_WINDOW_S else "inactive"),
                "last_seen_age_s": age, "last_project": s["last_project"] if s else None, "requests": s["requests"] if s else 0,
                "holder": holder == name, "current": current, "assigned": assigned, "open_subtasks": open_subs,
                "pending_handoffs": pending, "unread": unread, "unread_for_user": unread_for_user, "recent": recent, "auto_delivery": _auto_delivery(name), "instructions": _instructions(name),
                "configured": name in conf, "role": conf.get(name, {}).get("role", ""),
                "roles": conf.get(name, {}).get("roles", []),
                "role_legacy": conf.get(name, {}).get("role_legacy", ""),
                "color": conf.get(name, {}).get("color", ""), "delivery": conf.get(name, {}).get("delivery", "manual"),
            })
    return {"agents": out, "last_handoff": last_handoff, "role_catalog": agent_roles.list_roles()}


class AgentConfig(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    role: str = Field("", max_length=120)
    roles: list[str] = Field(default_factory=list)
    color: str = Field("#8B93A1", pattern=r"^#[0-9A-Fa-f]{6}$")
    delivery: str = "manual"

    @field_validator("delivery")
    @classmethod
    def check_delivery(cls, v: str) -> str:
        if v not in agent_profiles.valid_delivery_types():
            raise ValueError(f"Tipo de entrega no reconocido: {v}")
        return v

    @field_validator("roles")
    @classmethod
    def check_roles(cls, v: list[str]) -> list[str]:
        seen = set()
        for r in v:
            rid = str(r).strip().lower()
            if not agent_roles.get_role(rid):
                raise ValueError(f"Rol no válido: {r}")
            if rid in seen:
                raise ValueError(f"Rol duplicado: {r}")
            seen.add(rid)
        return [str(r).strip().lower() for r in v]


class AgentConfigPatch(BaseModel):
    role: Optional[str] = Field(None, max_length=120)
    roles: Optional[list[str]] = Field(None)
    color: Optional[str] = Field(None, pattern=r"^#[0-9A-Fa-f]{6}$")
    delivery: Optional[str] = None

    @field_validator("delivery")
    @classmethod
    def check_delivery(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in agent_profiles.valid_delivery_types():
            raise ValueError(f"Tipo de entrega no reconocido: {v}")
        return v

    @field_validator("roles")
    @classmethod
    def check_roles(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        if v is not None:
            seen = set()
            for r in v:
                rid = str(r).strip().lower()
                if not agent_roles.get_role(rid):
                    raise ValueError(f"Rol no válido: {r}")
                if rid in seen:
                    raise ValueError(f"Rol duplicado: {r}")
                seen.add(rid)
            return [str(r).strip().lower() for r in v]
        return None


class AgentProfileIn(BaseModel):
    id: str = Field(..., min_length=2, max_length=40)
    name: str = Field(..., min_length=1, max_length=60)
    role: str = Field("", max_length=120)
    color: str = Field("#8B93A1", pattern=r"^#[0-9A-Fa-f]{6}$")
    hook_file: Optional[str] = None
    hook_strategy: Literal["claude-json", "antigravity-json", "cursor-json", "copilot-json", "opencode-plugin", "shell-hook", "none"] = "shell-hook"
    hook_flag: str = "=plain"
    instructions_file: Optional[str] = None
    detect_files: list[str] = Field(default_factory=list)


def list_agent_profiles():
    return {
        "profiles": list(agent_profiles.all_profiles().values()),
        "strategies": list(agent_profiles.VALID_STRATEGIES),
    }


def create_agent_profile(body: AgentProfileIn):
    try:
        prof = agent_profiles.save_profile(body.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))
    publish("agent.updated", {"profile": prof["id"]})
    return prof


def delete_agent_profile(profile_id: str):
    try:
        removed = agent_profiles.delete_profile(profile_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not removed:
        raise HTTPException(404, f"Perfil «{profile_id}» no encontrado")
    publish("agent.updated", {"profile": profile_id, "removed": True})
    return {"removed": profile_id}


def get_agents_config():
    return {
        "agents": configured(),
        "role_catalog": agent_roles.list_roles(),
        "delivery_types": list(agent_profiles.valid_delivery_types()),
        "delivery_files": _delivery_files(),
        "profiles": list(agent_profiles.all_profiles().values()),
    }


def add_agent(body: AgentConfig):
    name = body.name.strip()
    if name.lower() == USER.lower():
        raise HTTPException(400, f"«{USER}» está reservado")
    if name in INTERNAL_AGENTS:
        raise HTTPException(400, f"«{name}» está reservado")
    agents = configured()
    if any(a["name"].lower() == name.lower() for a in agents):
        raise HTTPException(409, f"Ya existe el agente {name}")
    agents.append({**body.model_dump(), "name": name})
    agents = agent_roles.migrate_agents(agents)
    settings.update({"agents": agents})
    publish("agent.updated", {"agent": name, "configured": True})
    return {**agents[-1], "reassigned": _assign_for_roles(name, [], agents[-1].get("roles"))}


def edit_agent(name: str, body: AgentConfigPatch):
    agents = configured()
    a = next((x for x in agents if x["name"] == name), None)
    if not a:
        raise HTTPException(404, f"El agente {name} no está configurado")
    before = list(a.get("roles") or [])
    a.update(body.model_dump(exclude_none=True))
    agents = agent_roles.migrate_agents(agents)
    settings.update({"agents": agents})
    out = next(x for x in agents if x["name"] == name)
    return {**out, "reassigned": _assign_for_roles(name, before, out.get("roles"))}


def _assign_for_roles(name: str, before, after) -> list[dict]:
    """S2S-108: al cambiar los roles de un agente, las tareas sin empezar que ahora cubre pasan a él (y las que deja de
    cubrir, a otro agente con el rol)."""
    from app.modules.agents.assignment import assign_on_role_change
    moved = assign_on_role_change(name, before, after)
    return [{"id": t["id"], "code": t["code"], "agent": t["agent"]} for t in moved]


def remove_agent(name: str):
    agents = configured()
    if not any(x["name"] == name for x in agents):
        raise HTTPException(404, f"El agente {name} no está configurado")
    settings.update({"agents": [x for x in agents if x["name"] != name]})
    publish("agent.updated", {"agent": name, "configured": False})
    return {"removed": name, "note": "Su historial de tareas y mensajes se conserva."}


# ---------------------------------------------------------------- roles (nomenclador)
def list_agent_roles():
    """Catálogo completo de roles disponibles."""
    return {"roles": agent_roles.list_roles()}


def create_agent_role(body: agent_roles.RoleCreateIn):
    """Añade un rol personalizable al catálogo."""
    r = agent_roles.create_role(body)
    publish("agent.updated", {"role": r["id"], "created": True})
    return r


def edit_agent_role(role_id: str, body: agent_roles.RoleCreateIn):
    """Actualiza un rol personalizable."""
    r = agent_roles.update_role(role_id, body)
    publish("agent.updated", {"role": role_id})
    return r


def remove_agent_role(role_id: str):
    """Borra un rol personalizable (409 si está en uso)."""
    out = agent_roles.delete_role(role_id)
    publish("agent.updated", {"role": role_id, "removed": True})
    return out


def _instructions(name: str) -> str:
    from app.modules.agents import instructions
    cfg = next((a for a in configured() if a["name"] == name), None)
    return instructions.status((cfg or {}).get("delivery", ""), name)


def _agent_or_404(name: str) -> dict:
    a = next((x for x in configured() if x["name"] == name), None)
    if not a:
        raise HTTPException(404, f"El agente {name} no está configurado")
    return a


def preview_hook(name: str, action: Literal["install", "uninstall"] = "install"):
    """Vista previa del archivo que se modificaría para la entrega automática (no toca nada)."""
    from app.modules.agents import hooks
    a = _agent_or_404(name)
    try:
        return {"agent": name, "delivery": a["delivery"], **hooks.plan(a["delivery"], name, action == "install")}
    except ValueError as e:
        raise HTTPException(400, str(e))


class HookIn(BaseModel):
    action: Literal["install", "uninstall"] = "install"
    confirm: bool = False


def apply_hook(name: str, body: HookIn):
    from app.modules.agents import hooks
    if not body.confirm:
        raise HTTPException(400, "Modificar la configuración del agente exige confirmación explícita")
    a = _agent_or_404(name)
    try:
        out = hooks.apply(a["delivery"], name, body.action == "install")
    except ValueError as e:
        raise HTTPException(400, str(e))
    publish("agent.updated", {"agent": name, "hook": body.action})
    return {"agent": name, **out, "installed": _auto_delivery(name)}


def preview_instructions(name: str, action: Literal["install", "uninstall"] = "install"):
    """Vista previa del archivo global de instrucciones del agente con el bloque de Spec2Ship (no toca nada)."""
    from app.modules.agents import instructions
    a = _agent_or_404(name)
    try:
        return {"agent": name, "delivery": a.get("delivery"), **instructions.plan(a.get("delivery", ""), name, action == "install")}
    except ValueError as e:
        raise HTTPException(400, str(e))


class InstructionsIn(BaseModel):
    action: Literal["install", "uninstall"] = "install"
    confirm: bool = False
    force: bool = Field(False, description="añadir el bloque aunque el archivo ya tenga indicaciones escritas a mano")


def apply_instructions(name: str, body: InstructionsIn):
    from app.modules.agents import instructions
    if not body.confirm:
        raise HTTPException(400, "Modificar las instrucciones del agente exige confirmación explícita")
    a = _agent_or_404(name)
    try:
        out = instructions.apply(a.get("delivery", ""), name, body.action == "install", body.force)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except PermissionError as e:
        raise HTTPException(409, str(e))
    publish("agent.updated", {"agent": name, "instructions": body.action})
    return {"agent": name, **out}


class AgentPatch(BaseModel):
    enabled: bool


def patch_agent(name: str, body: AgentPatch):
    cfg = settings.load()
    disabled = set(cfg.get("disabled_agents", []))
    (disabled.discard if body.enabled else disabled.add)(name)
    settings.update({"disabled_agents": sorted(disabled)})
    publish("agent.updated", {"agent": name, "enabled": body.enabled})
    from app.modules.agents.assignment import reassign_from_disabled, reassign_on_enable
    if not body.enabled:  # S2S-108 · CA-07: sus tareas sin terminar pasan al agente disponible
        reassigned = reassign_from_disabled([name])
    else:  # Al habilitar un agente, recoge tareas retenidas en deshabilitados y las de su rol en agentes de respaldo
        by_id = {t["id"]: t for t in reassign_from_disabled()}
        for t in reassign_on_enable([name]):
            by_id[t["id"]] = t
        reassigned = list(by_id.values())
    moved = [{"id": t["id"], "code": t["code"], "agent": t["agent"]} for t in reassigned]
    return {"name": name, "enabled": body.enabled, "reassigned": moved}


# ---------------------------------------------------------------- mensajes
class MessageIn(BaseModel):
    body: str = Field(..., min_length=1, max_length=20000)
    sender: str = USER
    recipient: str = Field("*", description="agente concreto, '*' (cualquier agente) o 'Usuario'")
    task_id: Optional[int] = None
    project_id: Optional[str] = None
    reply_to: Optional[int] = None
    kind: Literal["comment", "changes", "approval", "question", "answer"] = "comment"


def create_message(conn, *, body: str, sender: str, recipient: str, task_id=None, project_id=None, reply_to=None, kind="comment") -> dict:
    # Al responder, la cita da contexto al destinatario (aunque sea un agente
    # distinto del que escribió el mensaje original). Si el cliente no indica
    # tarea/proyecto, se heredan del mensaje citado para que la respuesta
    # aparezca también en esa conversación.
    if reply_to is not None:
        parent = conn.execute("SELECT project_id, task_id, recipient FROM messages WHERE id=?", (reply_to,)).fetchone()
        if not parent:
            raise HTTPException(400, "El mensaje al que respondes no existe")
        if task_id is None and parent["task_id"] is not None:
            task_id = parent["task_id"]
        if project_id is None and parent["project_id"] is not None:
            project_id = parent["project_id"]
        # Si el mensaje original iba a cualquier agente ('*') y un agente concreto lo responde, queda asignado a ese agente
        if parent["recipient"] == "*" and sender != USER and sender not in INTERNAL_AGENTS:
            conn.execute(
                "UPDATE messages SET recipient=?, read_at=COALESCE(read_at, ?), read_by=COALESCE(read_by, ?) "
                "WHERE id=? AND recipient='*'",
                (sender, now(), sender, reply_to),
            )
    if task_id and not project_id:
        t = conn.execute("SELECT project_id FROM tasks WHERE id=? AND deleted_at IS NULL", (task_id,)).fetchone()
        if not t:
            raise HTTPException(404, f"Tarea {task_id} no existe")
        project_id = t[0]
    cur = conn.execute(
        "INSERT INTO messages(project_id,task_id,sender,recipient,kind,body,reply_to,created_at) VALUES(?,?,?,?,?,?,?,?)",
        (project_id, task_id, sender, recipient, kind, body, reply_to, now()))
    m = row(conn.execute("SELECT * FROM messages WHERE id=?", (cur.lastrowid,)).fetchone())
    if task_id:
        conn.execute("UPDATE tasks SET updated_at=? WHERE id=?", (now(), task_id))
    return m


def post_message(body: MessageIn):
    from app.modules.actions.handlers_service import notify_if_closed
    from app.modules.agents import runner as _runner
    with session() as conn:
        m = create_message(conn, **body.model_dump())
    publish("message.created", m)
    if m["recipient"] == USER and m["sender"] != USER:
        verb = "te pregunta" if m["kind"] == "question" else "te escribe"
        notify_if_closed("questions", f"{m['sender']} {verb}", m["body"])
    elif m["sender"] == USER and m["recipient"] not in (USER, "*"):
        run = _runner.maybe_wake_agent_for_message(m)
        if run:
            return {**m, "runner_run_id": run.get("id")}
    return m


class MessageEditIn(BaseModel):
    body: str = Field(..., min_length=1, max_length=20000)
    recipient: Optional[str] = Field(None, min_length=1)


def edit_message(message_id: int, body: MessageEditIn):
    """Edita un mensaje propio y, al reasignarlo, actualiza el agente de su tarea."""
    text = body.body.strip()
    if not text:
        raise HTTPException(400, "El mensaje no puede quedar vacío")
    updated_task = None
    with session() as conn:
        current = row(conn.execute("SELECT * FROM messages WHERE id=?", (message_id,)).fetchone())
        if not current:
            raise HTTPException(404, "Mensaje no existe")
        if current["sender"] != USER:
            raise HTTPException(403, "Solo puedes editar tus propios mensajes")
        recipient = current["recipient"] if body.recipient is None else body.recipient
        if recipient != current["recipient"]:
            conn.execute(
                "UPDATE messages SET body=?, recipient=?, read_at=NULL, read_by=NULL WHERE id=?",
                (text, recipient, message_id),
            )
        else:
            conn.execute("UPDATE messages SET body=? WHERE id=?", (text, message_id))
        if current["task_id"]:
            if recipient != current["recipient"]:
                task_agent = "" if recipient == "*" else recipient
                conn.execute(
                    "UPDATE tasks SET agent=?, updated_at=? WHERE id=?",
                    (task_agent, now(), current["task_id"]),
                )
                updated_task = row(conn.execute(
                    "SELECT * FROM tasks WHERE id=?", (current["task_id"],)
                ).fetchone())
            else:
                conn.execute("UPDATE tasks SET updated_at=? WHERE id=?", (now(), current["task_id"]))
        updated = row(conn.execute("SELECT * FROM messages WHERE id=?", (message_id,)).fetchone())
    publish("message.updated", updated)
    if updated_task:
        publish("task.updated", updated_task)
    return updated


def delete_message(message_id: int):
    """Elimina definitivamente un mensaje de la conversación."""
    with session() as conn:
        current = row(conn.execute("SELECT * FROM messages WHERE id=?", (message_id,)).fetchone())
        if not current:
            raise HTTPException(404, "Mensaje no existe")
        conn.execute("DELETE FROM messages WHERE id=?", (message_id,))
        if current["task_id"]:
            conn.execute("UPDATE tasks SET updated_at=? WHERE id=?", (now(), current["task_id"]))
    publish("message.deleted", {"id": message_id, "task_id": current["task_id"]})
    return {"deleted": message_id}


class MessageToTaskIn(BaseModel):
    mode: Literal["create", "reopen", "subtask"] = "create"
    project_id: Optional[str] = None
    title: str = Field("", max_length=240)
    description: str = Field("", max_length=20000)
    priority: Literal["low", "medium", "high", "critical"] = "medium"
    complexity: Literal["", "trivial", "low", "medium", "high", "critical"] = ""
    required_role: str = ""
    agent: str = ""
    target_task_id: Optional[int] = None
    notify_agent: bool = True


def convert_message_to_task(message_id: int, body: MessageToTaskIn):
    """S2S-103: convierte una orientación del chat en tarea nueva, reapertura o subtarea,
    vincula el mensaje a la tarea y entrega la orientación con task_id y contexto S2S-099 al agente."""
    from app.modules.tasks import service as tasks_service
    from app.modules.projects.service import get_project_or_404
    from app.modules.agents.assignment import auto_assign

    if body.required_role:
        tasks_service._check_role(body.required_role)

    delivery_msg = None
    event_kind = "task.created"
    with session() as conn:
        msg = row(conn.execute("SELECT * FROM messages WHERE id=?", (message_id,)).fetchone())
        if not msg:
            raise HTTPException(404, "Mensaje no existe")

        clean_body = (body.description or msg.get("body") or "").strip()
        default_title = (body.title or "").strip()
        if not default_title and body.mode in ("create", "subtask"):
            first_line = next((ln.strip() for ln in clean_body.splitlines() if ln.strip()), "")
            default_title = first_line[:120] or f"Orientación del chat #{message_id}"

        inferred_agent = (body.agent or "").strip()
        if not inferred_agent:
            if msg["recipient"] not in (USER, "*"):
                inferred_agent = msg["recipient"]
            elif msg["sender"] not in (USER, "*"):
                inferred_agent = msg["sender"]

        if body.mode == "create":
            pid = (body.project_id or msg.get("project_id") or "").strip()
            if not pid:
                raise HTTPException(400, "Debes indicar un proyecto para crear la tarea")
            get_project_or_404(conn, pid)
            task_data = {
                "project_id": pid,
                "parent_id": None,
                "code": "",
                "title": default_title,
                "description": clean_body,
                "status": "pending",
                "priority": body.priority,
                "complexity": body.complexity,
                "required_role": body.required_role,
                "agent": inferred_agent,
                "sprint": "",
                "estimated_hours": None,
                "tags": [],
                "files": [],
                "plan": "",
                "task_type": "feature",
                "prerequisites": "",
                "technical_scope": [],
                "acceptance_criteria": [],
                "out_of_scope": "",
                "validation_strategy": "",
            }
            task = tasks_service.insert_task(conn, task_data)
            tasks_service.add_log(
                conn,
                project_id=task["project_id"],
                task_id=task["id"],
                kind="status",
                agent=USER,
                message=f"Tarea creada desde orientación del chat (mensaje #{message_id})",
            )
            if not task.get("agent"):
                task = auto_assign(conn, task, actor=USER)
            event_kind = "task.created"

        elif body.mode == "reopen":
            if not body.target_task_id:
                raise HTTPException(400, "Debes indicar target_task_id para reabrir una tarea")
            target = tasks_service.get_task_or_404(conn, body.target_task_id)
            changes: dict = {}
            if target["status"] in ("done", "blocked", "testing"):
                changes["status"] = "in_progress" if (target.get("plan") or "").strip() else "pending"
            if body.agent and body.agent.strip() != target.get("agent"):
                changes["agent"] = body.agent.strip()
            if changes:
                task = tasks_service._patch(
                    conn,
                    target["id"],
                    changes,
                    note=f"Orientación del chat (mensaje #{message_id}): {clean_body[:200]}",
                    agent=USER,
                    force_reason="Reabierta desde orientación del chat",
                )
            else:
                tasks_service.add_log(
                    conn,
                    project_id=target["project_id"],
                    task_id=target["id"],
                    kind="note",
                    agent=USER,
                    message=f"Orientación vinculada desde el chat (mensaje #{message_id}): {clean_body[:240]}",
                )
                task = tasks_service.get_task_or_404(conn, target["id"])
            event_kind = "task.updated"

        else:  # subtask
            if not body.target_task_id:
                raise HTTPException(400, "Debes indicar target_task_id para añadir una subtarea")
            parent = tasks_service.get_task_or_404(conn, body.target_task_id)
            sub_data = {
                "project_id": parent["project_id"],
                "parent_id": parent["id"],
                "code": "",
                "title": default_title,
                "description": clean_body,
                "status": "pending",
                "priority": body.priority,
                "complexity": body.complexity,
                "required_role": body.required_role,
                "agent": inferred_agent or parent.get("agent") or "",
                "sprint": parent.get("sprint") or "",
                "estimated_hours": None,
                "tags": [],
                "files": [],
                "plan": "",
                "task_type": "feature",
                "prerequisites": "",
                "technical_scope": [],
                "acceptance_criteria": [],
                "out_of_scope": "",
                "validation_strategy": "",
            }
            task = tasks_service.insert_task(conn, sub_data)
            tasks_service.add_log(
                conn,
                project_id=parent["project_id"],
                task_id=parent["id"],
                kind="status",
                agent=USER,
                message=f"Subtarea «{task['title']}» añadida desde el chat (mensaje #{message_id})",
            )
            event_kind = "task.created"

        dest_agent = task.get("agent") or inferred_agent or "*"

        # CA-02: vincular el mensaje original a la tarea resultante
        if body.notify_agent and msg["sender"] == USER:
            # Re-entregar la orientación en el buzón del agente destino ahora con task_id
            conn.execute(
                "UPDATE messages SET task_id=?, project_id=?, recipient=?, read_at=NULL, read_by=NULL WHERE id=?",
                (task["id"], task["project_id"], dest_agent, message_id),
            )
        else:
            conn.execute(
                "UPDATE messages SET task_id=?, project_id=? WHERE id=?",
                (task["id"], task["project_id"], message_id),
            )

        updated_msg = row(conn.execute(
            "SELECT m.*, t.code task_code, t.title task_title FROM messages m "
            "LEFT JOIN tasks t ON t.id=m.task_id WHERE m.id=?",
            (message_id,),
        ).fetchone())

        # CA-03: si el mensaje original era una propuesta del agente, enviamos confirmación vinculada
        if body.notify_agent and msg["sender"] != USER:
            ref = task.get("code") or f"#{task['id']}"
            verb = {"create": "Tarea creada y confirmada", "reopen": "Tarea reabierta", "subtask": "Subtarea creada"}[body.mode]
            delivery_msg = create_message(
                conn,
                body=f"{verb} ({ref}): {task['title']}",
                sender=USER,
                recipient=dest_agent,
                task_id=task["id"],
                project_id=task["project_id"],
                reply_to=message_id,
                kind="approval",
            )

    # CA-02: entregar contexto Memory-First (S2S-099) al agente destino
    context = None
    if dest_agent and dest_agent not in (USER, "*"):
        try:
            from app.modules.memory_graph.task_context import deliver_task_context
            context = deliver_task_context(str(task["id"]), agent=dest_agent, via="inbox", since_version="last")
        except Exception:
            context = None

    publish(event_kind, task)
    publish("message.updated", updated_msg)
    if delivery_msg:
        publish("message.created", delivery_msg)

    out = {"mode": body.mode, "task": task, "message": updated_msg}
    if delivery_msg:
        out["delivery_message"] = delivery_msg
    if context:
        out["context"] = context
    return out


def inbox(agent: str = USER, unread: bool = True, project_id: Optional[str] = None, task_id: Optional[int] = None,
          limit: int = 50):
    """Mensajes para `agent` (incluye los dirigidos a cualquier agente si `agent` no es el usuario)."""
    where = ["(m.recipient=?" + (" OR m.recipient='*')" if agent != USER else ")")]
    args: list = [agent]
    if unread:
        where.append("m.read_at IS NULL")
    if project_id:
        where.append("(m.project_id=? OR m.project_id IS NULL)")
        args.append(project_id)
    if task_id:
        where.append("m.task_id=?")
        args.append(task_id)
    sql = ("SELECT m.*, rp.sender reply_sender, rp.body reply_body, rp.kind reply_kind, "
           "t.code task_code, t.title task_title FROM messages m "
           "LEFT JOIN messages rp ON rp.id=m.reply_to LEFT JOIN tasks t ON t.id=m.task_id WHERE "
           + " AND ".join(where) + " ORDER BY m.created_at DESC, m.id DESC LIMIT ?")
    with session() as conn:
        return rows(conn.execute(sql, (*args, limit)))


MAX_CONVERSATION = 500


def conversation(agent: str, limit: int = 50, include_tasks: bool = True):
    """Conversación entre el usuario y un agente: la general y, salvo include_tasks=false, también la de sus tareas
    (cada mensaje lleva task_code/task_title para identificarla)."""
    where = "(m.sender=? AND m.recipient=?) OR (m.sender=? AND m.recipient IN (?, '*'))"
    with session() as conn:
        # S2S-112: lo que el agente te escribió y no has leído siempre llega al chat (si quedara fuera de los últimos
        # `limit`, el contador del botón «Chat» nunca bajaría); hasta MAX_CONVERSATION mensajes.
        older = conn.execute(
            "SELECT COUNT(*) FROM messages m WHERE (" + where + ") AND m.created_at >= (SELECT MIN(created_at) FROM "
            "messages WHERE read_at IS NULL AND sender=? AND recipient=?" + ("" if include_tasks else " AND task_id IS NULL") + ")"
            + ("" if include_tasks else " AND m.task_id IS NULL"),
            (agent, USER, USER, agent, agent, USER)).fetchone()[0]
        limit = min(max(limit, older), MAX_CONVERSATION)
        return list(reversed(rows(conn.execute(
            "SELECT m.*, rp.sender reply_sender, rp.body reply_body, rp.kind reply_kind, "
            "t.code task_code, t.title task_title FROM messages m "
            "LEFT JOIN messages rp ON rp.id=m.reply_to LEFT JOIN tasks t ON t.id=m.task_id "
            f"WHERE ({where})" + ("" if include_tasks else " AND m.task_id IS NULL") +
            " ORDER BY m.created_at DESC, m.id DESC LIMIT ?", (agent, USER, USER, agent, limit)))))


class ReadIn(BaseModel):
    reader: str = USER
    ids: list[int] = []
    task_id: Optional[int] = None


def mark_read(body: ReadIn):
    claim_wildcard = body.reader != USER and body.reader not in INTERNAL_AGENTS
    with session() as conn:
        if body.ids:
            marks = ",".join("?" * len(body.ids))
            # Como en WhatsApp: leer un mensaje deja leídos los anteriores (de antes de ese instante) que ese mismo remitente
            # te envió (S2S-112).
            latest = conn.execute(f"SELECT sender, recipient, MAX(created_at) AS last_at FROM messages WHERE id IN ({marks}) "
                                  "GROUP BY sender, recipient", tuple(body.ids)).fetchall()
            ts = now()
            if claim_wildcard:
                n = conn.execute(
                    f"UPDATE messages SET read_at=?, read_by=?, recipient=CASE WHEN recipient='*' THEN ? ELSE recipient END "
                    f"WHERE read_at IS NULL AND id IN ({marks})",
                    (ts, body.reader, body.reader, *body.ids),
                ).rowcount
            else:
                n = conn.execute(f"UPDATE messages SET read_at=?, read_by=? WHERE read_at IS NULL AND id IN ({marks})",
                                 (ts, body.reader, *body.ids)).rowcount
            for r in latest:
                if r["recipient"] == body.reader:
                    n += conn.execute("UPDATE messages SET read_at=?, read_by=? WHERE read_at IS NULL AND sender=? "
                                      "AND recipient=? AND created_at<?",
                                      (ts, body.reader, r["sender"], r["recipient"], r["last_at"])).rowcount
        else:
            cond = "recipient=?" if body.reader == USER else "(recipient=? OR recipient='*')"
            extra = " AND task_id=?" if body.task_id else ""
            if claim_wildcard:
                n = conn.execute(
                    f"UPDATE messages SET read_at=?, read_by=?, recipient=CASE WHEN recipient='*' THEN ? ELSE recipient END "
                    f"WHERE read_at IS NULL AND {cond}{extra}",
                    (now(), body.reader, body.reader, body.reader, *([body.task_id] if body.task_id else [])),
                ).rowcount
            else:
                n = conn.execute(f"UPDATE messages SET read_at=?, read_by=? WHERE read_at IS NULL AND {cond}{extra}",
                                 (now(), body.reader, body.reader, *([body.task_id] if body.task_id else []))).rowcount
    if n:
        publish("message.read", {"reader": body.reader, "count": n})
    return {"marked": n}
