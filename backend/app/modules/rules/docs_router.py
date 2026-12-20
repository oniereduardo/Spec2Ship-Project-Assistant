"""Visor/editor de los Markdown de Spec2Ship (globales y por proyecto)."""
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query

from app.core.config import ORCH_ROOT
from app.core.events import publish, publish_agent_activity
from app.shared.schemas import DocWrite

router = APIRouter(prefix="/api/docs", tags=["docs"])

# Solo se exponen estas zonas; nada de backend/frontend/node_modules.
ROOTS = ["ORCHESTRATOR.md", "README.md", "core-rules", "user-rules", "projects", "skills"]
EXCLUDE_PARTS = {"node_modules", ".venv", "__pycache__", "legacy-agent", "artifacts"}  # artefactos: /api/artifacts


def _safe(rel: str) -> Path:
    p = (ORCH_ROOT / rel).resolve()
    if ORCH_ROOT not in p.parents and p != ORCH_ROOT:
        raise HTTPException(400, "Ruta fuera de ~/.ai-orchestrator")
    top = p.relative_to(ORCH_ROOT).parts[0]
    if top not in ROOTS:
        raise HTTPException(403, f"Zona no permitida: {top}")
    if p.suffix.lower() != ".md":
        raise HTTPException(400, "Solo archivos .md")
    if EXCLUDE_PARTS & set(p.parts):
        raise HTTPException(403, "Ruta excluida")
    return p


def _scope(rel: Path) -> tuple[str, str | None]:
    parts = rel.parts
    if parts[0] == "projects" and len(parts) > 2:
        return "project", parts[1]
    if parts[0] == "skills":
        return "skill", None
    return "global", None


def _meta(p: Path) -> dict:
    rel = p.relative_to(ORCH_ROOT)
    scope, project = _scope(rel)
    title = p.stem
    try:
        with p.open(encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("# "):
                    title = line[2:].strip()
                    break
    except OSError:
        pass
    st = p.stat()
    return {"path": str(rel), "name": p.name, "title": title, "scope": scope, "project_id": project,
            "size": st.st_size, "modified_at": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat()}


@router.get("")
def list_docs(scope: str | None = Query(None, description="global | project | skill"),
              project_id: str | None = None, include_skills: bool = False):
    out = []
    for root in ROOTS:
        base = ORCH_ROOT / root
        if root == "skills" and not include_skills and scope != "skill":
            continue
        files = [base] if base.is_file() else sorted(base.rglob("*.md")) if base.is_dir() else []
        for f in files:
            if EXCLUDE_PARTS & set(f.parts):
                continue
            m = _meta(f)
            if scope and m["scope"] != scope:
                continue
            if project_id and m["project_id"] != project_id:
                continue
            out.append(m)
    return out


@router.get("/file")
def read_doc(path: str):
    p = _safe(path)
    if not p.is_file():
        raise HTTPException(404, "No existe")
    m = _meta(p)
    import re as _re
    slug = _re.sub(r"[^a-z0-9]+", "-", p.stem.lower()).strip("-") or "item"
    nid = f"rule:{m['project_id']}:{slug}" if m.get("project_id") else f"rule:global:{slug}"
    publish_agent_activity({"action": "read_rule", "node_id": nid, "project_id": m.get("project_id"), "path": m["path"]})
    return {**m, "content": p.read_text(encoding="utf-8")}


@router.put("/file")
def write_doc(body: DocWrite):
    p = _safe(body.path)
    created = not p.exists()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body.content, encoding="utf-8")
    m = _meta(p)
    publish("doc.created" if created else "doc.updated", m)
    return m


@router.delete("/file")
def delete_doc(path: str):
    p = _safe(path)
    if not p.is_file():
        raise HTTPException(404, "No existe")
    p.unlink()
    publish("doc.deleted", {"path": path})
    return {"deleted": path}
