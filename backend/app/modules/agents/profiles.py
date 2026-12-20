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
    "OpenCode": ["opencode", "run", "--format", "json", "{prompt}"],
    "GitHub Copilot": ["copilot", "-p", "{prompt}"],
    "Gemini CLI": ["gemini", "-p", "{prompt}"],
    "Codex CLI": ["codex", "exec", "{prompt}"],
    "Cursor": ["cursor-agent", "-p", "{prompt}"],
    "Kilo CLI": ["kilo", "run", "--auto", "{prompt}"],
    "Freebuff CLI": ["freebuff", "--trust-agents"],
    "Aider": ["aider", "--yes-always", "--message", "{prompt}"],
    "Amp": ["amp", "-x", "{prompt}"],
    "Goose": ["goose", "run", "--text", "{prompt}"],
    "Kiro": ["q", "chat", "--no-interactive", "{prompt}"],
}

# Metadatos de adaptadores CLI (#1177): archivos de configuración del usuario respetados en solo lectura
RUNNER_ADAPTERS: dict[str, dict[str, Any]] = {
    "Antigravity": {"command": DEFAULT_RUNNER_COMMANDS["Antigravity"], "readonly_configs": ["~/.gemini/config/hooks.json", "~/.gemini/GEMINI.md"]},
    "Claude Code": {"command": DEFAULT_RUNNER_COMMANDS["Claude Code"], "readonly_configs": ["~/.claude/settings.json"]},
    "OpenCode": {"command": DEFAULT_RUNNER_COMMANDS["OpenCode"], "readonly_configs": ["~/.config/opencode/opencode.json"]},
    "GitHub Copilot": {"command": DEFAULT_RUNNER_COMMANDS["GitHub Copilot"], "readonly_configs": ["~/.copilot/config.json"]},
    "Gemini CLI": {"command": DEFAULT_RUNNER_COMMANDS["Gemini CLI"], "readonly_configs": ["~/.gemini/settings.json"]},
    "Codex CLI": {"command": DEFAULT_RUNNER_COMMANDS["Codex CLI"], "readonly_configs": ["~/.codex/config.toml"]},
    "Cursor": {"command": DEFAULT_RUNNER_COMMANDS["Cursor"], "readonly_configs": ["~/.cursor/mcp.json"]},
    "Kilo CLI": {"command": DEFAULT_RUNNER_COMMANDS["Kilo CLI"], "readonly_configs": ["~/.config/kilo/kilo.jsonc"]},
    "Freebuff CLI": {"command": DEFAULT_RUNNER_COMMANDS["Freebuff CLI"], "readonly_configs": ["mcp.json", "~/.freebuff/mcp.json"], "mode": "pty"},
    "Aider": {"command": DEFAULT_RUNNER_COMMANDS["Aider"], "readonly_configs": ["~/.aider.conf.yml"]},
    "Amp": {"command": DEFAULT_RUNNER_COMMANDS["Amp"], "readonly_configs": ["~/.config/amp/settings.json"]},
    "Goose": {"command": DEFAULT_RUNNER_COMMANDS["Goose"], "readonly_configs": ["~/.config/goose/config.yaml"]},
    "Kiro": {"command": DEFAULT_RUNNER_COMMANDS["Kiro"], "readonly_configs": ["~/.kiro/settings/mcp.json"]},
}


def default_runner_command(agent_name: str) -> list[str]:
    """Devuelve el comando CLI no interactivo por defecto para un agente (lista vacía si no admite modo headless)."""
    return list(DEFAULT_RUNNER_COMMANDS.get((agent_name or "").strip(), []))


def runner_adapter_info(agent_name: str) -> dict[str, Any] | None:
    """Devuelve la ficha del adaptador CLI headless si existe."""
    info = RUNNER_ADAPTERS.get((agent_name or "").strip())
    return dict(info) if info else None


def runner_mode(agent_name: str) -> str:
    """Modo de transporte del ejecutor: 'pipe' (CLI headless) o 'pty' (TUI interactivo con puente MCP)."""
    info = RUNNER_ADAPTERS.get((agent_name or "").strip()) or {}
    return str(info.get("mode") or "pipe")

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
        "instructions_file": "~/.config/kilo/AGENTS.md",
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
        "instructions_file": "~/.freebuff/AGENTS.md",
        "detect_files": ["~/.freebuff/mcp.json"],
        "builtin": True,
    },
    "aider-cli": {
        "id": "aider-cli",
        "name": "Aider",
        "role": "Edición asistida en terminal y commits",
        "color": "#14B8A6",
        "hook_file": None,
        "hook_strategy": "none",
        "hook_flag": "=plain",
        "instructions_file": "~/.aider/CONVENTIONS.md",
        "detect_files": ["~/.aider.conf.yml"],
        "builtin": True,
    },
    "cline-ext": {
        "id": "cline-ext",
        "name": "Cline",
        "role": "Agente autónomo en VS Code",
        "color": "#6366F1",
        "hook_file": None,
        "hook_strategy": "none",
        "hook_flag": "=plain",
        "instructions_file": "~/Documents/Cline/Rules/spec2ship.md",
        "detect_files": ["~/.cline"],
        "builtin": True,
    },
    "roo-code": {
        "id": "roo-code",
        "name": "Roo Code",
        "role": "Desarrollo multi-modo en IDE",
        "color": "#EC4899",
        "hook_file": None,
        "hook_strategy": "none",
        "hook_flag": "=plain",
        "instructions_file": "~/.roo/rules/spec2ship.md",
        "detect_files": ["~/.roo"],
        "builtin": True,
    },
    "continue-ext": {
        "id": "continue-ext",
        "name": "Continue",
        "role": "Asistente de código abierto en IDE",
        "color": "#0EA5E9",
        "hook_file": None,
        "hook_strategy": "none",
        "hook_flag": "=plain",
        "instructions_file": "~/.continue/rules/spec2ship.md",
        "detect_files": ["~/.continue/config.json"],
        "builtin": True,
    },
    "amp-cli": {
        "id": "amp-cli",
        "name": "Amp",
        "role": "Agente CLI de ingeniería",
        "color": "#F97316",
        "hook_file": None,
        "hook_strategy": "none",
        "hook_flag": "=plain",
        "instructions_file": "~/.config/amp/AGENTS.md",
        "detect_files": ["~/.config/amp/settings.json"],
        "builtin": True,
    },
    "goose-cli": {
        "id": "goose-cli",
        "name": "Goose",
        "role": "Automatización local y desarrollo",
        "color": "#22C55E",
        "hook_file": None,
        "hook_strategy": "none",
        "hook_flag": "=plain",
        "instructions_file": "~/.config/goose/AGENTS.md",
        "detect_files": ["~/.config/goose/config.yaml"],
        "builtin": True,
    },
    "zed-ai": {
        "id": "zed-ai",
        "name": "Zed AI",
        "role": "Edición rápida e IA integrada",
        "color": "#3B82F6",
        "hook_file": None,
        "hook_strategy": "none",
        "hook_flag": "=plain",
        "instructions_file": "~/.config/zed/rules/spec2ship.md",
        "detect_files": ["~/.config/zed/settings.json"],
        "builtin": True,
    },
    "kiro-cli": {
        "id": "kiro-cli",
        "name": "Kiro",
        "role": "Desarrollo guiado por especificaciones",
        "color": "#A855F7",
        "hook_file": None,
        "hook_strategy": "none",
        "hook_flag": "=plain",
        "instructions_file": "~/.kiro/steering/spec2ship.md",
        "detect_files": ["~/.kiro/settings/mcp.json"],
        "builtin": True,
    },
    "augment-ext": {
        "id": "augment-ext",
        "name": "Augment Code",
        "role": "Asistencia contextual de codebase",
        "color": "#06B6D4",
        "hook_file": None,
        "hook_strategy": "none",
        "hook_flag": "=plain",
        "instructions_file": "~/.augment/rules/spec2ship.md",
        "detect_files": ["~/.augment"],
        "builtin": True,
    },
    "trae-ide": {
        "id": "trae-ide",
        "name": "Trae",
        "role": "IDE con agente integrado",
        "color": "#EF4444",
        "hook_file": None,
        "hook_strategy": "none",
        "hook_flag": "=plain",
        "instructions_file": "~/.trae/rules/spec2ship.md",
        "detect_files": ["~/.trae"],
        "builtin": True,
    },
}

# Señales del sistema operativo para descubrir agentes realmente instalados en el equipo (onboarding)
SYSTEM_DETECTION_SPECS: list[dict[str, Any]] = [
    {"key": "claude", "profile_id": "claude-hook", "bins": ["claude"], "paths": ["~/.claude"], "apps": ["Claude.app"], "vscode_exts": ["anthropic.claude-code"]},
    {"key": "antigravity", "profile_id": "antigravity-hook", "bins": ["agy", "antigravity"], "paths": ["~/.gemini/antigravity", "~/.gemini/config/hooks.json"], "apps": ["Antigravity.app"], "vscode_exts": []},
    {"key": "opencode", "profile_id": "opencode-plugin", "bins": ["opencode"], "paths": ["~/.config/opencode"], "apps": [], "vscode_exts": []},
    {"key": "codex", "profile_id": "codex-hook", "bins": ["codex"], "paths": ["~/.codex"], "apps": ["Codex.app"], "vscode_exts": ["openai.chatgpt"]},
    {"key": "gemini", "profile_id": "gemini-hook", "bins": ["gemini"], "paths": ["~/.gemini/settings.json"], "apps": [], "vscode_exts": ["google.geminicodeassist"]},
    {"key": "cursor", "profile_id": "cursor-hook", "bins": ["cursor", "cursor-agent"], "paths": ["~/.cursor"], "apps": ["Cursor.app"], "vscode_exts": []},
    {"key": "windsurf", "profile_id": "windsurf-hook", "bins": ["windsurf"], "paths": ["~/.codeium/windsurf"], "apps": ["Windsurf.app"], "vscode_exts": []},
    {"key": "copilot", "profile_id": "copilot-hook", "bins": ["copilot"], "paths": ["~/.copilot"], "apps": [], "vscode_exts": ["github.copilot"]},
    {"key": "kilo", "profile_id": "kilo-cli", "bins": ["kilo"], "paths": ["~/.config/kilo"], "apps": [], "vscode_exts": ["kilocode.kilo-code"]},
    {"key": "freebuff", "profile_id": "freebuff-cli", "bins": ["freebuff"], "paths": ["~/.freebuff"], "apps": [], "vscode_exts": []},
    {"key": "aider", "profile_id": "aider-cli", "bins": ["aider"], "paths": ["~/.aider.conf.yml", "~/.aider"], "apps": [], "vscode_exts": []},
    {"key": "cline", "profile_id": "cline-ext", "bins": ["cline"], "paths": ["~/.cline", "~/Documents/Cline"], "apps": [], "vscode_exts": ["saoudrizwan.claude-dev"]},
    {"key": "roo", "profile_id": "roo-code", "bins": [], "paths": ["~/.roo"], "apps": [], "vscode_exts": ["rooveterinaryinc.roo-cline"]},
    {"key": "continue", "profile_id": "continue-ext", "bins": ["cn"], "paths": ["~/.continue"], "apps": [], "vscode_exts": ["continue.continue"]},
    {"key": "amp", "profile_id": "amp-cli", "bins": ["amp"], "paths": ["~/.config/amp"], "apps": [], "vscode_exts": ["sourcegraph.amp"]},
    {"key": "goose", "profile_id": "goose-cli", "bins": ["goose"], "paths": ["~/.config/goose"], "apps": ["Goose.app"], "vscode_exts": []},
    {"key": "zed", "profile_id": "zed-ai", "bins": ["zed"], "paths": ["~/.config/zed"], "apps": ["Zed.app"], "vscode_exts": []},
    {"key": "kiro", "profile_id": "kiro-cli", "bins": ["kiro", "q"], "paths": ["~/.kiro"], "apps": ["Kiro.app"], "vscode_exts": []},
    {"key": "augment", "profile_id": "augment-ext", "bins": ["auggie"], "paths": ["~/.augment"], "apps": [], "vscode_exts": ["augment.vscode-augment"]},
    {"key": "trae", "profile_id": "trae-ide", "bins": ["trae"], "paths": ["~/.trae"], "apps": ["Trae.app"], "vscode_exts": []},
]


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
