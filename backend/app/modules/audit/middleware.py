"""S2S-089: middleware ASGI de auditoría de accesos de agentes (sin leer cuerpos ni bloquear respuestas)."""
from __future__ import annotations

import re
import time
import urllib.parse

from app.core import events
from app.modules.audit import service as audit_service

_EXCLUDED_PREFIXES = ("/api/events", "/api/health", "/api/graph/agent-activity")
_TASK_ID_RE = re.compile(r"^/api/tasks/(\d+)(?:/|$)")
_PROJ_ID_RE = re.compile(r"^/api/projects/([a-zA-Z0-9._-]+)(?:/|$)")
_NUM_SEG_RE = re.compile(r"/\d+(?=/|$)")

_ROUTE_MODULE_MAP: tuple[tuple[str, str], ...] = (
    ("/api/inbox", "spec2ship:feature:backend/tasks"),
    ("/api/tasks", "spec2ship:feature:backend/tasks"),
    ("/api/trash", "spec2ship:feature:backend/tasks"),
    ("/api/projects", "spec2ship:feature:backend/projects"),
    ("/api/onboarding", "spec2ship:feature:backend/projects"),
    ("/api/analyzers", "spec2ship:feature:backend/projects"),
    ("/api/agents", "spec2ship:feature:backend/agents"),
    ("/api/graph", "spec2ship:feature:backend/memory_graph"),
    ("/api/memory-graph", "spec2ship:feature:backend/memory_graph"),
    ("/api/mcp", "spec2ship:feature:backend/memory_graph"),
    ("/api/artifacts", "spec2ship:feature:backend/artifacts"),
    ("/api/docs", "spec2ship:feature:backend/rules"),
    ("/api/skills", "spec2ship:feature:backend/rules"),
    ("/api/templates", "spec2ship:feature:backend/rules"),
    ("/api/integrations", "spec2ship:feature:backend/integrations"),
    ("/api/mcps", "spec2ship:feature:backend/integrations"),
    ("/api/openapi", "spec2ship:feature:backend/integrations"),
    ("/api/api-managers", "spec2ship:feature:backend/integrations"),
    ("/api/repo", "spec2ship:feature:backend/integrations"),
    ("/api/basecamp", "spec2ship:feature:backend/integrations"),
    ("/api/actions", "spec2ship:feature:backend/actions"),
    ("/api/custom-actions", "spec2ship:feature:backend/actions"),
    ("/api/dashboard", "spec2ship:feature:backend/dashboard"),
    ("/api/search", "spec2ship:feature:backend/dashboard"),
    ("/api/system", "spec2ship:feature:backend/system"),
    ("/api/settings", "spec2ship:feature:backend/system"),
    ("/api/notifications", "spec2ship:feature:backend/system"),
    ("/api/backup", "spec2ship:feature:backend/system"),
    ("/api/updates", "spec2ship:feature:backend/system"),
)


def _route_module_id(path: str) -> str:
    for prefix, mod_id in _ROUTE_MODULE_MAP:
        if path == prefix or path.startswith(prefix + "/"):
            return mod_id
    return ""


def _emit_http_graph_activity(method: str, path: str, pid: str) -> None:
    """Emite `graph.activity` con el contrato/módulo objetivo para iluminar la arista desde el nodo principal."""
    # /api/mcp, /api/docs/file y endpoints de grafo ya emiten su propio graph.activity más específico
    if (
        path.startswith("/api/mcp")
        or path.startswith("/api/graph/")
        or path.startswith("/api/memory-graph/")
        or path == "/api/docs/file"
    ):
        return
    norm_path = _NUM_SEG_RE.sub("/{id}", path.rstrip("/") or "/")
    canonical_key = f"api:rest:{method}:{norm_path}"
    contract_id = f"canonical:{canonical_key}"
    mod_id = _route_module_id(path)
    node_ids: list[str] = ["project:spec2ship", contract_id]
    if mod_id:
        node_ids.append(mod_id)
    if pid and pid != "spec2ship":
        node_ids.append(f"project:{pid}")
    events.publish_agent_activity({
        "action": f"http:{method}",
        "project_id": pid or "spec2ship",
        "node_id": mod_id or contract_id,
        "canonical_key": canonical_key,
        "node_ids": node_ids,
        "path": path,
    })


class AgentAccessMiddleware:
    """Registra peticiones HTTP identificadas como de un agente (`calling_agent()` no vacío)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path") or ""
        if not path.startswith("/api/") or any(path.startswith(p) for p in _EXCLUDED_PREFIXES):
            await self.app(scope, receive, send)
            return

        status_holder = {"status": 500}

        async def send_wrapper(message):
            if message.get("type") == "http.response.start":
                status_holder["status"] = int(message.get("status", 200))
            await send(message)

        t0 = time.monotonic()
        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            agent = events.calling_agent()
            if agent:
                dur_ms = int((time.monotonic() - t0) * 1000)
                method = (scope.get("method") or "GET").upper()
                qs = (scope.get("query_string") or b"").decode("utf-8", errors="replace")
                qmap = dict(urllib.parse.parse_qsl(qs, keep_blank_values=False))
                pid = qmap.get("project_id") or ""
                if not pid:
                    pm = _PROJ_ID_RE.match(path)
                    if pm:
                        pid = pm.group(1)
                tid: int | None = None
                tm = _TASK_ID_RE.match(path)
                if tm:
                    tid = int(tm.group(1))
                elif (qmap.get("task_id") or "").isdigit():
                    tid = int(qmap["task_id"])
                headers = {k.lower(): v for k, v in (scope.get("headers") or [])}
                client = headers.get(b"x-orchestrator-client", b"").decode("utf-8", errors="replace")
                audit_service.record_access(
                    agent=agent,
                    client=client,
                    method=method,
                    path=audit_service.sanitize_path(path, qs),
                    status=status_holder["status"],
                    duration_ms=dur_ms,
                    project_id=pid,
                    task_id=tid,
                )
                _emit_http_graph_activity(method, path, pid)
