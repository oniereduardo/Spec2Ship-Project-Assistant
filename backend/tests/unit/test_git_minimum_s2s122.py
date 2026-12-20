"""S2S-122: Git mínimo que entienda el repositorio SHA-256 (instaladores, orch update y actualizador del panel).

Con Git 2.22 «git clone» fallaba con «protocol error: unexpected '<64 caracteres> HEAD'»: los instaladores lo daban por
bueno (mínimo 2.0.0). El mínimo real se comprueba en CI (job «Git mínimo · SHA-256» de ci.yml).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app.modules.system import updater

APP = Path(__file__).resolve().parents[3]
INSTALL_PS1 = APP / "scripts" / "install-windows.ps1"
UNIX = pytest.mark.skipif(os.name == "nt", reason="Git falso en sh: en Windows lo cubre el job «Git mínimo» de ci.yml")


def _pwsh() -> str | None:
    return shutil.which("pwsh") or ("/opt/homebrew/bin/pwsh" if Path("/opt/homebrew/bin/pwsh").is_file() else None)


def _fake_bin(tmp_path: Path, git_version: str, include: tuple[str, ...] = ()) -> Path:
    b = tmp_path / "fakebin"
    b.mkdir(exist_ok=True)
    git = b / "git"
    git.write_text(f'#!/bin/sh\n[ "$1" = "--version" ] && {{ echo "git version {git_version}"; exit 0; }}\n'
                   'echo "git $*" >> "${FAKE_LOG:-/dev/null}"\nexit 0\n', encoding="utf-8")
    git.chmod(0o755)
    for cmd in include:
        src = shutil.which(cmd)
        if src and not (b / cmd).exists():
            os.symlink(src, b / cmd)
    return b


# ── CA-02: el mismo mínimo en todas partes, y entiende SHA-256 ───────────────────────────────────────────────────

def test_same_minimum_everywhere() -> None:
    ps = re.search(r"git\s*=\s*'(\d+\.\d+\.\d+)'", INSTALL_PS1.read_text(encoding="utf-8-sig")).group(1)
    sh = re.search(r'^MIN_GIT="(\d+\.\d+\.\d+)"', (APP / "install.sh").read_text(encoding="utf-8"), re.M).group(1)
    upd = re.search(r'^MIN_GIT="(\d+\.\d+\.\d+)"', (APP / "bin" / "orch-update").read_text(encoding="utf-8"), re.M).group(1)
    upd_ps = re.search(r"\$MinGit = '(\d+\.\d+\.\d+)'", (APP / "bin" / "orch-update.ps1").read_text(encoding="utf-8-sig")).group(1)
    assert ps == sh == upd == upd_ps == updater.MIN_GIT
    # Git empezó a entender repositorios SHA-256 en la 2.29
    assert updater.parse_semver(updater.MIN_GIT) >= (2, 29, 0)


def test_ci_checks_the_minimum_with_real_git() -> None:
    ci = (APP / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    job = ci[ci.index("git-minimum:"):]
    assert "MinGit-$ver-64-bit.zip" in job and "Test-Git $min" in job and "Test-Git '2.28.0'" in job
    assert "clone" in job and "fetch --quiet --tags" in job and "pull --ff-only" in job


# ── CA-01 / CA-03: install.sh ────────────────────────────────────────────────────────────────────────────────────

@UNIX
def test_install_sh_stops_before_clone_with_old_git(tmp_path: Path) -> None:
    fake = _fake_bin(tmp_path, "2.22.0", include=("node", "npm", "python3", "python3.12", "python3.11", "uname", "mkdir",
                                                   "dirname", "cat", "grep", "sed", "tr", "head", "id", "env"))
    (fake / "node").unlink(missing_ok=True)
    (fake / "node").write_text("#!/bin/sh\necho v20.0.0\n", encoding="utf-8")
    (fake / "node").chmod(0o755)
    root = tmp_path / "orch-old-git"
    env = {**os.environ, "PATH": str(fake), "ORCH_ROOT": str(root), "ORCH_STATE_DIR": str(tmp_path / "state"), "CI": "1"}
    res = subprocess.run([shutil.which("bash") or "bash", str(APP / "install.sh"), "--no-start", "--no-pause", "--no-path"],
                         env=env, capture_output=True, text=True, timeout=30)
    out = res.stdout + res.stderr
    assert res.returncode == 1, out
    assert "Git 2.22.0 no puede descargar Spec2Ship: hace falta 2.29.0 o superior" in out
    assert "es anterior a 2.29.0 y no puede descargar Spec2Ship (su repositorio usa SHA-256). Actualízalo:" in res.stderr
    assert "Falta git." not in res.stderr
    assert "Descargando el código" not in out


# ── CA-01 / CA-03: install-windows.ps1 ───────────────────────────────────────────────────────────────────────────

def _ps(tmp_path: Path, body: str, fake: Path) -> subprocess.CompletedProcess[str]:
    pwsh = _pwsh()
    if not pwsh:
        pytest.skip("pwsh no disponible")
    root = tmp_path / "orch-root"
    (root / "logs").mkdir(parents=True, exist_ok=True)
    home = tmp_path / "pwsh-home"
    home.mkdir(exist_ok=True)
    env = {**os.environ, "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "XDG_DATA_HOME": str(home / ".local"),
           "XDG_CACHE_HOME": str(home / ".cache"), "CI": "1", "PATH": f"{fake}:/usr/bin:/bin", "ORCH_ROOT": str(root),
           "ORCH_STATE_DIR": str(tmp_path / "state"), "FAKE_LOG": str(tmp_path / "winget.log")}
    code = f"""
    $ErrorActionPreference = 'Stop'
    . '{INSTALL_PS1}'
    function Write-Progress {{ param($Activity, $Status, [int]$Id, [int]$ParentId, [int]$PercentComplete = -1, [switch]$Completed) }}
    {body}
    """
    return subprocess.run([pwsh, "-NoProfile", "-Command", code], env=env, capture_output=True, text=True, timeout=90)


@UNIX
def test_ps1_scan_marks_old_git_outdated_and_explains(tmp_path: Path) -> None:
    fake = _fake_bin(tmp_path, "2.22.0.windows.1")
    res = _ps(tmp_path, """
      $g = Find-GitInfo
      Write-Output ('JSON:' + (@{ ok = $g.ok; outdated = $g.outdated; ver = $g.version; path = [string]$g.path;
                                  msg = (Get-GitRequirementMessage $g) } | ConvertTo-Json -Compress))
    """, fake)
    assert res.returncode == 0, res.stderr + res.stdout
    r = json.loads([ln for ln in res.stdout.splitlines() if ln.startswith("JSON:")][-1][5:])
    assert r["ok"] is False and r["outdated"] is True and r["ver"] == "2.22.0"
    assert r["path"].endswith("git")
    assert "Git 2.22.0 es anterior a 2.29.0 y no puede descargar Spec2Ship (su repositorio usa SHA-256)" in r["msg"]
    assert "winget upgrade --id Git.Git -e" in r["msg"]


@UNIX
@pytest.mark.parametrize("upgrade_rc, calls", [
    (0, ["upgrade"]),                       # winget actualiza el Git que instaló
    (-1978335212, ["upgrade", "install"]),  # ese Git no lo instaló winget: se instala la versión actual
])
def test_ps1_old_git_is_upgraded_not_reinstalled(tmp_path: Path, upgrade_rc: int, calls: list[str]) -> None:
    fake = _fake_bin(tmp_path, "2.22.0")
    (fake / "winget").write_text('#!/bin/sh\necho "$1" >> "$FAKE_LOG"\nexit 0\n', encoding="utf-8")
    (fake / "winget").chmod(0o755)
    res = _ps(tmp_path, f"""
      $script:UpgradeTools = @('git')
      $script:ToolSeconds.git = 2
      # El código real de winget no cabe en la salida de un script sh: la primera llamada lo fija desde aquí
      $script:fakeCodes = [System.Collections.Queue]::new(@([int]{upgrade_rc}, 0))
      $orig = Get-Command Start-Process -CommandType Cmdlet
      function Start-Process {{
        param($FilePath, $ArgumentList, [switch]$NoNewWindow, [switch]$PassThru, $RedirectStandardOutput, $RedirectStandardError)
        $p = & $orig -FilePath $FilePath -ArgumentList $ArgumentList -NoNewWindow -PassThru `
          -RedirectStandardOutput $RedirectStandardOutput -RedirectStandardError $RedirectStandardError
        $p.WaitForExit()
        $c = $script:fakeCodes.Dequeue()
        return [pscustomobject]@{{ HasExited = $true; ExitCode = $c; Handle = 1 }} | Add-Member -MemberType ScriptMethod -Name WaitForExit -Value {{ }} -PassThru
      }}
      $ok = Install-ToolWithWinget -Tool 'git' -HeartbeatSeconds 1 -PollMilliseconds 100
      Write-Output ('JSON:' + (@{{ ok = $ok }} | ConvertTo-Json -Compress))
    """, fake)
    assert res.returncode == 0, res.stderr + res.stdout
    assert json.loads([ln for ln in res.stdout.splitlines() if ln.startswith("JSON:")][-1][5:])["ok"] is True
    assert (tmp_path / "winget.log").read_text(encoding="utf-8").split() == calls
    assert "Actualizando Git" in res.stdout


def test_ps1_requirement_check_uses_the_git_message() -> None:
    src = INSTALL_PS1.read_text(encoding="utf-8-sig")
    assert "if (-not $scan.git.ok)    { Fail (Get-GitRequirementMessage $scan.git) }" in src
    assert "if ($info.outdated) { $script:UpgradeTools += $tool }" in src
    rescan = src.index("$scan = Scan-Requirements\n    if (-not $scan.git.ok)")
    assert rescan < src.index("Invoke-Step 'git clone'")


# ── orch update y actualizador del panel ─────────────────────────────────────────────────────────────────────────

@UNIX
def test_orch_update_refuses_old_git(tmp_path: Path) -> None:
    app = tmp_path / "app"
    (app / "bin").mkdir(parents=True)
    shutil.copy(APP / "bin" / "orch-update", app / "bin" / "orch-update")
    (app / "bin" / "_env.sh").write_text('ORCH_API="http://127.0.0.1:9"\n', encoding="utf-8")
    fake = _fake_bin(tmp_path, "2.22.0", include=("bash", "cat", "grep", "head", "dirname"))
    log = tmp_path / "git.log"
    r = subprocess.run([shutil.which("bash") or "bash", str(app / "bin" / "orch-update")], cwd=app, capture_output=True, text=True, timeout=30,
                       env={**os.environ, "PATH": str(fake), "FAKE_LOG": str(log)})
    assert r.returncode == 1
    assert "Git 2.22.0 es anterior a 2.29.0" in r.stderr
    assert not log.exists() or "pull" not in log.read_text(encoding="utf-8")


@pytest.mark.parametrize("ver, old", [("2.22.0", True), ("2.28.9", True), ("2.29.0", False), ("2.54.0", False), ("", False)])
def test_git_too_old(ver: str, old: bool) -> None:
    assert updater.git_too_old(ver) is old


def test_status_and_apply_refuse_old_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(updater, "STATE_FILE", tmp_path / "update_state.json")
    monkeypatch.setattr(updater, "is_git_repo", lambda: True)
    monkeypatch.setattr(updater, "_dirty_files", lambda limit=10: [])
    monkeypatch.setattr(updater, "_repo_slug", lambda: "o/r")
    monkeypatch.setattr(updater, "git_version", lambda: "2.22.0")
    (tmp_path / "update_state.json").write_text(
        json.dumps({"status": "ready_to_apply", "tag": "v9.9.9", "latest_version": "9.9.9"}), encoding="utf-8")
    st = updater.get_status()
    assert st["git_outdated"] is True and st["git_version"] == "2.22.0" and st["git_min"] == updater.MIN_GIT
    with pytest.raises(ValueError, match="Git 2.22.0 es anterior a 2.29.0"):
        updater.start_apply()
    assert json.loads((tmp_path / "update_state.json").read_text(encoding="utf-8"))["status"] == "ready_to_apply"


def test_old_git_message_is_translated() -> None:
    from app.shared import errors_i18n
    msg = "Git 2.22.0 es anterior a 2.29.0 y no puede descargar las actualizaciones de Spec2Ship: actualiza Git"
    assert errors_i18n.to_en(msg) == "Git 2.22.0 is older than 2.29.0 and cannot download Spec2Ship updates: update Git"


def test_panel_shows_old_git_and_disables_apply() -> None:
    jsx = (APP / "frontend" / "src" / "features" / "settings" / "components" / "UpdateManager.jsx").read_text(encoding="utf-8")
    assert 'data-testid="update-git-outdated"' in jsx
    assert "disabled={applyingReq || Boolean(st?.dirty) || Boolean(st?.git_outdated)}" in jsx
