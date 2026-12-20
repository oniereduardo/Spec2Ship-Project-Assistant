"""Servidor MCP federado del Grafo de Memoria (JSON-RPC 2.0 sobre HTTP y stdio).

Expone las 3 herramientas de interoperabilidad políglota cross-project:
- get_ecosystem_neighbors(project_id, depth=2)
- inspect_contract(canonical_key, env="")
- check_integration_compatibility(project_id)
"""
from __future__ import annotations

import json
import sys
from collections import deque
from typing import Any

from fastapi import APIRouter, HTTPException

from app.core.context import current_workspace_id
from app.core.events import publish, publish_agent_activity
from app.db.models import normalize_canonical_key
from app.modules.memory_graph import canonical_resolver, repository
from app.modules.memory_graph.sync import node_id_project

MCP_PROTOCOL_VERSION = "2024-11-05"

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_ecosystem_neighbors",
        "description": (
            "Devuelve los proyectos conectados aguas arriba (proveedores) y aguas abajo (consumidores) "
            "junto con los contratos compartidos dentro de `depth` saltos en el grafo de memoria."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "ID del proyecto origen."},
                "depth": {"type": "integer", "minimum": 1, "maximum": 4, "default": 2},
                "workspace_id": {"type": "string", "description": "Workspace opcional (default: actual)."},
            },
            "required": ["project_id"],
        },
    },
    {
        "name": "inspect_contract",
        "description": (
            "Devuelve el contrato JSON Schema normalizado, ejemplos de payload, códigos de error y reglas de negocio "
            "asociadas a una `canonical_key` para generar DTOs/clientes en cualquier lenguaje sin leer repos ajenos."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "canonical_key": {"type": "string", "description": "URI canónica (ej. api:rest:POST:/api/v1/transfers)."},
                "env": {"type": "string", "default": "", "description": "Entorno opcional (dev, staging, prod)."},
                "workspace_id": {"type": "string", "description": "Workspace opcional."},
            },
            "required": ["canonical_key"],
        },
    },
    {
        "name": "check_integration_compatibility",
        "description": (
            "Valida si los contratos consumidos por `project_id` siguen alineados con los esquemas expuestos "
            "por los proveedores del grafo y reporta breaking changes o contratos huérfanos."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "ID del proyecto consumidor a validar."},
                "workspace_id": {"type": "string", "description": "Workspace opcional."},
            },
            "required": ["project_id"],
        },
    },
    {
        "name": "get_project_context",
        "description": (
            "Consulta la memoria del proyecto (módulos, contratos, reglas aplicables y skills compatibles) "
            "priorizada por rol y query híbrida, emitiendo trazabilidad en vivo al grafo."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "ID del proyecto a consultar."},
                "role": {"type": "string", "description": "Rol del agente (architect, backend_dev, frontend_dev, mobile_dev, qa_engineer, pm, devops)."},
                "query": {"type": "string", "description": "Consulta semántica/léxica opcional para priorizar resultados."},
                "max_depth": {"type": "integer", "minimum": 1, "maximum": 3, "default": 2},
                "max_nodes": {"type": "integer", "minimum": 1, "maximum": 100, "default": 24},
                "max_tokens": {"type": "integer", "minimum": 100, "maximum": 16000, "default": 2000},
                "known_rules": {
                    "type": "string",
                    "description": "Reglas obligatorias que ya tienes (ids separados por comas, o * si ya leíste las core-rules): llegan como referencia, sin extracto, y ahorras tokens.",
                },
            },
            "required": ["project_id"],
        },
    },
    {
        "name": "get_task_context",
        "description": (
            "Contexto de la memoria para UNA tarea (úsalo al tomar una tarea, antes que get_project_context): parte de "
            "los módulos que toca, ordena por relevancia para su título y descripción, incluye lo que pasó antes en esos "
            "módulos (decisiones, reaperturas, fallos de QA, commits) y cabe en ~1.500 tokens. Guarda `version` y "
            "envíala como since_version al volver a pedirlo: si nada cambió recibes solo «sin cambios»."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string", "description": "Código de la tarea (ej. S2S-088) o su id numérico."},
                "project_id": {"type": "string", "description": "Proyecto, si el código pudiera repetirse."},
                "role": {"type": "string", "description": "Rol del agente (backend_dev, frontend_dev, qa_engineer…)."},
                "max_tokens": {"type": "integer", "minimum": 400, "maximum": 16000, "default": 1500},
                "known_rules": {"type": "string", "default": "*",
                                "description": "Reglas obligatorias que ya tienes (* = todas: llegan como referencia). Vacío para recibir su extracto."},
                "since_version": {"type": "string", "description": "`version` de la respuesta anterior para esta tarea."},
            },
            "required": ["task"],
        },
    },
    {
        "name": "search_memory_graph",
        "description": (
            "Ejecuta búsqueda híbrida RRF (léxica + vectorial + relacional) sobre todos los nodos del Grafo de Memoria "
            "(proyectos, módulos, contratos, eventos, reglas y skills)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Texto a buscar en la memoria."},
                "project_id": {"type": "string", "description": "Proyecto opcional para priorizar resultados."},
                "role": {"type": "string", "description": "Rol del agente opcional."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 60, "default": 20},
            },
            "required": ["query"],
        },
    },
    {
        "name": "sync_api_contracts",
        "description": (
            "Sincroniza los contratos OpenAPI/Swagger desde los API Managers configurados del proyecto hacia el "
            "Grafo Neuronal de Memoria (request/response JSON Schema, URLs, parámetros y estado de implementación) "
            "y opcionalmente planifica tareas para endpoints nuevos."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "ID del proyecto a sincronizar."},
                "manager_id": {"type": "string", "description": "ID de integración API Manager opcional (si se omite, sincroniza todas las del proyecto)."},
                "auto_plan": {"type": "boolean", "default": False, "description": "Si es true, crea tareas para endpoints nuevos detectados."},
                "allow_dcr": {"type": "boolean", "default": False, "description": "WSO2: permitir registro dinámico de cliente si no hay uno guardado."},
            },
            "required": ["project_id"],
        },
    },
    {
        "name": "test_api_endpoint",
        "description": (
            "Ejecuta una prueba HTTP real contra un endpoint del API Manager o Swagger configurado para el proyecto "
            "(usando automáticamente su seguridad/IdP: WSO2 IS, OAuth2, Bearer, API Key o Basic sin exponer secretos). "
            "Solo lectura (GET, HEAD, OPTIONS) y solo contra la URL base de la integración: las pruebas que modifican "
            "datos se lanzan desde el panel."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "ID del proyecto."},
                "method": {"type": "string", "enum": ["GET", "HEAD", "OPTIONS"], "description": "Método HTTP de solo lectura.", "default": "GET"},
                "path": {"type": "string", "description": "Ruta del endpoint relativa a la URL base (ej. /api/v1/transfers)."},
                "manager_id": {"type": "string", "description": "ID de integración API Manager opcional."},
                "path_params": {"type": "object", "description": "Valores para parámetros de ruta {id}."},
                "query_params": {"type": "object", "description": "Parámetros de query string."},
                "headers": {"type": "object", "description": "Cabeceras adicionales no secretas."},
            },
            "required": ["project_id", "path"],
        },
    },
    {
        "name": "plan_missing_api_endpoints",
        "description": (
            "Planifica tareas y subtareas en Spec2Ship para endpoints nuevos/pendientes detectados en el API Manager "
            "o Swagger del proyecto respecto al código implementado."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "ID del proyecto."},
                "manager_id": {"type": "string", "description": "ID de integración API Manager opcional."},
                "tags": {"type": "array", "items": {"type": "string"}, "description": "Etiquetas OpenAPI opcionales a planificar."},
                "signatures": {"type": "array", "items": {"type": "string"}, "description": "Firmas específicas 'METHOD /path' a planificar."},
                "sprint": {"type": "string", "default": ""},
            },
            "required": ["project_id"],
        },
    },
    {
        "name": "read_memory_node",
        "description": (
            "Lee el contenido completo Markdown y metadatos de cualquier regla (business_rule), habilidad (capability), "
            "guía/regla (doc:<ruta>), skill (skill:<id_o_nombre>), tarea (task:<código>), artefacto (artifact:<proyecto>/<archivo.md>) "
            "o nodo del Grafo Neuronal de Memoria, emitiendo trazabilidad SSE en vivo sobre ese nodo."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "node_id": {"type": "string", "description": "ID o canonical_key del nodo (ej. rule:global:02-commit-standard, cap:skill:postgresql), doc:<ruta> (ej. doc:core-rules/02-commit-standard.md), skill:<id_o_nombre>, task:<código> o artifact:<proyecto>/<nombre.md>."},
                "workspace_id": {"type": "string", "description": "Workspace opcional."},
            },
            "required": ["node_id"],
        },
    },
    {
        "name": "list_docs",
        "description": (
            "Lista las guías y reglas Markdown de Spec2Ship (globales en core-rules/, ORCHESTRATOR.md y por proyecto en projects/<id>/). "
            "Devuelve su identificador doc:<ruta> y metadatos."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "scope": {"type": "string", "enum": ["global", "project", "skill"], "description": "Ámbito opcional: global, project o skill."},
                "project_id": {"type": "string", "description": "ID del proyecto opcional."},
                "query": {"type": "string", "default": "", "description": "Texto para filtrar por título, nombre o ruta."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 50},
            },
        },
    },
    {
        "name": "read_doc",
        "description": (
            "Lee el contenido Markdown completo de una guía o regla de Spec2Ship por su ruta relativa (ej. core-rules/02-commit-standard.md) sin acceso al disco local."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Ruta relativa dentro de ~/.ai-orchestrator (ej. ORCHESTRATOR.md, core-rules/02-commit-standard.md)."},
            },
            "required": ["path"],
        },
    },
    {
        "name": "list_skills",
        "description": (
            "Lista las habilidades (skills) instaladas en Spec2Ship (globales, de proyecto o agentes) con su id, nombre, descripción y fuente."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {"type": "string", "default": "", "description": "Prefijo de fuente opcional (ej. orchestrator, project, claude…)."},
                "query": {"type": "string", "default": "", "description": "Texto para filtrar por nombre o descripción."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 50},
            },
        },
    },
    {
        "name": "read_skill",
        "description": (
            "Lee el contenido Markdown completo de SKILL.md y su frontmatter para una skill instalada en Spec2Ship (por id o nombre)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "skill_id": {"type": "string", "description": "ID exacto devuelto por list_skills o nombre/slug de la skill."},
            },
            "required": ["skill_id"],
        },
    },
    {
        "name": "list_artifacts",
        "description": (
            "Lista los artefactos Markdown guardados en Spec2Ship (planes, specs, ADRs, reportes QA, informes), "
            "filtrables por proyecto, texto o tipo. Devuelve su identificador artifact:<proyecto>/<nombre.md>."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "ID del proyecto opcional (o 'general'). Si se omite, lista todos."},
                "query": {"type": "string", "default": "", "description": "Texto para filtrar por título, archivo o etiquetas."},
                "type": {"type": "string", "default": "", "description": "Tipo opcional (plan, spec, qa, informe, documento, release…)."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 30},
            },
        },
    },
    {
        "name": "read_artifact",
        "description": (
            "Lee el contenido Markdown completo y metadatos de un artefacto guardado en Spec2Ship sin necesidad de acceso al disco local."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "ID del proyecto (o 'general')."},
                "name": {"type": "string", "description": "Nombre del archivo Markdown (ej. s2s_spec_mi-plan.md)."},
            },
            "required": ["project_id", "name"],
        },
    },
    {
        "name": "check_inbox",
        "description": (
            "Lee los mensajes pendientes del buzón de Spec2Ship para el agente actual (útil para agentes sin hook como Freebuff CLI, Cline, Roo Code o Zed)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent": {"type": "string", "description": "Nombre del agente (opcional; por defecto el de la cabecera X-Orch-Agent)."},
                "unread_only": {"type": "boolean", "description": "Solo mensajes sin leer (default: true)."},
                "project_id": {"type": "string", "description": "Filtrar opcionalmente por proyecto."},
                "limit": {"type": "integer", "description": "Máximo de mensajes a devolver (default: 20)."},
            },
        },
    },
    {
        "name": "reply_inbox",
        "description": (
            "Responde a un mensaje del usuario en el chat de Spec2Ship vinculándolo a su hilo/tarea y marcando el original como leído."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "message_id": {"type": "integer", "description": "ID del mensaje del usuario al que respondes."},
                "body": {"type": "string", "description": "Texto limpio de la respuesta para mostrar en el chat."},
                "agent": {"type": "string", "description": "Nombre del agente remitente (opcional; por defecto el de X-Orch-Agent)."},
            },
            "required": ["message_id", "body"],
        },
    },
    {
        "name": "read_linked_issue",
        "description": (
            "Herramienta MCP de solo lectura (S2S-102): lee la issue/MR externa vinculada a una tarea "
            "(Jira, Linear, GitLab, Bitbucket) devolviendo título, estado y últimos comentarios."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string", "description": "Código de la tarea (ej. S2S-102) o su id numérico."},
                "provider": {"type": "string", "description": "Proveedor opcional (jira, linear, gitlab, bitbucket)."},
                "project_id": {"type": "string", "description": "Proyecto opcional."},
            },
            "required": ["task"],
        },
    },
    {
        "name": "search_project_issues",
        "description": (
            "Herramienta MCP de solo lectura (S2S-102): busca issues del proyecto en el proveedor configurado "
            "(Jira, Linear, GitLab), respetando los permisos del agente."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "ID del proyecto."},
                "provider": {"type": "string", "description": "Proveedor (jira, linear, gitlab)."},
                "query": {"type": "string", "default": "", "description": "Texto o JQL de búsqueda."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 25, "default": 10},
            },
            "required": ["project_id", "provider"],
        },
    },
    {
        "name": "request_external_write",
        "description": (
            "Solicita una escritura externa en un conector (Jira, Linear, GitLab, Slack). Nunca escribe directamente: "
            "queda pendiente de confirmación manual en el panel de Spec2Ship (S2S-102 · CA-04)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "ID del proyecto."},
                "provider": {"type": "string", "description": "Proveedor (jira, linear, gitlab, slack, basecamp)."},
                "action": {"type": "string", "default": "publish", "description": "Acción: publish o update_status."},
                "title": {"type": "string", "default": ""},
                "body": {"type": "string", "default": ""},
                "external_id": {"type": "string", "default": ""},
                "target_status": {"type": "string", "default": ""},
                "target": {"type": "string", "default": ""},
            },
            "required": ["project_id", "provider"],
        },
    },
]


def _pid_from_node(node_id: str) -> str | None:
    return node_id[8:] if node_id.startswith("project:") else None


def _project_ids(edges: list[dict[str, Any]], edge_type: str) -> list[str]:
    """Proyectos origen de las aristas del tipo indicado, sin duplicados y ordenados."""
    pids: set[str] = set()
    for edge in edges:
        if edge["type"] != edge_type:
            continue
        pid = _pid_from_node(edge["source"])
        if pid:
            pids.add(pid)
    return sorted(pids)


def get_ecosystem_neighbors(
    project_id: str,
    depth: int = 2,
    workspace_id: str | None = None,
) -> dict[str, Any]:
    """Devuelve proyectos vecinos aguas arriba/abajo y sus contratos compartidos."""
    ws = workspace_id or current_workspace_id()
    depth = max(1, min(4, depth))
    with repository.session() as conn:
        proj = repository.row(conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone())
        if not proj:
            raise HTTPException(404, f"Proyecto '{project_id}' no existe")

        all_projs = {p["id"]: p for p in repository.rows(conn.execute("SELECT id, name, stack, methodology_key FROM projects"))}
        nodes = {
            n["id"]: n
            for n in repository.rows(conn.execute("SELECT * FROM graph_nodes WHERE workspace_id=?", (ws,)))
        }
        edges = repository.rows(conn.execute("SELECT * FROM graph_edges WHERE workspace_id=?", (ws,)))

    # Mapear contratos -> proveedores (EXPOSES) y consumidores (CONSUMES)
    providers_by_contract: dict[str, set[str]] = {}
    consumers_by_contract: dict[str, set[str]] = {}
    for e in edges:
        if e["type"] == "EXPOSES":
            pid = _pid_from_node(e["source"])
            if pid:
                providers_by_contract.setdefault(e["target"], set()).add(pid)
        elif e["type"] == "CONSUMES":
            pid = _pid_from_node(e["source"])
            if pid:
                consumers_by_contract.setdefault(e["target"], set()).add(pid)

    # Grafo dirigido entre proyectos a través de contratos compartidos o cross_project_link
    adj_up: dict[str, set[tuple[str, str]]] = {}    # consumer -> {(provider, contract_id)}
    adj_down: dict[str, set[tuple[str, str]]] = {}  # provider -> {(consumer, contract_id)}
    all_contract_ids = set(providers_by_contract) | set(consumers_by_contract)
    for cid in all_contract_ids:
        provs = providers_by_contract.get(cid, set())
        cons = consumers_by_contract.get(cid, set())
        for p in provs:
            for c in cons:
                if p == c:
                    continue
                adj_up.setdefault(c, set()).add((p, cid))
                adj_down.setdefault(p, set()).add((c, cid))

    # También incluir aristas manuales cross_project_link
    for e in edges:
        if e["type"] == "cross_project_link":
            p_src = (nodes.get(e["source"]) or {}).get("project_id")
            p_dst = (nodes.get(e["target"]) or {}).get("project_id")
            if p_src and p_dst and p_src != p_dst:
                adj_up.setdefault(p_src, set()).add((p_dst, e["target"]))
                adj_down.setdefault(p_dst, set()).add((p_src, e["source"]))

    visited_depth: dict[str, int] = {project_id: 0}
    upstream: dict[str, dict[str, Any]] = {}
    downstream: dict[str, dict[str, Any]] = {}
    shared_contracts_map: dict[str, dict[str, Any]] = {}

    q: deque[tuple[str, int]] = deque([(project_id, 0)])
    while q:
        cur_pid, d = q.popleft()
        if d >= depth:
            continue
        for prov_pid, cid in adj_up.get(cur_pid, set()):
            if prov_pid not in visited_depth:
                visited_depth[prov_pid] = d + 1
                q.append((prov_pid, d + 1))
            if prov_pid != project_id:
                pinfo = all_projs.get(prov_pid, {"id": prov_pid, "name": prov_pid, "stack": ""})
                upstream[prov_pid] = {
                    "project_id": prov_pid,
                    "name": pinfo.get("name", prov_pid),
                    "stack": pinfo.get("stack", ""),
                    "depth": visited_depth[prov_pid],
                }
            _record_shared_contract(shared_contracts_map, cid, nodes, providers_by_contract, consumers_by_contract)

        for cons_pid, cid in adj_down.get(cur_pid, set()):
            if cons_pid not in visited_depth:
                visited_depth[cons_pid] = d + 1
                q.append((cons_pid, d + 1))
            if cons_pid != project_id:
                pinfo = all_projs.get(cons_pid, {"id": cons_pid, "name": cons_pid, "stack": ""})
                downstream[cons_pid] = {
                    "project_id": cons_pid,
                    "name": pinfo.get("name", cons_pid),
                    "stack": pinfo.get("stack", ""),
                    "depth": visited_depth[cons_pid],
                }
            _record_shared_contract(shared_contracts_map, cid, nodes, providers_by_contract, consumers_by_contract)

    res = {
        "project_id": project_id,
        "workspace_id": ws,
        "depth": depth,
        "upstream": sorted(upstream.values(), key=lambda x: (x["depth"], x["project_id"])),
        "downstream": sorted(downstream.values(), key=lambda x: (x["depth"], x["project_id"])),
        "shared_contracts": sorted(shared_contracts_map.values(), key=lambda x: x["canonical_key"]),
    }
    active_ids = [f"project:{project_id}"]
    active_ids.extend(f"project:{p['project_id']}" for p in res["upstream"][:8])
    active_ids.extend(f"project:{p['project_id']}" for p in res["downstream"][:8])
    active_ids.extend(c["node_id"] for c in res["shared_contracts"][:16])
    publish_agent_activity({
            "action": "get_ecosystem_neighbors",
            "project_id": project_id,
            "node_id": f"project:{project_id}",
            "node_ids": active_ids,
        },
    )
    return res


def _record_shared_contract(
    bucket: dict[str, dict[str, Any]],
    cid: str,
    nodes: dict[str, dict[str, Any]],
    providers_by_contract: dict[str, set[str]],
    consumers_by_contract: dict[str, set[str]],
) -> None:
    node = nodes.get(cid)
    if not node:
        return
    ckey = node.get("canonical_key") or cid
    if ckey in bucket:
        return
    meta = node.get("meta") if isinstance(node.get("meta"), dict) else {}
    bucket[ckey] = {
        "canonical_key": ckey,
        "node_id": cid,
        "label": node.get("label") or ckey,
        "node_kind": node.get("node_kind") or node.get("type") or "contract",
        "protocol": meta.get("protocol") or "",
        "providers": sorted(providers_by_contract.get(cid, set())),
        "consumers": sorted(consumers_by_contract.get(cid, set())),
        "breaking_changes_count": len(meta.get("breaking_changes") or []),
    }


def inspect_contract(
    canonical_key: str,
    env: str = "",
    workspace_id: str | None = None,
) -> dict[str, Any]:
    """Devuelve JSON Schema normalizado, ejemplos, errores y reglas de negocio de un contrato canónico."""
    ws = workspace_id or current_workspace_id()
    norm_key = normalize_canonical_key(canonical_key)
    with repository.session() as conn:
        node = repository.row(
            conn.execute(
                "SELECT * FROM graph_nodes WHERE workspace_id=? AND (canonical_key=? OR id=?)",
                (ws, norm_key, canonical_key),
            ).fetchone()
        )
        if not node:
            raise HTTPException(404, f"Contrato '{canonical_key}' no encontrado en el grafo")
        edges = repository.rows(
            conn.execute(
                "SELECT * FROM graph_edges WHERE workspace_id=? AND (target=? OR source=?)",
                (ws, node["id"], node["id"]),
            )
        )
        rule_ids = [
            e["target"] if e["source"] == node["id"] else e["source"]
            for e in edges
            if e["type"] == "GOVERNED_BY"
        ]
        rule_nodes = (
            repository.rows(
                conn.execute(
                    f"SELECT id, label, description, canonical_key FROM graph_nodes WHERE id IN ({','.join('?' * len(rule_ids))})",
                    rule_ids,
                )
            )
            if rule_ids
            else []
        )

    if env and node.get("env") and node["env"] != env:
        raise HTTPException(404, f"Contrato '{canonical_key}' no encontrado en el entorno '{env}'")

    meta = node.get("meta") if isinstance(node.get("meta"), dict) else {}
    providers = _project_ids(edges, "EXPOSES")
    consumers = _project_ids(edges, "CONSUMES")

    rules = list(meta.get("business_rules") or [])
    for rn in rule_nodes:
        rules.append(f"{rn.get('label')}: {rn.get('description') or ''}".strip(": "))

    res = {
        "canonical_key": node.get("canonical_key") or norm_key,
        "node_id": node["id"],
        "workspace_id": ws,
        "node_kind": node.get("node_kind") or "contract",
        "label": node.get("label") or "",
        "description": node.get("description") or "",
        "protocol": meta.get("protocol") or "",
        "version": meta.get("version") or "",
        "env": node.get("env") or env,
        "branch": node.get("branch") or "",
        "languages": meta.get("languages") or [],
        "base_url": meta.get("base_url") or "",
        "full_url": meta.get("full_url") or "",
        "parameters": meta.get("parameters") or [],
        "tags": meta.get("tags") or [],
        "api_manager_id": meta.get("api_manager_id") or "",
        "api_manager_name": meta.get("api_manager_name") or "",
        "security_type": meta.get("security_type") or "",
        "idp_name": meta.get("idp_name") or "",
        "implementation_state": meta.get("implementation_state") or "",
        "providers": providers,
        "consumers": consumers,
        "json_schema": meta.get("provider_schema") or meta.get("json_schema") or {},
        "provider_schema": meta.get("provider_schema") or {},
        "consumer_schemas": meta.get("consumer_schemas") or {},
        "examples": meta.get("examples") or [],
        "errors": meta.get("errors") or [],
        "business_rules": rules,
        "breaking_changes": meta.get("breaking_changes") or [],
    }
    publish_agent_activity({"action": "inspect_contract", "node_id": node["id"], "canonical_key": res["canonical_key"]})
    return res


def check_integration_compatibility(
    project_id: str,
    workspace_id: str | None = None,
) -> dict[str, Any]:
    """Valida compatibilidad de los contratos consumidos por `project_id` frente a los proveedores del grafo."""
    ws = workspace_id or current_workspace_id()
    pnode = node_id_project(project_id)
    with repository.session() as conn:
        proj = repository.row(conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone())
        if not proj:
            raise HTTPException(404, f"Proyecto '{project_id}' no existe")

        consumed_edges = repository.rows(
            conn.execute(
                "SELECT * FROM graph_edges WHERE workspace_id=? AND source=? AND type='CONSUMES'",
                (ws, pnode),
            )
        )
        all_expose_edges = repository.rows(
            conn.execute(
                "SELECT * FROM graph_edges WHERE workspace_id=? AND type='EXPOSES'",
                (ws,),
            )
        )
        target_ids = list({e["target"] for e in consumed_edges})
        nodes = (
            {
                n["id"]: n
                for n in repository.rows(
                    conn.execute(
                        f"SELECT * FROM graph_nodes WHERE id IN ({','.join('?' * len(target_ids))})",
                        target_ids,
                    )
                )
            }
            if target_ids
            else {}
        )

    providers_by_target: dict[str, list[str]] = {}
    for e in all_expose_edges:
        pid = _pid_from_node(e["source"])
        if pid:
            providers_by_target.setdefault(e["target"], []).append(pid)

    breaking_changes: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    details: list[dict[str, Any]] = []

    for edge in consumed_edges:
        nid = edge["target"]
        node = nodes.get(nid)
        if not node:
            continue
        ckey = node.get("canonical_key") or nid
        meta = node.get("meta") if isinstance(node.get("meta"), dict) else {}
        providers = sorted(set(providers_by_target.get(nid, [])))
        item_issues: list[dict[str, Any]] = []
        item_warnings: list[dict[str, Any]] = []

        if not providers:
            w = {
                "kind": "orphaned_consumer",
                "severity": "warning",
                "canonical_key": ckey,
                "consumer_project": project_id,
                "message": f"Ningún proveedor en el workspace expone actualmente '{ckey}'.",
            }
            warnings.append(w)
            item_warnings.append(w)
        else:
            p_schema = meta.get("provider_schema") or meta.get("json_schema") or {}
            c_schema = (meta.get("consumer_schemas") or {}).get(project_id) or {}
            issues = canonical_resolver.detect_breaking_changes(
                p_schema,
                c_schema,
                canonical_key=ckey,
                consumer_project=project_id,
            )
            breaking_changes.extend(issues)
            item_issues.extend(issues)

        details.append(
            {
                "canonical_key": ckey,
                "label": node.get("label") or ckey,
                "providers": providers,
                "status": "breaking" if item_issues else ("warning" if item_warnings else "compatible"),
                "breaking_changes": item_issues,
                "warnings": item_warnings,
            }
        )

    overall = "breaking" if breaking_changes else ("warning" if warnings else "compatible")
    res = {
        "project_id": project_id,
        "workspace_id": ws,
        "status": overall,
        "checked_contracts": len(details),
        "breaking_changes": breaking_changes,
        "warnings": warnings,
        "details": details,
    }
    active_ids = [f"project:{project_id}", *target_ids[:20]]
    publish_agent_activity({
            "action": "check_integration_compatibility",
            "project_id": project_id,
            "node_id": f"project:{project_id}",
            "node_ids": active_ids,
        },
    )
    return res


def get_project_context(
    project_id: str,
    role: str | None = None,
    query: str | None = None,
    max_depth: int = 2,
    max_nodes: int = 24,
    max_tokens: int = 2000,
    known_rules: str | None = None,
) -> dict[str, Any]:
    """Devuelve contexto priorizado del proyecto desde ContextBuilder (emite SSE graph.activity)."""
    from app.modules.memory_graph import service as graph_service

    return graph_service.get_context(
        project_id=project_id,
        role=role,
        query=query,
        max_depth=max(1, min(3, max_depth)),
        max_nodes=max(1, min(100, max_nodes)),
        max_tokens=max(100, min(16000, max_tokens)),
        known_rules=known_rules,
    )


def search_memory_graph(
    query: str,
    project_id: str | None = None,
    role: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Ejecuta búsqueda híbrida RRF en el grafo (emite SSE graph.activity)."""
    from app.modules.memory_graph import service as graph_service

    return graph_service.get_hybrid_search(
        q=query,
        project_id=project_id,
        role=role,
        limit=max(1, min(60, limit)),
    )


def _resolve_project_managers(project_id: str, manager_id: str | None = None) -> list[dict[str, Any]]:
    from app.modules.integrations import api_managers_service

    if manager_id:
        return [api_managers_service.get_manager(manager_id)]
    listed = api_managers_service.list_managers(project_id=project_id)["managers"]
    active = [m for m in listed if m.get("enabled", True)]
    if not active:
        raise HTTPException(404, f"El proyecto '{project_id}' no tiene ningún API Manager o Swagger configurado")
    return active


def sync_api_contracts(
    project_id: str,
    manager_id: str | None = None,
    auto_plan: bool = False,
    allow_dcr: bool = False,
) -> dict[str, Any]:
    from app.modules.integrations import api_managers_service

    managers = _resolve_project_managers(project_id, manager_id)
    results = [
        api_managers_service.sync_manager(
            m["id"],
            api_managers_service.SyncManagerIn(auto_plan=auto_plan, allow_dcr=allow_dcr),
        )
        for m in managers
    ]
    return {"project_id": project_id, "synced_count": len(results), "results": results}


def test_api_endpoint(
    project_id: str,
    path: str,
    method: str = "GET",
    manager_id: str | None = None,
    path_params: dict[str, str] | None = None,
    query_params: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    body: Any = None,
) -> dict[str, Any]:
    from app.modules.integrations import api_managers_service

    managers = _resolve_project_managers(project_id, manager_id)
    target = managers[0]
    return api_managers_service.probe_endpoint(
        target["id"],
        api_managers_service.ProbeEndpointIn(
            method=str(method or "GET").upper(),  # type: ignore[arg-type]
            path=path,
            path_params=path_params or {},
            query_params=query_params or {},
            headers=headers or {},
            body=body,
        ),
    )


def plan_missing_api_endpoints(
    project_id: str,
    manager_id: str | None = None,
    tags: list[str] | None = None,
    signatures: list[str] | None = None,
    sprint: str = "",
) -> dict[str, Any]:
    from app.modules.integrations import api_managers_service

    managers = _resolve_project_managers(project_id, manager_id)
    results = [
        api_managers_service.plan_manager(
            m["id"],
            api_managers_service.PlanManagerIn(tags=tags, signatures=signatures, sprint=sprint),
        )
        for m in managers
    ]
    return {"project_id": project_id, "results": results}


def list_artifacts_tool(
    project_id: str | None = None,
    query: str = "",
    type: str = "",
    limit: int = 30,
) -> dict[str, Any]:
    """Herramienta MCP de solo lectura: lista artefactos Markdown guardados en Spec2Ship."""
    from app.modules.artifacts import service as artifacts_service

    items = artifacts_service.list_artifacts(
        project_id=project_id or None,
        q=query or None,
        type=type or None,
    )
    cap = max(1, min(100, int(limit or 30)))
    sliced = [
        {
            "id": f"artifact:{m['project_id']}/{m['name']}",
            "project_id": m["project_id"],
            "name": m["name"],
            "title": m["title"],
            "type": m["type"],
            "tags": m.get("tags") or [],
            "author": m.get("author") or "",
            "updated": m.get("updated") or "",
            "words": m.get("words") or 0,
            "task": m.get("task") or "",
        }
        for m in items[:cap]
    ]
    publish_agent_activity({
        "action": "list_artifacts",
        "project_id": project_id or "all",
        "query": query,
        "count": len(sliced),
    })
    return {"total": len(items), "items": sliced}


def read_artifact_tool(
    project_id: str,
    name: str,
) -> dict[str, Any]:
    """Herramienta MCP de solo lectura: lee contenido Markdown y metadatos de un artefacto."""
    from app.modules.artifacts import service as artifacts_service

    art = artifacts_service.read_artifact(project_id, name)
    art_id = f"artifact:{art['project_id']}/{art['name']}"
    publish_agent_activity({
        "action": "read_artifact",
        "project_id": art["project_id"],
        "node_id": art_id,
        "node_ids": [f"project:{art['project_id']}"],
    })
    return {
        "id": art_id,
        "project_id": art["project_id"],
        "name": art["name"],
        "title": art["title"],
        "type": art["type"],
        "tags": art.get("tags") or [],
        "author": art.get("author") or "",
        "created": art.get("created") or "",
        "updated": art.get("updated") or "",
        "words": art.get("words") or 0,
        "task": art.get("task") or "",
        "path": art.get("path") or "",
        "content": art.get("content") or "",
    }


def check_inbox_tool(
    agent: str | None = None,
    unread_only: bool = True,
    project_id: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Herramienta MCP: consulta los mensajes del buzón de Spec2Ship para el agente actual."""
    from app.core import events as core_events
    from app.modules.agents import service as agents_service

    raw_ag = (agent or core_events.calling_agent() or "").strip()
    ag = agents_service._canonical_agent_name(raw_ag) or raw_ag
    if not ag:
        raise ValueError("Indica el parámetro `agent` o la cabecera `X-Orch-Agent`")
    msgs = agents_service.inbox(
        agent=ag,
        unread=bool(unread_only),
        project_id=project_id or None,
        limit=max(1, min(int(limit or 20), 100)),
    )
    publish_agent_activity({
        "action": "check_inbox",
        "project_id": project_id or "",
        "count": len(msgs),
    })
    return {"agent": ag, "count": len(msgs), "messages": msgs}


def reply_inbox_tool(
    message_id: int,
    body: str,
    agent: str | None = None,
) -> dict[str, Any]:
    """Herramienta MCP: responde a un mensaje del usuario en el chat de Spec2Ship."""
    from app.core import events as core_events
    from app.modules.agents import runner as agent_runner
    from app.modules.agents import service as agents_service

    text = (body or "").strip()
    if not text:
        raise ValueError("El cuerpo de la respuesta no puede estar vacío")
    raw_ag = (agent or core_events.calling_agent() or "").strip()
    ag = agents_service._canonical_agent_name(raw_ag) or raw_ag or "Spec2Ship"

    agents_service.mark_read(agents_service.ReadIn(reader=ag, ids=[int(message_id)]))
    created = agents_service.post_message(
        agents_service.MessageIn(
            body=text,
            sender=ag,
            recipient=agents_service.USER,
            reply_to=int(message_id),
            kind="answer",
        )
    )
    agent_runner.notify_reply_received(int(message_id))
    publish_agent_activity({
        "action": "reply_inbox",
        "project_id": created.get("project_id") or "",
        "message_id": created.get("id"),
    })
    return {"replied": True, "message": created}


def list_docs_tool(
    scope: str | None = None,
    project_id: str | None = None,
    query: str = "",
    limit: int = 50,
) -> dict[str, Any]:
    """Herramienta MCP de solo lectura: lista guías y reglas Markdown de Spec2Ship."""
    from app.modules.rules import docs_router

    items = docs_router.list_docs(
        scope=scope or None,
        project_id=project_id or None,
        include_skills=(scope == "skill"),
    )
    ql = (query or "").strip().lower()
    if ql:
        items = [
            m for m in items
            if ql in f"{m.get('title', '')} {m.get('name', '')} {m.get('path', '')}".lower()
        ]
    cap = max(1, min(100, int(limit or 50)))
    sliced = [
        {
            "id": f"doc:{m['path']}",
            "path": m["path"],
            "name": m["name"],
            "title": m["title"],
            "scope": m["scope"],
            "project_id": m.get("project_id") or "",
            "modified_at": m.get("modified_at") or "",
        }
        for m in items[:cap]
    ]
    publish_agent_activity({
        "action": "list_docs",
        "project_id": project_id or "all",
        "query": query,
        "count": len(sliced),
    })
    return {"total": len(items), "items": sliced}


def read_doc_tool(path: str) -> dict[str, Any]:
    """Herramienta MCP de solo lectura: lee una guía o regla Markdown por su ruta relativa."""
    from app.modules.rules import docs_router

    doc = docs_router.read_doc(path)
    return {
        "id": f"doc:{doc['path']}",
        "path": doc["path"],
        "name": doc["name"],
        "title": doc["title"],
        "scope": doc["scope"],
        "project_id": doc.get("project_id") or "",
        "modified_at": doc.get("modified_at") or "",
        "content": doc.get("content") or "",
    }


def list_skills_tool(
    source: str = "",
    query: str = "",
    limit: int = 50,
) -> dict[str, Any]:
    """Herramienta MCP de solo lectura: lista skills instaladas en Spec2Ship."""
    from app.modules.rules import skills_service

    items = skills_service.list_skills(source=source or None, q=query or None)
    cap = max(1, min(100, int(limit or 50)))
    sliced = [
        {
            "id": f"skill:{s['id']}",
            "skill_id": s["id"],
            "name": s["name"],
            "description": s.get("description") or "",
            "source": s.get("source") or "",
            "project_id": s.get("project_id") or "",
        }
        for s in items[:cap]
    ]
    publish_agent_activity({
        "action": "list_skills",
        "project_id": "all",
        "query": query,
        "count": len(sliced),
    })
    return {"total": len(items), "items": sliced}


def read_skill_tool(skill_id: str) -> dict[str, Any]:
    """Herramienta MCP de solo lectura: lee SKILL.md y frontmatter por id exacto o nombre/slug."""
    from pathlib import Path as _Path
    from app.modules.rules import skills_service

    ref = (skill_id or "").strip()
    if ref.startswith("skill:"):
        ref = ref.split(":", 1)[1].strip()
    try:
        detail = skills_service.skill_detail(ref)
    except HTTPException:
        ref_low = ref.lower()
        match = next(
            (
                s for s in skills_service.list_skills()
                if s["name"].lower() == ref_low or _Path(s["path"]).name.lower() == ref_low
            ),
            None,
        )
        if not match:
            raise HTTPException(404, f"Skill '{skill_id}' no encontrada")
        detail = skills_service.skill_detail(match["id"])
    return {
        "id": f"skill:{detail['id']}",
        "skill_id": detail["id"],
        "name": detail["name"],
        "description": detail.get("description") or "",
        "source": detail.get("source") or "",
        "project_id": detail.get("project_id") or "",
        "frontmatter": detail.get("frontmatter") or {},
        "content": detail.get("content") or "",
    }


def read_memory_node(
    node_id: str,
    workspace_id: str | None = None,
) -> dict[str, Any]:
    """Devuelve el contenido completo Markdown y relaciones de una regla, skill o nodo de memoria."""
    from pathlib import Path
    from app.core import config as core_config

    ws = workspace_id or current_workspace_id()
    if node_id.startswith("doc:"):
        doc = read_doc_tool(node_id.split(":", 1)[1].strip())
        return {
            "id": doc["id"],
            "canonical_key": doc["id"],
            "workspace_id": ws,
            "node_kind": "business_rule",
            "project_id": doc.get("project_id") or "",
            "label": doc["title"],
            "description": f"[{doc['scope']}] {doc['path']}",
            "tags": [doc["scope"]],
            "mandatory": False,
            "path": doc["path"],
            "content": doc["content"],
            "connected_projects": [doc["project_id"]] if doc.get("project_id") else [],
            "edges": [],
        }
    if node_id.startswith("skill:"):
        sk = read_skill_tool(node_id.split(":", 1)[1].strip())
        return {
            "id": sk["id"],
            "canonical_key": sk["id"],
            "workspace_id": ws,
            "node_kind": "capability",
            "project_id": sk.get("project_id") or "",
            "label": sk["name"],
            "description": sk.get("description") or "",
            "tags": [sk.get("source") or "skill"],
            "mandatory": False,
            "path": "",
            "content": sk["content"],
            "connected_projects": [sk["project_id"]] if sk.get("project_id") else [],
            "edges": [],
        }
    if node_id.startswith("artifact:"):
        raw_ref = node_id.split(":", 1)[1].strip()
        if "/" in raw_ref:
            pid, fname = raw_ref.split("/", 1)
        else:
            pid, fname = "general", raw_ref
        art = read_artifact_tool(project_id=pid, name=fname)
        return {
            "id": f"artifact:{art['project_id']}/{art['name']}",
            "canonical_key": f"artifact:{art['project_id']}/{art['name']}",
            "workspace_id": ws,
            "node_kind": "artifact",
            "project_id": art["project_id"],
            "label": art["title"],
            "description": f"[{art.get('type') or 'documento'}] {art['name']}",
            "tags": art.get("tags") or [],
            "mandatory": False,
            "path": art.get("path") or "",
            "content": art.get("content") or "",
            "connected_projects": [art["project_id"]] if art.get("project_id") else [],
            "edges": [],
        }
    if node_id.startswith("task:"):  # S2S-088: las líneas de memoria de tareas remiten a la tarea completa
        from app.modules.memory_graph.task_memory import task_summary

        with repository.session() as conn:
            task = task_summary(conn, node_id.split(":", 1)[1])
        if not task:
            raise HTTPException(404, f"Tarea '{node_id}' no encontrada")
        publish_agent_activity({"action": "read_memory_node", "project_id": task["project_id"],
                                "node_id": node_id, "node_ids": [f"project:{task['project_id']}"]})
        return {**task, "workspace_id": ws, "canonical_key": task["id"], "tags": [], "mandatory": False, "path": "",
                "connected_projects": [task["project_id"]], "edges": []}
    norm_key = normalize_canonical_key(node_id)
    with repository.session() as conn:
        node = repository.row(
            conn.execute(
                "SELECT * FROM graph_nodes WHERE workspace_id=? AND (id=? OR canonical_key=?)",
                (ws, node_id, norm_key),
            ).fetchone()
        )
        if not node:
            raise HTTPException(404, f"Nodo '{node_id}' no encontrado en la memoria")
        edges = repository.rows(
            conn.execute(
                "SELECT source, target, type, relation_label FROM graph_edges WHERE workspace_id=? AND (source=? OR target=?)",
                (ws, node["id"], node["id"]),
            )
        )

    meta = node.get("meta") if isinstance(node.get("meta"), dict) else {}
    rel_path = str(meta.get("path") or "").strip()
    content = str(meta.get("content") or "")
    if rel_path:
        cand = (core_config.ORCH_ROOT / rel_path).resolve()
        try:
            cand.relative_to(core_config.ORCH_ROOT.resolve())
            if cand.is_file():
                content = cand.read_text(encoding="utf-8", errors="ignore")
        except (ValueError, OSError):
            pass

    connected_projects = sorted({
        _pid_from_node(e["source"]) or _pid_from_node(e["target"]) or ""
        for e in edges
        if _pid_from_node(e["source"]) or _pid_from_node(e["target"])
    })
    active_ids = [node["id"], *(f"project:{pid}" for pid in connected_projects[:12])]
    publish_agent_activity({
            "action": "read_memory_node",
            "project_id": node.get("project_id") or (connected_projects[0] if len(connected_projects) == 1 else ""),
            "node_id": node["id"],
            "node_ids": active_ids,
        },
    )

    clean_meta = {k: v for k, v in meta.items() if k != "content"}
    return {
        "id": node["id"],
        "canonical_key": node.get("canonical_key") or node["id"],
        "workspace_id": ws,
        "node_kind": node.get("node_kind") or node.get("type") or "use_case",
        "project_id": node.get("project_id"),
        "label": node.get("label") or node["id"],
        "description": node.get("description") or "",
        "tags": node.get("tags") if isinstance(node.get("tags"), list) else [],
        "mandatory": bool(meta.get("mandatory")),
        "path": rel_path,
        "content": content,
        "connected_projects": connected_projects,
        "edges": edges[:40],
        "meta": clean_meta,
    }


def read_linked_issue(task: str, provider: str = "", project_id: str | None = None) -> dict[str, Any]:
    """S2S-102 · CA-01 / CA-03: lee la issue/MR vinculada a una tarea respetando permisos del agente."""
    from app.core import events as _events
    from app.modules.integrations import connector_access, outbound, providers as _providers
    from app.modules.memory_graph.task_context import _load_task

    with repository.session() as conn:
        t = _load_task(conn, task, project_id)
    pid = t["project_id"]
    links = outbound.list_links(t["id"])
    want = (provider or "").strip().lower()
    if want:
        links = [lk for lk in links if lk["provider"] == want]
    if not links:
        raise ValueError(f"La tarea «{t.get('code') or t['id']}» no tiene ninguna issue externa vinculada")
    link = links[0]
    agent = _events.calling_agent()
    ok, reason = connector_access.is_connector_allowed(pid, link["provider"], agent)
    if not ok:
        raise PermissionError(reason)
    issue = _providers.read_issue(link["provider"], link["external_id"])
    return {
        "task": t.get("code") or f"#{t['id']}",
        "project_id": pid,
        **issue,
    }


def search_project_issues(project_id: str, provider: str, query: str = "", limit: int = 10) -> dict[str, Any]:
    """S2S-102 · CA-01 / CA-03: busca issues del proyecto en el proveedor respetando permisos del agente."""
    from app.core import events as _events
    from app.modules.integrations import connector_access, providers as _providers

    prov = (provider or "").strip().lower()
    agent = _events.calling_agent()
    ok, reason = connector_access.is_connector_allowed(project_id, prov, agent)
    if not ok:
        raise PermissionError(reason)
    items = _providers.search_issues(prov, query=query, limit=limit)
    return {
        "project_id": project_id,
        "provider": prov,
        "query": query,
        "count": len(items),
        "items": items,
    }


def request_external_write_tool(
    *,
    project_id: str,
    provider: str,
    action: str = "publish",
    title: str = "",
    body: str = "",
    external_id: str = "",
    target_status: str = "",
    target: str = "",
) -> dict[str, Any]:
    """S2S-102 · CA-04: las escrituras externas desde el agente quedan pendientes de confirmación en el panel."""
    from app.core import events as _events
    from app.modules.integrations import connector_access

    rec = connector_access.request_external_write(
        project_id=project_id,
        provider=provider,
        action=action,
        agent=_events.calling_agent() or "mcp",
        payload={
            "title": title,
            "body": body,
            "external_id": external_id,
            "target_status": target_status,
            "target": target,
        },
    )
    return {
        "status": "pending_confirmation",
        "write_id": rec["id"],
        "provider": rec["provider"],
        "action": rec["action"],
        "message": "Escritura externa registrada; pendiente de confirmación en el panel de Spec2Ship.",
    }


def _dispatch_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "get_ecosystem_neighbors":
        return get_ecosystem_neighbors(
            project_id=str(arguments["project_id"]),
            depth=int(arguments.get("depth", 2)),
            workspace_id=arguments.get("workspace_id"),
        )
    if name == "inspect_contract":
        return inspect_contract(
            canonical_key=str(arguments["canonical_key"]),
            env=str(arguments.get("env", "")),
            workspace_id=arguments.get("workspace_id"),
        )
    if name == "check_integration_compatibility":
        return check_integration_compatibility(
            project_id=str(arguments["project_id"]),
            workspace_id=arguments.get("workspace_id"),
        )
    if name == "get_project_context":
        return get_project_context(
            project_id=str(arguments["project_id"]),
            role=arguments.get("role"),
            query=arguments.get("query"),
            max_depth=int(arguments.get("max_depth", 2)),
            max_nodes=int(arguments.get("max_nodes", 24)),
            max_tokens=int(arguments.get("max_tokens", 2000)),
            known_rules=(",".join(arguments["known_rules"]) if isinstance(arguments.get("known_rules"), list)
                         else arguments.get("known_rules")),
        )
    if name == "get_task_context":
        from app.modules.memory_graph.task_context import get_task_context

        kr = arguments.get("known_rules", "*")
        return get_task_context(
            task=str(arguments["task"]),
            project_id=arguments.get("project_id"),
            role=arguments.get("role"),
            max_tokens=int(arguments.get("max_tokens", 1500)),
            known_rules=",".join(kr) if isinstance(kr, list) else kr,
            since_version=arguments.get("since_version"),
        )
    if name == "search_memory_graph":
        return search_memory_graph(
            query=str(arguments["query"]),
            project_id=arguments.get("project_id"),
            role=arguments.get("role"),
            limit=int(arguments.get("limit", 20)),
        )
    if name == "sync_api_contracts":
        return sync_api_contracts(
            project_id=str(arguments["project_id"]),
            manager_id=arguments.get("manager_id"),
            auto_plan=bool(arguments.get("auto_plan", False)),
            allow_dcr=bool(arguments.get("allow_dcr", False)),
        )
    if name == "test_api_endpoint":
        return test_api_endpoint(
            project_id=str(arguments["project_id"]),
            path=str(arguments["path"]),
            method=str(arguments.get("method", "GET")),
            manager_id=arguments.get("manager_id"),
            path_params=arguments.get("path_params"),
            query_params=arguments.get("query_params"),
            headers=arguments.get("headers"),
            body=arguments.get("body"),
        )
    if name == "plan_missing_api_endpoints":
        return plan_missing_api_endpoints(
            project_id=str(arguments["project_id"]),
            manager_id=arguments.get("manager_id"),
            tags=arguments.get("tags"),
            signatures=arguments.get("signatures"),
            sprint=str(arguments.get("sprint", "")),
        )
    if name == "read_memory_node":
        return read_memory_node(
            node_id=str(arguments["node_id"]),
            workspace_id=arguments.get("workspace_id"),
        )
    if name == "list_artifacts":
        return list_artifacts_tool(
            project_id=arguments.get("project_id") or None,
            query=str(arguments.get("query") or ""),
            type=str(arguments.get("type") or ""),
            limit=int(arguments.get("limit", 30)),
        )
    if name == "read_artifact":
        return read_artifact_tool(
            project_id=str(arguments["project_id"]),
            name=str(arguments["name"]),
        )
    if name == "check_inbox":
        return check_inbox_tool(
            agent=arguments.get("agent") or None,
            unread_only=bool(arguments.get("unread_only", True)),
            project_id=arguments.get("project_id") or None,
            limit=int(arguments.get("limit", 20)),
        )
    if name == "reply_inbox":
        return reply_inbox_tool(
            message_id=int(arguments["message_id"]),
            body=str(arguments["body"]),
            agent=arguments.get("agent") or None,
        )
    if name == "list_docs":
        return list_docs_tool(
            scope=arguments.get("scope") or None,
            project_id=arguments.get("project_id") or None,
            query=str(arguments.get("query") or ""),
            limit=int(arguments.get("limit", 50)),
        )
    if name == "read_doc":
        return read_doc_tool(path=str(arguments["path"]))
    if name == "list_skills":
        return list_skills_tool(
            source=str(arguments.get("source") or ""),
            query=str(arguments.get("query") or ""),
            limit=int(arguments.get("limit", 50)),
        )
    if name == "read_skill":
        return read_skill_tool(skill_id=str(arguments["skill_id"]))
    if name == "read_linked_issue":
        return read_linked_issue(
            task=str(arguments["task"]),
            provider=str(arguments.get("provider") or ""),
            project_id=arguments.get("project_id"),
        )
    if name == "search_project_issues":
        return search_project_issues(
            project_id=str(arguments["project_id"]),
            provider=str(arguments["provider"]),
            query=str(arguments.get("query") or ""),
            limit=int(arguments.get("limit", 10)),
        )
    if name == "request_external_write":
        return request_external_write_tool(
            project_id=str(arguments["project_id"]),
            provider=str(arguments["provider"]),
            action=str(arguments.get("action") or "publish"),
            title=str(arguments.get("title") or ""),
            body=str(arguments.get("body") or ""),
            external_id=str(arguments.get("external_id") or ""),
            target_status=str(arguments.get("target_status") or ""),
            target=str(arguments.get("target") or ""),
        )
    raise ValueError(f"Herramienta MCP desconocida: {name}")


def handle_mcp_jsonrpc(payload: dict[str, Any], *, audit_stdio: bool = False) -> dict[str, Any]:
    """Despacha mensajes JSON-RPC 2.0 del protocolo MCP (initialize, tools/list, tools/call)."""
    import time as _time
    req_id = payload.get("id")
    method = str(payload.get("method") or "")
    params = payload.get("params") if isinstance(payload.get("params"), dict) else {}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "spec2ship-memory-graph", "version": "1.0.0"},
            },
        }
    if method == "notifications/initialized":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}
    if method == "tools/call":
        tname = str(params.get("name") or "")
        targs = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        t0 = _time.monotonic()
        ok_call = True
        status_code = 200
        try:
            data = _dispatch_tool(tname, targs)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}],
                    "structuredContent": data,
                    "isError": False,
                },
            }
        except HTTPException as exc:
            ok_call = False
            status_code = exc.status_code
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": exc.detail}],
                    "isError": True,
                },
            }
        except Exception as exc:  # noqa: BLE001
            ok_call = False
            status_code = 400
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": str(exc)},
            }
        finally:
            if audit_stdio:
                from app.core.events import calling_agent
                from app.modules.audit import service as audit_service
                is_write = tname in ("sync_api_contracts", "plan_missing_api_endpoints", "request_external_write")
                pid = str(targs.get("project_id") or "")
                raw_task = str(targs.get("task") or "").strip().lstrip("#")
                tid = int(raw_task) if raw_task.isdigit() else None
                audit_service.record_access(
                    agent=calling_agent() or "mcp",
                    client="mcp-stdio",
                    action=f"{'write' if is_write else 'read'}:mcp:{tname}",
                    method="MCP",
                    path=f"mcp://{tname}",
                    status=status_code,
                    ok=ok_call,
                    duration_ms=int((_time.monotonic() - t0) * 1000),
                    project_id=pid,
                    task_id=tid,
                    summary=f"MCP {tname}" + (f" ({pid})" if pid else ""),
                )

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Método MCP no soportado: {method}"},
    }


router = APIRouter(prefix="/api/mcp", tags=["mcp"])


@router.post("")
def mcp_http_endpoint(payload: dict[str, Any]) -> Any:
    """Endpoint HTTP JSON-RPC 2.0 del servidor MCP federado de Spec2Ship."""
    # Notificaciones (sin id): MCP Streamable HTTP pide 202 sin cuerpo; responder con JSON confunde a los clientes
    if isinstance(payload, dict) and "id" not in payload and str(payload.get("method") or "").startswith("notifications/"):
        from fastapi import Response

        return Response(status_code=202)
    return handle_mcp_jsonrpc(payload)


@router.get("")
def mcp_http_stream() -> Any:
    """Sin flujo SSE del servidor: 405, como indica MCP Streamable HTTP (un 404 parecía que el servidor no existía)."""
    from fastapi.responses import JSONResponse

    return JSONResponse({"detail": "Este servidor MCP no abre un flujo SSE: usa POST"}, status_code=405, headers={"Allow": "POST"})


def run_stdio() -> None:
    """Ejecuta el servidor MCP sobre stdin/stdout (para Cursor, Claude Desktop, Antigravity, VS Code)."""
    import os

    from app.core.events import set_caller
    from app.db import init_db

    init_db()
    set_caller("mcp", os.environ.get("ORCH_AGENT", ""))
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            resp = handle_mcp_jsonrpc(msg, audit_stdio=True)
        sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    run_stdio()
