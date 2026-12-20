<h1><picture><source media="(prefers-color-scheme: dark)" srcset="docs/brand/spec2ship-logo-dark.svg"><img alt="Spec2Ship Project Assistant" src="docs/brand/spec2ship-logo-light.svg" width="295"></picture></h1>

> [Read in English](README.en.md) · [Guía Enterprise y Licenciamiento](docs/ENTERPRISE.md) · [Guía de inicio (ES)](docs/getting-started.es.md) · [Getting Started (EN)](docs/getting-started.en.md) · [Changelog](CHANGELOG.md) · [Contribuir](CONTRIBUTING.md) · [Licencia Community](LICENSE) · [Licencia Comercial](LICENSE-COMMERCIAL.md)

**Spec2Ship Project Assistant** es un **asistente de proyectos de software gestionado con inteligencia artificial**: convierte las especificaciones en tareas planificadas, las reparte entre agentes de IA (Claude Code, Antigravity, OpenCode, Cursor, Codex CLI, Gemini CLI, Windsurf, GitHub Copilot o agentes propios) y sigue cada una hasta la entrega, con aprobación de planes, QA y trazabilidad sobre uno o varios repositorios interconectados.

Para ello combina:
- **Grafo de Memoria Relacional Cross-Project (PostgreSQL 16 + SQLAlchemy 2 + Alembic):** conecta proyectos, módulos, reglas operativas, habilidades y contratos API bajo identidades canónicas (`canonical_key`) y relaciones tipadas (`EXPOSES`, `CONSUMES`, `IMPLEMENTS`, `GOVERNED_BY`, `DEPENDS_ON`).
- **Interoperabilidad políglota y API Managers / Swaggers:** ingesta AST con Tree-sitter y especificaciones OpenAPI/Swagger/WSO2 (con autenticación multi-IdP en el llavero del sistema), detección de *breaking changes* y generación de tareas por endpoints pendientes.
- **Protocolo *Memory-First* vía MCP local (`/api/mcp`):** servidor MCP (HTTP JSON-RPC 2.0 y stdio) con 9 herramientas para consultar contexto priorizado (`ContextBuilder` de 1 a 3 saltos con reglas obligatorias garantizadas), búsqueda híbrida RRF, inspección de contratos y pruebas en vivo de endpoints.
- **Ciclo de vida completo de ingeniería:** tablero Kanban/Gantt, aprobación de planes, estándares de QA, chat y relevos entre agentes, artefactos exportables (PDF/DOCX/MD), metodologías configurables (`spec_driven`, `scrum`, `kanban`, `enterprise_hybrid`) y panel web en tiempo real (SSE) con visualización de Red Neuronal 2D (`react-force-graph-2d` + `d3-force`).

---

## Ediciones: Community Edition vs. Enterprise Edition

Spec2Ship separa estrictamente el núcleo individual (**Community**) de la frontera empresarial (**Enterprise**) controlada por `ORCH_EDITION` (`community` por defecto | `enterprise`).

| Capacidad | Community Edition (Gratuita · Uso Individual) | Enterprise Edition (Comercial · Equipos y Empresas) |
| :--- | :--- | :--- |
| **Licencia** | [PolyForm Noncommercial 1.0.0](LICENSE) (uso estrictamente no comercial) | [Licencia Comercial](LICENSE-COMMERCIAL.md) ([`backend/app/enterprise/LICENSE`](backend/app/enterprise/LICENSE)) |
| **Modelo de ejecución** | Local-first en `127.0.0.1` sin login (`workspace_id='default'`, `user_id='default'`) | Despliegue centralizado (Docker / Kubernetes en VPC o Cloud) `[Roadmap / Enterprise]` |
| **Base de datos** | PostgreSQL 16 local (con rollback SQLite vía `ORCH_USE_SQLITE=1`) | PostgreSQL 16 centralizado con políticas de retención y exportación/importación multi-tenant (cimientos en `backend/app/enterprise/analytics/`) |
| **Aislamiento multi-workspace** | Un workspace local (`default`) con múltiples repositorios vinculados en tu equipo | **Vista previa, aún no funcional:** aislamiento por `workspace_id`, contexto autenticado y Row-Level Security (RLS) `[Roadmap / Enterprise]` (ver [docs/ENTERPRISE.md](docs/ENTERPRISE.md)) |
| **Roles y RBAC** | Catálogo de 7 roles (`architect`, `pm`, `backend_dev`, `frontend_dev`, `mobile_dev`, `qa_engineer`, `devops`) para contexto por rol y miembros de proyecto | RBAC aplicado en middleware sobre todos los endpoints `[Roadmap / Enterprise]` |
| **Autenticación y SSO** | Sin login; escrituras protegidas por `LocalOnlyMiddleware`, `X-Orchestrator-Client`, token Bearer local y emparejamiento de navegador | Cimientos OIDC/SAML y verificación JWT HS256 (`/api/enterprise/auth/*`); emisión de sesiones desactivada hasta validar el ID token del IdP (JWKS) `[Roadmap / Enterprise]` |
| **Grafo de Memoria y UI** | Panel web React 18 + Vite 6 con Red Neuronal 2D (`react-force-graph-2d` + `d3-force`), vista radial SVG, `ContextBuilder` y búsqueda híbrida RRF portable | Gate de evaluación para extensiones nativas (`/api/enterprise/federation/extensions-gate`); backend nativo Apache AGE y `pgvector` HNSW `[Roadmap / Enterprise]` |
| **Servidor MCP** | Servidor MCP local (`/api/mcp`, 9 herramientas, instalación directa en Antigravity, Claude Code y OpenCode) | Servidor MCP federado remoto sobre TLS/mTLS con autenticación por usuario `[Roadmap / Enterprise]` |
| **Sincronización de contratos** | Watcher local de Git `HEAD`, ingesta AST/OpenAPI bajo demanda e integrador de API Managers / Swaggers | Webhooks automáticos de Git push/PR para ingesta remota AST/OpenAPI `[Roadmap / Enterprise]` |
| **Auditoría y soporte** | Registro local de actividad, logs por tarea y reportes QA | Audit Logs inmutables en UI `[Roadmap / Enterprise]` y SLA / soporte prioritario |

> Consulta [docs/ENTERPRISE.md](docs/ENTERPRISE.md) para el detalle técnico de arquitectura centralizada, seguridad, roles y qué cimientos existen hoy frente a la hoja de ruta `[Roadmap / Enterprise]`.

---

## Guía de Instalación Rápida (Community Edition — Local)

### Prerrequisitos verificados
- **Sistema operativo:** **macOS** o **Linux** (soporte principal).
  - **Windows 10 22H2 / 11 (en pruebas):** instalación automática o manual, a elegir (ver abajo y [docs/windows-install.md](docs/windows-install.md)). PostgreSQL 16 nativo o en WSL2: [docs/windows-postgresql-wsl2.md](docs/windows-postgresql-wsl2.md).
- **Git 2.29 o superior** (el repositorio usa SHA-256: un Git anterior no puede descargarlo), **Python 3.11 o superior** (con módulo `venv`) y **Node.js 18 o superior** (`npm`).
- **PostgreSQL 16** en ejecución en `localhost:5432`, u otro puerto si ya tienes otro PostgreSQL en el 5432 (recomendado; si no está disponible o si defines `ORCH_USE_SQLITE=1`, el backend usa SQLite local en `$ORCH_ROOT/projects/orchestrator.db`).

### Opción A — Instalador automático

**macOS y Linux** (Terminal):

```bash
curl -fsSL https://raw.githubusercontent.com/oniereduardo/Spec2Ship-Project-Assistant/main/install.sh | bash
```

**Windows** (PowerShell 5.1 o superior; no hace falta abrirlo como administrador):

```powershell
irm https://raw.githubusercontent.com/oniereduardo/Spec2Ship-Project-Assistant/main/install.ps1 | iex
```

Comprueba Python, Node.js, Git, PostgreSQL y WSL 2 y te ofrece instalar con `winget` lo que falte. Si algo falla, muestra un enlace para [informar del error](https://github.com/oniereduardo/Spec2Ship-Project-Assistant/issues/new?template=error-instalacion.yml) con el mensaje ya rellenado y otro a la instalación manual. ¿Prefieres instalarlo a mano en Windows? Sigue la [instalación manual paso a paso](docs/windows-install.md#instalación-manual).

El instalador separa el código (`$ORCH_ROOT/app`, por defecto `~/.ai-orchestrator/app`) de tus datos (`$ORCH_ROOT`: configuración, reglas, habilidades, artefactos y respaldos), compila el panel web, añade `$ORCH_ROOT/bin` al `PATH`, arranca el backend en `http://127.0.0.1:8000` y abre el asistente de primer uso.

En macOS y Linux, `install.sh` funciona así:

- Pregunta primero por todo lo que falta y después lo instala con Homebrew, apt, dnf o pacman. Muestra una barra de progreso con el porcentaje, el tiempo que lleva y lo que suele tardar, también mientras instala las dependencias del backend y del panel.
- La salida de cada paso queda en `$ORCH_ROOT/logs/install-<paso>.log`.
- Si hace falta `sudo`, pide la contraseña una sola vez, al principio.
- Siempre instala PostgreSQL 16 o superior y Git 2.29 o superior, aunque tu sistema traiga versiones anteriores. Antes de instalar te dice qué repositorio oficial va a añadir, y solo lo añade si aceptas:
  - Ubuntu 22.04, Debian 12 y anteriores: el de postgresql.org (`apt.postgresql.org`).
  - RHEL, Rocky y AlmaLinux: el de postgresql.org (`postgresql16-server`).
  - Ubuntu con un Git antiguo (20.04): el PPA oficial `ppa:git-core/ppa`.
  - Si postgresql.org ya no publica para tu versión del sistema (Ubuntu 20.04), te avisa y sigue con SQLite.
- La pregunta de PostgreSQL viene marcada en «Sí», como en Windows.
- Si eliges PostgreSQL, lo deja listo para Spec2Ship:
  - Arranca el servicio. En Fedora, RHEL y Arch también inicializa el clúster.
  - En Linux, crea tu usuario de PostgreSQL con una contraseña generada, guardada en `~/.pgpass`.
  - Crea la base `spec2ship`.

Opciones admitidas por `install.sh`:
- Variables de entorno: `ORCH_ROOT=<carpeta>`, `ORCH_REPO=<url-git>`, `ORCH_PORT=<puerto>` (por defecto `8000`), `ORCH_ASSUME_YES=1` (responde «Sí» a todo, para instalaciones desatendidas).
- Argumentos CLI: `--branch <rama>` (por defecto `main`), `--no-start`, `--no-path`, `--configure-postgres` (solo prepara PostgreSQL; repara una instalación a medias sin reinstalar).

¿Spec2Ship arrancó con SQLite teniendo PostgreSQL instalado? Ve a **Ajustes › Sistema › Base de datos** en el panel. Puedes escribir la contraseña de PostgreSQL o pulsar «Preparar el acceso»:

- **macOS:** si PostgreSQL no es de Homebrew, te pedirá tu contraseña de administrador.
- **Linux:** te pedirá permiso de administrador con el diálogo del sistema. Sin escritorio, te da el comando para la terminal.
- **Windows:** el botón se llama «Restablecer la contraseña» y pide permiso con el aviso de Windows (UAC).

Al reiniciar, Spec2Ship copia tus datos de SQLite a PostgreSQL. SQLite se conserva.

**¿Ya tienes otro PostgreSQL en el puerto 5432?** (por ejemplo, un PostgreSQL 14 de otra aplicación). El instalador no lo toca: instala PostgreSQL 16 en el primer puerto libre entre 5433 y 5440 y te dice cuál. En Debian y Ubuntu usa el puerto que el sistema le da al clúster nuevo, y en Homebrew lo cambia en el `postgresql.conf` de `postgresql@16`. El puerto queda guardado en `config.json` (`"pg_port"`); el arranque, el panel y la desinstalación usan ese. Para forzar otro, define `ORCH_PG_PORT`.

### Opción B — Clonado manual, PostgreSQL 16 y migraciones Alembic (macOS y Linux)

> En Windows, sigue la [instalación manual para Windows](docs/windows-install.md#instalación-manual).

```bash
# 1. Clonar el repositorio
git clone https://github.com/oniereduardo/Spec2Ship-Project-Assistant.git
cd Spec2Ship-Project-Assistant

# 2. Preparar el entorno Python y compilar el panel web
python3 -m venv backend/.venv
backend/.venv/bin/pip install --upgrade pip
backend/.venv/bin/pip install -r backend/requirements.txt
(cd frontend && npm ci --no-audit --no-fund && npm run build)

# 3. Crear la base de datos en PostgreSQL 16 y aplicar migraciones Alembic
psql -d postgres -c "CREATE DATABASE spec2ship;"
(cd backend && ORCH_DATABASE_URL="postgresql+psycopg://localhost:5432/spec2ship" .venv/bin/alembic upgrade head)

# 4. Arrancar el backend (usa PostgreSQL 16 si responde; si la base está vacía y SQLite tiene datos, los copia)
./start.sh
# Modo desarrollo con Vite HMR en http://127.0.0.1:5173:
# ./start.sh --dev
```

> **Variables de entorno reales del backend:** `ORCH_ROOT` (carpeta de datos, por defecto `~/.ai-orchestrator`), `ORCH_PORT` (puerto HTTP, por defecto `8000`), `ORCH_DATABASE_URL` (URL SQLAlchemy 2, p. ej. `postgresql+psycopg://localhost:5432/spec2ship`), `ORCH_USE_SQLITE=1` (fuerza SQLite local), `ORCH_EDITION` (`community` por defecto | `enterprise`), `ORCH_SECRETS=file` (respaldo en `config.json` con permisos `0600` si no hay llavero del SO) y `ORCH_JWT_SECRET` (clave HS256 solo en modo Enterprise).

### Operación diaria y verificación

```bash
./start.sh                 # arranca el backend (:8000, sirve también el panel compilado)
./start.sh --dev           # arranca backend (:8000) + frontend dev Vite (:5173)
./stop.sh                  # detiene backend y frontend dev
./stop.sh --api            # detiene solo el backend (:8000) sin cerrar Vite (:5173)
./bin/orch-test            # ejecuta pytest (PG16 aislado + ORCH_ROOT temporal) y node --test
./bin/orch-test backend    # solo pruebas backend
./bin/orch-test frontend   # solo pruebas frontend + i18n EN + límite de bundle < 500 KB
```

Desde cualquier proyecto registrado (con `$ORCH_ROOT/bin` en el `PATH`):

```bash
orch open [carpeta] [--view tasks]   # arranca si hace falta y abre el panel
orch status                          # tareas activas y último relevo
orch graph sync                      # sincroniza código, reglas y skills al Grafo de Memoria
orch map                             # regenera PROJECT_MAP.md del proyecto
orch mcp list                        # lista servidores MCP y agentes conectados
orch update                          # actualiza código, dependencias y reinicia
```

### Desinstalar

Quita Spec2Ship del equipo: la carpeta `~/.ai-orchestrator` (código y datos), el arranque automático, los hooks e instrucciones que instaló en tus agentes, su MCP `spec2ship-memory-graph`, los hooks de git de la protección de commits (los tuyos propios no se tocan), los secretos guardados y lo que el instalador dejó fuera de la carpeta. En Windows eso es la entrada del `PATH`, los accesos directos y la tarea programada. En macOS y Linux son la aplicación o el lanzador, los enlaces `org`/`orch` de `/usr/local/bin` y la línea del `PATH` en `~/.zshrc` o `~/.bashrc`. Pide confirmación antes de borrar nada.

```powershell
# Windows (PowerShell)
powershell -ExecutionPolicy Bypass -File "$env:USERPROFILE\.ai-orchestrator\app\uninstall.ps1"
```

```bash
# macOS y Linux
~/.ai-orchestrator/app/uninstall.sh
```

| Opción (Windows · macOS/Linux) | Qué hace |
| :--- | :--- |
| `-DryRun` · `--dry-run` | Muestra qué se quitaría, sin tocar nada |
| `-KeepData` · `--keep-data` | Conserva `~/.ai-orchestrator`: tus proyectos, tareas, artefactos y copias. Si vuelves a instalar, los recuperas |
| `-DropDatabase` · `--drop-database` | Borra también la base `spec2ship` de PostgreSQL (pide confirmación aparte). Sin esta opción se conserva |
| `-Yes` · `--yes` | No pregunta |

`orch uninstall` hace lo mismo desde cualquier terminal (`--dry-run`, `--keep-data`, `--drop-database`, `--yes`). No desinstala Python, Node.js, Git ni PostgreSQL. Si ya no los usas, quítalos desde *Aplicaciones instaladas* (Windows), con `brew uninstall` (macOS) o con el gestor de paquetes (Linux).

### Complejidad, prioridad y aprobación del plan

Cada tarea tiene dos ejes independientes:

| Eje | Decide |
| :--- | :--- |
| **Complejidad** (baja ≤ 2 h · media 2–6 h · alta 6–16 h · crítica 16–40 h) | El tiempo asignado y si el plan necesita tu aprobación (Ajustes → «Requerir aprobación del plan»: por defecto, complejidad alta y crítica). |
| **Prioridad** (baja · media · alta · crítica) | El orden de implementación: crítica → alta → media → baja; a igual prioridad, primero la de mayor complejidad (`orch next`). |

Las tareas que redacta un agente llegan siempre con plan, complejidad y prioridad (`orch task new "Título" -f plan.md --complexity high --priority medium`), y ninguna tarea se empieza sin plan. El agente las clasifica con `core-rules/05-task-classification-standard.md` y la skill `task-classification`.

Cada tarea lleva además un **rol requerido** (`developer`, `docs`, `devops`, `tester`…) y se asigna sola al agente **activo** con ese rol; si está inactivo, al agente activo disponible, y nunca a uno deshabilitado (cuyas tareas pasan a otro agente). Varios agentes pueden trabajar a la vez: una tarea en implementación reserva sus archivos y los demás agentes los comprueban con `orch files check` antes de modificarlos (`core-rules/06-multi-agent-coordination-standard.md`).

---

## Arquitectura Modular y Estructura de Carpetas

Spec2Ship impone una **frontera unidireccional estricta** entre el núcleo Community y las extensiones Enterprise: ningún módulo en `backend/app/modules/` ni en `frontend/src/features/` puede importar desde `enterprise/`.

```text
Spec2Ship-Project-Assistant/
├── LICENSE                         # PolyForm Noncommercial 1.0.0 (Community Edition)
├── LICENSE-COMMERCIAL.md           # Términos de Licencia Comercial (Enterprise Edition)
├── THIRD_PARTY_NOTICES.md          # Licencias de componentes y skills de terceros
├── install.sh / install.ps1        # Instaladores (macOS/Linux) y arranque para Windows (irm | iex)
├── scripts/install-windows.ps1     # Instalador real de Windows (UTF-8 con BOM; lo ejecuta install.ps1)
├── start.sh / stop.sh              # Arranque y parada de servicios (y equivalentes .ps1)
├── bin/
│   ├── orch                        # Cliente CLI para agentes (Python stdlib)
│   ├── orch-test                   # Suite aislada (PG16 temporal + pytest + node --test)
│   ├── orch-open / orch-update     # Lanzador del panel y actualizador
│   └── _env.sh                     # Resolución de ORCH_ROOT y ORCH_PORT
├── docs/
│   ├── ENTERPRISE.md               # Arquitectura empresarial, seguridad, roles y licenciamiento
│   ├── getting-started.{es,en}.md  # Guías de inicio paso a paso
│   ├── windows-install.md          # Instalación en Windows: automática o manual
│   └── windows-postgresql-wsl2.md  # Guía PostgreSQL 16 en Windows / WSL2
├── defaults/                       # Reglas, skills iniciales, plantillas y registro MCP base
├── backend/
│   ├── alembic.ini                 # Configuración Alembic (PostgreSQL 16 por defecto)
│   ├── requirements.txt            # FastAPI, SQLAlchemy 2, Alembic, psycopg, Tree-sitter, keyring
│   ├── tests/                      # Pruebas unitarias e integración (pytest)
│   └── app/
│       ├── main.py                 # Factory FastAPI; monta enterprise solo si ORCH_EDITION=enterprise
│       ├── core/                   # config, settings, edition, context, security, secrets, events
│       ├── db/                     # SQLAlchemy 2 (models, session, schema, migration, migrations/)
│       ├── shared/                 # defaults, schemas DTO/Pydantic, errors_i18n
│       ├── modules/                # ── Núcleo Community Edition (10 dominios) ──
│       │   ├── actions/            # Acciones nativas, propias y versionadas (.spec2ship/actions.json)
│       │   ├── agents/             # Perfiles de agentes, hooks automáticos, instrucciones y chat
│       │   ├── artifacts/          # Documentos, planes, specs y exportación PDF/DOCX/MD
│       │   ├── dashboard/          # Métricas, estadísticas y búsqueda global
│       │   ├── integrations/       # MCPs, API Managers/Swaggers, OpenAPI, GitLab/GitHub/Jira/Basecamp
│       │   ├── memory_graph/       # Grafo cross-project, Tree-sitter, ContextBuilder, RRF y MCP (/api/mcp)
│       │   ├── projects/           # Proyectos, miembros/roles, onboarding, analizadores y PROJECT_MAP
│       │   ├── rules/              # Guías, reglas obligatorias, skills y plantillas de módulo
│       │   ├── system/             # Salud, ajustes, notificaciones, emparejamiento, backups y autostart
│       │   └── tasks/              # Tareas, subtareas, planes, QA estándar y papelera
│       └── enterprise/             # ── Frontera Comercial (excluida de Community) ──
│           ├── LICENSE             # Licencia propietaria Enterprise
│           ├── auth/               # SSO/OIDC config, JWT HS256 y EnterpriseWorkspaceContextProvider
│           ├── licensing/          # Estado de edición y esqueleto de licenciamiento (/api/enterprise/status)
│           ├── federation/         # Gate de evaluación AGE/pgvector y consultas acotadas de solo lectura
│           └── analytics/          # Retención por workspace y exportación/importación multi-tenant sin secretos
└── frontend/
    ├── tests/                      # node --test + cobertura i18n EN + límite de bundle < 500 KB
    └── src/
        ├── app/                    # Shell principal (App.jsx) y estilos globales
        ├── core/                   # api, edition (<EnterpriseOnly>), i18n (ES/EN), live (SSE), settings
        ├── features/               # ── Vistas y componentes Community por dominio ──
        │   ├── memory-graph/       # EnterpriseMemoryGraph (react-force-graph-2d + d3-force) y ContextPreviewModal
        │   └── ...                 # actions, agents, artifacts, dashboard, integrations, kanban, projects, rules-skills, settings, task-chat
        ├── pages/                  # Rutas con carga diferida (React.lazy)
        ├── shared/                 # Componentes base, modales, notificaciones y utilidades
        └── enterprise/             # ── Frontera Comercial Frontend (oculta en Community) ──
```

```text
Regla de dependencia estricta:
backend/app/enterprise/  ──▶  backend/app/modules/  ──▶  backend/app/core/  ──▶  backend/app/db/
         ▲
         ✖  PROHIBIDO: ningún módulo Community puede importar código Enterprise
```

---

## Seguridad y Gestión de Secretos

- **Aislamiento en Community:** `LocalOnlyMiddleware` restringe el tráfico a `localhost`/`127.0.0.1`/`[::1]` y exige `X-Orchestrator-Client` más token Bearer (o cookie `HttpOnly` de navegador emparejado) en toda escritura.
- **Secretos fuera de la base de datos:** Los tokens de integraciones y credenciales de API Managers se guardan en el almacén del sistema operativo (Keychain en macOS, Secret Service en Linux, Administrador de Credenciales en Windows) vía `keyring`, o como respaldo en `$ORCH_ROOT/config.json` con permisos `0600` (`ORCH_SECRETS=file`). Nunca se almacenan secretos en PostgreSQL ni se incluyen en exportaciones.

---

## Licenciamiento Dual

Este repositorio **ya no se distribuye bajo licencia open-source permisiva/copyleft anterior (MIT / GPLv3)** y opera bajo un esquema de **Licenciamiento Dual**:

1. **Community Edition — Gratuita para uso individual y no comercial:**
   Licenciada bajo **[PolyForm Noncommercial License 1.0.0](LICENSE)**. Permite usar, estudiar, modificar y distribuir el núcleo Community (`backend/app/modules/`, `frontend/src/features/`, `bin/`, `defaults/`) estrictamente para fines personales y no comerciales (o entidades no comerciales permitidas por PolyForm 1.0.0).
2. **Enterprise Edition — Licencia Comercial para empresas, equipos y uso comercial:**
   Todo uso corporativo, comercial o multi-usuario, el despliegue centralizado en servidores/VPC y cualquier uso de `ORCH_EDITION=enterprise` o de los paquetes [`backend/app/enterprise/`](backend/app/enterprise/LICENSE) y `frontend/src/enterprise/` requieren una **Licencia Comercial Vigente** conforme a **[LICENSE-COMMERCIAL.md](LICENSE-COMMERCIAL.md)**.
3. **Avisos de terceros:**
   Las habilidades y librerías de terceros incluidas mantienen sus licencias originales; consulta [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

### Solicitar una Licencia Enterprise

Para licencias comerciales, evaluaciones de equipo o acuerdos a medida:
- Consulta la guía técnica en [docs/ENTERPRISE.md](docs/ENTERPRISE.md) y los términos en [LICENSE-COMMERCIAL.md](LICENSE-COMMERCIAL.md).
- Abre una consulta con la etiqueta `licensing` en el repositorio oficial ([Spec2Ship-Project-Assistant](https://github.com/oniereduardo/Spec2Ship-Project-Assistant)) o contacta directamente al titular de los derechos de autor indicado en [LICENSE-COMMERCIAL.md](LICENSE-COMMERCIAL.md).
