"""S2S-133: en Windows el asistente guardaba project.json en cp1252 y el siguiente arranque fallaba (UnicodeDecodeError
en seed_projects). Toda E/S de texto del backend fija la codificación y los archivos ya escritos se reparan."""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from app.db import session
from app.shared import jsonfile

APP_DIR = Path(__file__).resolve().parents[2] / "app"
NAME = "Banca · Gestión de pagos — año 2026"
NOT_TEXT_OPEN = {"tarfile", "zipfile", "webbrowser", "os"}             # sus .open() no abren texto con codificación


def _meta(pid: str, path: str, name: str = NAME) -> str:
    return json.dumps({"id": pid, "name": name, "path": path, "description": "", "stack": "flutter", "color": ""},
                      indent=2, ensure_ascii=False)


def test_read_repairs_a_cp1252_file_and_keeps_utf8_and_bom(tmp_path: Path) -> None:
    f = tmp_path / "p.json"
    f.write_bytes(_meta("a", "/x").encode("cp1252"))
    with pytest.raises(UnicodeDecodeError):
        f.read_text(encoding="utf-8")                                 # lo que tumbaba el arranque
    assert jsonfile.read_json(f)["name"] == NAME
    assert json.loads(f.read_text(encoding="utf-8"))["name"] == NAME  # reescrito en UTF-8
    g = tmp_path / "bom.json"
    g.write_bytes(b"\xef\xbb\xbf" + _meta("b", "/y").encode("utf-8"))
    assert jsonfile.read_json(g)["id"] == "b"
    assert g.read_bytes().startswith(b"\xef\xbb\xbf")                 # un UTF-8 válido no se toca


def test_startup_registers_a_cp1252_project_and_skips_a_broken_one(tmp_path: Path, monkeypatch, caplog) -> None:
    """CA-02/03: el backend arranca; el proyecto en cp1252 se registra y el ilegible se omite con aviso."""
    projects = tmp_path / "projects"
    for pid, data in (("legacy", _meta("legacy", str(tmp_path / "repo-a")).encode("cp1252")),
                      ("broken", b"{ no es json"),
                      ("sinpath", json.dumps({"id": "sinpath"}).encode()),
                      ("ok", _meta("ok", str(tmp_path / "repo-b"), "Normal").encode("utf-8"))):
        (projects / pid).mkdir(parents=True)
        (projects / pid / "project.json").write_bytes(data)
    monkeypatch.setattr(session, "PROJECTS_DIR", projects)
    url = f"sqlite:///{tmp_path / 'orch.db'}"
    session.init_db(url=url)
    with session.get_conn(url) as conn:
        rows = {r[0]: r[1] for r in conn.execute("SELECT id, name FROM projects").fetchall()}
    assert rows == {"legacy": NAME, "ok": "Normal"}
    assert "broken" in caplog.text and "sinpath" in caplog.text
    session.init_db(url=url)                                          # segundo arranque: igual, sin errores


def _text_io_without_encoding(tree: ast.AST) -> list[int]:
    bad = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        kw = {k.arg for k in node.keywords}
        if "encoding" in kw:
            continue
        f = node.func
        if isinstance(f, ast.Attribute) and f.attr in ("read_text", "write_text"):
            bad.append(node.lineno)
        else:
            # open(ruta, modo) y Path.open(modo); otros .open(…) (urllib, zipfile…) no reciben un modo de texto
            if isinstance(f, ast.Name) and f.id == "open":
                mode = node.args[1] if len(node.args) > 1 else None
            elif isinstance(f, ast.Attribute) and f.attr == "open" and \
                    not (isinstance(f.value, ast.Name) and f.value.id in NOT_TEXT_OPEN) and \
                    (not node.args or isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                mode = node.args[0] if node.args else None
            else:
                continue
            mode = mode or next((k.value for k in node.keywords if k.arg == "mode"), None)
            text_mode = "r" if mode is None else (mode.value if isinstance(mode, ast.Constant) else "b?")
            if "b" not in text_mode:
                bad.append(node.lineno)
    return bad


def test_backend_text_io_always_sets_the_encoding() -> None:
    """CA-04: en Windows, sin `encoding` Python usa la codificación del sistema (cp1252), no UTF-8."""
    found = []
    for py in sorted(APP_DIR.rglob("*.py")):
        lines = _text_io_without_encoding(ast.parse(py.read_text(encoding="utf-8")))
        found += [f"{py.relative_to(APP_DIR.parent)}:{n}" for n in lines]
    assert not found, "E/S de texto sin encoding:\n" + "\n".join(found)
