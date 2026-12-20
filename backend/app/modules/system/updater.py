"""Verificación, descarga y aplicación de actualizaciones desde GitHub Releases / tags."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from app.core import events
from app.core.config import APP_ROOT, ORCH_ROOT, app_version
from app.modules.system import notifications as notif_svc
DEFAULT_REPO_URL = "https://github.com/oniereduardo/Spec2Ship-Project-Assistant"
STATE_FILE = ORCH_ROOT / "update_state.json"
_LOCK = threading.Lock()
_PCT_RE = re.compile(r"(\d{1,3})%")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_semver(raw: str | None) -> tuple[int, ...]:
    if not raw:
        return (0,)
    cleaned = str(raw).strip().lstrip("vV")
    cleaned = cleaned.split("-", 1)[0].split("+", 1)[0]
    parts = [int(p) for p in re.findall(r"\d+", cleaned)]
    return tuple(parts) if parts else (0,)


def is_newer(candidate: str | None, current: str | None) -> bool:
    a, b = parse_semver(candidate), parse_semver(current)
    n = max(len(a), len(b))
    a = a + (0,) * (n - len(a))
    b = b + (0,) * (n - len(b))
    return a > b


def is_git_repo() -> bool:
    return (APP_ROOT / ".git").exists()


def _git(*args: str, timeout: int = 15) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(APP_ROOT),
        capture_output=True,
        text=True,
        timeout=timeout,
    )


# S2S-122: el repositorio usa SHA-256; un Git anterior no lo entiende y fetch/checkout fallan con «protocol error».
# Mismo mínimo que install.sh (MIN_GIT) e install-windows.ps1 ($script:MinVersions.git).
MIN_GIT = "2.29.0"


def git_version() -> str:
    """Versión del git que usará la actualización ('' si no hay git)."""
    try:
        r = subprocess.run(["git", "--version"], capture_output=True, text=True, timeout=5)
    except Exception:
        return ""
    m = re.search(r"(\d+\.\d+(?:\.\d+)?)", r.stdout or "")
    return m.group(1) if (r.returncode == 0 and m) else ""


def git_too_old(version: str) -> bool:
    return bool(version) and is_newer(MIN_GIT, version)


DIRTY_FILES_LIMIT = 10


def _dirty_files(limit: int = DIRTY_FILES_LIMIT) -> list[str]:
    """Archivos con cambios locales (los primeros «limit»): el panel los nombra para que el usuario sepa qué bloquea."""
    if not is_git_repo():
        return []
    try:
        r = _git("status", "--porcelain", "--untracked-files=normal", timeout=5)
    except Exception:
        return []
    if r.returncode != 0:
        return []
    files = [line[3:].strip().strip('"') for line in r.stdout.splitlines() if len(line) > 3]
    return files[:limit]


def _is_dirty() -> bool:
    return bool(_dirty_files(limit=1))


# Nombres anteriores del repositorio oficial (AI-Orquestor → Spec2Ship-AI-Assistant → Spec2Ship-Project-Assistant).
# Los forks (otro propietario) no se tocan.
_OWNER = urlsplit(DEFAULT_REPO_URL).path.strip("/").split("/")[0]
_LEGACY_ORIGIN = re.compile(r"^(.*[/:]" + re.escape(_OWNER) + r"/)(?:AI-Orquestor|Spec2Ship-AI-Assistant)(\.git)?$", re.I)


def migrate_origin_url(url: str) -> str | None:
    """URL del repositorio con su nombre actual si `url` usa un nombre anterior; None si no hay que cambiarla."""
    m = _LEGACY_ORIGIN.match(url.strip())
    return f"{m.group(1)}{urlsplit(DEFAULT_REPO_URL).path.rsplit('/', 1)[-1]}{m.group(2) or ''}" if m else None


def _migrate_origin() -> None:
    """Apunta origin al nombre actual del repositorio: no depende de la redirección de GitHub."""
    try:
        r = _git("remote", "get-url", "origin", timeout=5)
        new = migrate_origin_url(r.stdout or "") if r.returncode == 0 else None
        if new:
            _git("remote", "set-url", "origin", new, timeout=5)
    except Exception:
        pass


def _repo_slug() -> str:
    if is_git_repo():
        try:
            r = _git("remote", "get-url", "origin", timeout=5)
            url = (r.stdout or "").strip()
            url = migrate_origin_url(url) or url
            m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?$", url)
            if m:
                return m.group(1)
        except Exception:
            pass
    return urlsplit(DEFAULT_REPO_URL).path.strip("/")


def _read_state() -> dict[str, Any]:
    if not STATE_FILE.is_file():
        return {}
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_state(data: dict[str, Any]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STATE_FILE)


def _enrich(state: dict[str, Any]) -> dict[str, Any]:
    cur = app_version()
    git_ok = is_git_repo()
    slug = _repo_slug()
    dirty_files = _dirty_files()
    gver = git_version() if git_ok else ""
    out: dict[str, Any] = {
        "status": "idle",
        "current_version": cur,
        "latest_version": cur,
        "tag": "",
        "release_name": "",
        "release_notes": "",
        "release_url": f"https://github.com/{slug}/releases",
        "zip_url": f"https://github.com/{slug}/archive/refs/heads/main.zip",
        "published_at": "",
        "checked_at": "",
        "progress": 0,
        "step": "",
        "steps_log": [],
        "error": "",
        "last_notified_version": "",
        **state,
        "current_version": cur,
        "is_git_repo": git_ok,
        "can_auto_update": git_ok,
        "dirty": bool(dirty_files),
        "dirty_files": dirty_files,
        "git_version": gver,
        "git_min": MIN_GIT,
        "git_outdated": git_too_old(gver),
        "repo_slug": slug,
        "repo_url": f"https://github.com/{slug}",
        "pid": os.getpid(),
    }
    # Si la actualización ya fue aplicada (VERSION >= latest_version), limpiamos estados obsoletos
    if out["status"] in ("available", "ready_to_apply") and out.get("latest_version"):
        if not is_newer(out["latest_version"], cur):
            out["status"] = "up_to_date"
            out["progress"] = 0
            out["step"] = ""
            out["steps_log"] = []
            _write_state({k: out[k] for k in (
                "status", "latest_version", "tag", "release_name", "release_notes",
                "release_url", "zip_url", "published_at", "checked_at", "last_notified_version",
            )})
    return out


def get_status() -> dict[str, Any]:
    with _LOCK:
        return _enrich(_read_state())


def _github_json(url: str) -> Any:
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"Spec2Ship-Project-Assistant/{app_version()}",
        },
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _fetch_remote_release(slug: str) -> dict[str, str]:
    """Obtiene la última release publicada en GitHub o, si no hay releases, el tag semver más alto."""
    try:
        rel = _github_json(f"https://api.github.com/repos/{slug}/releases/latest")
        tag = str(rel.get("tag_name") or "").strip()
        if tag:
            return {
                "tag": tag,
                "latest_version": tag.lstrip("vV"),
                "release_name": str(rel.get("name") or tag),
                "release_notes": str(rel.get("body") or "").strip(),
                "release_url": str(rel.get("html_url") or f"https://github.com/{slug}/releases/tag/{tag}"),
                "zip_url": str(rel.get("zipball_url") or f"https://github.com/{slug}/archive/refs/tags/{tag}.zip"),
                "published_at": str(rel.get("published_at") or ""),
            }
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise

    tags = _github_json(f"https://api.github.com/repos/{slug}/tags?per_page=20")
    if isinstance(tags, list) and tags:
        best = max(tags, key=lambda t: parse_semver(str(t.get("name") or "")))
        tag = str(best.get("name") or "").strip()
        if tag:
            return {
                "tag": tag,
                "latest_version": tag.lstrip("vV"),
                "release_name": tag,
                "release_notes": "",
                "release_url": f"https://github.com/{slug}/releases/tag/{tag}",
                "zip_url": str(best.get("zipball_url") or f"https://github.com/{slug}/archive/refs/tags/{tag}.zip"),
                "published_at": "",
            }

    return {
        "tag": "",
        "latest_version": app_version(),
        "release_name": "",
        "release_notes": "",
        "release_url": f"https://github.com/{slug}/releases",
        "zip_url": f"https://github.com/{slug}/archive/refs/heads/main.zip",
        "published_at": "",
    }


def check_updates(auto: bool = False) -> dict[str, Any]:
    with _LOCK:
        cur_state = _read_state()
        status = cur_state.get("status", "idle")
        if status in ("checking", "downloading", "applying", "restarting"):
            return _enrich(cur_state)
        if auto and status == "ready_to_apply":
            return _enrich(cur_state)
        prev_status = status
        cur_state["status"] = "checking"
        cur_state["error"] = ""
        _write_state(cur_state)
        events.publish("update.checking", {"auto": auto})

    slug = _repo_slug()
    cur_ver = app_version()
    try:
        rel = _fetch_remote_release(slug)
        found = bool(rel["tag"]) and is_newer(rel["latest_version"], cur_ver)
        with _LOCK:
            st = _read_state()
            # Si durante la consulta alguien ya descargó/aplicó, no sobreescribir
            if st.get("status") in ("downloading", "ready_to_apply", "applying", "restarting"):
                return _enrich(st)
            st.update(rel)
            st["checked_at"] = _now_iso()
            st["error"] = ""
            st["status"] = "available" if found else "up_to_date"
            should_notify = found and (not auto or st.get("last_notified_version") != rel["latest_version"])
            if should_notify:
                st["last_notified_version"] = rel["latest_version"]
            _write_state(st)
            enriched = _enrich(st)

        if should_notify:
            first_line = (rel["release_notes"].splitlines()[0].strip("#* -") if rel["release_notes"] else "")
            body = first_line[:180] if first_line else f"Versión {rel['latest_version']} disponible en Ajustes › Sistema"
            try:
                notif_svc.create(
                    f"Nueva actualización disponible: v{rel['latest_version']}",
                    body,
                    kind="update",
                    link="settings/system",
                    level="info",
                )
            except Exception:
                pass
        events.publish("update.available" if found else "update.checked", enriched)
        return enriched
    except Exception as e:
        with _LOCK:
            st = _read_state()
            st["status"] = prev_status if auto else "error"
            st["checked_at"] = _now_iso()
            st["error"] = "" if auto else f"No se pudo comprobar actualizaciones: {e}"
            _write_state(st)
            enriched = _enrich(st)
        if not auto:
            events.publish("update.error", enriched)
        return enriched


def schedule_startup_check() -> None:
    """Lanza una verificación asíncrona al iniciar Spec2Ship sin bloquear el arranque."""
    def _run() -> None:
        try:
            check_updates(auto=True)
        except Exception:
            pass

    threading.Thread(target=_run, name="s2s-update-check", daemon=True).start()


def _download_worker(tag: str) -> None:
    def _set_progress(pct: int, step: str) -> None:
        with _LOCK:
            st = _read_state()
            st["status"] = "downloading"
            st["progress"] = max(0, min(100, pct))
            st["step"] = step
            st["error"] = ""
            _write_state(st)
            payload = _enrich(st)
        events.publish("update.progress", payload)

    try:
        _set_progress(10, "Conectando con el repositorio remoto…")
        _migrate_origin()
        proc = subprocess.Popen(
            ["git", "fetch", "--tags", "--force", "--progress", "origin"],
            cwd=str(APP_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        pct = 15
        assert proc.stderr is not None
        for raw_line in proc.stderr:
            line = raw_line.strip()
            if not line:
                continue
            m = _PCT_RE.search(line)
            if m:
                raw_pct = int(m.group(1))
                pct = max(pct, min(85, 15 + int(raw_pct * 0.7)))
            _set_progress(pct, "Descargando objetos de la actualización…")
        proc.wait(timeout=180)
        if proc.returncode != 0:
            raise RuntimeError("git fetch falló al descargar la actualización")

        _set_progress(92, f"Verificando etiqueta {tag}…")
        verify = _git("rev-parse", "--verify", f"refs/tags/{tag}", timeout=10)
        if verify.returncode != 0:
            raise RuntimeError(f"No se encontró la etiqueta {tag} tras descargar")

        with _LOCK:
            st = _read_state()
            st["status"] = "ready_to_apply"
            st["progress"] = 100
            st["step"] = "Actualización descargada y lista para aplicar"
            st["error"] = ""
            _write_state(st)
            payload = _enrich(st)
        events.publish("update.ready", payload)
    except Exception as e:
        with _LOCK:
            st = _read_state()
            st["status"] = "available"
            st["progress"] = 0
            st["step"] = ""
            st["error"] = f"Error al descargar la actualización: {e}"
            _write_state(st)
            payload = _enrich(st)
        events.publish("update.error", payload)


def start_download() -> dict[str, Any]:
    with _LOCK:
        st = _read_state()
        if not is_git_repo():
            raise ValueError("Instalación sin Git: actualiza manualmente descargando el ZIP")
        if st.get("status") == "downloading":
            return _enrich(st)
        if st.get("status") == "ready_to_apply":
            return _enrich(st)
        tag = str(st.get("tag") or "").strip()
        if not tag or st.get("status") not in ("available", "error"):
            raise ValueError("No hay una actualización disponible para descargar")
        st["status"] = "downloading"
        st["progress"] = 5
        st["step"] = "Preparando descarga…"
        st["error"] = ""
        _write_state(st)
        payload = _enrich(st)
    events.publish("update.progress", payload)
    threading.Thread(target=_download_worker, args=(tag,), name="s2s-update-download", daemon=True).start()
    return payload


def start_apply() -> dict[str, Any]:
    with _LOCK:
        st = _read_state()
        if not is_git_repo():
            raise ValueError("Instalación sin Git: actualiza manualmente descargando el ZIP")
        if st.get("status") in ("applying", "restarting"):
            return _enrich(st)
        if st.get("status") != "ready_to_apply":
            raise ValueError("No hay una actualización descargada lista para aplicar")
        dirty_files = _dirty_files()
        if dirty_files:
            raise ValueError(f"Hay cambios locales sin guardar en el repositorio de Spec2Ship: {', '.join(dirty_files)}")
        gver = git_version()
        if git_too_old(gver):
            raise ValueError(f"Git {gver} es anterior a {MIN_GIT} y no puede descargar las actualizaciones de Spec2Ship: actualiza Git")
        tag = str(st.get("tag") or "").strip()
        if not tag:
            raise ValueError("Falta la etiqueta de la actualización a aplicar")
        st["status"] = "applying"
        st["progress"] = 10
        st["step"] = f"Aplicando actualización {tag}…"
        st["steps_log"] = [f"Iniciando actualización a {tag}…"]
        st["error"] = ""
        _write_state(st)
        payload = _enrich(st)
    events.publish("update.applying", payload)

    if sys.platform == "win32":
        script = APP_ROOT / "scripts" / "apply_update.ps1"
        cmd = [
            "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(script),
            "-AppRoot", str(APP_ROOT),
            "-OrchRoot", str(ORCH_ROOT),
            "-Tag", tag,
            "-OldPid", str(os.getpid()),
        ]
    else:
        script = APP_ROOT / "scripts" / "apply_update.sh"
        cmd = ["bash", str(script), str(APP_ROOT), str(ORCH_ROOT), tag, str(os.getpid())]

    log_dir = ORCH_ROOT / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_fh = open(log_dir / "update.log", "a", encoding="utf-8")
    subprocess.Popen(
        cmd,
        cwd=str(APP_ROOT),
        stdout=log_fh,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    return payload
