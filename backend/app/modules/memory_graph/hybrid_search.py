"""Motor de Búsqueda Híbrida (Léxica + Vectorial/Embeddings + Relacional) sobre el Grafo de Memoria (S2S-082).

Combina 3 señales mediante Reciprocal Rank Fusion (RRF):
1. Léxica (coincidencia normalizada sobre canonical_key, label, description y meta).
2. Semántica vectorial (vectores L2-normalizados de 256 dimensiones por n-gramas + tokens con similitud coseno,
   compatible con futura aceleración pgvector sin romper instalaciones sin extensión nativa).
3. Relacional (proximidad de 1er/2do grado en graph_edges respecto al proyecto activo + pesos por rol).
"""
from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from typing import Any

from app.core.context import current_workspace_id
from app.modules.memory_graph import repository

VECTOR_DIM = 256
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_ROLE_KIND_BOOST: dict[str, dict[str, float]] = {
    "architect": {"contract": 1.35, "event": 1.3, "capability": 1.25, "business_rule": 1.2},
    "backend_dev": {"contract": 1.4, "event": 1.35, "package": 1.2},
    "frontend_dev": {"contract": 1.35, "use_case": 1.25, "package": 1.15},
    "mobile_dev": {"contract": 1.35, "use_case": 1.25, "package": 1.25},
    "qa_engineer": {"use_case": 1.35, "business_rule": 1.3, "contract": 1.25},
    "pm": {"business_rule": 1.35, "use_case": 1.3, "capability": 1.25},
    "devops": {"project": 1.3, "package": 1.25, "event": 1.2},
}


def _fold(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", (text or "").lower()) if unicodedata.category(c) != "Mn"
    )


def embed_text(text: str, dim: int = VECTOR_DIM) -> list[float]:
    """Vector L2-normalizado determinista de 256 dimensiones combinando tokens y trigramas de caracteres."""
    folded = _fold(text)
    tokens = _TOKEN_RE.findall(folded)
    if not tokens:
        return [0.0] * dim

    vec = [0.0] * dim
    features: list[tuple[str, float]] = []
    for tok in tokens:
        features.append((f"w:{tok}", 2.0))
        padded = f"^{tok}$"
        for i in range(max(0, len(padded) - 2)):
            features.append((f"g:{padded[i:i+3]}", 1.0))

    for feat, weight in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=4).digest()
        h = int.from_bytes(digest, "little")
        idx = h % dim
        sign = 1.0 if (h & 1) == 0 else -1.0
        vec[idx] += sign * weight

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        inv = 1.0 / norm
        vec = [v * inv for v in vec]
    return vec


def cosine_similarity(a: list[float], b: list[float]) -> float:
    return max(0.0, sum(x * y for x, y in zip(a, b)))


def _lexical_score(query_folded: str, query_tokens: list[str], node: dict[str, Any]) -> float:
    ckey = _fold(node.get("canonical_key") or "")
    label = _fold(node.get("label") or "")
    desc = _fold(node.get("description") or "")
    meta_text = _fold(str(node.get("meta") or ""))
    haystack = f"{ckey} {label} {desc} {meta_text}"

    if not query_tokens:
        return 0.0
    hits = sum(1 for t in query_tokens if t in haystack)
    if hits == 0:
        return 0.0
    coverage = hits / len(query_tokens)
    score = coverage * 2.0
    if query_folded in ckey:
        score += 2.5
    elif query_folded in label:
        score += 2.0
    elif query_folded in desc:
        score += 1.0
    return round(score, 4)


def _relational_scores(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    *,
    project_id: str | None,
) -> dict[str, float]:
    """Calcula boost relacional por cercanía (0, 1er y 2do grado) al proyecto origen."""
    if not project_id:
        # Sin proyecto filtro, premia nodos con más conexiones cross-project
        deg: dict[str, int] = {}
        for e in edges:
            w = 2 if e.get("type") in ("EXPOSES", "CONSUMES", "cross_project_link") else 1
            deg[e["source"]] = deg.get(e["source"], 0) + w
            deg[e["target"]] = deg.get(e["target"], 0) + w
        return {nid: min(2.0, math.log1p(d) * 0.6) for nid, d in deg.items()}

    adj: dict[str, set[str]] = {}
    for e in edges:
        adj.setdefault(e["source"], set()).add(e["target"])
        adj.setdefault(e["target"], set()).add(e["source"])

    pnode = f"project:{project_id}"
    d0 = {n["id"] for n in nodes if n.get("project_id") == project_id or n["id"] == pnode}
    d1: set[str] = set()
    for nid in d0:
        d1.update(adj.get(nid, set()))
    d1 -= d0
    d2: set[str] = set()
    for nid in d1:
        d2.update(adj.get(nid, set()))
    d2 -= d0 | d1

    out: dict[str, float] = {}
    for nid in d0:
        out[nid] = 1.0
    for nid in d1:
        out[nid] = 1.6  # Vecinos directos cross-project tienen máxima prioridad
    for nid in d2:
        out[nid] = 0.8
    return out


def hybrid_search_nodes(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    query: str,
    *,
    project_id: str | None = None,
    role: str | None = None,
    limit: int = 20,
    rrf_k: int = 40,
) -> dict[str, Any]:
    """Ejecuta búsqueda híbrida pura sobre DTOs (léxica + vectorial + relacional con fusión RRF)."""
    q_folded = _fold(query).strip()
    q_tokens = _TOKEN_RE.findall(q_folded)
    q_vec = embed_text(query)
    rel_map = _relational_scores(nodes, edges, project_id=project_id)
    role_weights = _ROLE_KIND_BOOST.get(role or "", {})

    scored: list[dict[str, Any]] = []
    for n in nodes:
        doc_text = " ".join(
            [
                str(n.get("canonical_key") or ""),
                str(n.get("label") or ""),
                str(n.get("description") or ""),
                str(n.get("node_kind") or ""),
                str(n.get("project_id") or ""),
            ]
        )
        lex = _lexical_score(q_folded, q_tokens, n)
        vec = round(cosine_similarity(q_vec, embed_text(doc_text)), 4)
        rel = round(rel_map.get(n["id"], 0.0), 4)
        if lex <= 0.0 and vec < 0.12:
            continue
        scored.append({"node": n, "lex": lex, "vec": vec, "rel": rel})

    # Reciprocal Rank Fusion (RRF) sobre las 3 listas ordenadas
    by_lex = sorted(scored, key=lambda x: x["lex"], reverse=True)
    by_vec = sorted(scored, key=lambda x: x["vec"], reverse=True)
    by_rel = sorted(scored, key=lambda x: x["rel"], reverse=True)

    lex_rank = {item["node"]["id"]: idx + 1 for idx, item in enumerate(by_lex)}
    vec_rank = {item["node"]["id"]: idx + 1 for idx, item in enumerate(by_vec)}
    rel_rank = {item["node"]["id"]: idx + 1 for idx, item in enumerate(by_rel)}

    results: list[dict[str, Any]] = []
    for item in scored:
        n = item["node"]
        nid = n["id"]
        kind = "project" if n.get("type") == "project" else (n.get("node_kind") or n.get("type") or "use_case")
        rrf = (
            (1.4 / (rrf_k + lex_rank[nid]) if item["lex"] > 0 else 0.0)
            + (1.2 / (rrf_k + vec_rank[nid]) if item["vec"] > 0 else 0.0)
            + (0.7 / (rrf_k + rel_rank[nid]) if item["rel"] > 0 else 0.0)
        )
        role_mult = role_weights.get(kind, 1.0)
        final_score = round((rrf * 100.0 + item["vec"] * 1.5 + item["lex"] * 0.8) * role_mult, 4)
        results.append(
            {
                "id": nid,
                "canonical_key": n.get("canonical_key") or "",
                "label": n.get("label") or nid,
                "node_kind": kind,
                "direction": n.get("direction") or "internal",
                "project_id": n.get("project_id") or "",
                "description": n.get("description") or "",
                "score": final_score,
                "signals": {
                    "lexical": item["lex"],
                    "semantic": item["vec"],
                    "relational": item["rel"],
                },
            }
        )

    results.sort(key=lambda x: x["score"], reverse=True)
    return {
        "query": query,
        "vector_backend": "hashed_cosine_256d",
        "dimensions": VECTOR_DIM,
        "total_candidates": len(scored),
        "items": results[: max(1, min(100, limit))],
    }


def _searchable_artifact_nodes() -> list[dict[str, Any]]:
    """DTOs virtuales de artefactos Markdown para búsqueda híbrida sin escribir en graph_nodes."""
    try:
        from app.modules.artifacts import service as artifacts_service
        items = artifacts_service.list_artifacts()
    except Exception:
        return []
    out: list[dict[str, Any]] = []
    for m in items:
        art_id = f"artifact:{m['project_id']}/{m['name']}"
        tags_txt = " ".join(str(t) for t in (m.get("tags") or []))
        desc = f"[{m.get('type') or 'documento'}] {m.get('title') or m['name']}"
        if tags_txt:
            desc += f" · {tags_txt}"
        out.append({
            "id": art_id,
            "canonical_key": art_id,
            "type": "use_case",
            "node_kind": "artifact",
            "direction": "internal",
            "project_id": m.get("project_id") or "",
            "label": m.get("title") or m["name"],
            "description": desc,
            "meta": {
                "name": m["name"],
                "artifact_type": m.get("type") or "documento",
                "tags": m.get("tags") or [],
                "task": m.get("task") or "",
            },
        })
    return out


def _searchable_doc_and_skill_nodes(existing_nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """DTOs virtuales de guías/reglas y skills no sincronizadas aún en graph_nodes (sin duplicar)."""
    seen_paths: set[str] = set()
    seen_skill_names: set[str] = set()
    for n in existing_nodes:
        meta = n.get("meta") if isinstance(n.get("meta"), dict) else {}
        if meta.get("path"):
            seen_paths.add(str(meta["path"]).strip())
        if n.get("node_kind") == "capability":
            if n.get("label"):
                seen_skill_names.add(str(n["label"]).strip().lower())
            if n.get("canonical_key"):
                seen_skill_names.add(str(n["canonical_key"]).rsplit(":", 1)[-1].strip().lower())

    out: list[dict[str, Any]] = []
    try:
        from app.modules.rules import docs_router
        for m in docs_router.list_docs(scope=None, project_id=None, include_skills=False):
            rel = str(m.get("path") or "").strip()
            if not rel or rel in seen_paths:
                continue
            doc_id = f"doc:{rel}"
            out.append({
                "id": doc_id,
                "canonical_key": doc_id,
                "type": "use_case",
                "node_kind": "business_rule",
                "direction": "internal",
                "project_id": m.get("project_id") or "",
                "label": m.get("title") or m.get("name") or rel,
                "description": f"[{m.get('scope') or 'global'}] {rel}",
                "meta": {"path": rel, "scope": m.get("scope") or "global"},
            })
    except Exception:
        pass

    try:
        from pathlib import Path as _Path
        from app.modules.rules import skills_service
        for s in skills_service.list_skills():
            sname = str(s.get("name") or "").strip()
            slug = _Path(str(s.get("path") or "")).name.strip().lower()
            if sname.lower() in seen_skill_names or (slug and slug in seen_skill_names):
                continue
            sk_id = f"skill:{s['id']}"
            out.append({
                "id": sk_id,
                "canonical_key": sk_id,
                "type": "use_case",
                "node_kind": "capability",
                "direction": "internal",
                "project_id": s.get("project_id") or "",
                "label": sname or s["id"],
                "description": s.get("description") or f"[skill] {s.get('source') or ''}",
                "meta": {"skill_id": s["id"], "source": s.get("source") or ""},
            })
    except Exception:
        pass
    return out


def hybrid_search_graph(
    query: str,
    *,
    workspace_id: str | None = None,
    project_id: str | None = None,
    role: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Carga nodos/aristas del workspace, tareas cerradas/con lecciones (S2S-104), artefactos, docs y skills, y ejecuta búsqueda híbrida RRF."""
    from app.modules.memory_graph.task_memory import searchable_task_nodes

    ws = workspace_id or current_workspace_id()
    with repository.session() as conn:
        nodes = repository.rows(conn.execute("SELECT * FROM graph_nodes WHERE workspace_id=?", (ws,)))
        edges = repository.rows(conn.execute("SELECT * FROM graph_edges WHERE workspace_id=?", (ws,)))
        nodes.extend(searchable_task_nodes(conn, workspace_id=ws))
    nodes.extend(_searchable_artifact_nodes())
    nodes.extend(_searchable_doc_and_skill_nodes(nodes))
    res = hybrid_search_nodes(nodes, edges, query, project_id=project_id, role=role, limit=limit)
    res["workspace_id"] = ws
    return res
