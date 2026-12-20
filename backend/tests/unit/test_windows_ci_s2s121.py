"""S2S-121: CI de Windows en verde. Las pruebas no tocan el registro real y uninstall.ps1 comprueba que borra la carpeta."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from app.db import autoselect
from app.modules.system import uninstall

APP = Path(__file__).resolve().parents[3]


def test_save_credentials_sets_pguser_through_the_registry_helper(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """La escritura en HKCU pasa por _set_windows_user_env (que conftest anula): ninguna prueba ensucia el registro."""
    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(autoselect, "_set_windows_user_env", lambda name, value: calls.append((name, value)))
    monkeypatch.setenv("PGPASSFILE", str(tmp_path / "pgpass"))
    monkeypatch.setenv("PGUSER", "antes")  # save_credentials define PGUSER: así monkeypatch lo deshace al terminar
    autoselect.save_credentials("postgres", "x")
    assert calls == [("PGUSER", "postgres")]


def test_pg_user_ignores_the_registry_in_tests(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PGUSER", raising=False)
    monkeypatch.setenv("PGPASSFILE", str(tmp_path / "pgpass"))
    assert autoselect._windows_user_env("PGUSER") is None
    assert autoselect.pg_user() is None


def test_root_removed_by_uninstall_ps1_when_it_asks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Con ORCH_UNINSTALL_ROOT_BY_CALLER=1 Python no programa el borrado: lo hace uninstall.ps1 y lo comprueba."""
    monkeypatch.setattr(uninstall, "os_items", lambda **kw: [])
    monkeypatch.setattr(uninstall, "_root_in_use", lambda: True)
    monkeypatch.setattr(uninstall, "_schedule_root_removal", lambda: pytest.fail("no debe programar el borrado"))
    monkeypatch.setenv("ORCH_UNINSTALL_ROOT_BY_CALLER", "1")
    res = uninstall.run_uninstall(keep_data=False)
    assert res["root_pending"] is True and res["root_removed"] is False
    assert uninstall.ORCH_ROOT.exists()


def test_deferred_removal_retries() -> None:
    src = (APP / "backend" / "app" / "modules" / "system" / "uninstall.py").read_text(encoding="utf-8")
    body = src[src.index("def _schedule_root_removal"):src.index("def plan_uninstall")]
    assert "for /l %i in (1,1,15)" in body and "if exist" in body


def test_uninstall_ps1_removes_and_verifies_the_folder() -> None:
    raw = (APP / "uninstall.ps1").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")  # Windows PowerShell 5.1 lee los acentos con BOM
    text = raw.decode("utf-8-sig")
    run = text.index("& $Py $Orch @orchArgs --yes")
    assert text.index("$env:ORCH_UNINSTALL_ROOT_BY_CALLER = '1'") < run
    after = text[run:]
    assert "Remove-Item -LiteralPath $root -Recurse -Force" in after
    # Cierra lo de Spec2Ship que aún use la carpeta (S2S-114), nunca el propio desinstalador ni quien lo lanzó
    assert "Stop-OurUsers $root (Get-FolderUsers $root" in after
    assert "for ($id = $PID; $id -and -not $Self.ContainsKey($id); $id = $procs[$id])" in text
    assert "exit 1" in after  # si queda algo, falla y dice qué
    assert "Puedes cerrar esta ventana" not in text


@pytest.mark.skipif(shutil.which("pwsh") is None, reason="requiere pwsh")
def test_uninstall_ps1_parses() -> None:
    code = ("$e = $null; [System.Management.Automation.Language.Parser]::ParseFile("
            f"'{APP / 'uninstall.ps1'}', [ref]$null, [ref]$e) | Out-Null; $e.Count")
    r = subprocess.run(["pwsh", "-NoProfile", "-Command", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and r.stdout.strip() == "0", r.stdout + r.stderr


def test_ci_pytest_annotations_read_the_log_as_text() -> None:
    for wf in ("ci.yml", "windows-postgres.yml"):
        text = (APP / ".github" / "workflows" / wf).read_text(encoding="utf-8")
        assert 'grep -aE "^(FAILED|ERROR) " pytest.log' in text, wf
        assert 'grep -E "^(FAILED|ERROR) " pytest.log' not in text, wf


def test_no_test_writes_the_real_windows_registry() -> None:
    """Toda escritura de variables de usuario en el backend pasa por la función que conftest anula."""
    offenders = []
    for path in (APP / "backend" / "app").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "SetValueEx" in text and "PGUSER" in text and path.name != "autoselect.py":
            offenders.append(str(path))
    assert offenders == []
    src = (APP / "backend" / "app" / "db" / "autoselect.py").read_text(encoding="utf-8")
    assert src.count("SetValueEx") == 1
