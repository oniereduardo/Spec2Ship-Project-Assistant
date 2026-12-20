"""Selector nativo de archivos y carpetas del sistema operativo para formularios del panel."""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path
from typing import Literal

from app.core.config import PROJECTS_DIR

_EXT_RE = re.compile(r"^[A-Za-z0-9]{1,12}$")
_TIMEOUT = 180


def _project_root(project_id: str) -> Path | None:
    pid = (project_id or "").strip()
    if not pid or not re.match(r"^[a-zA-Z0-9._-]+$", pid):
        return None
    meta_file = PROJECTS_DIR / pid / "meta.json"
    try:
        meta = json.loads(meta_file.read_text(encoding="utf-8")) if meta_file.is_file() else {}
    except (OSError, ValueError):
        meta = {}
    raw = (meta.get("path") or "").strip()
    if not raw:
        return None
    p = Path(os.path.expanduser(raw))
    return p if p.exists() else None


def resolve_initial_dir(initial_path: str = "", project_id: str = "") -> Path:
    """Devuelve la carpeta inicial existente más cercana para abrir el explorador."""
    proj = _project_root(project_id)
    raw = (initial_path or "").strip()
    cand: Path | None = None
    if raw:
        p = Path(os.path.expanduser(raw))
        if not p.is_absolute() and proj is not None:
            p = proj / p
        cand = p
    elif proj is not None:
        cand = proj
    else:
        cand = Path.home()

    # Subir hasta encontrar un directorio real
    cur = cand
    for _ in range(12):
        if cur.is_dir():
            return cur
        if cur.is_file():
            return cur.parent
        parent = cur.parent
        if parent == cur:
            break
        cur = parent
    return proj if (proj and proj.is_dir()) else Path.home()


def format_selected_path(selected: str, *, mode: Literal["file", "dir"], project_id: str = "",
                         relative_to_project: bool = False) -> tuple[str, str]:
    """Normaliza la ruta elegida y, si se pidió y cae dentro del proyecto, devuelve la ruta relativa."""
    cleaned = selected.strip()
    if mode == "dir" and len(cleaned) > 1:
        cleaned = cleaned.rstrip("/\\")
    abs_path = str(Path(cleaned).expanduser())
    if relative_to_project:
        proj = _project_root(project_id)
        if proj is not None:
            try:
                rel = Path(abs_path).resolve().relative_to(proj.resolve())
                return ("" if str(rel) == "." else rel.as_posix()), abs_path
            except ValueError:
                pass
    return abs_path, abs_path


def _clean_extensions(extensions: list[str] | None) -> list[str]:
    out: list[str] = []
    for ext in extensions or []:
        e = ext.strip().lstrip(".").lower()
        if e and _EXT_RE.match(e) and e not in out:
            out.append(e)
    return out


def _pick_macos(mode: Literal["file", "dir"], start_dir: Path, title: str, exts: list[str]) -> str | None:
    if not shutil.which("osascript"):
        raise RuntimeError("No se encontró osascript para abrir el selector de archivos en macOS")
    if mode == "dir":
        script = (
            "on run argv\n"
            "  set pPrompt to item 1 of argv\n"
            "  set pLoc to POSIX file (item 2 of argv)\n"
            "  tell application \"System Events\" to activate\n"
            "  set chosen to choose folder with prompt pPrompt default location pLoc\n"
            "  return POSIX path of chosen\n"
            "end run\n"
        )
        argv = ["osascript", "-", title, str(start_dir)]
    else:
        if exts:
            type_list = ", ".join(f'"{e}"' for e in exts)
            choose_line = f"  set chosen to choose file with prompt pPrompt default location pLoc of type {{{type_list}}}\n"
        else:
            choose_line = "  set chosen to choose file with prompt pPrompt default location pLoc\n"
        script = (
            "on run argv\n"
            "  set pPrompt to item 1 of argv\n"
            "  set pLoc to POSIX file (item 2 of argv)\n"
            "  tell application \"System Events\" to activate\n"
            + choose_line
            + "  return POSIX path of chosen\n"
            "end run\n"
        )
        argv = ["osascript", "-", title, str(start_dir)]

    proc = subprocess.run(argv, input=script, text=True, capture_output=True, timeout=_TIMEOUT, check=False)
    if proc.returncode != 0:
        err = (proc.stderr or "").strip()
        if "-128" in err or "User canceled" in err or "cancel" in err.lower():
            return None
        raise RuntimeError(err or "No se pudo abrir el explorador de archivos")
    out = (proc.stdout or "").strip()
    return out or None


def _pick_linux(mode: Literal["file", "dir"], start_dir: Path, title: str, exts: list[str]) -> str | None:
    if shutil.which("zenity"):
        cmd = ["zenity", "--file-selection", f"--title={title}", f"--filename={start_dir}/"]
        if mode == "dir":
            cmd.append("--directory")
        elif exts:
            patterns = " ".join(f"*.{e}" for e in exts)
            cmd.append(f"--file-filter=Archivos ({patterns}) | {patterns}")
            cmd.append("--file-filter=Todos | *")
        proc = subprocess.run(cmd, text=True, capture_output=True, timeout=_TIMEOUT, check=False)
        if proc.returncode == 1:
            return None
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or "").strip() or "No se pudo abrir el explorador de archivos")
        return (proc.stdout or "").strip() or None
    if shutil.which("kdialog"):
        if mode == "dir":
            cmd = ["kdialog", "--getexistingdirectory", str(start_dir), "--title", title]
        else:
            filt = " ".join(f"*.{e}" for e in exts) if exts else "*"
            cmd = ["kdialog", "--getopenfilename", str(start_dir), filt, "--title", title]
        proc = subprocess.run(cmd, text=True, capture_output=True, timeout=_TIMEOUT, check=False)
        if proc.returncode == 1:
            return None
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or "").strip() or "No se pudo abrir el explorador de archivos")
        return (proc.stdout or "").strip() or None
    raise RuntimeError("Instala zenity o kdialog para abrir el explorador de archivos en Linux")


def _pick_windows(mode: Literal["file", "dir"], start_dir: Path, title: str, exts: list[str]) -> str | None:
    ps = shutil.which("powershell") or shutil.which("pwsh")
    if not ps:
        raise RuntimeError("No se encontró PowerShell para abrir el explorador de archivos en Windows")
    env = {**os.environ, "S2S_PICK_TITLE": title, "S2S_PICK_DIR": str(start_dir)}
    if mode == "dir":
        script = (
            "Add-Type -AssemblyName System.Windows.Forms;"
            "$d = New-Object System.Windows.Forms.FolderBrowserDialog;"
            "$d.Description = $env:S2S_PICK_TITLE;"
            "$d.SelectedPath = $env:S2S_PICK_DIR;"
            "if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $d.SelectedPath }"
        )
    else:
        filt = "|".join([f"Archivos ({';'.join(f'*.{e}' for e in exts)})", ";".join(f"*.{e}" for e in exts), "Todos (*.*)", "*.*"]) if exts else "Todos (*.*)|*.*"
        env["S2S_PICK_FILTER"] = filt
        script = (
            "Add-Type -AssemblyName System.Windows.Forms;"
            "$d = New-Object System.Windows.Forms.OpenFileDialog;"
            "$d.Title = $env:S2S_PICK_TITLE;"
            "$d.InitialDirectory = $env:S2S_PICK_DIR;"
            "$d.Filter = $env:S2S_PICK_FILTER;"
            "if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $d.FileName }"
        )
    proc = subprocess.run([ps, "-NoProfile", "-STA", "-Command", script], text=True, capture_output=True, timeout=_TIMEOUT, env=env, check=False)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or "").strip() or "No se pudo abrir el explorador de archivos")
    return (proc.stdout or "").strip() or None


def pick_path(
    *,
    mode: Literal["file", "dir"] = "file",
    initial_path: str = "",
    project_id: str = "",
    relative_to_project: bool = False,
    extensions: list[str] | None = None,
    title: str = "",
) -> dict:
    """Abre el explorador nativo del SO y devuelve la ruta seleccionada (o `cancelled: True`)."""
    start_dir = resolve_initial_dir(initial_path, project_id)
    exts = _clean_extensions(extensions)
    prompt = (title or "").strip()[:120] or ("Selecciona una carpeta" if mode == "dir" else "Selecciona un archivo")
    system = platform.system()
    if system == "Darwin":
        chosen = _pick_macos(mode, start_dir, prompt, exts)
    elif system == "Linux":
        chosen = _pick_linux(mode, start_dir, prompt, exts)
    elif system == "Windows":
        chosen = _pick_windows(mode, start_dir, prompt, exts)
    else:
        raise RuntimeError(f"Selector de archivos no soportado en {system}")
    if not chosen:
        return {"cancelled": True, "path": None, "absolute_path": None}
    formatted, abs_path = format_selected_path(
        chosen, mode=mode, project_id=project_id, relative_to_project=relative_to_project
    )
    return {"cancelled": False, "path": formatted, "absolute_path": abs_path}
