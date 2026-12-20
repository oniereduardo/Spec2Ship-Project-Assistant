"""Instala o retira la entrega automática del buzón en la configuración de cada agente.

- claude-hook: hooks SessionStart y UserPromptSubmit en ~/.claude/settings.json (se fusiona, no se reemplaza).
- antigravity-hook: clave «ai-orchestrator-inbox» en ~/.gemini/config/hooks.json.
- copilot-hook: hook userPromptSubmitted en ~/.copilot/hooks/orch-inbox.json.
- opencode-plugin: plugin ~/.config/opencode/plugins/orch-inbox.js.

Antes de modificar un archivo existente se guarda una copia «<archivo>.orch-bak». Todo es idempotente.
"""
import json
import os
import platform
import shlex
import shutil
from pathlib import Path

from app.core.config import ORCH_ROOT
from app.modules.agents import profiles as agent_profiles
MARK = "inbox --hook"


def _is_windows() -> bool:
    return platform.system() == "Windows"


def _orch() -> str:
    return str(ORCH_ROOT / "bin" / ("orch.cmd" if _is_windows() else "orch"))


def _home(rel: str) -> Path:
    return Path(os.path.expanduser(rel))


def target(delivery: str) -> Path | None:
    prof = agent_profiles.get_profile(delivery)
    if not prof or not prof.get("hook_file") or prof.get("hook_strategy") == "none":
        return None
    return _home(prof["hook_file"])


def _cmd(agent: str, flag: str = "") -> str:
    if _is_windows():
        agent_flag = "" if agent == "Claude Code" else f' --agent "{agent.replace(chr(34), "")}"'
        return f'"{_orch()}" inbox --hook{flag}{agent_flag}'
    env = "" if agent == "Claude Code" else f"ORCH_AGENT={shlex.quote(agent)} "
    return f"{env}{shlex.quote(_orch())} inbox --hook{flag} 2>/dev/null || true"


def _read_json(p: Path) -> dict:
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8") or "{}")
    except json.JSONDecodeError as e:
        raise ValueError(f"{p} no es JSON válido; corrígelo antes de instalar ({e})")
    return data if isinstance(data, dict) else {}


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():
        shutil.copy2(p, p.with_name(p.name + ".orch-bak"))
    p.write_text(text, encoding="utf-8")


def opencode_major() -> int:
    """Versión principal de OpenCode instalada (2 si no se puede saber: es la actual).
    OpenCode 2.x cambió la API de plugins: `export default {{ id, setup(api) }}` en lugar de funciones exportadas."""
    import re
    import subprocess
    exe = shutil.which("opencode")
    if not exe:
        return 2
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=8).stdout
    except (OSError, subprocess.SubprocessError):
        return 2
    m = re.search(r"(\d+)\.\d+", out or "")
    return int(m.group(1)) if m else 2


def _opencode_fetch(agent: str) -> str:
    return f'''import {{ execFileSync }} from "node:child_process";

const ORCH = {json.dumps(_orch())};

function fetchInbox(cwd) {{
  try {{
    return execFileSync(ORCH, ["inbox", "--hook=plain"], {{
      input: JSON.stringify({{ cwd: cwd || process.cwd() }}),
      encoding: "utf8",
      timeout: 3000,
      shell: process.platform === "win32",
      env: {{ ...process.env, ORCH_AGENT: {json.dumps(agent)} }},
      stdio: ["pipe", "pipe", "ignore"],
    }}).trim();
  }} catch {{
    return "";
  }}
}}
'''


def opencode_plugin(agent: str, major: int | None = None) -> str:
    major = opencode_major() if major is None else major
    head = f"// Instalado por Spec2Ship Project Assistant: inyecta en el contexto los mensajes del panel para {agent}.\n"
    if major >= 2:
        # OpenCode 2.x: un único servidor atiende todas las carpetas; la carpeta de cada sesión (y con ella el
        # proyecto de Spec2Ship) se obtiene de la propia sesión.
        return head + f"// Formato de plugin de OpenCode 2.x.\n" + _opencode_fetch(agent) + '''
async function sessionDir(api, cache, sessionID) {
  if (!sessionID) return "";
  if (cache.has(sessionID)) return cache.get(sessionID);
  let dir = "";
  try {
    const s = await api.session.get({ sessionID });
    const info = s?.data ?? s;
    dir = info?.location?.directory || "";
    if (dir && info?.subpath) dir = dir.replace(/[\\\\/]+$/, "") + "/" + info.subpath;
  } catch {}
  cache.set(sessionID, dir);
  return dir;
}

export default {
  id: "spec2ship.orch-inbox",
  setup(api) {
    const cache = new Map();
    api.session.hook("context", async (ctx) => {
      if (!Array.isArray(ctx?.system)) return;
      const text = fetchInbox((await sessionDir(api, cache, ctx.sessionID)) || process.cwd());
      if (!text) return;
      // El modelo lo recibe en este turno sin crear mensajes sintéticos que bloquean `opencode run`.
      ctx.system.push({ type: "text", text });
    });
  },
};
'''
    return head + "// Formato de plugin de OpenCode 1.x.\n" + _opencode_fetch(agent) + f'''
export const OrchInboxPlugin = async ({{ directory, worktree }} = {{}}) => {{
  const cwd = directory || worktree || process.cwd();
  return {{
    "experimental.chat.system.transform": async (_input, output) => {{
      const text = fetchInbox(cwd);
      if (text && Array.isArray(output?.system)) output.system.push(text);
    }},
  }};
}};

export default OrchInboxPlugin;
'''


def _shell_hook(agent: str, flag: str = "=plain") -> str:
    return (
        "#!/usr/bin/env sh\n"
        f"# Instalado por Spec2Ship Project Assistant: entrega automática del buzón para {agent}.\n"
        f"{_cmd(agent, flag)}\n"
    )


def _render(delivery: str, agent: str, install: bool) -> str | None:
    """Contenido nuevo del archivo (None = borrar el archivo)."""
    prof = agent_profiles.get_profile(delivery)
    p = target(delivery)
    if p is None or prof is None:
        raise ValueError(f"El tipo de entrega «{delivery}» no se instala automáticamente")
    strategy = prof.get("hook_strategy", "none")
    flag = prof.get("hook_flag", "")
    if strategy == "claude-json":
        cfg = _read_json(p)
        hooks = cfg.setdefault("hooks", {})
        for ev in ("SessionStart", "UserPromptSubmit"):
            groups = [g for g in hooks.get(ev, []) if not any(MARK in h.get("command", "") for h in g.get("hooks", []))]
            if install:
                groups.append({"hooks": [{"type": "command", "command": _cmd(agent, flag), "timeout": 5}]})
            if groups:
                hooks[ev] = groups
            else:
                hooks.pop(ev, None)
        if not hooks:
            cfg.pop("hooks", None)
        return json.dumps(cfg, indent=2, ensure_ascii=False) + "\n"
    if strategy == "antigravity-json":
        cfg = _read_json(p)
        cfg.pop("ai-orchestrator-inbox", None)
        if install:
            entry = [{"type": "command", "command": _cmd(agent, flag or "=antigravity"), "timeout": 5}]
            cfg["ai-orchestrator-inbox"] = {"SessionStart": entry, "PreInvocation": entry}
        return json.dumps(cfg, indent=2, ensure_ascii=False) + "\n"
    if strategy == "cursor-json":
        cfg = _read_json(p)
        cfg.setdefault("version", 1)
        hooks = cfg.setdefault("hooks", {})
        ev_list = [h for h in hooks.get("beforeSubmitPrompt", []) if MARK not in str(h.get("command", ""))]
        if install:
            ev_list.append({"command": _cmd(agent, flag or "=plain")})
        if ev_list:
            hooks["beforeSubmitPrompt"] = ev_list
        else:
            hooks.pop("beforeSubmitPrompt", None)
        return json.dumps(cfg, indent=2, ensure_ascii=False) + "\n"
    if strategy == "copilot-json":
        if not install:
            return None
        cfg = {
            "version": 1,
            "hooks": {
                "userPromptSubmitted": [{
                    "type": "command",
                    "command": _cmd(agent, flag or "=copilot"),
                    "timeoutSec": 5,
                }],
            },
        }
        return json.dumps(cfg, indent=2, ensure_ascii=False) + "\n"
    if strategy == "opencode-plugin":
        return opencode_plugin(agent) if install else None
    if strategy == "shell-hook":
        return _shell_hook(agent, flag or "=plain") if install else None
    raise ValueError(f"El tipo de entrega «{delivery}» no se instala automáticamente")


def plan(delivery: str, agent: str, install: bool = True) -> dict:
    """Qué cambiaría, sin tocar nada."""
    p = target(delivery)
    if p is None:
        raise ValueError(f"El tipo de entrega «{delivery}» no se instala automáticamente")
    old = p.read_text(encoding="utf-8") if p.exists() else None
    if not install and old is None:
        return {"file": str(p), "exists": False, "changes": False, "action": "uninstall",
                "old_content": None, "content": None, "backup": None}
    new = _render(delivery, agent, install)
    return {"file": str(p), "exists": old is not None, "changes": new != old, "action": "install" if install else "uninstall",
            "old_content": old, "content": new, "backup": str(p.with_name(p.name + ".orch-bak")) if old is not None else None}


def apply(delivery: str, agent: str, install: bool = True) -> dict:
    out = plan(delivery, agent, install)
    p = Path(out["file"])
    if out["changes"]:
        if out["content"] is None:
            shutil.move(str(p), str(p.with_name(p.name + ".orch-bak")))
        else:
            _write(p, out["content"])
            prof = agent_profiles.get_profile(delivery)
            if prof and prof.get("hook_strategy") == "shell-hook" and not _is_windows():
                os.chmod(p, 0o755)
    out.pop("content", None)
    out.pop("old_content", None)
    return out
