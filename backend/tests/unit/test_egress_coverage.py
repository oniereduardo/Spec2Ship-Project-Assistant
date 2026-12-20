"""S2S-126 (CA-09): guardia estática. Todo el tráfico del backend hacia GitLab/GitHub pasa por egress.

Si alguien añade un `urlopen` directo o un git con red en los módulos de GitLab/GitHub, esta prueba falla.
"""
from __future__ import annotations

import ast
from pathlib import Path

INTEGRATIONS = Path(__file__).resolve().parents[2] / "app" / "modules" / "integrations"
GIT_HOSTING = ("service.py", "repo_service.py", "repo_router.py", "git_connections.py")
APIM_MODULES = ("api_managers_service.py", "openapi_sync.py")
NETWORK_GIT = {"fetch", "pull", "push", "ls-remote", "clone", "remote-update"}


def _calls(tree: ast.AST) -> list[ast.Call]:
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call)]


def _name(func: ast.AST) -> str:
    if isinstance(func, ast.Attribute):
        return f"{_name(func.value)}.{func.attr}"
    return func.id if isinstance(func, ast.Name) else ""


def test_no_direct_urlopen_in_gitlab_github_modules() -> None:
    for name in GIT_HOSTING + APIM_MODULES:
        tree = ast.parse((INTEGRATIONS / name).read_text(encoding="utf-8"))
        bad = [c.lineno for c in _calls(tree) if _name(c.func).endswith("urlopen") or _name(c.func).endswith("build_opener")]
        assert not bad, f"{name}: urlopen directo en las líneas {bad}; usa egress.open_url(conn_id, …)"


def test_gitlab_github_http_helpers_pass_the_connection() -> None:
    src = (INTEGRATIONS / "repo_service.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    for c in _calls(tree):
        if _name(c.func) in ("_gl", "_gh"):
            assert len(c.args) == 4, f"repo_service.py:{c.lineno}: {_name(c.func)} sin la conexión"
    svc = ast.parse((INTEGRATIONS / "service.py").read_text(encoding="utf-8"))
    for c in _calls(svc):
        if _name(c.func) == "_http" and c.args and isinstance(c.args[0], ast.JoinedStr):
            text = ast.unparse(c.args[0])
            if "api/v4" in text or "/user" in text and "basecamp" not in text:
                assert any(k.arg == "conn_id" for k in c.keywords), f"service.py:{c.lineno}: _http sin conn_id"


def test_network_git_only_in_repo_fetch_with_the_route_env() -> None:
    for path in INTEGRATIONS.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        funcs = {id(n): n.name for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) for n in [f]}
        for f in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
            for c in _calls(f):
                if not _name(c.func).endswith("subprocess.run") or not c.args or not isinstance(c.args[0], ast.List):
                    continue
                words = {e.value for e in c.args[0].elts if isinstance(e, ast.Constant) and isinstance(e.value, str)}
                if words & NETWORK_GIT:
                    assert path.name == "repo_service.py" and f.name in ("repo_fetch", "repo_push"), \
                        f"{path.name}:{c.lineno}: git con red fuera de repo_fetch/repo_push ({sorted(words & NETWORK_GIT)})"
                    assert any(k.arg == "env" for k in c.keywords), f"{path.name}:{c.lineno}: git sin el entorno de la ruta"
        assert funcs is not None
