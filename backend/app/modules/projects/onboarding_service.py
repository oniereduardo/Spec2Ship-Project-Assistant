"""Asistente de primer uso: escanear el workspace y registrar proyectos."""
import json
import os
import re
import shutil
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from typing import Optional

from pydantic import BaseModel, Field

from app.core import settings
from app.core.config import ORCH_ROOT, PROJECTS_DIR
from .repository import session, now, rows
from app.core.events import publish


PALETTE = ["#7C7CF0", "#2FB67C", "#E5A04B", "#E06C9F", "#4CB8C4", "#82AAFF", "#F5B17A"]
MARKERS = [
    ".git", "pubspec.yaml", "package.json", "pom.xml", "build.gradle", "build.gradle.kts",
    "go.mod", "pyproject.toml", "requirements.txt", "Cargo.toml", "composer.json",
    "Gemfile", "mix.exs", "CMakeLists.txt", "AGENTS.md",
]
SKIP = {"node_modules", ".Trash", "Library", "Applications"}


class ScanIn(BaseModel):
    path: str


class RegisterItem(BaseModel):
    name: str
    path: str
    stack: str = ""
    analyzer: str = "auto"
    methodology_key: str = "spec_driven"


class RegisterIn(BaseModel):
    projects: list[RegisterItem]
    workspace: str | None = None


def _stack(d: Path) -> str:
    if (d / "pubspec.yaml").exists():
        txt = (d / "pubspec.yaml").read_text(encoding="utf-8", errors="ignore")
        extras = [label for key, label in [("isar", "Isar"), ("flutter_blue", "BLE"), ("nfc_manager", "NFC")] if key in txt]
        return " · ".join(["Flutter", *extras[:2]])
    if (d / "package.json").exists():
        try:
            deps = json.loads((d / "package.json").read_text(encoding="utf-8", errors="replace")).get("dependencies", {})
        except json.JSONDecodeError:
            deps = {}
        for k, label in [("@nestjs/core", "NestJS"), ("next", "Next.js"), ("react", "React"), ("vue", "Vue"), ("express", "Express")]:
            if k in deps:
                return label
        return "Node.js"
    if (d / "pom.xml").exists() or (d / "build.gradle").exists() or (d / "build.gradle.kts").exists():
        for mf in ("pom.xml", "build.gradle", "build.gradle.kts"):
            if (d / mf).exists() and "spring-boot" in (d / mf).read_text(encoding="utf-8", errors="ignore").lower():
                return "Spring Boot"
        return "Java"
    if (d / "go.mod").exists():
        return "Go"
    if (d / "pyproject.toml").exists() or (d / "requirements.txt").exists():
        return "Python"
    if (d / "Cargo.toml").exists():
        return "Rust"
    if (d / "composer.json").exists():
        return "Laravel" if (d / "artisan").exists() else "PHP"
    if (d / "Gemfile").exists():
        return "Ruby"
    if any(d.glob("*.sln")) or any(d.glob("*.csproj")):
        return ".NET"
    return ""


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "project"


def _installed_vscode_extensions(home: Path) -> set[str]:
    """Devuelve prefijos en minúsculas de extensiones instaladas en VS Code / Cursor / Windsurf."""
    found: set[str] = set()
    for base in (home / ".vscode" / "extensions", home / ".cursor" / "extensions", home / ".windsurf" / "extensions"):
        if not base.is_dir():
            continue
        try:
            for entry in base.iterdir():
                if entry.is_dir():
                    found.add(entry.name.lower())
        except OSError:
            continue
    return found


def _has_vscode_ext(installed_exts: set[str], ext_id: str) -> bool:
    prefix = ext_id.lower() + "-"
    return any(name == ext_id.lower() or name.startswith(prefix) for name in installed_exts)


def detect_agents():
    """Escanea el sistema operativo real (binarios, apps, carpetas y extensiones IDE) para listar
    únicamente los agentes instalados en este ordenador junto con sus capacidades reales en Spec2Ship."""
    from app.modules.agents import profiles as agent_profiles
    from app.modules.agents.runner import _augmented_path
    from app.modules.integrations import mcps_service

    home = Path.home()
    search_path = _augmented_path()
    installed_exts = _installed_vscode_extensions(home)
    app_dirs = [Path("/Applications"), home / "Applications"]
    all_profs = agent_profiles.all_profiles()

    checks: dict[str, bool] = {}
    installed: list[dict] = []
    seen_profiles: set[str] = set()

    def _capabilities(name: str, prof: dict | None) -> tuple[dict[str, bool], str]:
        delivery = (prof or {}).get("id") or "manual"
        caps = {
            "instructions": bool((prof or {}).get("instructions_file")),
            "hook": bool((prof or {}).get("hook_file") and (prof or {}).get("hook_strategy") not in (None, "", "none")),
            "mcp": bool(mcps_service._agent_family(name, delivery)),
            "runner": bool(agent_profiles.default_runner_command(name)),
        }
        if caps["instructions"] and (caps["hook"] or caps["mcp"]):
            compat = "full"
        elif any(caps.values()):
            compat = "partial"
        else:
            compat = "manual"
        return caps, compat

    for spec in agent_profiles.SYSTEM_DETECTION_SPECS:
        key = spec["key"]
        pid = spec["profile_id"]
        prof = all_profs.get(pid)
        seen_profiles.add(pid)
        evidence = ""

        for b in spec.get("bins") or []:
            if shutil.which(b, path=search_path):
                evidence = f"CLI {b}"
                break
        if not evidence:
            for app_name in spec.get("apps") or []:
                if any((d / app_name).exists() for d in app_dirs):
                    evidence = app_name
                    break
        if not evidence:
            for ext in spec.get("vscode_exts") or []:
                if _has_vscode_ext(installed_exts, ext):
                    evidence = f"Extensión {ext}"
                    break
        if not evidence:
            for rel in spec.get("paths") or []:
                if Path(rel).expanduser().exists():
                    evidence = rel
                    break

        found = bool(evidence)
        checks[key] = found
        if found and prof:
            caps, compat = _capabilities(prof["name"], prof)
            installed.append({
                "id": key,
                "profile_id": pid,
                "name": prof["name"],
                "role": prof.get("role") or "",
                "color": prof.get("color") or "#8B93A1",
                "delivery": pid,
                "evidence": evidence,
                "capabilities": caps,
                "compatibility": compat,
            })

    # Perfiles personalizados en ~/.ai-orchestrator/agents/*.json detectables en disco
    for pid, prof in all_profs.items():
        if pid in seen_profiles:
            continue
        evidence = ""
        for rel in prof.get("detect_files") or []:
            if Path(rel).expanduser().exists():
                evidence = rel
                break
        if evidence:
            checks[pid] = True
            caps, compat = _capabilities(prof["name"], prof)
            installed.append({
                "id": pid,
                "profile_id": pid,
                "name": prof["name"],
                "role": prof.get("role") or "",
                "color": prof.get("color") or "#8B93A1",
                "delivery": pid,
                "evidence": evidence,
                "capabilities": caps,
                "compatibility": compat,
            })

    return {"detected": checks, "installed": installed}


def _owner(path: Path, registered: dict[str, dict]) -> dict | None:
    """Proyecto registrado que contiene `path` (el más interno), sin contar el propio `path`."""
    best = None
    for root_path, proj in registered.items():
        root = Path(root_path)
        if path != root and root in path.parents and (not best or len(root_path) > len(best[0])):
            best = (root_path, proj)
    return {"id": best[1]["id"], "name": best[1]["name"]} if best else None


def scan(body: ScanIn):
    """Carpetas candidatas a proyecto dentro de `path`. S2S-110: las que están dentro de un proyecto ya registrado
    llevan `inside` (son partes de él, p. ej. backend/ y frontend/ de un monorepo) y la respuesta indica si la propia
    carpeta escaneada ya es un proyecto registrado (`root_project`) o lo parece (`root_markers`), para sugerir escanear
    la carpeta superior."""
    root = Path(body.path).expanduser().resolve()
    if not root.is_dir():
        raise HTTPException(400, f"No existe la carpeta {root}")
    with session() as conn:
        registered = {str(Path(r["path"]).expanduser().resolve()): r
                      for r in rows(conn.execute("SELECT id, name, path FROM projects"))}
    from app.db.upgrade import compute_repo_key
    from app.modules.memory_graph.sync import detect as detect_analyzer
    from app.modules.projects.logical_service import detect_layer_kind
    from app.modules.projects.service import find_project_icon
    found = []
    for d in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".") and p.name not in SKIP):
        markers = [m for m in MARKERS if (d / m).exists()]
        reg = registered.get(str(d))
        reg_id = reg["id"] if reg else None
        st_label = _stack(d)
        det_an = detect_analyzer(d)
        found.append({
            "name": d.name, "path": str(d), "stack": st_label, "markers": markers,
            "detected_analyzer": det_an,
            "layer_kind": detect_layer_kind(det_an, st_label),
            "repo_key": compute_repo_key(str(d)),
            "registered": reg is not None, "project_id": reg_id,
            "inside": None if reg else _owner(d, registered),
            "has_icon": find_project_icon(reg_id or "", str(d)) is not None,
            "hint": "" if markers else "sin manifiesto de proyecto",
        })
    root_reg = registered.get(str(root))
    root_project = ({"id": root_reg["id"], "name": root_reg["name"]} if root_reg else _owner(root, registered))
    return {"root": str(root), "found": found, "root_project": root_project,
            "root_markers": [m for m in MARKERS if (root / m).exists()], "parent": str(root.parent)}


def onboarding_icon(path: str):
    """Sirve el icono detectado para un directorio escaneado en onboarding antes de registrarlo."""
    from app.modules.projects.service import find_project_icon
    p = Path(path).expanduser().resolve()
    if not p.is_dir():
        raise HTTPException(404, "Proyecto sin icono")
    icon = find_project_icon("", str(p))
    if not icon:
        raise HTTPException(404, "Proyecto sin icono")
    return FileResponse(icon)


def register(body: RegisterIn):
    created, skipped = [], []
    with session() as conn:
        existing = rows(conn.execute("SELECT id, path, color FROM projects"))
        paths = {p["path"] for p in existing}
        ids = {p["id"] for p in existing}
        used = [p["color"] for p in existing if p["color"]]
        for item in body.projects:
            path = str(Path(item.path).expanduser().resolve())
            if path in paths or not Path(path).is_dir():
                skipped.append(item.name)
                continue
            pid = slugify(item.name)
            while pid in ids:
                pid += "-2"
            color = next((c for c in PALETTE if c not in used), PALETTE[len(used) % len(PALETTE)])
            used.append(color)
            ts = now()
            from app.core.config import DEFAULT_METHODOLOGY_KEY, METHODOLOGY_CATALOG
            from app.modules.memory_graph.sync import registry as _reg
            analyzer = item.analyzer if item.analyzer in ("auto", "manual", *_reg()) else "auto"
            mkey = item.methodology_key if item.methodology_key in METHODOLOGY_CATALOG else DEFAULT_METHODOLOGY_KEY
            conn.execute("INSERT INTO projects(id,name,path,description,stack,color,analyzer,methodology_key,created_at,updated_at)"
                         " VALUES(?,?,?,?,?,?,?,?,?,?)", (pid, item.name, path, "", item.stack, color, analyzer, mkey, ts, ts))
            d = PROJECTS_DIR / pid
            (d / "context").mkdir(parents=True, exist_ok=True)
            (d / "project.json").write_text(json.dumps({"id": pid, "name": item.name, "path": path, "description": "",
                                                        "stack": item.stack, "color": color, "analyzer": analyzer}, indent=2, ensure_ascii=False),
                                                encoding="utf-8")
            ids.add(pid)
            paths.add(path)
            created.append({"id": pid, "name": item.name, "color": color})
    patch = {"onboarded": True}
    if body.workspace:
        patch["workspace"] = str(Path(body.workspace).expanduser())
    settings.update(patch)
    if created:
        publish("project.created", {"bulk": True, "ids": [c["id"] for c in created]})
    return {"created": created, "skipped": skipped}


# ---------------------------------------------------------------- reglas de partida
PACKS_DIR = Path(__file__).resolve().parents[2] / "templates" / "rules"


def _packs() -> list[dict]:
    meta = json.loads((PACKS_DIR / "packs.json").read_text(encoding="utf-8"))["packs"]
    for p in meta:
        p["files"] = [{"name": f.name, "preview": f.read_text(encoding="utf-8")}
                      for f in sorted((PACKS_DIR / p["id"]).glob("*.md"))] if (PACKS_DIR / p["id"]).is_dir() else []
    return meta


def rule_packs():
    """Paquetes de reglas iniciales (neutro, Flutter, web, Python) con vista previa de cada archivo."""
    return {"packs": _packs()}


class PackIn(BaseModel):
    pack: str
    project_id: Optional[str] = Field(None, description="vacío = reglas globales (core-rules)")


def apply_rule_pack(body: PackIn):
    """Copia el paquete en core-rules o en projects/<id>/rules. Nunca sobrescribe archivos existentes."""
    pack = next((p for p in _packs() if p["id"] == body.pack), None)
    if not pack:
        raise HTTPException(404, f"No existe el paquete «{body.pack}»")
    if body.project_id:
        with session() as conn:
            if not conn.execute("SELECT 1 FROM projects WHERE id=?", (body.project_id,)).fetchone():
                raise HTTPException(404, f"Proyecto '{body.project_id}' no existe")
        dest = PROJECTS_DIR / body.project_id / "rules"
    else:
        dest = ORCH_ROOT / "core-rules"
    dest.mkdir(parents=True, exist_ok=True)
    created, skipped = [], []
    for f in pack["files"]:
        target = dest / f["name"]
        if target.exists():
            skipped.append(target.relative_to(ORCH_ROOT).as_posix())
        else:
            target.write_text(f["preview"], encoding="utf-8")
            created.append(target.relative_to(ORCH_ROOT).as_posix())
    if created:
        try:
            from app.modules.memory_graph import sync as graph_sync

            with session() as conn:
                if body.project_id:
                    projs = rows(conn.execute("SELECT * FROM projects WHERE id=?", (body.project_id,)))
                else:
                    projs = rows(conn.execute("SELECT * FROM projects"))
                if projs:
                    graph_sync.sync_knowledge_assets(conn, projs)
        except Exception:  # noqa: BLE001
            pass
    publish("doc.updated", {"created": created})
    return {"pack": body.pack, "created": created, "skipped": skipped}
