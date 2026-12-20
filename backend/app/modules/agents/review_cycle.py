"""#1177 Fase 3: Máquina de estados de revisión cruzada entre agentes (tope duro de 3 iteraciones).

Estados:
  WORKING -> READY_FOR_REVIEW -> IN_REVIEW -> APPROVED | CHANGES_REQUESTED | ESCALATED
  CHANGES_REQUESTED -> WORKING (hasta 3 iteraciones; a la 4.ª solicitud de cambios pasa a ESCALATED)

Se enruta mediante el `inbox` existente (`messages`), sincroniza `tasks.review_state` (S2S-098)
cuando hay `task_id` y emite eventos tipados `runner.review` sobre `/api/events`.
"""
from __future__ import annotations

import threading
import uuid
from typing import Any, Literal

from app.core.events import publish
from app.db import now
from app.modules.agents.runner import emit_runner_event
from app.modules.tasks.repository import session

ReviewCycleState = Literal[
    "WORKING",
    "READY_FOR_REVIEW",
    "IN_REVIEW",
    "CHANGES_REQUESTED",
    "APPROVED",
    "ESCALATED",
]

MAX_REVIEW_ITERATIONS = 3

_lock = threading.Lock()
_cycles: dict[str, dict[str, Any]] = {}


def reset_cycles() -> None:
    with _lock:
        _cycles.clear()


def _send_inbox(
    *,
    project_id: str,
    sender: str,
    recipient: str,
    body: str,
    kind: str,
    task_id: int | None = None,
) -> dict[str, Any] | None:
    try:
        from app.modules.agents.service import create_message
        with session() as conn:
            msg = create_message(
                conn,
                body=body,
                sender=sender,
                recipient=recipient,
                task_id=task_id,
                project_id=project_id,
                kind=kind,
            )
        publish("message.created", msg)
        return msg
    except Exception:  # noqa: BLE001
        return None


def _sync_task_review_state(task_id: int | None, state: ReviewCycleState, note: str, actor: str) -> None:
    if not task_id:
        return
    mapped = {
        "READY_FOR_REVIEW": "pending_review",
        "IN_REVIEW": "pending_review",
        "CHANGES_REQUESTED": "changes_requested",
        "APPROVED": "approved",
        "ESCALATED": "changes_requested",
    }.get(state)
    if not mapped:
        return
    try:
        from app.modules.tasks.service import add_log
        with session() as conn:
            conn.execute(
                "UPDATE tasks SET review_state=?, updated_at=? WHERE id=? AND deleted_at IS NULL",
                (mapped, now(), task_id),
            )
            row = conn.execute("SELECT project_id FROM tasks WHERE id=?", (task_id,)).fetchone()
            if row:
                add_log(
                    conn,
                    project_id=row["project_id"],
                    task_id=task_id,
                    kind="review",
                    level="warning" if state in ("CHANGES_REQUESTED", "ESCALATED") else "info",
                    agent=actor,
                    message=f"Revisión cruzada → {state}" + (f": {note}" if note else ""),
                )
    except Exception:  # noqa: BLE001
        pass


def _copy(rec: dict[str, Any]) -> dict[str, Any]:
    out = dict(rec)
    out["history"] = [dict(h) for h in rec.get("history", [])]
    return out


def create_cycle(
    *,
    project_id: str,
    author: str,
    reviewer: str,
    task_id: int | None = None,
    batch_id: str = "",
    max_iterations: int = MAX_REVIEW_ITERATIONS,
) -> dict[str, Any]:
    au = (author or "").strip()
    rv = (reviewer or "").strip()
    if not project_id or not au or not rv:
        raise ValueError("Debes indicar project_id, author y reviewer")
    if au == rv:
        raise ValueError("El agente revisor debe ser distinto al autor")
    cid = uuid.uuid4().hex[:12]
    rec: dict[str, Any] = {
        "id": cid,
        "batch_id": (batch_id or cid).strip(),
        "project_id": project_id,
        "task_id": task_id,
        "author": au,
        "reviewer": rv,
        "state": "WORKING",
        "iterations": 0,
        "max_iterations": max(1, min(int(max_iterations), MAX_REVIEW_ITERATIONS)),
        "last_notes": "",
        "created_at": now(),
        "updated_at": now(),
        "history": [{"state": "WORKING", "actor": au, "notes": "Ciclo iniciado", "at": now()}],
    }
    with _lock:
        _cycles[cid] = rec
        snap = _copy(rec)
    emit_runner_event("review", {"action": "created", **snap})
    return snap


def get_cycle(cycle_id: str) -> dict[str, Any] | None:
    with _lock:
        rec = _cycles.get(cycle_id)
        return _copy(rec) if rec else None


def list_cycles(project_id: str = "", batch_id: str = "") -> list[dict[str, Any]]:
    with _lock:
        items = [_copy(r) for r in _cycles.values()]
    if project_id:
        items = [r for r in items if r["project_id"] == project_id]
    if batch_id:
        items = [r for r in items if r["batch_id"] == batch_id]
    items.sort(key=lambda r: r["updated_at"], reverse=True)
    return items


def submit_for_review(cycle_id: str, *, notes: str = "") -> dict[str, Any]:
    with _lock:
        rec = _cycles.get(cycle_id)
        if not rec:
            raise KeyError(f"Ciclo «{cycle_id}» no encontrado")
        if rec["state"] == "ESCALATED":
            raise ValueError("El ciclo está en ESCALATED y requiere intervención humana")
        if rec["state"] not in ("WORKING", "CHANGES_REQUESTED"):
            raise ValueError(f"No se puede enviar a revisión desde el estado {rec['state']}")
        rec["state"] = "READY_FOR_REVIEW"
        rec["last_notes"] = notes
        rec["updated_at"] = now()
        rec["history"].append({"state": "READY_FOR_REVIEW", "actor": rec["author"], "notes": notes, "at": rec["updated_at"]})
        snap = _copy(rec)

    _sync_task_review_state(snap["task_id"], "READY_FOR_REVIEW", notes, snap["author"])
    _send_inbox(
        project_id=snap["project_id"],
        sender=snap["author"],
        recipient=snap["reviewer"],
        task_id=snap["task_id"],
        kind="question",
        body=f"[Revisión cruzada #{snap['id']}] Listo para revisión (iteración {snap['iterations'] + 1}/{snap['max_iterations']}). {notes}".strip(),
    )
    emit_runner_event("review", {"action": "ready_for_review", **snap})
    return snap


def start_review(cycle_id: str) -> dict[str, Any]:
    with _lock:
        rec = _cycles.get(cycle_id)
        if not rec:
            raise KeyError(f"Ciclo «{cycle_id}» no encontrado")
        if rec["state"] != "READY_FOR_REVIEW":
            raise ValueError(f"El ciclo debe estar en READY_FOR_REVIEW (actual: {rec['state']})")
        rec["state"] = "IN_REVIEW"
        rec["updated_at"] = now()
        rec["history"].append({"state": "IN_REVIEW", "actor": rec["reviewer"], "notes": "Revisión iniciada", "at": rec["updated_at"]})
        snap = _copy(rec)
    emit_runner_event("review", {"action": "in_review", **snap})
    return snap


def resume_working(cycle_id: str, *, notes: str = "") -> dict[str, Any]:
    with _lock:
        rec = _cycles.get(cycle_id)
        if not rec:
            raise KeyError(f"Ciclo «{cycle_id}» no encontrado")
        if rec["state"] != "CHANGES_REQUESTED":
            raise ValueError(f"Solo se puede retomar trabajo desde CHANGES_REQUESTED (actual: {rec['state']})")
        rec["state"] = "WORKING"
        rec["last_notes"] = notes
        rec["updated_at"] = now()
        rec["history"].append({"state": "WORKING", "actor": rec["author"], "notes": notes or "Aplicando cambios", "at": rec["updated_at"]})
        snap = _copy(rec)
    emit_runner_event("review", {"action": "working", **snap})
    return snap


def record_verdict(
    cycle_id: str,
    *,
    decision: Literal["APPROVED", "CHANGES_REQUESTED"],
    notes: str = "",
) -> dict[str, Any]:
    """Registra el veredicto del revisor. Tope duro de 3 iteraciones: al superarlas escala a ESCALATED."""
    escalated = False
    with _lock:
        rec = _cycles.get(cycle_id)
        if not rec:
            raise KeyError(f"Ciclo «{cycle_id}» no encontrado")
        if rec["state"] == "ESCALATED":
            raise ValueError("El ciclo ya está en ESCALATED y el bucle fue detenido")
        if rec["state"] not in ("READY_FOR_REVIEW", "IN_REVIEW"):
            raise ValueError(f"No se puede emitir veredicto en estado {rec['state']}")

        ts = now()
        if decision == "APPROVED":
            rec["state"] = "APPROVED"
            rec["last_notes"] = notes
            rec["updated_at"] = ts
            rec["history"].append({"state": "APPROVED", "actor": rec["reviewer"], "notes": notes, "at": ts})
        else:
            rec["iterations"] += 1
            if rec["iterations"] > rec["max_iterations"]:
                rec["state"] = "ESCALATED"
                escalated = True
                rec["last_notes"] = notes or f"Superado el tope de {rec['max_iterations']} iteraciones de revisión"
                rec["updated_at"] = ts
                rec["history"].append({
                    "state": "ESCALATED",
                    "actor": "Spec2Ship",
                    "notes": rec["last_notes"],
                    "at": ts,
                })
            else:
                rec["state"] = "CHANGES_REQUESTED"
                rec["last_notes"] = notes
                rec["updated_at"] = ts
                rec["history"].append({
                    "state": "CHANGES_REQUESTED",
                    "actor": rec["reviewer"],
                    "notes": notes,
                    "at": ts,
                })
        snap = _copy(rec)

    _sync_task_review_state(snap["task_id"], snap["state"], snap["last_notes"], snap["reviewer"])

    if snap["state"] == "APPROVED":
        _send_inbox(
            project_id=snap["project_id"],
            sender=snap["reviewer"],
            recipient=snap["author"],
            task_id=snap["task_id"],
            kind="approval",
            body=f"[Revisión cruzada #{snap['id']}] Aprobado por {snap['reviewer']}. {notes}".strip(),
        )
    elif escalated:
        _send_inbox(
            project_id=snap["project_id"],
            sender="Spec2Ship",
            recipient="Usuario",
            task_id=snap["task_id"],
            kind="question",
            body=(
                f"[Revisión cruzada #{snap['id']} · ESCALATED] {snap['reviewer']} pidió cambios por "
                f"{snap['iterations']}.ª vez (tope {snap['max_iterations']}). Se detiene el bucle para revisión humana. {notes}"
            ).strip(),
        )
    else:
        _send_inbox(
            project_id=snap["project_id"],
            sender=snap["reviewer"],
            recipient=snap["author"],
            task_id=snap["task_id"],
            kind="changes",
            body=(
                f"[Revisión cruzada #{snap['id']} · Iteración {snap['iterations']}/{snap['max_iterations']}] "
                f"Cambios solicitados por {snap['reviewer']}: {notes}"
            ).strip(),
        )

    emit_runner_event("review", {"action": snap["state"].lower(), **snap})
    return snap


def batch_all_approved(batch_id: str) -> tuple[bool, list[dict[str, Any]]]:
    items = list_cycles(batch_id=batch_id)
    if not items:
        return False, []
    return all(c["state"] == "APPROVED" for c in items), items
