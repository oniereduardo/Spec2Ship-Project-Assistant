"""Capa de Proyectos Lógicos (Fase 1): CRUD, emparejamiento de repositorios y vinculación."""
from __future__ import annotations

import json
import re
from typing import Any, Literal, Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field

from app.core.config import DEFAULT_METHODOLOGY_KEY, METHODOLOGY_CATALOG, PROJECTS_DIR
from app.core.context import current_user_id, current_workspace_id
from app.core.events import publish
from app.db.upgrade import compute_repo_key
from app.modules.projects.repository import now, row, rows, session

VALID_PROJECT_TYPES = ("mobile_app", "web_app", "rest_api", "distributed_system", "library", "other")
VALID_LAYER_KINDS = ("backend", "frontend", "mobile", "database", "infra", "cli_sdk")


class LayerSpec(BaseModel):
    kind: Literal["backend", "frontend", "mobile", "database", "infra", "cli_sdk"]
    stack: str = ""
    analyzer: str = "auto"


class LogicalProjectIn(BaseModel):
    id: Optional[str] = Field(None, pattern=r"^[a-z0-9][a-z0-9._-]{0,120}$")
    name: str = Field(..., min_length=1, max_length=255)
    project_type: Literal["mobile_app", "web_app", "rest_api", "distributed_system", "library", "other"] = "other"
    layers: list[LayerSpec] = Field(default_factory=list)
    methodology_key: str = DEFAULT_METHODOLOGY_KEY
    methodology_config: dict[str, Any] = Field(default_factory=dict)
    domain_context: str = ""
    color: str = ""


class LogicalProjectPatch(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    project_type: Optional[Literal["mobile_app", "web_app", "rest_api", "distributed_system", "library", "other"]] = None
    layers: Optional[list[LayerSpec]] = None
    methodology_key: Optional[str] = None
    methodology_config: Optional[dict[str, Any]] = None
    domain_context: Optional[str] = None
    color: Optional[str] = None
    regenerate_rules: bool = False


class RepoLinkIn(BaseModel):
    logical_project_id: Optional[str] = None
    layer_kind: str = ""


class ScanRepoItem(BaseModel):
    path: str
    name: str = ""
    analyzer: str = ""
    detected_analyzer: str = ""
    stack: str = ""
    layer_kind: str = ""


class MatchRequestIn(BaseModel):
    repos: list[ScanRepoItem] = Field(default_factory=list)


def _slug(text: str) -> str:
    s = text.lower()
    for a, b in zip("áéíóúüñ", "aeiouun"):
        s = s.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:80] or "proyecto"


def detect_layer_kind(analyzer: str = "", stack: str = "") -> str:
    """Infiere la capa (`backend`, `frontend`, `mobile`, `database`, `infra`, `cli_sdk`) desde analizador y stack."""
    a = (analyzer or "").strip().lower()
    s = (stack or "").strip().lower()
    if a == "flutter" or any(k in s for k in ("flutter", "react native", "swift", "kotlin", "android", "ios")):
        return "mobile"
    if any(k in s for k in ("react", "vue", "angular", "svelte", "next.js", "nuxt", "vite")):
        return "frontend"
    if a in ("python", "spring", "java", "go", "rust", "dotnet", "php", "ruby") or any(
        k in s for k in ("fastapi", "django", "flask", "spring", "nestjs", "express", "laravel", "python", "go", "rust", "java", ".net")
    ):
        return "backend"
    if any(k in s for k in ("terraform", "docker", "kubernetes", "helm", "ansible")):
        return "infra"
    if any(k in s for k in ("postgres", "mysql", "mongo", "prisma", "alembic", "sql")):
        return "database"
    if any(k in s for k in ("cli", "sdk")):
        return "cli_sdk"
    return ""


def _attach_repos(conn, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not items:
        return items
    by_lp: dict[str, list[dict[str, Any]]] = {it["id"]: [] for it in items}
    repos = rows(conn.execute(
        "SELECT id, name, path, stack, color, analyzer, logical_project_id, layer_kind, repo_key, linked_by "
        "FROM projects WHERE logical_project_id IS NOT NULL ORDER BY name"
    ).fetchall())
    for r in repos:
        lpid = r.get("logical_project_id")
        if lpid in by_lp:
            by_lp[lpid].append(r)
    for it in items:
        it["repos"] = by_lp.get(it["id"], [])
    return items


def _regenerate_methodology_rules(conn, lp: dict[str, Any]) -> list[str]:
    """Regenera `rules/00-methodology.md` de todos los repos vinculados al proyecto lógico."""
    mkey = lp.get("methodology_key") or DEFAULT_METHODOLOGY_KEY
    mbase = METHODOLOGY_CATALOG.get(mkey, METHODOLOGY_CATALOG[DEFAULT_METHODOLOGY_KEY])
    by_stage = mbase.get("artifacts_by_stage") or {}
    by_stage_lines = "\n".join(
        f"  - `{st}`: " + ", ".join(f"`{a}`" for a in arts)
        for st, arts in by_stage.items()
    )
    skills_md = ", ".join(f"`{s}`" for s in (mbase.get("recommended_skills") or []))
    stages_md = " -> ".join(mbase["stages"])
    arts_md = ", ".join(f"`{a}`" for a in mbase["required_artifacts"])
    body = (
        f"# Metodología del proyecto: {mbase['name']} (`{mkey}`) (proyecto lógico: **{lp['name']}**)\n\n"
        f"- **Etapas activas:** {stages_md}\n"
        f"- **Artefactos requeridos:** {arts_md}\n"
        + (f"- **Artefactos por etapa:**\n{by_stage_lines}\n" if by_stage_lines else "")
        + (f"- **Skills recomendadas:** {skills_md}\n" if skills_md else "")
        + (f"- **Guía de planificación:** {mbase['planning_guide']}\n" if mbase.get("planning_guide") else "")
        + f"- **Revisión de plan obligatoria:** {'Sí' if mbase.get('require_plan_review') else 'No'}\n"
        + f"- **Reporte QA obligatorio:** {'Sí' if mbase.get('require_qa_report') else 'No'}\n"
    )
    updated_files: list[str] = []
    linked = rows(conn.execute("SELECT id FROM projects WHERE logical_project_id=?", (lp["id"],)).fetchall())
    for r in linked:
        f = PROJECTS_DIR / r["id"] / "rules" / "00-methodology.md"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body, encoding="utf-8")
        updated_files.append(str(f))
    return updated_files


def list_logical_projects() -> dict[str, Any]:
    ws = current_workspace_id()
    with session() as conn:
        items = rows(conn.execute(
            "SELECT * FROM logical_projects WHERE workspace_id=? ORDER BY name",
            (ws,),
        ).fetchall())
        _attach_repos(conn, items)
    return {"items": items, "total": len(items)}


def get_logical_project(logical_project_id: str) -> dict[str, Any]:
    ws = current_workspace_id()
    with session() as conn:
        item = row(conn.execute(
            "SELECT * FROM logical_projects WHERE id=? AND workspace_id=?",
            (logical_project_id, ws),
        ).fetchone())
        if not item:
            raise HTTPException(404, f"Proyecto lógico '{logical_project_id}' no existe")
        _attach_repos(conn, [item])
    return item


def preview_methodology_change(logical_project_id: str, methodology_key: str) -> dict[str, Any]:
    """Fase 2: lista los archivos `rules/00-methodology.md` que se crearán/actualizarán al cambiar metodología."""
    if methodology_key not in METHODOLOGY_CATALOG:
        raise HTTPException(400, f"Metodología desconocida: {methodology_key}")
    lp = get_logical_project(logical_project_id)
    mbase = METHODOLOGY_CATALOG[methodology_key]
    files = []
    for r in lp.get("repos") or []:
        f = PROJECTS_DIR / r["id"] / "rules" / "00-methodology.md"
        files.append({
            "project_id": r["id"],
            "project_name": r["name"],
            "path": str(f),
            "action": "update" if f.exists() else "create",
        })
    return {
        "logical_project_id": lp["id"],
        "from_methodology": lp.get("methodology_key") or DEFAULT_METHODOLOGY_KEY,
        "to_methodology": methodology_key,
        "methodology_name": mbase["name"],
        "files": files,
    }


def create_logical_project(body: LogicalProjectIn) -> dict[str, Any]:
    if body.methodology_key not in METHODOLOGY_CATALOG:
        raise HTTPException(400, f"Metodología desconocida: {body.methodology_key}")
    ws = current_workspace_id()
    uid = current_user_id()
    ts = now()
    with session() as conn:
        lpid = body.id or _slug(body.name)
        existing = conn.execute("SELECT 1 FROM logical_projects WHERE id=?", (lpid,)).fetchone()
        if existing:
            if body.id:
                raise HTTPException(409, f"Ya existe un proyecto lógico con id '{lpid}'")
            idx = 2
            while conn.execute("SELECT 1 FROM logical_projects WHERE id=?", (f"{lpid}-{idx}",)).fetchone():
                idx += 1
            lpid = f"{lpid}-{idx}"
        layers_json = json.dumps([ly.model_dump() for ly in body.layers], ensure_ascii=False)
        mcfg_json = json.dumps(body.methodology_config or {}, ensure_ascii=False)
        conn.execute(
            """INSERT INTO logical_projects(
                 id, workspace_id, name, project_type, layers, methodology_key, methodology_config,
                 domain_context, color, created_by, created_at, updated_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                lpid, ws, body.name.strip(), body.project_type, layers_json,
                body.methodology_key, mcfg_json, body.domain_context, body.color, uid, ts, ts,
            ),
        )
        created = row(conn.execute("SELECT * FROM logical_projects WHERE id=?", (lpid,)).fetchone())
        _attach_repos(conn, [created])
    publish("logical_project.created", {"id": lpid, "name": created["name"]})
    return created


def update_logical_project(logical_project_id: str, body: LogicalProjectPatch) -> dict[str, Any]:
    ws = current_workspace_id()
    changes = body.model_dump(exclude_none=True, exclude={"regenerate_rules"})
    if "methodology_key" in changes and changes["methodology_key"] not in METHODOLOGY_CATALOG:
        raise HTTPException(400, f"Metodología desconocida: {changes['methodology_key']}")
    if not changes and not body.regenerate_rules:
        return get_logical_project(logical_project_id)
    regenerated: list[str] = []
    with session() as conn:
        cur = row(conn.execute(
            "SELECT * FROM logical_projects WHERE id=? AND workspace_id=?",
            (logical_project_id, ws),
        ).fetchone())
        if not cur:
            raise HTTPException(404, f"Proyecto lógico '{logical_project_id}' no existe")
        if changes:
            sets = []
            vals: list[Any] = []
            for k, v in changes.items():
                if k == "layers":
                    v = json.dumps([ly if isinstance(ly, dict) else ly.model_dump() for ly in v], ensure_ascii=False)
                elif k == "methodology_config":
                    v = json.dumps(v or {}, ensure_ascii=False)
                sets.append(f"{k}=?")
                vals.append(v)
            sets.append("updated_at=?")
            vals.append(now())
            vals.append(logical_project_id)
            conn.execute(f"UPDATE logical_projects SET {', '.join(sets)} WHERE id=?", tuple(vals))
            if "methodology_key" in changes:
                conn.execute(
                    "UPDATE projects SET methodology_key=?, updated_at=? WHERE logical_project_id=?",
                    (changes["methodology_key"], now(), logical_project_id),
                )
        updated = row(conn.execute("SELECT * FROM logical_projects WHERE id=?", (logical_project_id,)).fetchone())
        if body.regenerate_rules:
            regenerated = _regenerate_methodology_rules(conn, updated)
        _attach_repos(conn, [updated])
    if regenerated:
        updated["regenerated_rules"] = regenerated
    publish("logical_project.updated", {"id": logical_project_id})
    return updated


def delete_logical_project(logical_project_id: str) -> dict[str, Any]:
    """Borra el proyecto lógico dejando `logical_project_id = NULL` en sus repos (nunca borra repos)."""
    ws = current_workspace_id()
    with session() as conn:
        cur = conn.execute(
            "SELECT id FROM logical_projects WHERE id=? AND workspace_id=?",
            (logical_project_id, ws),
        ).fetchone()
        if not cur:
            raise HTTPException(404, f"Proyecto lógico '{logical_project_id}' no existe")
        conn.execute(
            "UPDATE projects SET logical_project_id=NULL, layer_kind='', updated_at=? WHERE logical_project_id=?",
            (now(), logical_project_id),
        )
        conn.execute("DELETE FROM logical_projects WHERE id=?", (logical_project_id,))
        # Limpiar nodo del grafo si existía
        conn.execute("DELETE FROM graph_nodes WHERE id=?", (f"logical:{logical_project_id}",))
    publish("logical_project.deleted", {"id": logical_project_id})
    return {"deleted": logical_project_id}


def link_project_repo(project_id: str, body: RepoLinkIn) -> dict[str, Any]:
    """Vincula o desvincula un repositorio (`projects.id`) de un proyecto lógico y una capa."""
    ws = current_workspace_id()
    uid = current_user_id()
    if body.layer_kind and body.layer_kind not in VALID_LAYER_KINDS:
        raise HTTPException(400, f"Capa no válida: {body.layer_kind}")
    with session() as conn:
        proj = row(conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone())
        if not proj:
            raise HTTPException(404, f"Proyecto '{project_id}' no existe")
        lpid = (body.logical_project_id or "").strip() or None
        if lpid:
            lp = conn.execute(
                "SELECT id FROM logical_projects WHERE id=? AND workspace_id=?",
                (lpid, ws),
            ).fetchone()
            if not lp:
                raise HTTPException(404, f"Proyecto lógico '{lpid}' no existe")
        rkey = (proj.get("repo_key") or "").strip() or compute_repo_key(proj.get("path"))
        conn.execute(
            "UPDATE projects SET logical_project_id=?, layer_kind=?, repo_key=?, linked_by=?, updated_at=? WHERE id=?",
            (lpid, body.layer_kind if lpid else "", rkey, uid, now(), project_id),
        )
        updated = row(conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone())
    try:
        from app.modules.memory_graph.service import sync_logical_project_links
        sync_logical_project_links(workspace_id=ws)
    except Exception:
        pass
    publish("project.updated", {"id": project_id, "logical_project_id": lpid})
    return updated


def match_repos_to_logical_projects(body: MatchRequestIn) -> dict[str, Any]:
    """Sugiere a qué proyecto lógico y capa pertenece cada repo escaneado.

    - Con 0 candidatos o empate entre varios proyectos lógicos: `logical_project_id = None`.
    - La compatibilidad solo sugiere, nunca prohíbe asignación manual."""
    ws = current_workspace_id()
    with session() as conn:
        lps = rows(conn.execute(
            "SELECT id, name, layers FROM logical_projects WHERE workspace_id=? ORDER BY name",
            (ws,),
        ).fetchall())

    matches: list[dict[str, Any]] = []
    for repo in body.repos:
        an = (repo.detected_analyzer or repo.analyzer or "").strip().lower()
        st = (repo.stack or "").strip().lower()
        lk = (repo.layer_kind or detect_layer_kind(an, st)).strip().lower()
        rname = (repo.name or "").strip().lower()

        scored: list[tuple[int, str, str, str]] = []  # (score, lp_id, layer_kind, reason)
        for lp in lps:
            layers = lp.get("layers") if isinstance(lp.get("layers"), list) else []
            best_layer_score = 0
            best_layer_kind = lk
            reasons: list[str] = []

            lp_name_l = (lp.get("name") or "").strip().lower()
            if lp_name_l and rname and (lp_name_l in rname or rname in lp_name_l):
                best_layer_score += 2
                reasons.append(f"nombre coincide con '{lp['name']}'")

            for ly in layers:
                if not isinstance(ly, dict):
                    continue
                ly_kind = str(ly.get("kind") or "").strip().lower()
                ly_an = str(ly.get("analyzer") or "").strip().lower()
                ly_st = str(ly.get("stack") or "").strip().lower()
                sc = 0
                r_parts: list[str] = []
                if an and an not in ("auto", "manual") and ly_an and ly_an == an:
                    sc += 4
                    r_parts.append(f"analizador '{an}'")
                if st and ly_st:
                    st_toks = {t for t in re.findall(r"[a-z0-9]+", st) if len(t) >= 2}
                    ly_toks = {t for t in re.findall(r"[a-z0-9]+", ly_st) if len(t) >= 2}
                    overlap = st_toks & ly_toks
                    if overlap:
                        sc += 3
                        r_parts.append(f"stack ({', '.join(sorted(overlap))})")
                if lk and ly_kind and lk == ly_kind:
                    sc += 2
                    r_parts.append(f"capa '{ly_kind}'")
                if sc > best_layer_score:
                    best_layer_score = sc
                    best_layer_kind = ly_kind or lk
                    reasons = r_parts

            if best_layer_score > 0:
                scored.append((best_layer_score, lp["id"], best_layer_kind, "; ".join(reasons)))

        if not scored:
            matches.append({
                "repo_path": repo.path,
                "logical_project_id": None,
                "layer_kind": lk,
                "confidence": 0.0,
                "reason": "Sin coincidencias automáticas; asigna manualmente si aplica.",
            })
            continue

        scored.sort(key=lambda x: x[0], reverse=True)
        top_score = scored[0][0]
        tied = [s for s in scored if s[0] == top_score]
        if len(tied) > 1:
            matches.append({
                "repo_path": repo.path,
                "logical_project_id": None,
                "layer_kind": lk,
                "confidence": 0.0,
                "reason": f"Empate entre {len(tied)} proyectos lógicos; selección manual requerida.",
            })
        else:
            _, lp_id, ly_kind, reason = tied[0]
            conf = round(min(1.0, top_score / 9.0), 2)
            matches.append({
                "repo_path": repo.path,
                "logical_project_id": lp_id,
                "layer_kind": ly_kind,
                "confidence": conf,
                "reason": reason,
            })

    return {"matches": matches}
