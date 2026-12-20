"""Repositorio de cada proyecto: estado de git local y, con una conexión de GitLab o GitHub, merge/pull requests y
pipelines.

Cada proyecto usa su propia conexión (services/git_connections.py): la elegida en el proyecto o, si no, la que
coincide con el servidor de su remoto. Un token solo se envía al servidor de su conexión.

S2S-126: todo el tráfico hacia GitLab/GitHub (API y `git fetch`) sale por la ruta de su conexión (egress.py). Cada
remoto se descarga con la ruta de la conexión de su servidor.
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.modules.integrations import egress
from app.modules.integrations import token_scopes as ts
from app.modules.integrations import git_connections as gc
from .repository import session
from app.core.events import publish
from app.modules.projects.service import get_project_or_404

SEP = "\x1f"
_cache: dict[str, tuple[float, dict]] = {}


def _git(path: str, *args: str, timeout: int = 15) -> str:
    try:
        p = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, timeout=timeout)
    except (subprocess.TimeoutExpired, OSError):
        return ""
    return p.stdout if p.returncode == 0 else ""


def _project_path(project_id: str) -> str:
    with session() as conn:
        p = get_project_or_404(conn, project_id)
    if not (Path(p["path"]) / ".git").exists():
        raise HTTPException(404, f"{p['name']} no es un repositorio git")
    return p["path"]


def parse_remote(url: str) -> tuple[str, str] | None:
    """('gitlab.host', 'grupo/sub/proyecto') desde una URL https o ssh."""
    m = re.match(r"^(?:https?://(?:[^@/]+@)?([^/:]+)(?::\d+)?/|(?:ssh://)?git@([^:/]+)[:/])(.+?)(?:\.git)?/?$", url.strip())
    if not m:
        return None
    return (m.group(1) or m.group(2)), m.group(3)


def _remotes(path: str) -> list[dict]:
    seen, out = set(), []
    for line in _git(path, "remote", "-v").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] not in seen:
            seen.add(parts[0])
            parsed = parse_remote(parts[1])
            out.append({"name": parts[0], "url": re.sub(r"//[^@/]+@", "//", parts[1]),
                        "host": parsed[0] if parsed else None, "path": parsed[1] if parsed else None})
    out.sort(key=lambda r: r["name"] != "origin")
    return out


def _task_codes(project_id: str) -> dict[str, int]:
    """Mapa {código: id} de las tareas del proyecto (prioriza tareas raíz)."""
    with session() as conn:
        rows = conn.execute(
            "SELECT id, code FROM tasks WHERE project_id=? AND deleted_at IS NULL AND code IS NOT NULL AND code!='' "
            "ORDER BY parent_id IS NOT NULL, id", (project_id,)
        ).fetchall()
    out: dict[str, int] = {}
    for r in rows:
        code = r["code"].strip()
        if code and code.upper() not in {k.upper() for k in out}:
            out[code] = r["id"]
    return out


def _project_task_ids(project_id: str) -> dict[int, Optional[str]]:
    with session() as conn:
        rows = conn.execute(
            "SELECT id, code FROM tasks WHERE project_id=? AND deleted_at IS NULL",
            (project_id,),
        ).fetchall()
    return {r["id"]: (r["code"].strip() if r["code"] else None) for r in rows}


def _match_tasks(subject: str, code_map: dict[str, int], task_ids: Optional[dict[int, Optional[str]]] = None) -> list[dict]:
    if not subject:
        return []
    seen, found = set(), []
    if code_map:
        ordered = sorted(code_map.items(), key=lambda kv: len(kv[0]), reverse=True)
        pat = re.compile(
            r"(?<![A-Za-z0-9])(" + "|".join(re.escape(c) for c, _ in ordered) + r")(?![A-Za-z0-9])",
            re.IGNORECASE,
        )
        by_upper = {c.upper(): (tid, c) for c, tid in ordered}
        for m in pat.finditer(subject):
            tid, canonical = by_upper[m.group(1).upper()]
            if tid not in seen:
                seen.add(tid)
                found.append({"id": tid, "code": canonical})
    if task_ids:
        for m in re.finditer(r"(?<![A-Za-z0-9])#(\d+)(?![0-9])", subject):
            tid = int(m.group(1))
            if tid in task_ids and tid not in seen:
                seen.add(tid)
                found.append({"id": tid, "code": task_ids[tid] or f"#{tid}"})
    return found


def repo_status(project_id: str):
    path = _project_path(project_id)
    branch = _git(path, "rev-parse", "--abbrev-ref", "HEAD").strip()
    upstream = _git(path, "rev-parse", "--abbrev-ref", "@{u}").strip() or None
    ahead = behind = 0
    if upstream:
        counts = _git(path, "rev-list", "--left-right", "--count", "HEAD...@{u}").split()
        if len(counts) == 2:
            ahead, behind = int(counts[0]), int(counts[1])
    changes = []
    for line in _git(path, "-c", "core.quotepath=false", "status", "--porcelain=v1").splitlines()[:300]:
        code, raw_file = line[:2], line[3:]
        old_path = None
        file_path = raw_file
        if " -> " in raw_file and (code[0] in ("R", "C") or code[1] in ("R", "C")):
            old_path, file_path = raw_file.split(" -> ", 1)
        staged = code[0] not in (" ", "?")
        unstaged = code[1] not in (" ", "?")
        kind = "untracked" if code == "??" else "staged" if staged and not unstaged else "modified"
        entry = {"code": code.strip() or code, "path": file_path, "kind": kind, "staged": staged, "unstaged": unstaged}
        if old_path:
            entry["old_path"] = old_path
        changes.append(entry)
    task_codes = _task_codes(project_id)
    task_ids = _project_task_ids(project_id)
    commits = []
    for line in _git(path, "log", "-n", "25", f"--pretty=format:%H{SEP}%h{SEP}%s{SEP}%an{SEP}%aI{SEP}%D").splitlines():
        h, short, subject, author, date, refs = (line.split(SEP) + [""] * 6)[:6]
        commits.append({"hash": h, "short": short, "subject": subject, "author": author, "date": date,
                        "refs": [r.strip() for r in refs.split(",") if r.strip()],
                        "tasks": _match_tasks(subject, task_codes, task_ids)})
    branches = []
    fmt = SEP.join(["%(refname:short)", "%(committerdate:iso-strict)", "%(upstream:short)", "%(upstream:track)", "%(subject)"])
    for line in _git(path, "for-each-ref", "--sort=-committerdate", "--count=20", f"--format={fmt}", "refs/heads").splitlines():
        name, date, up, track, subject = (line.split(SEP) + [""] * 5)[:5]
        branches.append({"name": name, "date": date, "upstream": up or None, "track": track.strip("[]"),
                         "subject": subject, "current": name == branch})
    fetch_head = Path(path) / ".git" / "FETCH_HEAD"
    last_fetch = (datetime.fromtimestamp(fetch_head.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
                  if fetch_head.exists() else None)
    try:
        provider = provider_of(project_id)
    except Exception:  # noqa: BLE001
        provider = None
    return {"project_id": project_id, "path": path, "branch": branch, "provider": provider, "upstream": upstream, "ahead": ahead,
            "behind": behind, "changes": changes, "commits": commits, "branches": branches,
            "remotes": _remotes(path), "last_fetch": last_fetch, "task_codes": task_codes}


SSH_HELPER = Path(__file__).resolve().parents[4] / "scripts" / "egress_ssh_proxy.py"


def _is_ssh(url: str) -> bool:
    return url.startswith("ssh://") or bool(re.match(r"^[^/:@\s]+@[^/:\s]+:", url)) or bool(re.match(r"^[^/:\s]+:[^/]", url) and "://" not in url)


def _ssh_env(path: str, conn_id: str, env: dict[str, str]) -> dict[str, str]:
    """Remoto SSH por la ruta de la conexión: ProxyCommand con la pasarela (respeta el core.sshCommand del usuario)."""
    from app.modules.integrations import egress_gateway as gw
    if env.get("GIT_SSH") and not env.get("GIT_SSH_COMMAND"):
        raise egress.EgressRouteError(conn_id, "ssh-client", "GIT_SSH")
    base = env.get("GIT_SSH_COMMAND") or _git(path, "config", "--get", "core.sshCommand").strip() or "ssh"
    if re.search(r"plink", base, re.I):
        raise egress.EgressRouteError(conn_id, "ssh-client", base)
    py = sys.executable.replace("\\", "/")
    helper = str(SSH_HELPER).replace("\\", "/")
    out = dict(env)
    out["S2S_EGRESS_PROXY"] = gw.proxy_url(conn_id)
    out["GIT_SSH_COMMAND"] = f'{base} -o ProxyCommand="\'{py}\' \'{helper}\' %h %p"'
    return out


def _fetch_plan(project_id: str) -> tuple[str, list[tuple[dict, dict | None]]]:
    """(ruta, [(remoto, conexión)]): el remoto del proyecto con su conexión y los demás con la de su servidor."""
    proj, conn, remote, remotes = _resolve(project_id)
    plan = []
    for r in remotes:
        if conn is not None and remote is not None and r["name"] == remote["name"]:
            plan.append((r, conn))
        else:
            plan.append((r, gc.resolve("", [r])[0]))
    return proj["path"], plan


def _raw_remote_urls(path: str) -> dict[str, str]:
    urls: dict[str, str] = {}
    for line in _git(path, "remote", "-v").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] not in urls:
            urls[parts[0]] = parts[1]
    return urls


def repo_fetch(project_id: str):
    """Descarga las referencias (no toca la copia de trabajo). Sin rutas de salida: `git fetch --all --prune`, como
    siempre. Si algún remoto tiene una ruta, cada remoto se descarga por separado con la de su conexión (S2S-126)."""
    _project_path(project_id)
    path, plan = _fetch_plan(project_id)
    base_env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    if not any(c and egress.uses_gateway(c["id"]) for _, c in plan):
        try:
            p = subprocess.run(["git", "-C", path, "fetch", "--all", "--prune"], capture_output=True, text=True,
                               timeout=45, env=base_env)
        except subprocess.TimeoutExpired:
            raise HTTPException(504, "El servidor git no respondió en 45 s (revisa tu red: VPN, proxy o cortafuegos)")
        if p.returncode != 0:
            raise HTTPException(502, (p.stderr or p.stdout).strip()[-600:] or "git fetch falló")
        output = (p.stderr + p.stdout).strip()
    else:
        urls = _raw_remote_urls(path)
        outputs, errors = [], []
        for r, c in plan:
            cid = c["id"] if c else None
            try:
                env = egress.git_env(cid, base_env)
                if cid and egress.uses_gateway(cid) and _is_ssh(urls.get(r["name"], "")):
                    env = _ssh_env(path, cid, env)
                p = subprocess.run(["git", "-C", path, "fetch", "--prune", r["name"]], capture_output=True, text=True,
                                   timeout=45, env=env)
            except egress.EgressRouteError as e:
                errors.append(f"Remoto «{r['name']}»: {e.message}")
                continue
            except subprocess.TimeoutExpired:
                errors.append(f"Remoto «{r['name']}»: el servidor git no respondió en 45 s")
                continue
            if p.returncode != 0:
                fail = egress.last_failure(cid) if cid and egress.uses_gateway(cid) else None
                errors.append(f"Remoto «{r['name']}»: " + (fail.message if fail else (p.stderr or p.stdout).strip()[-400:]
                                                          or "git fetch falló"))
            else:
                outputs.append((p.stderr + p.stdout).strip())
        if errors:
            raise HTTPException(502, " · ".join(errors))
        output = "\n".join(o for o in outputs if o)
    _cache.pop(project_id, None)
    publish("repo.fetched", {"project_id": project_id})
    return {"ok": True, "output": output[-2000:]}


def _gl(base: str, token: str, path: str, conn_id: str | None = None):
    req = urllib.request.Request(f"{base}/api/v4{path}", headers={"PRIVATE-TOKEN": token, "User-Agent": "ai-orchestrator"})
    with egress.open_url(conn_id, req, timeout=6) as r:
        return json.loads(r.read().decode() or "null")


def _conn_info(conn: dict | None) -> dict | None:
    return {k: conn[k] for k in ("id", "name", "provider", "url", "host", "primary")} if conn else None


def _resolve(project_id: str, provider: str | None = None):
    """(proyecto, conexión, remoto, remotos). Con `provider`, si la conexión del proyecto es de otro proveedor (o no
    hay ninguna), se usa la principal de ese proveedor: así responden /gitlab y /github como antes."""
    path = _project_path(project_id)
    with session() as c:
        proj = get_project_or_404(c, project_id)
    remotes = _remotes(path)
    conn, remote = gc.resolve(proj.get("repo_connection") or "", remotes)
    if provider and (conn is None or conn["provider"] != provider):
        conn = gc.get(provider)
        remote = next((r for r in remotes if r["host"] and r["host"].lower() == conn["host"]), None)
    return proj, conn, remote, remotes


def _gitlab_data(project_id: str, conn: dict, remote: dict | None, refresh: bool) -> dict:
    base, token, info = conn["url"], gc.token(conn), _conn_info(conn)
    if not token:
        return {"configured": False, "gitlab_url": base, "connection": info}
    if not remote:
        return {"configured": True, "connection": info, "error": f"Ningún remoto del repositorio apunta a {conn['host']}"}
    key = f"gl:{conn['id']}:{project_id}"
    hit = _cache.get(key)
    if hit and not refresh and time.time() - hit[0] < 30:
        return hit[1]
    pid = urllib.parse.quote(remote["path"], safe="")
    try:
        proj = _gl(base, token, f"/projects/{pid}", conn["id"])
        mrs = _gl(base, token, f"/projects/{pid}/merge_requests?state=opened&per_page=20&order_by=updated_at", conn["id"])
        pipes = _gl(base, token, f"/projects/{pid}/pipelines?per_page=12", conn["id"])
    except egress.EgressRouteError as e:
        return {"configured": True, "connection": info, "error": e.message, "egress_error": e.code}
    except urllib.error.HTTPError as e:
        if e.code == 403 and (required := ts.required_from_error(conn, e)):  # S2S-128: el permiso y dónde crearlo
            return {"configured": True, "connection": info, "token_missing": ts.recommend(required),
                    "token_url": ts.token_url(conn),
                    "error": f"Al token de «{conn['name']}» le falta el permiso «{ts.recommend(required)}»"}
        msg = {401: f"El token de «{conn['name']}» no es válido o caducó",
               403: f"El token de «{conn['name']}» no tiene permiso de lectura (read_api)",
               404: f"{conn['host']} no encuentra el proyecto {remote['path']} (¿es la conexión correcta?)"}.get(
                   e.code, f"GitLab respondió {e.code}")
        return {"configured": True, "connection": info, "error": msg}
    except (urllib.error.URLError, TimeoutError, OSError):
        return {"configured": True, "connection": info,
                "error": f"No se pudo conectar con {conn['host']}. Revisa tu red: algunos servidores solo responden con la VPN y otros sin ella."}
    out = {
        "configured": True, "connection": info, "remote": remote["path"], "web_url": proj.get("web_url"),
        "default_branch": proj.get("default_branch"),
        "merge_requests": [{"iid": m["iid"], "title": m["title"], "author": (m.get("author") or {}).get("name"),
                            "source": m["source_branch"], "target": m["target_branch"], "draft": m.get("draft", False),
                            "updated_at": m["updated_at"], "web_url": m["web_url"],
                            "conflicts": m.get("has_conflicts", False)} for m in mrs],
        "pipelines": [{"id": p["id"], "status": p["status"], "ref": p["ref"], "sha": p["sha"][:8],
                       "updated_at": p.get("updated_at") or p.get("created_at"), "web_url": p["web_url"]} for p in pipes],
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    _cache[key] = (time.time(), out)
    return out


def repo_gitlab(project_id: str, refresh: bool = False):
    _, conn, remote, _ = _resolve(project_id, "gitlab")
    return _gitlab_data(project_id, conn, remote, refresh)


# ---------------------------------------------------------------- GitHub
PR_STATUS = {"success": "success", "failure": "failed", "cancelled": "canceled", "skipped": "skipped",
             "timed_out": "failed", "action_required": "manual", "in_progress": "running", "queued": "pending",
             "waiting": "pending", "requested": "pending", "pending": "pending"}


def _github_host(api: str) -> str:
    """api.github.com → github.com; GitHub Enterprise https://ghe.empresa/api/v3 → ghe.empresa."""
    return gc.host_of("github", api)


def _gh(api: str, token: str, path: str, conn_id: str | None = None):
    req = urllib.request.Request(f"{api}{path}", headers={"Authorization": f"Bearer {token}", "User-Agent": "ai-orchestrator",
                                                           "Accept": "application/vnd.github+json"})
    with egress.open_url(conn_id, req, timeout=6) as r:
        return json.loads(r.read().decode() or "null")


def _github_data(project_id: str, conn: dict, remote: dict | None, refresh: bool) -> dict:
    api, token, info = conn["url"] or "https://api.github.com", gc.token(conn), _conn_info(conn)
    if not token:
        return {"configured": False, "provider": "github", "github_url": api, "connection": info}
    if not remote:
        return {"configured": True, "provider": "github", "connection": info,
                "error": f"Ningún remoto del repositorio apunta a {conn['host']}"}
    key = f"gh:{conn['id']}:{project_id}"
    hit = _cache.get(key)
    if hit and not refresh and time.time() - hit[0] < 30:
        return hit[1]
    slug = remote["path"]
    try:
        repo = _gh(api, token, f"/repos/{slug}", conn["id"])
        pulls = _gh(api, token, f"/repos/{slug}/pulls?state=open&per_page=20&sort=updated&direction=desc", conn["id"])
        runs = (_gh(api, token, f"/repos/{slug}/actions/runs?per_page=12", conn["id"]) or {}).get("workflow_runs", [])
    except egress.EgressRouteError as e:
        return {"configured": True, "provider": "github", "connection": info, "error": e.message, "egress_error": e.code}
    except urllib.error.HTTPError as e:
        if e.code == 403 and (required := ts.required_from_error(conn, e)):  # S2S-128: el permiso y dónde crearlo
            return {"configured": True, "provider": "github", "connection": info,
                    "token_missing": ts.recommend(required), "token_url": ts.token_url(conn),
                    "error": f"Al token de «{conn['name']}» le falta el permiso «{ts.recommend(required)}»"}
        msg = {401: f"El token de «{conn['name']}» no es válido o caducó",
               403: f"El token de «{conn['name']}» no tiene permiso de lectura del repositorio",
               404: f"{conn['host']} no encuentra el repositorio {slug} (¿es la conexión o la cuenta correcta?)"}.get(
                   e.code, f"GitHub respondió {e.code}")
        return {"configured": True, "provider": "github", "connection": info, "error": msg}
    except (urllib.error.URLError, TimeoutError, OSError):
        return {"configured": True, "provider": "github", "connection": info,
                "error": f"No se pudo conectar con {conn['host']}. Revisa tu conexión."}
    out = {
        "configured": True, "provider": "github", "connection": info, "remote": slug, "web_url": repo.get("html_url"),
        "default_branch": repo.get("default_branch"),
        "merge_requests": [{"iid": p["number"], "title": p["title"], "author": (p.get("user") or {}).get("login"),
                            "source": p["head"]["ref"], "target": p["base"]["ref"], "draft": p.get("draft", False),
                            "updated_at": p["updated_at"], "web_url": p["html_url"], "conflicts": False} for p in pulls],
        "pipelines": [{"id": r["id"], "status": PR_STATUS.get(r.get("conclusion") or r.get("status"), r.get("status")),
                       "ref": r["head_branch"], "sha": (r.get("head_sha") or "")[:8], "name": r.get("name"),
                       "updated_at": r.get("updated_at"), "web_url": r["html_url"]} for r in runs],
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    _cache[key] = (time.time(), out)
    return out


def repo_github(project_id: str, refresh: bool = False):
    _, conn, remote, _ = _resolve(project_id, "github")
    return _github_data(project_id, conn, remote, refresh)


def provider_of(project_id: str) -> str | None:
    """'gitlab', 'github' o None: el de la conexión del proyecto o, si no hay ninguna, el que sugiere el remoto."""
    _, conn, _, remotes = _resolve(project_id)
    return conn["provider"] if conn else gc.guess_provider(remotes)


def repo_hosting(project_id: str, refresh: bool = False):
    """Merge/pull requests y pipelines con la conexión del proyecto (elegida o automática por el remoto)."""
    proj, conn, remote, remotes = _resolve(project_id)
    common = {"repo_connection": proj.get("repo_connection") or "",
              "remote_host": next((r["host"] for r in remotes if r.get("host")), None)}
    if conn:
        data = _github_data(project_id, conn, remote, refresh) if conn["provider"] == "github" \
            else {**_gitlab_data(project_id, conn, remote, refresh), "provider": "gitlab"}
        return {**data, **common}
    provider = gc.guess_provider(remotes)
    if not provider:
        return {"configured": False, "provider": None, "connection": None, **common,
                "error": "El repositorio no tiene un remoto de GitLab ni de GitHub"}
    # Remoto de GitLab/GitHub sin ninguna conexión configurada para su servidor.
    return {"configured": False, "provider": provider, "connection": None, "missing_host": common["remote_host"], **common}


# ---------------------------------------------------------------- S2S-084: diff, commit y push

MAX_DIFF_CHARS = 80_000
MAX_UNTRACKED_BYTES = 120_000


class RepoCommitIn(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    paths: list[str] = Field(default_factory=list, max_length=500)


class RepoPushIn(BaseModel):
    remote: Optional[str] = Field(None, max_length=120)
    set_upstream: bool = False


def _only_paired_panel(request: Request, what: str) -> None:
    from app.core import panel_session

    if not panel_session.valid(request.cookies.get(panel_session.COOKIE)):
        raise HTTPException(403, what)


def _safe_repo_path(repo_root: str, raw_path: str) -> str:
    """Valida que una ruta de archivo pertenezca al repositorio, sin traversal ni prefijo de opción."""
    if not isinstance(raw_path, str):
        raise HTTPException(400, "Ruta de archivo no válida")
    rel = raw_path.replace("\\", "/").strip("\r\n")
    if not rel or "\x00" in rel or rel.startswith("-") or rel.startswith("/"):
        raise HTTPException(400, "Ruta de archivo no válida")
    p = PurePosixPath(rel)
    if p.is_absolute() or ".." in p.parts or "." in p.parts:
        raise HTTPException(400, "Ruta de archivo no válida")
    root = Path(repo_root).resolve()
    try:
        resolved = (root / rel).resolve()
        resolved.relative_to(root)
    except (OSError, ValueError):
        raise HTTPException(400, "Ruta de archivo no válida")
    return rel


def repo_diff(project_id: str, path: str):
    """Diff unificado de un archivo modificado, preparado, eliminado o nuevo (untracked)."""
    repo_root = _project_path(project_id)
    rel = _safe_repo_path(repo_root, path)
    status_line = _git(repo_root, "-c", "core.quotepath=false", "status", "--porcelain=v1", "--", rel).strip()
    is_untracked = status_line.startswith("??")
    if is_untracked:
        full = Path(repo_root) / rel
        if not full.is_file():
            return {"path": rel, "diff": "", "binary": False, "truncated": False, "untracked": True}
        try:
            raw = full.read_bytes()
        except OSError:
            raise HTTPException(400, "No se pudo leer el archivo solicitado")
        if b"\x00" in raw[:8192]:
            return {"path": rel, "diff": "", "binary": True, "truncated": False, "untracked": True}
        truncated = len(raw) > MAX_UNTRACKED_BYTES
        text = raw[:MAX_UNTRACKED_BYTES].decode("utf-8", errors="replace")
        lines = text.splitlines()
        header = f"--- /dev/null\n+++ b/{rel}\n@@ -0,0 +1,{len(lines)} @@\n"
        diff_text = header + "\n".join(f"+{ln}" for ln in lines)
        if len(diff_text) > MAX_DIFF_CHARS:
            diff_text = diff_text[:MAX_DIFF_CHARS]
            truncated = True
        return {"path": rel, "diff": diff_text, "binary": False, "truncated": truncated, "untracked": True}

    diff_text = _git(repo_root, "-c", "core.quotepath=false", "diff", "HEAD", "--", rel)
    if not diff_text:
        diff_text = _git(repo_root, "-c", "core.quotepath=false", "diff", "--cached", "--", rel)
    if not diff_text:
        diff_text = _git(repo_root, "-c", "core.quotepath=false", "diff", "--", rel)
    is_binary = ("Binary files " in diff_text and " differ" in diff_text) or "GIT binary patch" in diff_text
    truncated = len(diff_text) > MAX_DIFF_CHARS
    if truncated:
        diff_text = diff_text[:MAX_DIFF_CHARS]
    return {"path": rel, "diff": "" if is_binary else diff_text, "binary": is_binary, "truncated": truncated,
            "untracked": False}


def repo_commit(project_id: str, body: RepoCommitIn, request: Request):
    """Crea un commit local con los archivos seleccionados. Solo desde un navegador emparejado con el panel."""
    _only_paired_panel(request, "Hacer commit solo se puede desde un navegador emparejado con el panel")
    repo_root = _project_path(project_id)
    msg = body.message.strip()
    if not msg:
        raise HTTPException(400, "Escribe un mensaje para el commit")
    if not body.paths:
        raise HTTPException(400, "Selecciona al menos un archivo para hacer commit")
    paths = list(dict.fromkeys(_safe_repo_path(repo_root, p) for p in body.paths))

    # Entorno sin ORCH_AGENT: es un commit del usuario desde el panel emparejado (git_guard lo trata como humano).
    env = {k: v for k, v in os.environ.items() if k != "ORCH_AGENT"}
    env["GIT_TERMINAL_PROMPT"] = "0"

    try:
        add_p = subprocess.run(["git", "-C", repo_root, "add", "-A", "--", *paths], capture_output=True, text=True,
                               timeout=30, env=env)
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "git add tardó demasiado")
    if add_p.returncode != 0:
        raise HTTPException(400, (add_p.stderr or add_p.stdout).strip()[-600:] or "No se pudieron preparar los archivos")

    has_head = subprocess.run(["git", "-C", repo_root, "rev-parse", "--verify", "HEAD"], capture_output=True,
                              text=True, timeout=10, env=env).returncode == 0
    commit_cmd = (["git", "-C", repo_root, "commit", "--only", "-m", msg, "--", *paths]
                  if has_head else ["git", "-C", repo_root, "commit", "-m", msg])
    try:
        p = subprocess.run(commit_cmd, capture_output=True, text=True, timeout=45, env=env)
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "git commit tardó demasiado")
    if p.returncode != 0:
        err_txt = (p.stderr or p.stdout).strip()[-600:] or "git commit falló"
        raise HTTPException(400, err_txt)

    full_hash = _git(repo_root, "rev-parse", "HEAD").strip()
    short_hash = _git(repo_root, "rev-parse", "--short", "HEAD").strip()
    subject = _git(repo_root, "log", "-1", "--pretty=format:%s").strip()
    branch = _git(repo_root, "rev-parse", "--abbrev-ref", "HEAD").strip()
    ahead = 0
    if _git(repo_root, "rev-parse", "--abbrev-ref", "@{u}").strip():
        counts = _git(repo_root, "rev-list", "--left-right", "--count", "HEAD...@{u}").split()
        if len(counts) == 2:
            ahead = int(counts[0])
    _cache.pop(project_id, None)
    publish("repo.committed", {"project_id": project_id, "hash": full_hash, "short": short_hash, "branch": branch})
    return {"ok": True, "hash": full_hash, "short": short_hash, "subject": subject, "branch": branch,
            "files": paths, "ahead": ahead}


def repo_push(project_id: str, body: RepoPushIn, request: Request):
    """Sube commits locales al remoto usando las credenciales Git del equipo y la ruta egress de su conexión.
    Nunca ejecuta force-push. Solo desde un navegador emparejado con el panel."""
    _only_paired_panel(request, "Subir cambios al remoto solo se puede desde un navegador emparejado con el panel")
    _project_path(project_id)
    path, plan = _fetch_plan(project_id)
    if not plan:
        raise HTTPException(400, "El repositorio no tiene ningún remoto configurado")

    branch = _git(path, "rev-parse", "--abbrev-ref", "HEAD").strip()
    if not branch or branch == "HEAD":
        raise HTTPException(400, "No se puede subir en estado detached HEAD; selecciona una rama primero")

    upstream = _git(path, "rev-parse", "--abbrev-ref", "@{u}").strip() or None
    target_remote = (body.remote or "").strip()
    if target_remote:
        if target_remote.startswith("-"):
            raise HTTPException(400, "Nombre de remoto no válido")
        chosen = next(((r, c) for r, c in plan if r["name"] == target_remote), None)
        if chosen is None:
            raise HTTPException(400, f"El remoto «{target_remote}» no existe en este repositorio")
    else:
        up_remote = upstream.split("/", 1)[0] if upstream and "/" in upstream else ""
        chosen = next(((r, c) for r, c in plan if r["name"] == up_remote), None) or plan[0]

    remote_info, conn = chosen
    remote_name = remote_info["name"]
    cid = conn["id"] if conn else None
    needs_upstream = (not upstream) or body.set_upstream
    base_env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}

    try:
        env = egress.git_env(cid, base_env)
        urls = _raw_remote_urls(path)
        if cid and egress.uses_gateway(cid) and _is_ssh(urls.get(remote_name, "")):
            env = _ssh_env(path, cid, env)
        if needs_upstream:
            p = subprocess.run(["git", "-C", path, "push", "-u", remote_name, branch], capture_output=True, text=True,
                               timeout=60, env=env)
        else:
            p = subprocess.run(["git", "-C", path, "push", remote_name, branch], capture_output=True, text=True,
                               timeout=60, env=env)
    except egress.EgressRouteError as e:
        raise HTTPException(502, e.message)
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "El servidor git no respondió en 60 s (revisa tu red: VPN, proxy o cortafuegos)")

    if p.returncode != 0:
        fail = egress.last_failure(cid) if cid and egress.uses_gateway(cid) else None
        if fail:
            raise HTTPException(502, fail.message)
        raw_err = (p.stderr or p.stdout).strip()
        low = raw_err.lower()
        if "non-fast-forward" in low or "[rejected]" in low or "fetch first" in low:
            raise HTTPException(409, "El remoto tiene cambios más nuevos (non-fast-forward). Trae e integra los cambios antes de subir.")
        if any(k in low for k in ("authentication failed", "could not read username", "permission denied", "access denied")):
            raise HTTPException(502, f"No se pudo autenticar con el remoto usando las credenciales Git del equipo: {raw_err[-300:]}")
        raise HTTPException(502, raw_err[-600:] or "git push falló")

    _cache.pop(project_id, None)
    publish("repo.pushed", {"project_id": project_id, "remote": remote_name, "branch": branch})
    return {"ok": True, "remote": remote_name, "branch": branch, "upstream": f"{remote_name}/{branch}",
            "output": (p.stderr + p.stdout).strip()[-2000:]}
