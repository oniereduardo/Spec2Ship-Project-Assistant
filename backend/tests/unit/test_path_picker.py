"""Pruebas unitarias para el selector nativo de rutas locales (`POST /api/system/pick-path`)."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from app.modules.system import path_picker


def _register_project(tmp_path: Path, pid: str, root: Path) -> None:
    pdir = tmp_path / "projects" / pid
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "meta.json").write_text(json.dumps({"id": pid, "name": pid, "path": str(root)}), encoding="utf-8")


def test_resolve_initial_dir_and_format_relative(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    proj_root = tmp_path / "workspace" / "demo"
    docs_dir = proj_root / "docs"
    docs_dir.mkdir(parents=True)
    spec_file = docs_dir / "openapi.json"
    spec_file.write_text("{}", encoding="utf-8")

    monkeypatch.setattr(path_picker, "PROJECTS_DIR", tmp_path / "projects")
    _register_project(tmp_path, "demo", proj_root)

    # Archivo relativo existente → devuelve su carpeta padre
    assert path_picker.resolve_initial_dir("docs/openapi.json", "demo") == docs_dir
    # Subruta aún inexistente → sube a la carpeta padre existente más cercana
    assert path_picker.resolve_initial_dir("docs/sub/missing.yaml", "demo") == docs_dir
    # Sin ruta inicial con proyecto → raíz del proyecto
    assert path_picker.resolve_initial_dir("", "demo") == proj_root

    # Relativización dentro y fuera del proyecto
    rel, abs_p = path_picker.format_selected_path(
        str(spec_file), mode="file", project_id="demo", relative_to_project=True
    )
    assert rel == "docs/openapi.json"
    assert abs_p == str(spec_file)

    outside = tmp_path / "other" / "api.yaml"
    rel2, abs_p2 = path_picker.format_selected_path(
        str(outside), mode="file", project_id="demo", relative_to_project=True
    )
    assert rel2 == str(outside)
    assert abs_p2 == str(outside)

    # Carpeta: quita barra final
    d_fmt, _ = path_picker.format_selected_path(f"{docs_dir}/", mode="dir", project_id="demo", relative_to_project=True)
    assert d_fmt == "docs"


def test_pick_path_endpoint_success_cancel_and_unavailable(client, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(path_picker.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(path_picker.shutil, "which", lambda name: "/usr/bin/osascript" if name == "osascript" else None)

    chosen_dir = tmp_path / "my-proj"
    chosen_dir.mkdir()

    # 1. Selección exitosa
    def fake_ok(*args, **kwargs):
        return subprocess.CompletedProcess(args[0], 0, stdout=f"{chosen_dir}/\n", stderr="")

    monkeypatch.setattr(path_picker.subprocess, "run", fake_ok)
    r = client.post("/api/system/pick-path", json={"mode": "dir", "initial_path": str(tmp_path)})
    assert r.status_code == 200
    assert r.json() == {"cancelled": False, "path": str(chosen_dir), "absolute_path": str(chosen_dir)}

    # 2. Cancelación por el usuario (-128 en macOS)
    def fake_cancel(*args, **kwargs):
        return subprocess.CompletedProcess(args[0], 1, stdout="", stderr="execution error: User canceled. (-128)")

    monkeypatch.setattr(path_picker.subprocess, "run", fake_cancel)
    r2 = client.post("/api/system/pick-path", json={"mode": "file", "extensions": [".json", "yaml", "../bad"]})
    assert r2.status_code == 200
    assert r2.json() == {"cancelled": True, "path": None, "absolute_path": None}

    # 3. Sin herramienta nativa disponible → 501
    monkeypatch.setattr(path_picker.shutil, "which", lambda name: None)
    r3 = client.post("/api/system/pick-path", json={"mode": "dir"})
    assert r3.status_code == 501
