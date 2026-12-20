"""Inventario e importación de skills: globales, por proyecto, desde agentes, repos, URL o comando."""
import io
import json
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Optional

import yaml
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.config import HOME, ORCH_ROOT, PROJECTS_DIR, SKILLS_DIR, SYSTEM_SKILL_DIRS
from .repository import session, rows
from app.core.events import publish, publish_agent_activity


FRONTMATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n?", re.S)
TRIGGER_PATTERNS = [
    re.compile(r"(?:Triggers?(?: on| when)?|Use (?:this skill )?(?:when|whenever|for)|Use it when|Usar cuando|Úsala cuando|Se activa cuando)\s*[:\-—]?\s*(.+?)(?:\.\s|$)", re.I),
]
_DANGEROUS_SHELL = re.compile(r"[;&|`$><\n\r]")

_AGENT_SKILL_DIRS: dict[str, list[Path]] = {
    "antigravity": [
        HOME / ".gemini" / "antigravity" / "skills",
        HOME / ".gemini" / "antigravity" / "builtin" / "skills",
        HOME / ".agents" / "skills",
    ],
    "claude": [HOME / ".claude" / "skills"],
    "opencode": [HOME / ".config" / "opencode" / "skills"],
    "cursor": [HOME / ".cursor" / "skills"],
    "windsurf": [HOME / ".codeium" / "windsurf" / "skills"],
    "gemini": [HOME / ".gemini" / "skills"],
    "codex": [HOME / ".codex" / "skills"],
    "copilot": [HOME / ".copilot" / "skills"],
}

_PROJECT_SKILL_SUBDIRS = (
    ".agents/skills",
    ".claude/skills",
    ".cursor/skills",
    ".gemini/skills",
    ".windsurf/skills",
    ".codex/skills",
    ".copilot/skills",
    ".spec2ship/skills",
    "skills",
)


def _slug_skill(name: str) -> str:
    return re.sub(r"[^a-z0-9_-]+", "-", str(name).lower()).strip("-_") or "skill"


def _agent_family(name: str, delivery: str = "") -> str:
    d = (delivery or "").lower()
    n = (name or "").lower()
    for fam in ("antigravity", "claude", "opencode", "cursor", "windsurf", "gemini", "codex", "copilot"):
        if fam in d or fam in n:
            return fam
    return ""


def _dest_base(project_id: Optional[str]) -> Path:
    if project_id and project_id != "global":
        with session() as conn:
            exists = conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone()
        if not exists:
            raise HTTPException(404, f"Proyecto '{project_id}' no existe")
        base = PROJECTS_DIR / project_id / "skills"
    else:
        base = SKILLS_DIR
    base.mkdir(parents=True, exist_ok=True)
    return base


def _record_lock(skill_name: str, source_label: str) -> None:
    lock_file = SKILLS_DIR / "skills-lock.json"
    SKILLS_DIR.mkdir(parents=True, exist_ok=True)
    data: dict[str, Any] = {"skills": {}}
    if lock_file.is_file():
        try:
            loaded = json.loads(lock_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except (json.JSONDecodeError, OSError):
            pass
    data.setdefault("skills", {})[skill_name] = {"source": source_label}
    lock_file.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _install_skill_dir(src_dir: Path, base: Path, source_label: str, overwrite: bool = False, forced_name: str = "") -> tuple[str, bool]:
    """Copia una carpeta que contiene SKILL.md al directorio destino. Devuelve (nombre, importada)."""
    skill_md = src_dir / "SKILL.md"
    if not skill_md.is_file():
        raise HTTPException(400, "No se encontró SKILL.md en el origen indicado")
    parsed = _parse(skill_md)
    raw_name = forced_name.strip() or str(parsed["meta"].get("name") or src_dir.name)
    slug = _slug_skill(raw_name)
    dest = base / slug
    if dest.exists():
        if not overwrite:
            return raw_name, False
        shutil.rmtree(dest)
    shutil.copytree(src_dir, dest, ignore=shutil.ignore_patterns(".git", "node_modules", ".DS_Store", "__pycache__"))
    _record_lock(raw_name, source_label)
    return raw_name, True


def _install_skill_markdown(md_text: str, base: Path, source_label: str, fallback_name: str, overwrite: bool = False) -> tuple[str, bool]:
    tmp_meta = {}
    m = FRONTMATTER.match(md_text)
    if m:
        try:
            tmp_meta = yaml.safe_load(m.group(1)) or {}
        except yaml.YAMLError:
            tmp_meta = {}
    raw_name = fallback_name.strip() or str(tmp_meta.get("name") or "imported-skill")
    slug = _slug_skill(raw_name)
    dest = base / slug
    if dest.exists():
        if not overwrite:
            return raw_name, False
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    if not FRONTMATTER.match(md_text):
        md_text = f"---\nname: {slug}\ndescription: Imported from {source_label}\n---\n\n{md_text}"
    (dest / "SKILL.md").write_text(md_text, encoding="utf-8")
    _record_lock(raw_name, source_label)
    return raw_name, True


def _scan_dir_skills(dirs: list[Path], installed_slugs: set[str]) -> list[dict]:
    found: list[dict] = []
    seen_slugs: set[str] = set()
    for base in dirs:
        if not base.is_dir():
            continue
        for skill_md in sorted(base.rglob("SKILL.md")):
            if any(part in {"node_modules", ".git", "build", "dist"} for part in skill_md.parts):
                continue
            parsed = _parse(skill_md)
            name = str(parsed["meta"].get("name") or skill_md.parent.name)
            slug = _slug_skill(name)
            if slug in seen_slugs:
                continue
            seen_slugs.add(slug)
            found.append({
                "slug": slug,
                "name": name,
                "description": parsed["description"],
                "triggers": parsed["triggers"],
                "already_installed": slug in installed_slugs,
                "_src_dir": str(skill_md.parent),
            })
    return found


def _collect_import_sources(extra_paths: list[str] | None = None) -> dict[str, list[dict]]:
    from app.core import settings as _settings
    installed_slugs = {_slug_skill(s["name"]) for s in _scan() if s["source"] in ("global", "project")}

    agents_out: list[dict] = []
    for ag in _settings.load().get("agents") or []:
        ag_name = str(ag.get("name") or "").strip()
        if not ag_name:
            continue
        fam = _agent_family(ag_name, str(ag.get("delivery") or ""))
        skills = _scan_dir_skills(_AGENT_SKILL_DIRS.get(fam, []), installed_slugs)
        agents_out.append({
            "name": ag_name,
            "color": ag.get("color") or "#7C7CF0",
            "skills": skills,
        })

    projects_out: list[dict] = []
    seen_roots: set[str] = set()
    with session() as conn:
        projs = rows(conn.execute("SELECT id, name, path, color FROM projects ORDER BY name"))
    for p in projs:
        root = Path(p["path"]).expanduser().resolve()
        seen_roots.add(str(root))
        dirs = [root / sub for sub in _PROJECT_SKILL_SUBDIRS if (root / sub).is_dir()]
        skills = _scan_dir_skills(dirs, installed_slugs)
        projects_out.append({
            "id": p["id"],
            "name": p["name"],
            "path": str(root),
            "color": p.get("color") or "#7C7CF0",
            "skills": skills,
        })

    for raw_p in extra_paths or []:
        rp = str(raw_p or "").strip()
        if not rp:
            continue
        root = Path(rp).expanduser().resolve()
        if not root.is_dir() or str(root) in seen_roots:
            continue
        seen_roots.add(str(root))
        dirs = [root / sub for sub in _PROJECT_SKILL_SUBDIRS if (root / sub).is_dir()]
        skills = _scan_dir_skills(dirs, installed_slugs)
        projects_out.append({
            "id": str(root),
            "name": root.name,
            "path": str(root),
            "color": "#7C7CF0",
            "unregistered": True,
            "skills": skills,
        })
    return {"agents": agents_out, "projects": projects_out}


def list_skill_sources(paths: Optional[str] = None):
    """Lista habilidades disponibles para importar desde agentes configurados y repositorios (registrados o `paths`)."""
    extra = [p.strip() for p in (paths or "").split(",") if p.strip()]
    raw = _collect_import_sources(extra_paths=extra)
    return {
        "agents": [
            {**a, "skills": [{k: v for k, v in s.items() if not k.startswith("_")} for s in a["skills"]]}
            for a in raw["agents"]
        ],
        "projects": [
            {**p, "skills": [{k: v for k, v in s.items() if not k.startswith("_")} for s in p["skills"]]}
            for p in raw["projects"]
        ],
    }


class ImportLocalSkillsIn(BaseModel):
    source_kind: str  # "agent" | "project" | "path"
    source_id: str    # nombre del agente, id del proyecto o ruta local
    slugs: list[str] = []
    target_project: Optional[str] = None
    overwrite: bool = False


def import_local_skills(body: ImportLocalSkillsIn):
    extra = [body.source_id] if body.source_kind in ("path", "project") and Path(body.source_id).expanduser().is_dir() else []
    raw = _collect_import_sources(extra_paths=extra)
    if body.source_kind == "agent":
        src = next((a for a in raw["agents"] if a["name"].lower() == body.source_id.strip().lower()), None)
        label = f"agent:{src['name']}" if src else ""
    elif body.source_kind in ("project", "path"):
        sid = body.source_id.strip()
        resolved = str(Path(sid).expanduser().resolve()) if Path(sid).expanduser().exists() else sid
        src = next((p for p in raw["projects"] if p["id"] in (sid, resolved) or p.get("path") == resolved), None)
        label = f"project:{src['name']}" if src else ""
    else:
        raise HTTPException(400, "Origen de importación no válido")
    if not src:
        raise HTTPException(404, "Origen no encontrado")

    wanted = set(body.slugs) if body.slugs else {s["slug"] for s in src["skills"]}
    chosen = [s for s in src["skills"] if s["slug"] in wanted]
    if not chosen:
        raise HTTPException(400, "Selecciona al menos una habilidad para importar")

    base = _dest_base(body.target_project)
    imported, skipped = [], []
    for item in chosen:
        name, ok = _install_skill_dir(Path(item["_src_dir"]), base, label, overwrite=body.overwrite)
        (imported if ok else skipped).append(name)

    publish("skill.updated", {"imported": imported, "source": label})
    return {"imported": imported, "skipped": skipped}


class ImportUrlSkillIn(BaseModel):
    url: str
    name: str = ""
    target_project: Optional[str] = None
    overwrite: bool = False


def _normalize_github_url(url: str) -> str:
    m = re.match(r"^https?://github\.com/([^/]+)/([^/]+)/blob/([^/]+)/(.+)$", url.strip())
    if m:
        owner, repo, branch, path = m.groups()
        return f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{path}"
    return url.strip()


def _import_from_url_impl(url: str, name: str, base: Path, overwrite: bool) -> tuple[list[str], list[str]]:
    u = url.strip()
    if not re.match(r"^https?://", u, re.I):
        raise HTTPException(400, "La URL debe empezar por http:// o https://")

    # Caso 1: URL de carpeta/repo GitHub (github.com/owner/repo o /tree/branch/subdir)
    gh_tree = re.match(r"^https?://github\.com/([^/]+)/([^/]+)(?:/tree/([^/]+)(?:/(.+))?)?/?$", u)
    if gh_tree and not u.endswith((".md", ".zip", ".tar.gz", ".tgz")):
        owner, repo, branch, subpath = gh_tree.groups()
        repo = repo.removesuffix(".git")
        candidates = []
        if branch and subpath:
            candidates.append(f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{subpath.rstrip('/')}/SKILL.md")
        elif branch:
            candidates.append(f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/SKILL.md")
        else:
            candidates.append(f"https://raw.githubusercontent.com/{owner}/{repo}/main/SKILL.md")
            candidates.append(f"https://raw.githubusercontent.com/{owner}/{repo}/master/SKILL.md")
        for cand in candidates:
            try:
                req = urllib.request.Request(cand, headers={"User-Agent": "Spec2Ship-Project-Assistant"})
                with urllib.request.urlopen(req, timeout=15) as resp:
                    text = resp.read().decode("utf-8", errors="replace")
                fallback = name or (Path(subpath).name if subpath else repo)
                n, ok = _install_skill_markdown(text, base, u, fallback, overwrite=overwrite)
                return ([n], []) if ok else ([], [n])
            except urllib.error.HTTPError:
                continue
        # Si no había SKILL.md en la raíz, intentar descargar el ZIP de la rama
        zip_branch = branch or "main"
        u = f"https://github.com/{owner}/{repo}/archive/refs/heads/{zip_branch}.zip"

    u = _normalize_github_url(u)
    req = urllib.request.Request(u, headers={"User-Agent": "Spec2Ship-Project-Assistant"})
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            raw_bytes = resp.read(15 * 1024 * 1024)
            ctype = (resp.headers.get("Content-Type") or "").lower()
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise HTTPException(400, f"No se pudo descargar desde la URL: {e}")

    imported: list[str] = []
    skipped: list[str] = []

    if u.lower().endswith(".zip") or "zip" in ctype:
        with tempfile.TemporaryDirectory(prefix="s2s-skill-") as td:
            td_path = Path(td)
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                for member in zf.infolist():
                    target = (td_path / member.filename).resolve()
                    if not target.is_relative_to(td_path.resolve()):
                        continue
                    zf.extract(member, td_path)
            found = sorted(td_path.rglob("SKILL.md"))
            if not found:
                raise HTTPException(400, "No se encontró ningún archivo SKILL.md en el paquete descargado")
            for smd in found:
                n, ok = _install_skill_dir(smd.parent, base, u, overwrite=overwrite, forced_name=name if len(found) == 1 else "")
                (imported if ok else skipped).append(n)
        return imported, skipped

    if u.lower().endswith((".tar.gz", ".tgz")) or "gzip" in ctype:
        with tempfile.TemporaryDirectory(prefix="s2s-skill-") as td:
            td_path = Path(td)
            with tarfile.open(fileobj=io.BytesIO(raw_bytes), mode="r:gz") as tf:
                for member in tf.getmembers():
                    target = (td_path / member.name).resolve()
                    if not target.is_relative_to(td_path.resolve()):
                        continue
                    tf.extract(member, td_path)
            found = sorted(td_path.rglob("SKILL.md"))
            if not found:
                raise HTTPException(400, "No se encontró ningún archivo SKILL.md en el paquete descargado")
            for smd in found:
                n, ok = _install_skill_dir(smd.parent, base, u, overwrite=overwrite, forced_name=name if len(found) == 1 else "")
                (imported if ok else skipped).append(n)
        return imported, skipped

    text = raw_bytes.decode("utf-8", errors="replace")
    fallback = name or Path(u.split("?")[0]).stem
    if fallback.lower() == "skill":
        fallback = Path(u.split("?")[0]).parent.name or "imported-skill"
    n, ok = _install_skill_markdown(text, base, u, fallback, overwrite=overwrite)
    return ([n], []) if ok else ([], [n])


def import_skill_from_url(body: ImportUrlSkillIn):
    base = _dest_base(body.target_project)
    imported, skipped = _import_from_url_impl(body.url, body.name, base, body.overwrite)
    publish("skill.updated", {"imported": imported, "source": body.url})
    return {"imported": imported, "skipped": skipped}


class ImportCommandSkillIn(BaseModel):
    command: str
    target_project: Optional[str] = None
    overwrite: bool = False
    confirm: bool = False


def import_skill_from_command(body: ImportCommandSkillIn):
    """Importa habilidades a partir de un comando seguro (npx, curl o git clone) en un entorno temporal aislado."""
    if not body.confirm:
        raise HTTPException(400, "Ejecutar un comando de importación exige confirmación explícita")
    raw_cmd = body.command.strip()
    if not raw_cmd or _DANGEROUS_SHELL.search(raw_cmd):
        raise HTTPException(400, "Comando no permitido (evita operadores como ; | & $ > <)")
    try:
        tokens = shlex.split(raw_cmd)
    except ValueError:
        raise HTTPException(400, "No se pudo interpretar el comando")
    if not tokens:
        raise HTTPException(400, "Indica un comando válido")

    exe = tokens[0].lower()
    base = _dest_base(body.target_project)

    # 1. curl <flags> <url> → descarga directa sin ejecutar shell
    if exe == "curl":
        urls = [t for t in tokens[1:] if re.match(r"^https?://", t, re.I)]
        if not urls:
            raise HTTPException(400, "El comando curl debe incluir una URL http:// o https://")
        imported, skipped = _import_from_url_impl(urls[0], "", base, body.overwrite)
        publish("skill.updated", {"imported": imported, "source": urls[0]})
        return {"imported": imported, "skipped": skipped}

    # 2. git clone <url>
    if exe == "git":
        if len(tokens) < 3 or tokens[1] != "clone":
            raise HTTPException(400, "Con git solo se admite «git clone <url>»")
        repo_url = next((t for t in tokens[2:] if not t.startswith("-")), "")
        if not repo_url:
            raise HTTPException(400, "Falta la URL del repositorio en git clone")
        with tempfile.TemporaryDirectory(prefix="s2s-git-skill-") as td:
            td_path = Path(td)
            proc = subprocess.run(
                ["git", "clone", "--depth", "1", repo_url, str(td_path / "repo")],
                capture_output=True, text=True, timeout=90,
            )
            if proc.returncode != 0:
                raise HTTPException(400, f"No se pudo clonar el repositorio: {(proc.stderr or proc.stdout).strip()[:200]}")
            found = sorted((td_path / "repo").rglob("SKILL.md"))
            if not found:
                raise HTTPException(400, "No se encontró ningún archivo SKILL.md en el repositorio clonado")
            imported, skipped = [], []
            for smd in found:
                n, ok = _install_skill_dir(smd.parent, base, repo_url, overwrite=body.overwrite)
                (imported if ok else skipped).append(n)
        publish("skill.updated", {"imported": imported, "source": repo_url})
        return {"imported": imported, "skipped": skipped}

    # 3. npx <paquete ...> (p. ej. npx skills add owner/repo ...)
    if exe == "npx":
        if not shutil.which("npx"):
            raise HTTPException(400, "No se encontró npx instalado en el equipo")
        with tempfile.TemporaryDirectory(prefix="s2s-npx-skill-") as td:
            td_path = Path(td)
            cmd = ["npx", "--yes", *[t for t in tokens[1:] if t not in ("-y", "--yes")]]
            proc = subprocess.run(cmd, cwd=str(td_path), capture_output=True, text=True, timeout=120)
            found = sorted(td_path.rglob("SKILL.md"))
            if not found:
                err_tail = ((proc.stderr or proc.stdout or "").strip().splitlines() or [""])[-1][:200]
                raise HTTPException(400, f"El comando no generó ningún SKILL.md ({err_tail})" if err_tail else "El comando no generó ningún SKILL.md")
            imported, skipped = [], []
            for smd in found:
                n, ok = _install_skill_dir(smd.parent, base, raw_cmd[:120], overwrite=body.overwrite)
                (imported if ok else skipped).append(n)
        publish("skill.updated", {"imported": imported, "source": raw_cmd[:120]})
        return {"imported": imported, "skipped": skipped}

    raise HTTPException(400, "Solo se admiten comandos que empiecen por npx, curl o git clone")


def _sources() -> list[tuple[str, str | None, Path]]:
    srcs: list[tuple[str, str | None, Path]] = [("global", None, SKILLS_DIR)]
    for pdir in sorted(PROJECTS_DIR.glob("*/skills")):
        srcs.append(("project", pdir.parent.name, pdir))
    for name, path in SYSTEM_SKILL_DIRS.items():
        srcs.append((f"system:{name}", None, path))
    return srcs


def _parse(skill_md: Path) -> dict:
    text = skill_md.read_text(encoding="utf-8", errors="replace")
    meta, body = {}, text
    m = FRONTMATTER.match(text)
    if m:
        try:
            meta = yaml.safe_load(m.group(1)) or {}
        except yaml.YAMLError:
            meta = {}
        body = text[m.end():]
    description = str(meta.get("description", "")).strip()
    triggers = meta.get("triggers") or meta.get("when_to_use") or []
    if isinstance(triggers, str):
        triggers = [triggers]
    if not triggers:
        for pat in TRIGGER_PATTERNS:
            triggers += [t.strip() for t in pat.findall(description)]
    return {"meta": meta, "body": body, "description": description, "triggers": triggers[:8]}


def _scan() -> list[dict]:
    out, seen = [], set()
    for kind, project, base in _sources():
        if not base.is_dir():
            continue
        for skill_md in sorted(base.rglob("SKILL.md")):
            if any(part in {"node_modules", ".git"} for part in skill_md.parts):
                continue
            parsed = _parse(skill_md)
            name = str(parsed["meta"].get("name") or skill_md.parent.name)
            sid = f"{kind}{':' + project if project else ''}:{skill_md.parent.relative_to(base)}"
            if sid in seen:
                continue
            seen.add(sid)
            files = [f.relative_to(skill_md.parent).as_posix() for f in sorted(skill_md.parent.rglob("*"))
                     if f.is_file() and f.name != ".DS_Store"]
            out.append({
                "id": sid, "name": name, "source": kind, "project_id": project,
                "path": str(skill_md.parent), "description": parsed["description"],
                "triggers": parsed["triggers"], "files": files,
                "editable": str(skill_md).startswith(str(ORCH_ROOT)),
                "doc_path": skill_md.relative_to(ORCH_ROOT).as_posix() if str(skill_md).startswith(str(ORCH_ROOT)) else None,
            })
    lock_file = SKILLS_DIR / "skills-lock.json"
    lock = json.loads(lock_file.read_text(encoding="utf-8")).get("skills", {}) if lock_file.exists() else {}
    for s in out:
        s["origin"] = lock.get(s["name"], {}).get("source", "local")
    return out


def list_skills(source: str | None = None, q: str | None = None):
    skills = _scan()
    if source:
        skills = [s for s in skills if s["source"].startswith(source)]
    if q:
        ql = q.lower()
        skills = [s for s in skills if ql in s["name"].lower() or ql in s["description"].lower()]
    return skills


def skill_detail(id: str):
    for s in _scan():
        if s["id"] == id:
            parsed = _parse(Path(s["path"]) / "SKILL.md")
            slug = re.sub(r"[^a-z0-9]+", "-", Path(s["path"]).name.lower()).strip("-") or "item"
            pid = s.get("project_id") or None
            nid = f"cap:skill:{pid}:{slug}" if pid else f"cap:skill:{slug}"
            publish_agent_activity({"action": "read_skill", "node_id": nid, "project_id": pid, "skill_id": id})
            return {**s, "frontmatter": parsed["meta"], "content": parsed["body"]}
    raise HTTPException(404, "Skill no encontrada")
