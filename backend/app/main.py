"""Spec2Ship Project Assistant — API local (solo 127.0.0.1; escrituras con token Bearer y X-Orchestrator-Client)."""
import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import HTTPException, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.staticfiles import StaticFiles

from .core import events, settings
from .core.config import APP_ROOT, CORS_ORIGINS, DB_PATH, ORCH_ROOT, app_version
from .db import init_db, now
from .shared.errors_i18n import localize
from .modules.actions import custom_router as custom_actions
from .modules.actions import router as actions
from .modules.agents import router as agents
from .modules.artifacts import router as artifacts
from .modules.dashboard import router as dashboard
from .modules.dashboard import search_router as search
from .modules.integrations import api_managers_router as api_managers
from .modules.integrations import basecamp_router as basecamp
from .modules.integrations import mcps_router as mcps
from .modules.integrations import openapi_router as openapi
from .modules.integrations import repo_router as repo
from .modules.integrations import router as integrations
from .modules.memory_graph import mcp_server as memory_mcp
from .modules.memory_graph import router as graph
from .modules.projects import analyzers_router as analyzers
from .modules.projects import onboarding_router as onboarding
from .modules.projects import router as projects
from .modules.rules import docs_router as docs
from .modules.rules import skills_router as skills
from .modules.rules import templates_router as templates
from .modules.system import backup_router as backup
from .modules.system import notifications_router as notifications
from .modules.system import panel_router as panel
from .modules.system import router as system
from .modules.system import settings_router
from .modules.system import updates_router as updates
from .modules.tasks import router as tasks
from .modules.tasks import trash_router as trash
from .core.security import LocalOnlyMiddleware

FRONTEND_DIST = APP_ROOT / "frontend" / "dist"


def _refresh_agent_instructions() -> None:
    """S2S-086: los agentes configurados reciben siempre la versión actual del bloque de indicaciones (Memory-First)."""
    try:
        from .modules.agents import instructions
        from .modules.agents.service import configured
        from .modules.system import notifications
        done = instructions.refresh_outdated(configured())
        if done:
            names = ", ".join(d["agent"] for d in done)
            notifications.create(
                "Indicaciones de los agentes actualizadas",
                f"{names}: se actualizó el bloque de Spec2Ship en su archivo de instrucciones (copia en .orch-bak).",
                kind="agents", level="info", link="settings",
            )
    except Exception:  # el arranque nunca falla por esto
        pass


def _refresh_agent_mcp_tokens() -> None:
    """Los agentes con el MCP del orquestador instalado llevan el token actual (si no, reciben 401 y piden OAuth)."""
    try:
        from .modules.integrations.mcps_service import refresh_local_mcp_headers
        from .modules.system import notifications
        done = refresh_local_mcp_headers()
        if done:
            files = ", ".join(sorted({d["file"].replace(str(Path.home()), "~") for d in done}))
            notifications.create(
                "Conexión MCP de los agentes reparada",
                f"Se actualizó el token del MCP de Spec2Ship en {files}. Reinicia esos agentes o vuelve a conectar el MCP.",
                kind="agents", level="info", link="mcps",
            )
    except Exception:  # el arranque nunca falla por esto
        pass


def _reassign_from_disabled_agents() -> None:
    """S2S-108: si se deshabilitó un agente con el backend parado, sus tareas sin terminar pasan a otro al arrancar."""
    try:
        from .modules.agents.assignment import reassign_from_disabled
        reassign_from_disabled()
    except Exception:  # noqa: BLE001 — nunca impide arrancar
        logging.getLogger(__name__).exception("No se pudieron reasignar las tareas de agentes deshabilitados")


@asynccontextmanager
async def lifespan(_: FastAPI):
    events.bind_loop(asyncio.get_running_loop())
    from .shared import defaults
    defaults.seed()  # instalación nueva: reglas, habilidades y registro MCP iniciales
    init_db()
    trash.purge_expired()
    settings.load()  # crea config.json (600) con token si no existe
    from .core import secrets
    secrets.migrate()  # tokens de config.json → llavero del sistema
    backup.maybe_daily_backup()
    from .modules.system import updater
    updater.schedule_startup_check()
    _refresh_agent_instructions()
    _refresh_agent_mcp_tokens()
    _reassign_from_disabled_agents()
    try:  # S2S-134: lista de redes en uso para el servicio de rutas propias (macOS)
        from .modules.integrations import egress_routes
        egress_routes.sync_wanted()
    except Exception:  # noqa: BLE001 - nunca impide arrancar
        pass
    try:  # S2S-117: aviso si el arranque copió los datos a PostgreSQL o tuvo que seguir con SQLite
        from .modules.system import database_switch
        database_switch.notify_startup()
    except Exception:  # noqa: BLE001 — nunca impide arrancar
        logging.getLogger(__name__).exception("No se pudo avisar del estado de la base de datos")
    try:
        from .modules.tasks.git_guard import refresh_on_startup
        refresh_on_startup()  # S2S-108: hooks pre-commit al día
    except Exception:  # noqa: BLE001 — nunca impide arrancar
        logging.getLogger(__name__).exception("No se pudieron actualizar los hooks pre-commit")
    from .modules.memory_graph import watcher as git_watcher
    git_watcher.start()
    from .modules.integrations import outbound as outbound_engine
    outbound_engine.start()
    try:
        yield
    finally:
        outbound_engine.stop()
        await git_watcher.stop()
        from .modules.integrations import egress_gateway  # S2S-126: arranca en la primera ruta usada; se cierra aquí
        egress_gateway.stop()


def create_app() -> FastAPI:
    """Factory FastAPI: monta routers Community y, solo si ORCH_EDITION='enterprise', hooks Enterprise."""
    application = FastAPI(
        title="Spec2Ship Project Assistant",
        version=app_version(),
        lifespan=lifespan,
        description="Estado, reglas, skills, MCPs y grafo de conocimiento de Spec2Ship, el asistente de proyectos gestionado con IA.",
    )

    @application.exception_handler(StarletteHTTPException)
    async def localized_http_error(request: Request, exc: StarletteHTTPException):
        """Los errores se lanzan en español; se traducen si el panel está en inglés (ver errors_i18n)."""
        return JSONResponse(
            {"detail": localize(exc.detail, request.headers)},
            status_code=exc.status_code,
            headers=getattr(exc, "headers", None),
        )

    # El orden importa: CORS (último añadido = más externo) responde los preflight; luego el filtro local; luego auditoría.
    from .modules.audit.middleware import AgentAccessMiddleware
    from .modules.audit import router as audit_router
    from .modules.projects import logical_router
    from .modules.rules import import_router as rules_import_router
    application.add_middleware(AgentAccessMiddleware)
    application.add_middleware(LocalOnlyMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGINS,
        allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?",
        allow_methods=["*"],
        allow_credentials=True,
        allow_headers=[
            "Content-Type",
            "Authorization",
            "X-Orchestrator-Client",
            "X-Orchestrator-Agent",
            "X-Orchestrator-Lang",
        ],
    )

    for r in (
        projects, tasks, docs, skills, mcps, actions, graph, memory_mcp, settings_router, onboarding, artifacts,
        dashboard, agents, repo, basecamp, search, trash, backup, system, custom_actions, integrations,
        analyzers, openapi, api_managers, templates, panel, notifications, updates,
    ):
        application.include_router(r.router)
    application.include_router(graph.topology_router)
    application.include_router(audit_router.router)
    application.include_router(logical_router.router)
    application.include_router(rules_import_router.router)

    # Hook condicional Enterprise: en modo "community" nunca se importan ni montan rutas Enterprise.
    if settings.is_enterprise():
        from .enterprise import register_enterprise
        register_enterprise(application)

    @application.get("/api/health", tags=["meta"])
    def health():
        from .core.edition import capabilities, get_edition
        from .db import is_postgresql
        return {
            "status": "ok",
            "version": app_version(),
            "edition": get_edition(),
            "capabilities": capabilities().as_dict(),
            "pid": os.getpid(),
            "at": now(),
            "root": str(ORCH_ROOT),
            "app": str(APP_ROOT),
            "db": str(DB_PATH),
            "db_engine": "postgresql" if is_postgresql() else "sqlite",
        }

    @application.get("/api/events", tags=["meta"])
    async def stream(request: Request):
        """Server-Sent Events: cada cambio (tareas, logs, grafo, docs) se emite aquí."""
        q = events.subscribe()

        async def gen():
            try:
                yield "event: ready\ndata: {}\n\n"
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        msg = await asyncio.wait_for(q.get(), timeout=10)
                        yield f"data: {msg}\n\n"
                    except asyncio.TimeoutError:
                        # Evento con nombre (no comentario) para que el cliente detecte streams colgados.
                        yield "event: ping\ndata: {}\n\n"
            finally:
                events.unsubscribe(q)

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # Si existe el build del frontend, se sirve también desde :8000.
    if FRONTEND_DIST.exists():
        application.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

        @application.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str):
            # .well-known: un cliente MCP que recibe 401 busca aquí OAuth; con el HTML del panel fallaba con un
            # error de JSON en vez de decir que el token no vale
            if full_path == "api" or full_path.startswith(("api/", ".well-known/")):
                raise HTTPException(404, f"No existe la ruta /{full_path}")
            target = (FRONTEND_DIST / full_path).resolve()
            if full_path and FRONTEND_DIST in target.parents and target.is_file():
                return FileResponse(target)
            return FileResponse(FRONTEND_DIST / "index.html")

    return application


app = create_app()
