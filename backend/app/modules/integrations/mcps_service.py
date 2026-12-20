"""Registro unificado de MCPs externos, con prueba/ejecución desde la web.

Los secretos (tokens, API keys) NUNCA se copian a mcps.json ni se devuelven por la API:
los servidores remotos indican `secret_source` (archivo + ruta de claves) y la cabecera
se lee solo en el momento de probar la conexión.
"""
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.shared.jsonfile import read_json
from app.core.config import ADAPTERS_DIR, MCP_CLIENT_CONFIGS, MCPS_REGISTRY, ORCH_ROOT, PROJECTS_DIR
from .repository import session, now, row
from app.core.events import publish
from app.shared.schemas import McpPatch, McpRun

SECRET_KEY = re.compile(r"(authorization|api[-_]?key|token|secret|password|cookie|x-goog-api-key)", re.I)
RUN_LOG = ORCH_ROOT / "logs" / "mcp_runs.log"
MCP_INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "ai-orchestrator", "version": "1.0"}}}


def _expand(p: str) -> Path:
    return Path(os.path.expanduser(p))


def redact(value: Any, key: str = "") -> Any:
    if isinstance(value, dict):
        return {k: redact(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v, key) for v in value]
    if isinstance(value, str) and SECRET_KEY.search(key):
        return "•••• (oculto)"
    return value


def _load_registry() -> dict:
    if not MCPS_REGISTRY.exists():
        return {"servers": []}
    return json.loads(MCPS_REGISTRY.read_text(encoding="utf-8"))


def _save_registry(reg: dict) -> None:
    MCPS_REGISTRY.write_text(json.dumps(reg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _dig(data: Any, path: list[str]) -> Any:
    for k in path:
        if not isinstance(data, dict):
            return None
        data = data.get(k)
    return data


def _secret_config(server: dict) -> dict:
    src = server.get("secret_source")
    if not src:
        return {}
    f = _expand(src["file"])
    if not f.exists():
        return {}
    try:
        return _dig(json.loads(f.read_text(encoding="utf-8")), src.get("key_path", [])) or {}
    except (json.JSONDecodeError, OSError):
        return {}


def _discover_client_servers() -> list[dict]:
    """Servidores definidos en las configs de cada cliente IA (solo lectura, redactados)."""
    found = []
    for client, f in MCP_CLIENT_CONFIGS.items():
        if not f.exists():
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        servers = data.get("mcpServers") or data.get("mcp") or {}
        if isinstance(servers, dict):
            for name, cfg in servers.items():
                if not isinstance(cfg, dict):
                    continue
                url = cfg.get("serverUrl") or cfg.get("url")
                found.append({"client": client, "name": name, "config_file": str(f),
                              "type": "stdio" if cfg.get("command") else ("http" if url else "unknown"),
                              "command": cfg.get("command"), "args": cfg.get("args", []), "url": url,
                              "config": redact({k: v for k, v in cfg.items() if not k.startswith("$")})})
    for pf in PROJECTS_DIR.glob("*/project.json"):
        try:
            meta = read_json(pf)  # S2S-133: repara los guardados en cp1252
            mcp_json = Path(meta["path"]) / ".mcp.json"
            servers = (json.loads(mcp_json.read_text(encoding="utf-8-sig")).get("mcpServers") or {}) \
                if mcp_json.exists() else {}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue  # un proyecto con metadatos o .mcp.json ilegibles no rompe el listado
        if servers:
            for name, cfg in servers.items():
                found.append({"client": f"project:{meta['id']}", "name": name, "config_file": str(mcp_json),
                              "type": "stdio" if cfg.get("command") else "http", "command": cfg.get("command"),
                              "args": cfg.get("args", []), "url": cfg.get("url"), "config": redact(cfg)})
    return found


def _status(server: dict) -> tuple[str, str]:
    if not server.get("enabled", True):
        return "inactive", "Deshabilitado en el registro"
    t = server["type"]
    if t == "stdio":
        return ("active", "Comando disponible") if shutil.which(server["command"]) else \
            ("inactive", f"No se encuentra '{server['command']}' en PATH")
    if t in ("http", "sse"):
        cfg = _secret_config(server)
        if server.get("secret_source") and not cfg:
            return "inactive", "No se encuentra la configuración con credenciales"
        return "active", "Configurado (credenciales en origen)"
    if t == "external-script":
        script = ADAPTERS_DIR / server["script"] if server.get("script") else None
        if script and not script.exists():
            return "inactive", f"Falta el script {server['script']}"
        if not shutil.which(server["command"]):
            return "inactive", f"No se encuentra '{server['command']}' en PATH"
        return "active", "Script y runtime disponibles"
    if t == "openapi":
        src = server.get("source") or {}
        if not server.get("project_id"):
            return "inactive", "Sin proyecto"
        if src.get("kind") == "file":
            return "active", "Contrato desde archivo"
        return "active", "Contrato desde WSO2" if src.get("kind") == "wso2" else "Contrato desde URL"
    return "inactive", "Tipo desconocido"


def _public(server: dict) -> dict:
    s = redact(dict(server))
    s["status"], s["status_detail"] = _status(server)
    if server["type"] in ("http", "sse"):
        cfg = _secret_config(server)
        s["url"] = server.get("url") or cfg.get("serverUrl") or cfg.get("url")
        s["headers"] = sorted((cfg.get("headers") or {}).keys())
    return s


def list_mcps():
    reg = _load_registry()
    return {"servers": [_public(s) for s in reg.get("servers", [])],
            "discovered": _discover_client_servers(),
            "registry_file": str(MCPS_REGISTRY)}


_AGENT_MCP_REL_PATHS: dict[str, list[str]] = {
    "antigravity": [
        ".gemini/antigravity/mcp_config.json",
        ".gemini/config/mcp_config.json",
    ],
    "claude": [
        ".claude.json",
        ".claude/settings.json",
    ],
    "opencode": [
        ".config/opencode/opencode.json",
    ],
    "cursor": [
        ".cursor/mcp.json",
    ],
    "windsurf": [
        ".codeium/windsurf/mcp_config.json",
    ],
    "gemini": [
        ".gemini/settings.json",
    ],
    "codex": [
        ".codex/config.toml",
    ],
    "copilot": [
        ".copilot/mcp-config.json",
    ],
    "kilo": [
        ".config/kilo/kilo.jsonc",
    ],
    "freebuff": [
        ".freebuff/mcp.json",
    ],
    "cline": [
        ".cline/mcp_settings.json",
    ],
    "roo": [
        ".roo/mcp.json",
    ],
    "continue": [
        ".continue/mcpServers/spec2ship.json",
    ],
    "amp": [
        ".config/amp/settings.json",
    ],
    "kiro": [
        ".kiro/settings/mcp.json",
    ],
    "zed": [
        ".config/zed/settings.json",
    ],
    "trae": [
        ".trae/mcp.json",
    ],
    "augment": [
        ".augment/mcp.json",
    ],
}

# Diccionario editable (monkeypatch en tests); si una familia no fue sobreescrita, se resuelve sobre Path.home() en vivo.
_AGENT_MCP_PATHS: dict[str, list[Path]] = {}


def _agent_mcp_paths(family: str) -> list[Path]:
    if family in _AGENT_MCP_PATHS:
        return list(_AGENT_MCP_PATHS[family])
    home = Path.home()
    return [home / rel for rel in _AGENT_MCP_REL_PATHS.get(family, [])]


def _slug_mcp(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "mcp"


def _agent_family(agent_name: str, delivery: str = "") -> str:
    d = (delivery or "").lower()
    n = (agent_name or "").lower()
    for fam in _AGENT_MCP_REL_PATHS.keys():
        if fam in d or fam in n:
            return fam
    return ""


def _toml_quote(val: str) -> str:
    return json.dumps(str(val), ensure_ascii=False)


def _render_toml_mcp_section(entry_name: str, entry: dict[str, Any]) -> str:
    key = entry_name if re.match(r"^[A-Za-z0-9_-]+$", entry_name) else _toml_quote(entry_name)
    lines = [f"[mcp_servers.{key}]"]
    if entry.get("url"):
        lines.append(f"url = {_toml_quote(entry['url'])}")
    if entry.get("command"):
        lines.append(f"command = {_toml_quote(entry['command'])}")
    if entry.get("args"):
        args_s = ", ".join(_toml_quote(str(a)) for a in entry["args"])
        lines.append(f"args = [{args_s}]")
    headers = entry.get("headers") if isinstance(entry.get("headers"), dict) else {}
    if headers:
        lines.append(f"[mcp_servers.{key}.http_headers]")
        for hk, hv in headers.items():
            hkey = hk if re.match(r"^[A-Za-z0-9_-]+$", str(hk)) else _toml_quote(str(hk))
            lines.append(f"{hkey} = {_toml_quote(str(hv))}")
    return "\n".join(lines) + "\n"


def _strip_toml_mcp_section(raw: str, entry_name: str) -> str:
    """Elimina solo las tablas `[mcp_servers.<entry_name>]` y sus subtablas preservando el resto del TOML."""
    esc = re.escape(entry_name)
    header_rx = re.compile(rf"^\s*\[\s*mcp_servers\.(?:{esc}|\"{esc}\")(?:\.[^]]+)?\s*\]\s*$")
    any_header_rx = re.compile(r"^\s*\[[^\]]+\]\s*$")
    out: list[str] = []
    skipping = False
    for line in raw.splitlines(keepends=True):
        if header_rx.match(line):
            skipping = True
            continue
        if skipping and any_header_rx.match(line):
            skipping = False
        if not skipping:
            out.append(line)
    return "".join(out).rstrip() + ("\n" if out else "")


def _upsert_toml_mcp_entry(cfg_path: Path, entry_name: str, entry: dict[str, Any], *, overwrite: bool) -> dict[str, Any]:
    import tomllib

    raw = ""
    existing_data: dict[str, Any] = {}
    if cfg_path.is_file():
        raw = cfg_path.read_text(encoding="utf-8")
        try:
            existing_data = tomllib.loads(raw) if raw.strip() else {}
        except Exception:
            raise HTTPException(400, "El archivo TOML de configuración MCP del agente no es válido")

    servers = existing_data.get("mcp_servers") if isinstance(existing_data.get("mcp_servers"), dict) else {}
    existed = entry_name in servers
    if existed and not overwrite:
        return {"installed": False, "skipped": True, "updated": False}

    base = _strip_toml_mcp_section(raw, entry_name) if raw else ""
    section = _render_toml_mcp_section(entry_name, entry)
    rendered = (base.rstrip() + "\n\n" + section) if base.strip() else section
    if raw == rendered:
        return {"installed": True, "skipped": False, "updated": False}

    if cfg_path.is_file():
        cfg_path.with_suffix(cfg_path.suffix + ".bak").write_text(raw, encoding="utf-8")
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(rendered, encoding="utf-8")
    return {"installed": True, "skipped": False, "updated": existed}


def _parse_mcp_file(f: Path) -> list[dict]:
    """Extrae servidores MCP de un archivo JSON o TOML (Codex) de configuración de agente."""
    if not f.is_file():
        return []
    if f.suffix.lower() == ".toml":
        import tomllib
        try:
            data = tomllib.loads(f.read_text(encoding="utf-8"))
        except Exception:
            return []
        if not isinstance(data, dict):
            return []
        servers = data.get("mcp_servers")
        if not isinstance(servers, dict):
            return []
        out_toml: list[dict] = []
        for name, cfg in servers.items():
            if not isinstance(cfg, dict):
                continue
            cmd = str(cfg.get("command") or "").strip()
            args = [str(x) for x in (cfg.get("args") or [])]
            url = str(cfg.get("url") or "").strip()
            stype = "stdio" if cmd else ("http" if url else "")
            if not stype:
                continue
            hdrs = cfg.get("http_headers") if isinstance(cfg.get("http_headers"), dict) else (
                cfg.get("headers") if isinstance(cfg.get("headers"), dict) else {}
            )
            out_toml.append({
                "id": _slug_mcp(name),
                "name": str(name),
                "type": stype,
                "command": cmd or None,
                "args": args,
                "url": url or None,
                "headers": dict(hdrs),
                "has_secrets": bool(hdrs or cfg.get("env")),
                "config_file": str(f),
                "key_path": ["mcp_servers", str(name)],
            })
        return out_toml
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    if not isinstance(data, dict):
        return []
    out: list[dict] = []
    for root_key in ("mcpServers", "mcp"):
        servers = data.get(root_key)
        if not isinstance(servers, dict):
            continue
        for name, cfg in servers.items():
            if not isinstance(cfg, dict):
                continue
            raw_cmd = cfg.get("command")
            args = list(cfg.get("args") or [])
            cmd = ""
            if isinstance(raw_cmd, list) and raw_cmd:
                cmd = str(raw_cmd[0])
                args = [str(x) for x in raw_cmd[1:]] + [str(x) for x in args]
            elif isinstance(raw_cmd, str):
                cmd = raw_cmd.strip()
                args = [str(x) for x in args]
            url = str(cfg.get("serverUrl") or cfg.get("url") or "").strip()
            if cmd:
                stype = "stdio"
            elif url:
                stype = "http"
            else:
                continue
            has_secrets = bool(cfg.get("headers") or cfg.get("env"))
            out.append({
                "id": _slug_mcp(name),
                "name": str(name),
                "type": stype,
                "command": cmd or None,
                "args": args,
                "url": url or None,
                "has_secrets": has_secrets,
                "_config_file": str(f),
                "_key_path": [root_key, str(name)],
            })
    return out


def _scan_configured_agents_mcps(reg: dict) -> list[dict]:
    from app.core import settings as _settings
    configured = _settings.load().get("agents") or []
    existing_ids = {s.get("id") for s in reg.get("servers", [])}
    existing_urls = {s.get("url") for s in reg.get("servers", []) if s.get("url")}
    existing_cmds = {
        (s.get("command"), tuple(s.get("args") or []))
        for s in reg.get("servers", [])
        if s.get("type") == "stdio" and s.get("command")
    }
    results: list[dict] = []
    for ag in configured:
        ag_name = str(ag.get("name") or "").strip()
        if not ag_name:
            continue
        fam = _agent_family(ag_name, str(ag.get("delivery") or ""))
        paths = _agent_mcp_paths(fam)
        seen_names: set[str] = set()
        found: list[dict] = []
        config_found = False
        for p in paths:
            if p.is_file():
                config_found = True
            for item in _parse_mcp_file(p):
                if item["name"] in seen_names:
                    continue
                seen_names.add(item["name"])
                already = (
                    item["id"] in existing_ids
                    or (item["url"] and item["url"] in existing_urls)
                    or (item["command"] and (item["command"], tuple(item["args"])) in existing_cmds)
                )
                found.append({**item, "already_registered": bool(already)})
        results.append({
            "name": ag_name,
            "family": fam,
            "color": ag.get("color") or "#7C7CF0",
            "delivery": ag.get("delivery") or "manual",
            "config_found": config_found,
            "servers": found,
        })
    return results


def list_agent_mcp_sources():
    """Lista los agentes configurados y los MCPs detectados en la configuración local de cada uno."""
    reg = _load_registry()
    agents = _scan_configured_agents_mcps(reg)
    # Limpiar claves internas (_config_file, _key_path) antes de devolver a la UI
    public_agents = []
    for ag in agents:
        public_agents.append({
            **ag,
            "servers": [{k: v for k, v in s.items() if not k.startswith("_")} for s in ag["servers"]],
        })
    return {"agents": public_agents}


class ImportAgentMcpsIn(BaseModel):
    agent: str
    names: list[str] = []
    overwrite: bool = False


def import_mcps_from_agent(body: ImportAgentMcpsIn):
    """Importa al registro de Spec2Ship los MCPs seleccionados de un agente configurado (sin copiar secretos)."""
    reg = _load_registry()
    agents = _scan_configured_agents_mcps(reg)
    target = next((a for a in agents if a["name"].lower() == body.agent.strip().lower()), None)
    if not target:
        raise HTTPException(404, "El agente indicado no está configurado")
    wanted = set(body.names) if body.names else {s["name"] for s in target["servers"]}
    chosen = [s for s in target["servers"] if s["name"] in wanted]
    if not chosen:
        raise HTTPException(400, "Selecciona al menos un servidor MCP para importar")

    _backup(reg)
    servers = reg.setdefault("servers", [])
    by_id = {s["id"]: i for i, s in enumerate(servers)}
    imported: list[str] = []
    skipped: list[str] = []

    for item in chosen:
        sid = item["id"]
        if sid in by_id and not body.overwrite:
            skipped.append(item["name"])
            continue
        entry: dict[str, Any] = {
            "id": sid,
            "name": item["name"],
            "description": f"Importado desde {target['name']}",
            "type": item["type"],
            "enabled": True,
            "clients": [target["name"]],
            "tags": ["imported", _slug_mcp(target["name"])],
        }
        if item["type"] == "stdio":
            entry["command"] = item["command"]
            entry["args"] = item["args"]
        else:
            entry["url"] = item["url"]
        if item["has_secrets"]:
            entry["secret_source"] = {
                "file": item["_config_file"],
                "key_path": item["_key_path"],
            }
        if sid in by_id:
            servers[by_id[sid]] = entry
        else:
            by_id[sid] = len(servers)
            servers.append(entry)
        imported.append(item["name"])

    _save_registry(reg)
    publish("mcp.updated", {"imported": imported, "agent": target["name"]})
    return {"imported": imported, "skipped": skipped, "agent": target["name"]}


class InstallAgentMcpIn(BaseModel):
    agent: str
    entry_name: Optional[str] = None
    overwrite: bool = True


def _resolve_agent_target(agent_name: str) -> tuple[dict[str, Any], str, Path]:
    from app.core import settings as _settings

    configured = _settings.load().get("agents") or []
    wanted = agent_name.strip().lower()
    target = next((a for a in configured if str(a.get("name") or "").strip().lower() == wanted), None)
    if not target:
        raise HTTPException(404, "El agente indicado no está configurado")
    fam = _agent_family(str(target.get("name") or ""), str(target.get("delivery") or ""))
    paths = _agent_mcp_paths(fam)
    if not fam or not paths:
        raise HTTPException(400, f"El agente '{target['name']}' no tiene una ruta MCP soportada")
    cfg_path = next((p for p in paths if p.is_file()), paths[0])
    return target, fam, cfg_path


class BootstrapMemoryMcpIn(BaseModel):
    install_agents: bool = True
    agents: Optional[list[str]] = None


def ensure_memory_graph_mcp(body: BootstrapMemoryMcpIn | None = None) -> dict[str, Any]:
    """Garantiza que `spec2ship-memory-graph` esté registrado en mcps.json y opcionalmente instalado en los agentes."""
    from app.core import settings as _settings

    opts = body or BootstrapMemoryMcpIn()
    port = os.environ.get("ORCH_PORT", "8000").strip() or "8000"
    mcp_url = f"http://127.0.0.1:{port}/api/mcp"
    reg = _load_registry()
    servers = reg.setdefault("servers", [])
    existing = next((s for s in servers if s.get("id") == "spec2ship-memory-graph"), None)
    created = False
    if existing is None:
        existing = {
            "id": "spec2ship-memory-graph",
            "name": "Spec2Ship Memory Graph (MCP)",
            "type": "http",
            "url": mcp_url,
            "description": (
                "Servidor MCP federado del Grafo Neuronal de Memoria "
                "(contexto, búsqueda híbrida, contratos API, pruebas en vivo y compatibilidad cross-project)."
            ),
            "clients": [],
            "enabled": True,
            "tags": ["memory-graph", "mcp", "contracts"],
            "source": "builtin",
        }
        servers.insert(0, existing)
        _save_registry(reg)
        publish("mcp.created", {"id": "spec2ship-memory-graph"})
        created = True

    installed: list[dict[str, Any]] = []
    warnings: list[str] = []
    if opts.install_agents:
        configured = _settings.load().get("agents") or []
        wanted = {a.strip().lower() for a in opts.agents} if opts.agents else None
        for ag in configured:
            name = str(ag.get("name") or "").strip()
            delivery = str(ag.get("delivery") or "manual")
            if not name or delivery in ("manual", "none"):
                continue
            if wanted is not None and name.lower() not in wanted:
                continue
            fam = _agent_family(name, delivery)
            if not fam or not _agent_mcp_paths(fam):
                continue
            try:
                res = install_mcp_to_agent("spec2ship-memory-graph", InstallAgentMcpIn(agent=name, overwrite=True))
                installed.append(res)
            except (HTTPException, OSError) as exc:
                detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
                warnings.append(f"{name} mcp: {detail}")

    return {
        "mcp_id": "spec2ship-memory-graph",
        "url": existing.get("url") or mcp_url,
        "created": created,
        "installed": installed,
        "warnings": warnings,
    }


def _is_local_orch_mcp_url(url: str) -> bool:
    return bool(re.match(r"^https?://(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?/api/mcp/?$", (url or "").strip(), re.I))


def _local_orch_mcp_headers(agent_name: str = "mcp") -> dict[str, str]:
    from app.core import settings as _settings

    token = str((_settings.load() or {}).get("token") or "").strip()
    headers = {
        "X-Orchestrator-Client": "mcp",
        "X-Orchestrator-Agent": agent_name,
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def refresh_local_mcp_headers() -> list[dict[str, str]]:
    """Repara el token del MCP del orquestador en las configuraciones de los agentes.

    El token va en la cabecera `Authorization` de cada agente; si se regenera (Ajustes › Token) o cambia, el agente
    recibe 401 y su cliente MCP lo interpreta como «necesita autenticación» (OpenCode intenta OAuth y falla con un
    error de JSON). Recorre las configuraciones conocidas y actualiza solo las entradas que apuntan al MCP local
    (`http://127.0.0.1:<puerto>/api/mcp`) con un token distinto. Copia `.bak` antes de escribir. Devuelve
    [{"file", "entry"}] de lo corregido."""
    from app.core import settings as _settings

    token = str((_settings.load() or {}).get("token") or "").strip()
    if not token:
        return []
    want = f"Bearer {token}"
    fixed: list[dict[str, str]] = []
    seen: set[Path] = set()
    for family in _AGENT_MCP_REL_PATHS:
        for path in _agent_mcp_paths(family):
            if path in seen or not path.is_file():
                continue
            seen.add(path)
            if path.suffix.lower() == ".toml":
                import tomllib
                try:
                    raw_t = path.read_text(encoding="utf-8")
                    tdata = tomllib.loads(raw_t) if raw_t.strip() else {}
                except Exception:
                    continue
                tservers = tdata.get("mcp_servers") if isinstance(tdata.get("mcp_servers"), dict) else {}
                for tname, tentry in tservers.items():
                    if not isinstance(tentry, dict):
                        continue
                    turl = str(tentry.get("url") or "")
                    if not _is_local_orch_mcp_url(turl):
                        continue
                    thdrs = tentry.get("http_headers") if isinstance(tentry.get("http_headers"), dict) else {}
                    if thdrs.get("Authorization") == want and thdrs.get("X-Orchestrator-Client"):
                        continue
                    new_entry = {
                        **tentry,
                        "url": turl,
                        "headers": {**thdrs, "X-Orchestrator-Client": thdrs.get("X-Orchestrator-Client") or "mcp", "Authorization": want},
                    }
                    _upsert_toml_mcp_entry(path, str(tname), new_entry, overwrite=True)
                    fixed.append({"file": str(path), "entry": str(tname)})
                continue
            try:
                raw = path.read_text(encoding="utf-8")
                data = json.loads(raw)
            except (OSError, json.JSONDecodeError):
                continue  # JSONC u otro formato: no se toca
            if not isinstance(data, dict):
                continue
            changed: list[str] = []
            for root_key in ("mcp", "mcpServers"):
                bucket = data.get(root_key)
                if not isinstance(bucket, dict):
                    continue
                for name, entry in bucket.items():
                    if not isinstance(entry, dict):
                        continue
                    if not _is_local_orch_mcp_url(str(entry.get("url") or entry.get("serverUrl") or "")):
                        continue
                    headers = entry.get("headers") if isinstance(entry.get("headers"), dict) else {}
                    copilot_fix = family == "copilot" and (entry.get("type") != "http" or "tools" not in entry)
                    if headers.get("Authorization") == want and headers.get("X-Orchestrator-Client") and not copilot_fix:
                        continue
                    if copilot_fix:
                        entry["type"] = "http"
                        entry.setdefault("tools", ["*"])
                    entry["headers"] = {**headers, "X-Orchestrator-Client": headers.get("X-Orchestrator-Client") or "mcp",
                                        "Authorization": want}
                    changed.append(str(name))
            if changed:
                try:
                    path.with_suffix(path.suffix + ".bak").write_text(raw, encoding="utf-8")
                    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                except OSError:
                    continue
                fixed.extend({"file": str(path), "entry": n} for n in changed)
    if fixed:
        publish("mcp.updated", {"id": "spec2ship-memory-graph", "refreshed_tokens": len(fixed)})
    return fixed


def _format_agent_mcp_entry(family: str, server: dict[str, Any], *, agent_name: str = "mcp") -> tuple[str, dict[str, Any]]:
    stype = server.get("type")
    if stype not in ("http", "sse", "stdio"):
        raise HTTPException(400, f"Solo se pueden instalar servidores MCP stdio o http en agentes (tipo actual: {stype})")
    if stype == "stdio":
        cmd = str(server.get("command") or "").strip()
        args = [str(x) for x in (server.get("args") or [])]
        if not cmd:
            raise HTTPException(400, "Un servidor stdio necesita un comando")
        if family == "opencode":
            return "mcp", {"type": "local", "command": [cmd, *args], "enabled": True}
        if family == "claude":
            return "mcpServers", {"type": "stdio", "command": cmd, "args": args}
        return "mcpServers", {"command": cmd, "args": args}

    cfg = _secret_config(server)
    url = str(server.get("url") or cfg.get("serverUrl") or cfg.get("url") or "").strip()
    if not url:
        raise HTTPException(400, "Un servidor HTTP necesita una URL")
    headers = _local_orch_mcp_headers(agent_name) if _is_local_orch_mcp_url(url) else {}
    if family == "opencode":
        entry: dict[str, Any] = {"type": "remote", "url": url, "enabled": True}
    elif family == "antigravity":
        entry = {"serverUrl": url}
    elif family == "claude":
        entry = {"type": "http", "url": url}
    elif family == "copilot":
        entry = {"type": "http", "url": url, "tools": ["*"]}  # formato de ~/.copilot/mcp-config.json
    else:
        entry = {"url": url}
    if headers:
        entry["headers"] = headers
    return ("mcp" if family == "opencode" else "mcpServers"), entry


def install_mcp_to_agent(mcp_id: str, body: InstallAgentMcpIn) -> dict[str, Any]:
    """Instala de forma idempotente un servidor MCP registrado en la configuración de un agente."""
    reg, server = _find(mcp_id)
    target, family, cfg_path = _resolve_agent_target(body.agent)
    root_key, entry = _format_agent_mcp_entry(family, server, agent_name=target["name"])
    entry_name = (body.entry_name or server.get("id") or _slug_mcp(server.get("name", mcp_id))).strip()

    if cfg_path.suffix.lower() == ".toml":
        res_t = _upsert_toml_mcp_entry(cfg_path, entry_name, entry, overwrite=body.overwrite)
        if res_t["skipped"]:
            return {
                "installed": False,
                "skipped": True,
                "mcp_id": mcp_id,
                "entry_name": entry_name,
                "agent": target["name"],
                "family": family,
                "config_file": str(cfg_path),
            }
        clients = list(server.get("clients") or [])
        if target["name"] not in clients:
            clients.append(target["name"])
            server["clients"] = clients
            _backup(reg)
            _save_registry(reg)
        publish("mcp.updated", {"id": mcp_id, "installed_agent": target["name"]})
        return {
            "installed": True,
            "updated": res_t["updated"],
            "mcp_id": mcp_id,
            "entry_name": entry_name,
            "agent": target["name"],
            "family": family,
            "config_file": str(cfg_path),
        }

    data: dict[str, Any] = {}
    if cfg_path.is_file():
        try:
            loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            raise HTTPException(400, "El archivo de configuración MCP del agente no es un JSON válido")
        if not isinstance(loaded, dict):
            raise HTTPException(400, "El archivo de configuración MCP del agente no es un JSON válido")
        data = loaded
        cfg_path.with_suffix(cfg_path.suffix + ".bak").write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    bucket = data.get(root_key)
    if not isinstance(bucket, dict):
        bucket = {}
        data[root_key] = bucket

    existed = entry_name in bucket
    if existed and not body.overwrite:
        return {
            "installed": False,
            "skipped": True,
            "mcp_id": mcp_id,
            "entry_name": entry_name,
            "agent": target["name"],
            "family": family,
            "config_file": str(cfg_path),
        }

    bucket[entry_name] = entry
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    clients = list(server.get("clients") or [])
    if target["name"] not in clients:
        clients.append(target["name"])
        server["clients"] = clients
        _backup(reg)
        _save_registry(reg)

    publish("mcp.updated", {"id": mcp_id, "installed_agent": target["name"]})
    return {
        "installed": True,
        "updated": existed,
        "mcp_id": mcp_id,
        "entry_name": entry_name,
        "agent": target["name"],
        "family": family,
        "config_file": str(cfg_path),
    }


def uninstall_mcp_from_agent(mcp_id: str, agent: str) -> dict[str, Any]:
    """Elimina un servidor MCP de la configuración local de un agente (sin tocar los demás MCPs)."""
    reg, server = _find(mcp_id)
    target, family, cfg_path = _resolve_agent_target(agent)
    root_key = "mcp" if family == "opencode" else "mcpServers"
    removed = False

    if cfg_path.is_file():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            raise HTTPException(400, "El archivo de configuración MCP del agente no es un JSON válido")
        bucket = data.get(root_key) if isinstance(data, dict) else None
        if isinstance(bucket, dict):
            candidates = [mcp_id, str(server.get("name") or ""), _slug_mcp(str(server.get("name") or ""))]
            for key in candidates:
                if key and key in bucket:
                    cfg_path.with_suffix(cfg_path.suffix + ".bak").write_text(
                        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8",
                    )
                    del bucket[key]
                    removed = True
            if removed:
                cfg_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    clients = [c for c in (server.get("clients") or []) if c.lower() != target["name"].lower()]
    if clients != (server.get("clients") or []):
        server["clients"] = clients
        _backup(reg)
        _save_registry(reg)

    publish("mcp.updated", {"id": mcp_id, "uninstalled_agent": target["name"]})
    return {
        "removed": removed,
        "mcp_id": mcp_id,
        "agent": target["name"],
        "family": family,
        "config_file": str(cfg_path),
    }


def _find(mcp_id: str) -> tuple[dict, dict]:
    reg = _load_registry()
    for s in reg.get("servers", []):
        if s["id"] == mcp_id:
            return reg, s
    raise HTTPException(404, f"MCP '{mcp_id}' no registrado")


def get_mcp(mcp_id: str):
    _, s = _find(mcp_id)
    return _public(s)


def toggle_mcp(mcp_id: str, body: McpPatch):
    reg, s = _find(mcp_id)
    s["enabled"] = body.enabled
    _save_registry(reg)
    publish("mcp.updated", {"id": mcp_id, "enabled": body.enabled})
    return _public(s)


class _McpFields(BaseModel):
    description: Optional[str] = None
    tags: Optional[list[str]] = None
    command: Optional[str] = None
    args: Optional[list[str]] = None
    url: Optional[str] = None


class McpEdit(_McpFields):
    name: Optional[str] = None


class McpNew(_McpFields):
    id: Optional[str] = None
    name: str
    type: Literal["stdio", "http"]


def _backup(reg: dict) -> None:
    MCPS_REGISTRY.with_suffix(".json.bak").write_text(json.dumps(reg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _check_fields(server: dict, changes: dict) -> None:
    """Desde el panel no se cambia lo que ejecutan los scripts externos ni la URL de servidores con credenciales."""
    if server["type"] == "openapi" and {"command", "args", "url"} & changes.keys():
        raise HTTPException(400, "Este conector se configura en su propio formulario (/api/openapi)")
    if server["type"] == "external-script" and {"command", "args", "url"} & changes.keys():
        raise HTTPException(403, "En los scripts externos solo se editan nombre, descripción y etiquetas")
    if server["type"] in ("http", "sse") and server.get("secret_source") and "url" in changes:
        raise HTTPException(403, "La URL de este servidor viene de su configuración con credenciales; edítala allí")
    if (server["type"] == "stdio" and "url" in changes) or (server["type"] in ("http", "sse") and {"command", "args"} & changes.keys()):
        raise HTTPException(400, f"Campo no válido para un servidor {server['type']}")
    if "url" in changes and not re.match(r"^https?://", changes["url"] or ""):
        raise HTTPException(400, "La URL debe empezar por http:// o https://")
    if "command" in changes and (not changes["command"] or re.search(r"[\s;|&$`<>]", changes["command"])):
        raise HTTPException(400, "El comando debe ser un único ejecutable (los argumentos van aparte)")


def edit_mcp(mcp_id: str, body: McpEdit):
    reg, s = _find(mcp_id)
    changes = body.model_dump(exclude_none=True)
    _check_fields(s, changes)
    _backup(reg)
    s.update(changes)
    _save_registry(reg)
    publish("mcp.updated", {"id": mcp_id})
    return _public(s)


def create_mcp(body: McpNew):
    reg = _load_registry()
    mid = body.id or re.sub(r"[^a-z0-9]+", "-", body.name.lower()).strip("-")
    if any(x["id"] == mid for x in reg.get("servers", [])):
        raise HTTPException(409, f"Ya existe un conector con id '{mid}'")
    server = {"id": mid, "name": body.name, "type": body.type, "description": body.description or "",
              "enabled": True, "tags": body.tags or [], "clients": [], "source": "panel"}
    changes = {k: v for k, v in body.model_dump(exclude_none=True).items() if k in ("command", "args", "url")}
    _check_fields(server, changes)
    if body.type == "stdio" and not body.command:
        raise HTTPException(400, "Un servidor stdio necesita un comando")
    if body.type == "http" and not body.url:
        raise HTTPException(400, "Un servidor HTTP necesita una URL")
    server.update(changes)
    _backup(reg)
    reg.setdefault("servers", []).append(server)
    _save_registry(reg)
    publish("mcp.created", {"id": mid})
    return _public(server)


def delete_mcp(mcp_id: str):
    reg, server = _find(mcp_id)
    _backup(reg)
    reg["servers"] = [x for x in reg["servers"] if x["id"] != mcp_id]
    _save_registry(reg)
    if server.get("type") == "openapi":
        from app.modules.integrations import openapi_sync
        openapi_sync.forget(mcp_id)  # sus secretos salen del llavero
    publish("mcp.deleted", {"id": mcp_id})
    return {"deleted": mcp_id, "backup": str(MCPS_REGISTRY.with_suffix(".json.bak"))}


def _project_vars(project_id: str | None) -> dict[str, str]:
    if not project_id:
        return {}
    with session() as conn:
        p = row(conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone())
    if not p:
        raise HTTPException(404, f"Proyecto '{project_id}' no existe")
    ctx = PROJECTS_DIR / project_id / "context"
    ctx.mkdir(parents=True, exist_ok=True)
    return {"PROJECT_ROOT": p["path"], "PROJECT_CONTEXT": str(ctx), "PROJECT_ID": project_id}


def _fill(value: str, variables: dict[str, str]) -> str:
    for k, v in variables.items():
        value = value.replace("{" + k + "}", v)
    return value


def run_external(server: dict, args: list[str], *, confirm: bool, timeout: int, project_id: str | None) -> dict[str, Any]:
    blocked = [f for f in server.get("confirm_flags", []) if f in args]
    if blocked and not confirm:
        raise HTTPException(409, f"Los argumentos {blocked} producen efectos externos; reenvía con confirm=true")
    project_id = project_id or server.get("project_id")
    variables = {"ORCH_ROOT": str(ORCH_ROOT), **_project_vars(project_id)}
    missing = [v for v in server.get("requires", []) if v not in variables]
    if missing:
        raise HTTPException(400, f"Este conector necesita project_id ({', '.join(missing)})")
    cmd = [server["command"]]
    if server.get("script"):
        cmd.append(str(ADAPTERS_DIR / server["script"]))
    cmd += [_fill(a, variables) for a in server.get("default_args", [])] + args
    env = {**os.environ, **{k: _fill(v, variables) for k, v in server.get("env", {}).items()}}
    cwd = _fill(server.get("cwd", "{ORCH_ROOT}"), variables)
    started = time.monotonic()
    result: dict[str, Any]
    try:
        proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL)
        result = {"exit_code": proc.returncode, "stdout": proc.stdout[-50000:], "stderr": proc.stderr[-20000:]}
    except subprocess.TimeoutExpired as e:
        result = {"exit_code": None, "stdout": (e.stdout or "")[-50000:] if isinstance(e.stdout, str) else "",
                  "stderr": f"Tiempo agotado tras {timeout}s", "timeout": True}
    except FileNotFoundError as e:
        result = {"exit_code": None, "stdout": "", "stderr": str(e)}
    result.update(command=" ".join(cmd), duration_ms=int((time.monotonic() - started) * 1000),
                  ok=result.get("exit_code") == 0)
    return result


def _read_stdout_line(proc: subprocess.Popen[str], timeout: float) -> str | None:
    stdout = proc.stdout
    if stdout is None:
        return None
    box: list[str] = []
    t = threading.Thread(target=lambda: box.append(stdout.readline()), daemon=True)
    t.start()
    t.join(timeout)
    return box[0] if box else None


def probe_stdio(server: dict, timeout: int) -> dict[str, Any]:
    cmd = [server["command"], *server.get("args", [])]
    started = time.monotonic()
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, env={**os.environ, **server.get("env", {})})
    except FileNotFoundError as e:
        return {"ok": False, "error": str(e)}
    try:
        stdin = proc.stdin
        if stdin is None or proc.stdout is None:
            return {"ok": False, "error": "No se pudieron abrir los canales stdio del proceso", "command": " ".join(cmd)}

        def call(msg: dict) -> dict | None:
            stdin.write(json.dumps(msg) + "\n")
            stdin.flush()
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                line = _read_stdout_line(proc, max(0.1, deadline - time.monotonic()))
                if not line:
                    return None
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if data.get("id") == msg.get("id"):
                    return data
            return None
        init = call(MCP_INIT)
        if not init:
            return {"ok": False, "error": "Sin respuesta a initialize", "command": " ".join(cmd)}
        stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        stdin.flush()
        tools = call({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}) or {}
        return {"ok": "result" in init, "command": " ".join(cmd),
                "server_info": init.get("result", {}).get("serverInfo"),
                "tools": [t.get("name") for t in tools.get("result", {}).get("tools", [])],
                "duration_ms": int((time.monotonic() - started) * 1000)}
    finally:
        proc.kill()


def _http_rpc(url: str, headers: dict, payload: dict, timeout: int, session: str | None = None):
    h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", **headers}
    if session:
        h["Mcp-Session-Id"] = session
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=h, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8", "replace")
        sid = resp.headers.get("Mcp-Session-Id")
    if body.lstrip().startswith("{"):
        return json.loads(body), sid
    for line in body.splitlines():
        if line.startswith("data:"):
            try:
                return json.loads(line[5:].strip()), sid
            except json.JSONDecodeError:
                continue
    return {}, sid


def probe_http(server: dict, timeout: int) -> dict:
    cfg = _secret_config(server)
    url = server.get("url") or cfg.get("serverUrl") or cfg.get("url")
    if not url:
        return {"ok": False, "error": "Sin URL"}
    headers = dict(cfg.get("headers") or {})
    if not headers and _is_local_orch_mcp_url(str(url)):
        from app.modules.agents.service import PROBE_AGENT
        headers = _local_orch_mcp_headers(PROBE_AGENT)
    started = time.monotonic()
    try:
        init, sid = _http_rpc(url, headers, MCP_INIT, timeout)
        tools, _ = _http_rpc(url, headers, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                             timeout, sid)
        return {"ok": "result" in init, "url": url, "server_info": init.get("result", {}).get("serverInfo"),
                "tools": [t.get("name") for t in tools.get("result", {}).get("tools", [])],
                "duration_ms": int((time.monotonic() - started) * 1000)}
    except urllib.error.HTTPError as e:
        return {"ok": False, "url": url, "error": f"HTTP {e.code}: {e.reason}"}
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return {"ok": False, "url": url, "error": str(e)}


def run_mcp(mcp_id: str, body: McpRun):
    _, server = _find(mcp_id)
    if not server.get("enabled", True):
        raise HTTPException(409, "MCP deshabilitado")
    t = server["type"]
    if t == "external-script":
        result = run_external(server, body.args, confirm=body.confirm, timeout=body.timeout,
                              project_id=body.project_id)
    elif t == "stdio":
        result = probe_stdio(server, min(body.timeout, 30))
    elif t in ("http", "sse"):
        result = probe_http(server, min(body.timeout, 30))
    elif t == "openapi":  # «Probar» = analizar el contrato sin crear tareas
        from app.modules.integrations.openapi_service import PreviewIn, preview
        try:
            out = preview(mcp_id, PreviewIn())
            c = out["counts"]
            result = {"ok": True, "api": out["api"], "counts": c, "stdout":
                      f"{out['api']['title']}: {c['total']} endpoints · {c['implemented']} implementados · "
                      f"{c['planned']} planificados · {c['missing']} pendientes"}
        except HTTPException as e:
            result = {"ok": False, "error": e.detail}
    else:
        raise HTTPException(400, f"Tipo no ejecutable: {t}")
    result.update(id=mcp_id, type=t, at=now())
    RUN_LOG.parent.mkdir(parents=True, exist_ok=True)
    with RUN_LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({k: result.get(k) for k in ("at", "id", "type", "ok", "command", "duration_ms")},
                            ensure_ascii=False) + "\n")
    publish("mcp.run", {"id": mcp_id, "ok": result.get("ok")})
    return result
