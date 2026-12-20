"""Contrato declarativo de perfiles de agentes (built-in + ~/.ai-orchestrator/agents/*.json).

Permite añadir cualquier agente nuevo sin tocar código del backend: basta con colocar un archivo JSON
en `~/.ai-orchestrator/agents/<id>.json` (o crearlo mediante `POST /api/agents/profiles`) con:
  - id: identificador de entrega (ej. "aider-hook")
  - name: nombre visible del agente (ej. "Aider")
  - role: rol sugerido (opcional)
  - color: color hex #RRGGBB (opcional)
  - hook_file: ruta del archivo de hook/plugin (opcional, soporta ~)
  - hook_strategy: claude-json | antigravity-json | cursor-json | opencode-plugin | shell-hook | none
  - hook_flag: bandera extra para `orch inbox --hook<flag>` (ej. "=plain", "=antigravity", "")
  - instructions_file: ruta del archivo global de instrucciones (opcional, soporta ~)
  - detect_files: lista opcional de archivos adicionales donde verificar instalación del hook
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.core.config import ORCH_ROOT

VALID_STRATEGIES = ("claude-json", "antigravity-json", "cursor-json", "copilot-json", "opencode-plugin", "shell-hook", "none")
PROFILE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,40}$")

# S2S-105 / #1177: comandos CLI no interactivos por defecto para el ejecutor de agentes (desactivado por defecto)
DEFAULT_RUNNER_COMMANDS: dict[str, list[str]] = {
    "Antigravity": ["agy", "-p", "{prompt}"],
    "Claude Code": ["claude", "-p", "{prompt}"],
    "OpenCode": ["opencode", "run", "{prompt}"],
    "GitHub Copilot": ["copilot", "-p", "{prompt}"],
    "Gemini CLI": ["gemini", "-p", "{prompt}"],
    "Codex CLI": ["codex", "exec", "{prompt}"],
    "Kilo CLI": ["kilo", "run", "{prompt}"],
    "Freebuff CLI": ["freebuff", "--trust-agents", "{prompt}"],
}

# Metadatos de adaptadores CLI (#1177): archivos de configuración del usuario respetados en solo lectura
RUNNER_ADAPTERS: dict[str, dict[str, Any]] = {
    "Antigravity": {"command": DEFAULT_RUNNER_COMMANDS["Antigravity"], "readonly_configs": ["~/.gemini/config/hooks.json", "~/.gemini/GEMINI.md"]},
    "Claude Code": {"command": DEFAULT_RUNNER_COMMANDS["Claude Code"], "readonly_configs": ["~/.claude/settings.json"]},
    "OpenCode": {"command": DEFAULT_RUNNER_COMMANDS["OpenCode"], "readonly_configs": ["~/.config/opencode/opencode.json"]},
    "GitHub Copilot": {"command": DEFAULT_RUNNER_COMMANDS["GitHub Copilot"], "readonly_configs": ["~/.copilot/config.json"]},
    "Gemini CLI": {"command": DEFAULT_RUNNER_COMMANDS["Gemini CLI"], "readonly_configs": ["~/.gemini/settings.json"]},
    "Codex CLI": {"command": DEFAULT_RUNNER_COMMANDS["Codex CLI"], "readonly_configs": ["~/.codex/config.toml"]},
    "Kilo CLI": {"command": DEFAULT_RUNNER_COMMANDS["Kilo CLI"], "readonly_configs": ["~/.config/kilo/kilo.jsonc"]},
    "Freebuff CLI": {"command": DEFAULT_RUNNER_COMMANDS["Freebuff CLI"], "readonly_configs": ["mcp.json", "~/.freebuff/mcp.json"]},
}


def default_runner_command(agent_name: str) -> list[str]:
    """Devuelve el comando CLI no interactivo por defecto para un agente (lista vacía si no admite modo headless)."""
    return list(DEFAULT_RUNNER_COMMANDS.get((agent_name or "").strip(), []))


def runner_adapter_info(agent_name: str) -> dict[str, Any] | None:
    """Devuelve la ficha del adaptador CLI headless si existe."""
    info = RUNNER_ADAPTERS.get((agent_name or "").strip())
    return dict(info) if info else None

BUILTIN_PROFILES: dict[str, dict[str, Any]] = {
    "claude-hook": {
        "id": "claude-hook",
        "name": "Claude Code",
        "role": "Arquitectura, planificación y revisión",
        "color": "#D97757",
        "hook_file": "~/.claude/settings.json",
        "hook_strategy": "claude-json",
        "hook_flag": "",
        "instructions_file": "~/.claude/CLAUDE.md",
        "detect_files": ["~/.claude/settings.json"],
        "builtin": True,
    },
    "antigravity-hook": {
        "id": "antigravity-hook",
        "name": "Antigravity",
        "role": "UI/UX, análisis y pruebas visuales",
        "color": "#4C8DFF",
        "hook_file": "~/.gemini/config/hooks.json",
        "hook_strategy": "antigravity-json",
        "hook_flag": "=antigravity",
        "instructions_file": "~/.gemini/GEMINI.md",
        "detect_files": ["~/.gemini/config/hooks.json"],
        "builtin": True,
    },
    "opencode-plugin": {
        "id": "opencode-plugin",
        "name": "OpenCode",
        "role": "Implementación y tests automatizados",
        "color": "#2FB67C",
        "hook_file": "~/.config/opencode/plugins/orch-inbox.js",
        "hook_strategy": "opencode-plugin",
        "hook_flag": "=plain",
        "instructions_file": "~/.config/opencode/AGENTS.md",
        "detect_files": [
            "~/.config/opencode/plugins/orch-inbox.js",
            "~/.config/opencode/plugins/orch-inbox.ts",
        ],
        "builtin": True,
    },
    "codex-hook": {
        "id": "codex-hook",
        "name": "Codex CLI",
        "role": "Implementación y refactorización",
        "color": "#10A37F",
        "hook_file": "~/.codex/hooks/orch-inbox.sh",
        "hook_strategy": "shell-hook",
        "hook_flag": "=plain",
        "instructions_file": "~/.codex/AGENTS.md",
        "detect_files": ["~/.codex/hooks/orch-inbox.sh"],
        "builtin": True,
    },
    "gemini-hook": {
        "id": "gemini-hook",
        "name": "Gemini CLI",
        "role": "Investigación y análisis de código",
        "color": "#4285F4",
        "hook_file": "~/.gemini/settings.json",
        "hook_strategy": "claude-json",
        "hook_flag": "",
        "instructions_file": "~/.gemini/GEMINI.md",
        "detect_files": ["~/.gemini/settings.json"],
        "builtin": True,
    },
    "cursor-hook": {
        "id": "cursor-hook",
        "name": "Cursor",
        "role": "Edición asistida e iteración rápida",
        "color": "#7C7CF0",
        "hook_file": "~/.cursor/hooks.json",
        "hook_strategy": "cursor-json",
        "hook_flag": "=plain",
        "instructions_file": "~/.cursor/rules/spec2ship.mdc",
        "detect_files": ["~/.cursor/hooks.json"],
        "builtin": True,
    },
    "windsurf-hook": {
        "id": "windsurf-hook",
        "name": "Windsurf",
        "role": "Desarrollo guiado y refactor",
        "color": "#09B6A2",
        "hook_file": "~/.codeium/windsurf/hooks.json",
        "hook_strategy": "cursor-json",
        "hook_flag": "=plain",
        "instructions_file": "~/.codeium/windsurf/memories/global_rules.md",
        "detect_files": ["~/.codeium/windsurf/hooks.json"],
        "builtin": True,
    },
    "copilot-hook": {
        "id": "copilot-hook",
        "name": "GitHub Copilot",
        "role": "Asistencia en código y revisiones",
        "color": "#8B93A1",
        "hook_file": "~/.copilot/hooks/orch-inbox.json",
        "hook_strategy": "copilot-json",
        "hook_flag": "=copilot",
        "instructions_file": "~/.copilot/copilot-instructions.md",
        "detect_files": ["~/.copilot/hooks/orch-inbox.json"],
        "builtin": True,
    },
    "kilo-cli": {
        "id": "kilo-cli",
        "name": "Kilo CLI",
        "role": "Implementación autónoma y refactorización",
        "color": "#F59E0B",
        "hook_file": None,
        "hook_strategy": "none",
        "hook_flag": "=plain",
        "instructions_file": None,
        "detect_files": ["~/.config/kilo/kilo.jsonc"],
        "builtin": True,
    },
    "freebuff-cli": {
        "id": "freebuff-cli",
        "name": "Freebuff CLI",
        "role": "Autoejecución multi-agente CLI",
        "color": "#8B5CF6",
        "hook_file": None,
        "hook_strategy": "none",
        "hook_flag": "=plain",
        "instructions_file": None,
        "detect_files": ["~/.freebuff/mcp.json"],
        "builtin": True,
    },
}


def profiles_dir() -> Path:
    return ORCH_ROOT / "agents"


def _normalize(raw: dict[str, Any], *, builtin: bool = False) -> dict[str, Any] | None:
    pid = str(raw.get("id", "")).strip().lower()
    name = str(raw.get("name", "")).strip()
    if not pid or not PROFILE_ID_RE.match(pid) or not name:
        return None
    strategy = str(raw.get("hook_strategy") or "none").strip()
    if strategy not in VALID_STRATEGIES:
        strategy = "none"
    hook_file = str(raw.get("hook_file") or "").strip() or None
    inst_file = str(raw.get("instructions_file") or "").strip() or None
    detect = raw.get("detect_files")
    if not isinstance(detect, list) or not detect:
        detect = [hook_file] if hook_file else []
    color = str(raw.get("color") or "#8B93A1").strip()
    if not re.match(r"^#[0-9A-Fa-f]{6}$", color):
        color = "#8B93A1"
    return {
        "id": pid,
        "name": name[:60],
        "role": str(raw.get("role") or "")[:120],
        "color": color,
        "hook_file": hook_file,
        "hook_strategy": strategy,
        "hook_flag": str(raw.get("hook_flag") or ""),
        "instructions_file": inst_file,
        "detect_files": [str(x) for x in detect if x],
        "builtin": builtin,
    }


def custom_profiles() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    d = profiles_dir()
    if not d.is_dir():
        return out
    for path in sorted(d.glob("*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(raw, dict):
            continue
        raw.setdefault("id", path.stem)
        prof = _normalize(raw, builtin=False)
        if prof and prof["id"] not in ("manual", "none"):
            out[prof["id"]] = prof
    return out


def all_profiles() -> dict[str, dict[str, Any]]:
    merged = {k: dict(v) for k, v in BUILTIN_PROFILES.items()}
    merged.update(custom_profiles())
    return merged


def get_profile(delivery: str) -> dict[str, Any] | None:
    return all_profiles().get(delivery)


def valid_delivery_types() -> tuple[str, ...]:
    return tuple(all_profiles().keys()) + ("manual", "none")


def delivery_files_map() -> dict[str, list[str]]:
    return {pid: list(p["detect_files"]) for pid, p in all_profiles().items() if p.get("detect_files")}


def save_profile(raw: dict[str, Any]) -> dict[str, Any]:
    prof = _normalize(raw, builtin=False)
    if not prof:
        raise ValueError("Perfil inválido: se requiere id (a-z, 0-9, -, _) y name")
    if prof["id"] in ("manual", "none"):
        raise ValueError(f"El id «{prof['id']}» está reservado")
    d = profiles_dir()
    d.mkdir(parents=True, exist_ok=True)
    payload = {k: v for k, v in prof.items() if k != "builtin"}
    (d / f"{prof['id']}.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return prof


def delete_profile(profile_id: str) -> bool:
    pid = profile_id.strip().lower()
    if pid in BUILTIN_PROFILES and not (profiles_dir() / f"{pid}.json").exists():
        raise ValueError(f"El perfil integrado «{pid}» no se puede eliminar")
    path = profiles_dir() / f"{pid}.json"
    if not path.exists():
        return False
    path.unlink()
    return True
