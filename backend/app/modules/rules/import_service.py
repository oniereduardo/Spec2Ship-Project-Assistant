"""Fase 3: descubrimiento e importación segura de guías y reglas desde agentes y repositorios.

Garantías:
- Quita el bloque inyectado por Spec2Ship (`ai-orchestrator:start..end` y `ai-orchestrator:pointer`) antes de importar.
- Nunca escribe ni sobrescribe `CORE_RULES_DIR`: las reglas globales importadas van a `ORCH_ROOT/user-rules/`.
- Las reglas de repositorio van a `PROJECTS_DIR/<id>/rules/imported-<slug>.md` con cabecera de origen.
- Detecta duplicados por hash SHA-256 del contenido normalizado y avisa (sin bloquear) posibles contradicciones con `core-rules`.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field

from app.core.config import ORCH_ROOT, PROJECTS_DIR
from app.core.events import publish
from app.modules.rules.repository import rows, session

_S2S_BLOCK_RE = re.compile(
    r"\n?<!--\s*ai-orchestrator:start\b[^>]*-->.*?<!--\s*ai-orchestrator:end\b[^>]*-->\n?",
    re.S,
)
_S2S_POINTER_RE = re.compile(r"^\s*<!--\s*ai-orchestrator:pointer\s*-->.*$", re.S)
_IMPORTED_HDR_RE = re.compile(r"^\s*<!--\s*imported-from:[^>]*-->\s*", re.S)
_REPO_SINGLE_FILES = (
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    ".windsurfrules",
    ".github/copilot-instructions.md",
)
_REPO_GLOBS = (
    ".cursor/rules/*.mdc",
    ".cursor/rules/*.md",
    ".agents/rules/*.md",
    "docs/*.md",
)
_CONTRADICTION_HINTS = (
    (re.compile(r"(?:--no-verify|\bskip\s+hooks|\bno\s+commit\s+hook)\b", re.I),
     "Menciona omitir hooks de git, lo que contradice core-rules/02-commit-standard.md"),
    (re.compile(r"\b(no\s+tests?\s+needed|skip\s+qa|sin\s+pruebas)\b", re.I),
     "Menciona omitir pruebas/QA, posible conflicto con core-rules/03-qa-report-standard.md"),
    (re.compile(r"\b(git\s+commit\s+-m\s+[\"']?(wip|fixup|misc))\b", re.I),
     "Sugiere formato de commit no convencional (revisar frente a core-rules/02-commit-standard.md)"),
)


def _user_rules_dir() -> Path:
    return ORCH_ROOT / "user-rules"


def _core_rules_dir() -> Path:
    return ORCH_ROOT / "core-rules"


def strip_spec2ship_blocks(text: str) -> str:
    """Elimina cualquier bloque inyectado por Spec2Ship (Memory-First o puntero)."""
    if not text:
        return ""
    if _S2S_POINTER_RE.match(text):
        return ""
    cleaned = _IMPORTED_HDR_RE.sub("", text)
    cleaned = _S2S_BLOCK_RE.sub("\n", cleaned)
    return cleaned.strip()


def _normalize_hash(text: str) -> str:
    norm = re.sub(r"\s+", " ", (text or "").strip().lower())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s[:70] or "regla"


def _contradiction_warnings(text: str) -> list[str]:
    out = []
    for rx, msg in _CONTRADICTION_HINTS:
        if rx.search(text):
            out.append(msg)
    return out


def _existing_hashes() -> dict[str, str]:
    """Mapa hash -> ruta de reglas ya presentes en `user-rules/` o `projects/*/rules/`."""
    seen: dict[str, str] = {}
    for base in [_user_rules_dir(), *list(PROJECTS_DIR.glob("*/rules"))]:
        if not base.is_dir():
            continue
        for f in base.glob("*.md"):
            try:
                h = _normalize_hash(strip_spec2ship_blocks(f.read_text(encoding="utf-8", errors="ignore")))
                seen.setdefault(h, str(f))
            except OSError:
                pass
    return seen


def _global_rule_candidates() -> list[tuple[str, Path]]:
    home = Path.home()
    out: list[tuple[str, Path]] = []
    for label, rel in (
        ("Claude Code", ".claude/CLAUDE.md"),
        ("Codex", ".codex/AGENTS.md"),
        ("Gemini / Antigravity", ".gemini/GEMINI.md"),
    ):
        p = home / rel
        if p.is_file():
            out.append((label, p))
    ag_rules = home / ".gemini" / "antigravity" / "rules"
    if ag_rules.is_dir():
        for f in sorted(ag_rules.glob("*.md")):
            out.append(("Antigravity", f))
    return out


def _repo_rule_candidates(root: Path) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()
    for rel in _REPO_SINGLE_FILES:
        f = root / rel
        if f.is_file() and f not in seen:
            seen.add(f)
            found.append(f)
    for pattern in _REPO_GLOBS:
        for f in sorted(root.glob(pattern)):
            if f.is_file() and f not in seen:
                seen.add(f)
                found.append(f)
    return found


def list_rule_import_sources(paths: Optional[str] = None) -> dict[str, Any]:
    """Descubre guías y reglas importables desde orígenes globales y repos (`paths` o registrados)."""
    existing = _existing_hashes()
    seen_hashes: dict[str, str] = dict(existing)

    def _build_item(f: Path, *, scope: str, origin: str, project_id: str = "") -> dict[str, Any] | None:
        try:
            raw = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return None
        cleaned = strip_spec2ship_blocks(raw)
        if not cleaned:
            return None
        h = _normalize_hash(cleaned)
        dup_of = seen_hashes.get(h)
        seen_hashes.setdefault(h, str(f))
        title_m = re.search(r"^#\s+(.+)$", cleaned, re.M)
        title = title_m.group(1).strip() if title_m else f.stem
        return {
            "id": f"{scope}:{h}:{f.name}",
            "scope": scope,
            "origin": origin,
            "project_id": project_id,
            "path": str(f),
            "name": f.name,
            "title": title,
            "hash": h,
            "duplicate": dup_of is not None,
            "duplicate_of": dup_of or "",
            "warnings": _contradiction_warnings(cleaned),
            "preview": cleaned[:600],
            "chars": len(cleaned),
        }

    globals_out: list[dict[str, Any]] = []
    for origin_label, p in _global_rule_candidates():
        item = _build_item(p, scope="global", origin=origin_label)
        if item:
            globals_out.append(item)

    repos_out: list[dict[str, Any]] = []
    seen_roots: set[str] = set()

    extra_paths = [p.strip() for p in (paths or "").split(",") if p.strip()]
    if extra_paths:
        for raw_p in extra_paths:
            root = Path(raw_p).expanduser().resolve()
            if not root.is_dir() or str(root) in seen_roots:
                continue
            seen_roots.add(str(root))
            items = [
                it for f in _repo_rule_candidates(root)
                if (it := _build_item(f, scope="repo", origin=root.name)) is not None
            ]
            repos_out.append({"name": root.name, "path": str(root), "project_id": "", "rules": items})
    else:
        with session() as conn:
            projs = rows(conn.execute("SELECT id, name, path FROM projects ORDER BY name"))
        for pr in projs:
            root = Path(pr["path"]).expanduser().resolve()
            if not root.is_dir() or str(root) in seen_roots:
                continue
            seen_roots.add(str(root))
            items = [
                it for f in _repo_rule_candidates(root)
                if (it := _build_item(f, scope="repo", origin=pr["name"], project_id=pr["id"])) is not None
            ]
            repos_out.append({"name": pr["name"], "path": str(root), "project_id": pr["id"], "rules": items})

    return {"global_rules": globals_out, "repo_rules": repos_out}


class ImportRuleItemIn(BaseModel):
    path: str
    scope: str = "global"  # "global" | "repo"
    project_id: str = ""
    overwrite: bool = False


class ImportLocalRulesIn(BaseModel):
    items: list[ImportRuleItemIn] = Field(default_factory=list)


def import_local_rules(body: ImportLocalRulesIn) -> dict[str, Any]:
    """Importa reglas seleccionadas quitando el bloque de Spec2Ship y sin escribir nunca en `CORE_RULES_DIR`."""
    if not body.items:
        raise HTTPException(400, "Selecciona al menos una guía o regla para importar")

    core_dir = _core_rules_dir().resolve()
    imported: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    for it in body.items:
        src = Path(it.path).expanduser().resolve()
        if not src.is_file():
            skipped.append({"path": str(src), "reason": "No existe el archivo"})
            continue
        cleaned = strip_spec2ship_blocks(src.read_text(encoding="utf-8", errors="ignore"))
        if not cleaned:
            skipped.append({"path": str(src), "reason": "Solo contenía el bloque de Spec2Ship"})
            continue

        slug = _slug(src.stem)
        if it.scope == "repo" and it.project_id:
            dest_dir = (PROJECTS_DIR / it.project_id / "rules").resolve()
            dest = dest_dir / f"imported-{slug}.md"
        else:
            dest_dir = _user_rules_dir().resolve()
            dest = dest_dir / f"{slug}.md"

        # Seguridad: jamás escribir dentro de CORE_RULES_DIR
        if dest_dir == core_dir or core_dir in dest.parents:
            raise HTTPException(403, "No se permite escribir reglas importadas en core-rules")

        if dest.exists() and not it.overwrite:
            skipped.append({"path": str(src), "target": str(dest), "reason": "Ya existe (usa overwrite=true)"})
            continue

        dest_dir.mkdir(parents=True, exist_ok=True)
        header = f"<!-- imported-from: {src} -->\n\n"
        dest.write_text(header + cleaned + "\n", encoding="utf-8")
        imported.append({
            "source": str(src),
            "target": str(dest),
            "scope": it.scope,
            "project_id": it.project_id,
            "warnings": _contradiction_warnings(cleaned),
        })

    if imported:
        publish("rules.imported", {"count": len(imported)})
    return {"imported": imported, "skipped": skipped}
