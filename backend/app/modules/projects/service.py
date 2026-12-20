import json
import re
import shutil

from pathlib import Path
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.core.config import PROJECTS_DIR
from .repository import session, now, row, rows
from app.core.events import publish
from app.shared.schemas import ProjectIn, ProjectPatch



def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "project"


def _write_meta(p: dict) -> None:
    d = PROJECTS_DIR / p["id"]
    d.mkdir(parents=True, exist_ok=True)
    meta = {k: p[k] for k in ("id", "name", "path", "description", "stack", "color")}
    (d / "project.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")


def _check_connection(conn_id: str | None) -> None:
    from app.modules.integrations import git_connections
    if conn_id and git_connections.get(conn_id) is None:
        raise HTTPException(400, f"No existe la conexión «{conn_id}»: créala en Ajustes › Integraciones")


def get_project_or_404(conn, project_id: str) -> dict:
    p = row(conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone())
    if not p:
        raise HTTPException(404, f"Proyecto '{project_id}' no existe")
    return p


def _detect(path: str) -> str:
    """Tecnología detectada para el analizador «auto» (flutter, js, python o manual)."""
    from pathlib import Path as _P
    from app.modules.memory_graph.sync import detect
    return detect(_P(path)) if _P(path).is_dir() else "manual"


_ICON_CANDIDATES = (
    "frontend/public/favicon.svg",
    "frontend/public/logo.svg",
    "frontend/public/logo.png",
    "frontend/public/icon.svg",
    "frontend/public/icon.png",
    "public/favicon.svg",
    "public/logo.svg",
    "public/logo.png",
    "public/icon.svg",
    "public/icon.png",
    "public/favicon.png",
    "src/assets/logo.svg",
    "src/assets/logo.png",
    "app/icon.svg",
    "app/icon.png",
    "static/favicon.svg",
    "static/logo.svg",
    "static/logo.png",
    "logo.svg",
    "logo.png",
    "icon.svg",
    "icon.png",
    "favicon.svg",
    "assets/icon/icon.png",
    "assets/icons/icon.png",
    "assets/images/logo.png",
    "assets/images/app_icon.png",
    "assets/logo.png",
    "assets/icon.png",
    "web/icons/Icon-192.png",
    "web/favicon.png",
    "android/app/src/main/res/mipmap-xxxhdpi/ic_launcher.png",
    "android/app/src/main/res/mipmap-xxhdpi/ic_launcher.png",
    "android/app/src/main/res/mipmap-xhdpi/ic_launcher.png",
    "ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-60x60@3x.png",
)

_ICON_SKIP_DIRS = {
    ".git", "node_modules", "build", "dist", ".venv", "venv", "target", "Pods",
    ".dart_tool", ".next", ".nuxt", "vendor", "__pycache__", ".idea", ".vscode",
    "coverage", "out", ".gradle", ".cache", "DerivedData", "tmp", "temp",
    "test", "tests", "__tests__",
}
_ICON_NAME_RE = re.compile(
    r"^(app[-_]?icon|ic[-_]?launcher|logo|icon|brand|favicon|isotipo|isotype)([._-].*)?\.(svg|png|webp|ico)$",
    re.IGNORECASE,
)
_ICON_EXT_RANK = {".svg": 0, ".png": 1, ".webp": 2, ".ico": 3}


def _scan_repo_icon(root: Path, max_depth: int = 4, max_dirs: int = 400) -> Path | None:
    """Búsqueda superficial y acotada de un icono/logo representativo en cualquier tipo de repo."""
    queue: list[tuple[Path, int]] = [(root, 0)]
    visited = 0
    best: tuple[tuple[int, int, int, int, str], Path] | None = None
    while queue and visited < max_dirs:
        cur, depth = queue.pop(0)
        visited += 1
        try:
            entries = sorted(cur.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for entry in entries:
            name = entry.name
            if entry.is_dir():
                if depth < max_depth and not name.startswith(".") and name not in _ICON_SKIP_DIRS:
                    queue.append((entry, depth + 1))
                continue
            m = _ICON_NAME_RE.match(name)
            if not m or not entry.is_file():
                continue
            ext_rank = _ICON_EXT_RANK.get(entry.suffix.lower(), 9)
            exact_rank = 0 if not m.group(2) else 1
            score = (ext_rank, exact_rank, depth, len(name), str(entry))
            if best is None or score < best[0]:
                best = (score, entry)
    return best[1] if best else None


_IMAGE_EXTS = {".svg", ".png", ".webp", ".jpg", ".jpeg", ".ico"}
_IMAGE_FOLDERS = (
    "assets",
    "images",
    "img",
    "media",
    "icons",
    "public",
    "frontend/public",
    "src/assets",
    "static",
    "web",
    "resources",
    "res",
    "docs/images",
    "lib/assets",
    "app/assets",
    "client/public",
    "client/src/assets",
)
_IMAGE_DIR_TOKENS = (
    "image", "img", "asset", "media", "icon", "logo", "brand",
    "graphic", "picture", "photo", "drawable", "mipmap",
)


class ProjectIconIn(BaseModel):
    rel_path: str


def _custom_asset(project_id: str, stem: str) -> Path | None:
    if not project_id:
        return None
    for ext in ("svg", "png", "webp", "jpg", "jpeg", "ico"):
        custom = PROJECTS_DIR / project_id / f"{stem}.{ext}"
        if custom.is_file():
            return custom
    return None


def _custom_icon(project_id: str) -> Path | None:
    return _custom_asset(project_id, "icon")


def find_project_icon(project_id: str, repo_path: str = "") -> Path | None:
    """Localiza el icono representativo de un proyecto (personalizado o detectado en su repo)."""
    custom = _custom_asset(project_id, "icon")
    if custom:
        return custom
    if repo_path:
        root = Path(repo_path)
        if root.is_dir():
            for rel in _ICON_CANDIDATES:
                cand = root / rel
                if cand.is_file():
                    return cand
            return _scan_repo_icon(root)
    return None


def find_project_report_icon(project_id: str, repo_path: str = "") -> Path | None:
    """Localiza el isotipo para reportes del proyecto (personalizado o respaldo al icono del proyecto)."""
    custom = _custom_asset(project_id, "report_icon")
    if custom:
        return custom
    return find_project_icon(project_id, repo_path)


def _file_version(path: Path | None) -> int | None:
    if not path:
        return None
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return None


def _icon_meta(project_id: str, repo_path: str = "") -> dict:
    custom_icon = _custom_asset(project_id, "icon")
    icon = custom_icon or find_project_icon(project_id, repo_path)
    custom_report = _custom_asset(project_id, "report_icon")
    report_icon = custom_report or icon
    return {
        "has_icon": icon is not None,
        "icon_version": _file_version(icon),
        "custom_icon": custom_icon is not None,
        "has_report_icon": report_icon is not None,
        "report_icon_version": _file_version(report_icon),
        "custom_report_icon": custom_report is not None,
    }


def _safe_repo_image(repo_path: str, rel_path: str) -> Path:
    if not repo_path or not rel_path:
        raise HTTPException(400, "Imagen no válida")
    root = Path(repo_path).resolve()
    target = (root / rel_path).resolve()
    if not target.is_relative_to(root) or not target.is_file() or target.suffix.lower() not in _IMAGE_EXTS:
        raise HTTPException(404, "Imagen no encontrada en el proyecto")
    return target


def _is_image_dir_name(name: str) -> bool:
    low = name.lower()
    return any(tok in low for tok in _IMAGE_DIR_TOKENS)


def _list_repo_images(repo_path: str, limit: int = 300) -> list[dict]:
    """Escanea recursivamente todas las subcarpetas de imágenes/assets del proyecto."""
    if not repo_path:
        return []
    root = Path(repo_path).resolve()
    if not root.is_dir():
        return []
    seen: set[str] = set()
    scanned_dirs: set[Path] = set()
    items: list[dict] = []

    def add_file(f: Path, priority: int) -> None:
        if len(items) >= limit or f.suffix.lower() not in _IMAGE_EXTS or not f.is_file():
            return
        try:
            st = f.stat()
        except OSError:
            return
        if st.st_size <= 0 or st.st_size > 10 * 1024 * 1024:
            return
        try:
            rel = f.resolve().relative_to(root).as_posix()
        except ValueError:
            return
        if rel in seen:
            return
        seen.add(rel)
        folder = Path(rel).parent.as_posix()
        items.append({
            "rel_path": rel,
            "name": f.name,
            "folder": "" if folder == "." else folder,
            "ext": f.suffix.lower().lstrip("."),
            "size": st.st_size,
            "_prio": priority,
        })

    def walk_all_subdirs(start_dir: Path, priority: int) -> None:
        """Recorre todas las subcarpetas de un directorio de imágenes/assets sin límite bajo de profundidad."""
        resolved = start_dir.resolve()
        if resolved in scanned_dirs or not resolved.is_dir():
            return
        queue: list[Path] = [resolved]
        visited = 0
        while queue and visited < 800 and len(items) < limit:
            cur = queue.pop(0)
            if cur in scanned_dirs:
                continue
            scanned_dirs.add(cur)
            visited += 1
            try:
                entries = sorted(cur.iterdir(), key=lambda p: p.name.lower())
            except OSError:
                continue
            for entry in entries:
                if entry.is_dir():
                    if not entry.name.startswith(".") and entry.name not in _ICON_SKIP_DIRS:
                        queue.append(entry.resolve())
                else:
                    add_file(entry, priority)

    # 1. Recorrer completamente todas las subrutas de las carpetas conocidas de imágenes/assets
    for rel_dir in _IMAGE_FOLDERS:
        d = root / rel_dir
        if d.is_dir():
            walk_all_subdirs(d, 0)

    # 2. Descubrir cualquier otra carpeta de imágenes/assets anidada en el repo y recorrer todas sus subrutas
    if len(items) < limit:
        queue: list[tuple[Path, int]] = [(root, 0)]
        visited = 0
        while queue and visited < 600 and len(items) < limit:
            cur, depth = queue.pop(0)
            visited += 1
            try:
                entries = sorted(cur.iterdir(), key=lambda p: p.name.lower())
            except OSError:
                continue
            for entry in entries:
                if entry.is_dir():
                    if entry.name.startswith(".") or entry.name in _ICON_SKIP_DIRS:
                        continue
                    if _is_image_dir_name(entry.name):
                        walk_all_subdirs(entry, 0)
                    elif depth < 5:
                        queue.append((entry, depth + 1))
                elif depth <= 2:
                    add_file(entry, 1)

    items.sort(key=lambda x: (x["_prio"], x["folder"], _ICON_EXT_RANK.get("." + x["ext"], 9), x["name"].lower()))
    for x in items:
        x.pop("_prio", None)
    return items


def list_projects():
    with session() as conn:
        projects = rows(conn.execute("SELECT * FROM projects ORDER BY name"))
        counts = conn.execute(
            "SELECT project_id, status, COUNT(*) n FROM tasks WHERE parent_id IS NULL AND deleted_at IS NULL GROUP BY project_id, status")
        by = {}
        for r in counts:
            by.setdefault(r["project_id"], {})[r["status"]] = r["n"]
        for p in projects:
            p["task_counts"] = by.get(p["id"], {})
            p["context_dir"] = str(PROJECTS_DIR / p["id"])
            p["detected_analyzer"] = _detect(p["path"])
            p.update(_icon_meta(p["id"], p["path"]))
        return projects


def list_methodologies():
    """Catálogo de metodologías soportadas para alta y autoconfiguración de proyectos."""
    from app.core.config import DEFAULT_METHODOLOGY_KEY, METHODOLOGY_CATALOG
    return {"default": DEFAULT_METHODOLOGY_KEY, "methodologies": list(METHODOLOGY_CATALOG.values())}


def _validate_methodology(key: str | None) -> str:
    from app.core.config import DEFAULT_METHODOLOGY_KEY, METHODOLOGY_CATALOG
    mkey = (key or DEFAULT_METHODOLOGY_KEY).strip()
    if mkey not in METHODOLOGY_CATALOG:
        raise HTTPException(400, f"Metodología desconocida: {mkey}")
    return mkey


def create_project(body: ProjectIn):
    _check_connection(body.repo_connection)
    mkey = _validate_methodology(body.methodology_key)
    mcfg = json.dumps(body.methodology_config or {}, ensure_ascii=False)
    pid = body.id or slugify(body.name)
    ts = now()
    with session() as conn:
        if conn.execute("SELECT 1 FROM projects WHERE id=? OR path=?", (pid, body.path)).fetchone():
            raise HTTPException(409, "Ya existe un proyecto con ese id o ruta")
        conn.execute(
            "INSERT INTO projects(id,name,path,description,stack,color,analyzer,repo_connection,methodology_key,methodology_config,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (pid, body.name, body.path, body.description, body.stack, body.color, body.analyzer, body.repo_connection, mkey, mcfg, ts, ts))
        p = get_project_or_404(conn, pid)
    _write_meta(p)
    from app.modules.tasks.git_guard import ensure_for_project
    ensure_for_project(p)  # S2S-108: si la protección de commits está activada, también para este proyecto
    publish("project.created", p)
    return p


def get_project_icon(project_id: str):
    with session() as conn:
        p = get_project_or_404(conn, project_id)
    icon = find_project_icon(project_id, p["path"])
    if not icon:
        raise HTTPException(404, f"Proyecto '{project_id}' no tiene icono")
    return FileResponse(icon)


def get_project_report_icon(project_id: str):
    with session() as conn:
        p = get_project_or_404(conn, project_id)
    icon = find_project_report_icon(project_id, p["path"])
    if not icon:
        raise HTTPException(404, "Proyecto sin icono")
    return FileResponse(icon)


def list_project_images(project_id: str):
    with session() as conn:
        p = get_project_or_404(conn, project_id)
    return {
        "images": _list_repo_images(p["path"]),
        **_icon_meta(project_id, p["path"]),
    }


def get_project_image(project_id: str, rel: str):
    with session() as conn:
        p = get_project_or_404(conn, project_id)
    return FileResponse(_safe_repo_image(p["path"], rel))


def _save_custom_asset(project_id: str, repo_path: str, stem: str, rel_path: str) -> dict:
    src = _safe_repo_image(repo_path, rel_path)
    dest_dir = PROJECTS_DIR / project_id
    dest_dir.mkdir(parents=True, exist_ok=True)
    for ext in ("svg", "png", "webp", "jpg", "jpeg", "ico"):
        old = dest_dir / f"{stem}.{ext}"
        if old.is_file():
            old.unlink()
    dest = dest_dir / f"{stem}{src.suffix.lower()}"
    shutil.copy2(src, dest)
    meta = _icon_meta(project_id, repo_path)
    publish("project.updated", {"id": project_id, **meta})
    return {"ok": True, **meta}


def _delete_custom_asset(project_id: str, repo_path: str, stem: str) -> dict:
    dest_dir = PROJECTS_DIR / project_id
    for ext in ("svg", "png", "webp", "jpg", "jpeg", "ico"):
        old = dest_dir / f"{stem}.{ext}"
        if old.is_file():
            old.unlink()
    meta = _icon_meta(project_id, repo_path)
    publish("project.updated", {"id": project_id, **meta})
    return {"ok": True, **meta}


def set_project_icon(project_id: str, body: ProjectIconIn):
    with session() as conn:
        p = get_project_or_404(conn, project_id)
    return _save_custom_asset(project_id, p["path"], "icon", body.rel_path)


def reset_project_icon(project_id: str):
    with session() as conn:
        p = get_project_or_404(conn, project_id)
    return _delete_custom_asset(project_id, p["path"], "icon")


def set_project_report_icon(project_id: str, body: ProjectIconIn):
    with session() as conn:
        p = get_project_or_404(conn, project_id)
    return _save_custom_asset(project_id, p["path"], "report_icon", body.rel_path)


def reset_project_report_icon(project_id: str):
    with session() as conn:
        p = get_project_or_404(conn, project_id)
    return _delete_custom_asset(project_id, p["path"], "report_icon")


def get_project(project_id: str):
    with session() as conn:
        p = get_project_or_404(conn, project_id)
        p["task_counts"] = {r["status"]: r["n"] for r in conn.execute(
            "SELECT status, COUNT(*) n FROM tasks WHERE project_id=? AND parent_id IS NULL AND deleted_at IS NULL GROUP BY status",
            (project_id,))}
        p["context_dir"] = str(PROJECTS_DIR / project_id)
        p["detected_analyzer"] = _detect(p["path"])
        p.update(_icon_meta(p["id"], p["path"]))
        return p


def update_project(project_id: str, body: ProjectPatch):
    changes = body.model_dump(exclude_none=True)
    phase_policy = changes.pop("phase_policy", None)
    _check_connection(changes.get("repo_connection"))
    if "methodology_key" in changes:
        changes["methodology_key"] = _validate_methodology(changes["methodology_key"])
    with session() as conn:
        cur = get_project_or_404(conn, project_id)
        if phase_policy is not None:
            base_cfg = cur.get("methodology_config")
            if isinstance(base_cfg, str):
                try:
                    base_cfg = json.loads(base_cfg)
                except ValueError:
                    base_cfg = {}
            merged_cfg = {**(base_cfg if isinstance(base_cfg, dict) else {}), **(changes.get("methodology_config") or {}), "phase_policy": phase_policy}
            changes["methodology_config"] = merged_cfg
        if "methodology_config" in changes:
            changes["methodology_config"] = json.dumps(changes["methodology_config"], ensure_ascii=False)
        if changes:
            sets = ", ".join(f"{k}=?" for k in changes)
            conn.execute(f"UPDATE projects SET {sets}, updated_at=? WHERE id=?",
                         (*changes.values(), now(), project_id))
        p = get_project_or_404(conn, project_id)
    _write_meta(p)
    publish("project.updated", p)
    return p


def delete_project(project_id: str, purge_files: bool = False):
    """Elimina un proyecto y su conocimiento privado en BD, preservando contratos canónicos compartidos."""
    from app.core import settings as _settings

    pnode = f"project:{project_id}"
    preserved_shared = 0
    with session() as conn:
        get_project_or_404(conn, project_id)

        # Preservar nodos canónicos compartidos (contratos/eventos/paquetes) vinculados a otros proyectos activos
        # para evitar que ON DELETE CASCADE destruya trazabilidad cross-project o alertas orphaned_consumer.
        owned_nodes = rows(
            conn.execute(
                "SELECT id, type, node_kind, direction FROM graph_nodes WHERE project_id=? AND type != 'project'",
                (project_id,),
            )
        )
        for n in owned_nodes:
            nid = n["id"]
            edges = rows(
                conn.execute(
                    "SELECT source, target, type FROM graph_edges WHERE source=? OR target=?",
                    (nid, nid),
                )
            )
            other_exposers: list[str] = []
            other_consumers: list[str] = []
            for e in edges:
                other = e["target"] if e["source"] == nid else e["source"]
                if other == pnode:
                    continue
                if other.startswith("project:"):
                    opid = other[8:]
                    if opid != project_id:
                        if e["type"] == "EXPOSES":
                            other_exposers.append(opid)
                        elif e["type"] == "CONSUMES":
                            other_consumers.append(opid)
                        else:
                            other_consumers.append(opid)
                else:
                    onode = row(conn.execute("SELECT project_id FROM graph_nodes WHERE id=?", (other,)).fetchone())
                    opid = onode.get("project_id") if onode else None
                    if opid and opid != project_id:
                        other_consumers.append(opid)

            if other_exposers or other_consumers:
                new_owner = other_exposers[0] if other_exposers else other_consumers[0]
                new_dir = "exposes" if other_exposers else "consumes"
                conn.execute(
                    "UPDATE graph_nodes SET project_id=?, direction=?, updated_at=? WHERE id=?",
                    (new_owner, new_dir, now(), nid),
                )
                preserved_shared += 1

        conn.execute("DELETE FROM projects WHERE id=?", (project_id,))

    # Limpia referencias residuales en hidden_projects si el proyecto estaba oculto
    cfg = _settings.load()
    hidden = list(cfg.get("hidden_projects") or [])
    if project_id in hidden:
        _settings.update({"hidden_projects": [h for h in hidden if h != project_id]})

    if purge_files:
        shutil.rmtree(PROJECTS_DIR / project_id, ignore_errors=True)
    publish("project.deleted", {"id": project_id, "preserved_shared_nodes": preserved_shared})
    publish("graph.updated", {"project_id": project_id, "deleted": True})
    return {
        "deleted": project_id,
        "files_purged": purge_files,
        "preserved_shared_nodes": preserved_shared,
    }


class BootstrapIn(BaseModel):
    install_agents: bool = True
    write_map_to_repo: bool = False


def bootstrap_project(project_id: str, body: BootstrapIn = BootstrapIn()):
    """Prepara un proyecto recién añadido sin scripts manuales: PROJECT_MAP, grafo + contratos, MCP e instrucciones/hooks."""
    from app.core import settings as _settings
    from app.shared.schemas import ProjectMapIn
    from app.modules.memory_graph import ingest as graph_ingest
    from app.modules.memory_graph import sync as graph_sync
    from app.modules.integrations import mcps_service
    from app.modules.agents import hooks
    from app.modules.agents import instructions
    from app.modules.actions.handlers_service import regenerate_project_map

    with session() as conn:
        p = get_project_or_404(conn, project_id)

    warnings: list[str] = []
    map_ok = False
    graph_ok = False
    contracts_ingested = 0
    mcp_bootstrap: dict | None = None
    agents_configured: list[dict] = []

    try:
        regenerate_project_map(ProjectMapIn(project_id=project_id, write_to_repo=body.write_map_to_repo))
        map_ok = True
    except Exception as e:  # noqa: BLE001
        warnings.append(f"project_map: {e}")

    try:
        with session() as conn:
            graph_sync.sync(conn, [p])
        graph_ok = True
        publish("graph.updated", {"project_id": project_id})
    except Exception as e:  # noqa: BLE001
        warnings.append(f"graph_sync: {e}")

    try:
        ing = graph_ingest.ingest_contracts(graph_ingest.IngestIn(project_id=project_id, scan_repo=True))
        contracts_ingested = int(ing.get("contracts_detected") or 0)
    except Exception as e:  # noqa: BLE001
        warnings.append(f"graph_ingest: {e}")

    if body.install_agents:
        try:
            mcp_bootstrap = mcps_service.ensure_memory_graph_mcp(
                mcps_service.BootstrapMemoryMcpIn(install_agents=False)
            )
        except Exception as e:  # noqa: BLE001
            warnings.append(f"mcp_bootstrap: {e}")

        for ag in _settings.load().get("agents") or []:
            name = ag.get("name") or ""
            delivery = ag.get("delivery") or "manual"
            if not name or delivery in ("manual", "none"):
                continue
            entry: dict[str, object] = {
                "name": name,
                "delivery": delivery,
                "instructions": None,
                "hook": None,
                "mcp": None,
            }
            try:
                res_i = instructions.apply(delivery, name, install=True, force=False)
                entry["instructions"] = res_i.get("status")
            except PermissionError:
                entry["instructions"] = "manual"
            except (ValueError, OSError) as e:
                warnings.append(f"{name} instructions: {e}")
            try:
                res_h = hooks.apply(delivery, name, install=True)
                entry["hook"] = "installed" if res_h.get("changes") or hooks.is_installed(delivery, name) else "unchanged"
            except (ValueError, OSError) as e:
                warnings.append(f"{name} hook: {e}")
            try:
                res_m = mcps_service.install_mcp_to_agent(
                    "spec2ship-memory-graph",
                    mcps_service.InstallAgentMcpIn(agent=name, overwrite=True),
                )
                entry["mcp"] = "installed" if res_m.get("installed") else "skipped"
            except (HTTPException, ValueError, OSError) as e:
                detail = e.detail if isinstance(e, HTTPException) else str(e)
                warnings.append(f"{name} mcp: {detail}")
            agents_configured.append(entry)

    from app.core.config import DEFAULT_METHODOLOGY_KEY, METHODOLOGY_CATALOG
    # Si el repositorio pertenece a un proyecto lógico, su metodología efectiva sale del proyecto lógico
    mkey = p.get("methodology_key") or DEFAULT_METHODOLOGY_KEY
    mcfg = p.get("methodology_config") if isinstance(p.get("methodology_config"), dict) else {}
    logical_name = ""
    if p.get("logical_project_id"):
        with session() as conn:
            lp = row(conn.execute(
                "SELECT name, methodology_key, methodology_config FROM logical_projects WHERE id=?",
                (p["logical_project_id"],),
            ).fetchone())
        if lp:
            logical_name = lp.get("name") or ""
            mkey = lp.get("methodology_key") or mkey
            if isinstance(lp.get("methodology_config"), dict) and lp["methodology_config"]:
                mcfg = lp["methodology_config"]
    mbase = METHODOLOGY_CATALOG.get(mkey, METHODOLOGY_CATALOG[DEFAULT_METHODOLOGY_KEY])
    methodology = {**mbase, "config": mcfg}

    # Autoconfiguración de regla operativa por metodología sin sobrescribir cambios manuales
    meth_rule_file = PROJECTS_DIR / project_id / "rules" / "00-methodology.md"
    meth_rule_created = False
    if not meth_rule_file.exists():
        meth_rule_file.parent.mkdir(parents=True, exist_ok=True)
        stages_md = " -> ".join(methodology["stages"])
        arts_md = ", ".join(f"`{a}`" for a in methodology["required_artifacts"])
        by_stage = methodology.get("artifacts_by_stage") or {}
        by_stage_lines = "\n".join(
            f"  - `{st}`: " + ", ".join(f"`{a}`" for a in arts)
            for st, arts in by_stage.items()
        )
        skills_md = ", ".join(f"`{s}`" for s in (methodology.get("recommended_skills") or []))
        header_extra = f" (proyecto lógico: **{logical_name}**)" if logical_name else ""
        body_md = (
            f"# Metodología del proyecto: {methodology['name']} (`{mkey}`){header_extra}\n\n"
            f"- **Etapas activas:** {stages_md}\n"
            f"- **Artefactos requeridos:** {arts_md}\n"
            + (f"- **Artefactos por etapa:**\n{by_stage_lines}\n" if by_stage_lines else "")
            + (f"- **Skills recomendadas:** {skills_md}\n" if skills_md else "")
            + (f"- **Guía de planificación:** {methodology['planning_guide']}\n" if methodology.get("planning_guide") else "")
            + f"- **Revisión de plan obligatoria:** {'Sí' if methodology.get('require_plan_review') else 'No'}\n"
            + f"- **Reporte QA obligatorio:** {'Sí' if methodology.get('require_qa_report') else 'No'}\n"
        )
        meth_rule_file.write_text(body_md, encoding="utf-8")
        meth_rule_created = True
        try:
            with session() as conn:
                graph_sync.sync_knowledge_assets(conn, [p])
        except Exception as e:  # noqa: BLE001
            warnings.append(f"knowledge_sync: {e}")

    publish("project.updated", {"id": project_id, "bootstrapped": True})
    return {
        "project_id": project_id,
        "project_map": map_ok,
        "graph_synced": graph_ok,
        "contracts_ingested": contracts_ingested,
        "mcp_memory_graph": mcp_bootstrap,
        "methodology": methodology,
        "methodology_rule_created": meth_rule_created,
        "agents_configured": agents_configured,
        "warnings": warnings,
    }
