# Guía de inicio · Spec2Ship Project Assistant

> [Read this guide in English](getting-started.en.md)

Esta guía te lleva desde cero hasta tener tus proyectos registrados, tus agentes conectados y tu primera tarea aprobada desde el panel web.

---

## 1. Requisitos

- **Git**
- **Python 3.11 o superior** (en Debian/Ubuntu: `sudo apt install python3-venv`)
- **Node.js 18 o superior** (incluye `npm`)
- **Opcional:** Google Chrome, Chromium o Microsoft Edge (para exportar documentos a PDF)

---

## 2. Instalación

### macOS y Linux

```bash
curl -fsSL https://raw.githubusercontent.com/oniereduardo/Spec2Ship-Project-Assistant/main/install.sh | bash
```

### Windows (PowerShell 5.1+)

```powershell
irm https://raw.githubusercontent.com/oniereduardo/Spec2Ship-Project-Assistant/main/install.ps1 | iex
```

Si algo falla, el instalador muestra un enlace para informar del error y otro a la [instalación manual paso a paso](windows-install.md#instalación-manual), que también puedes elegir desde el principio.

### Qué instala y dónde

| Carpeta | Contenido |
| :--- | :--- |
| `~/.ai-orchestrator/app` | Código del programa (repositorio git, entorno Python y panel compilado). |
| `~/.ai-orchestrator/` | **Tus datos:** `config.json`, base de datos SQLite, proyectos, artefactos, reglas propias, habilidades, conectores MCP y copias de seguridad. |

El instalador añade `orch` a tu `PATH`, arranca el backend local en `http://127.0.0.1:8000` (solo accesible desde tu equipo) y abre el panel web con el asistente de primer uso.

> **Opciones útiles:** `ORCH_ROOT=/otra/ruta`, `ORCH_PORT=8080`, `--branch dev`, `--no-start`, `--no-path`.

---

## 3. Primer uso con el asistente

Al abrir `http://127.0.0.1:8000` por primera vez verás un asistente guiado de 6 pasos (puedes cambiar entre **Español** e **English** en el primer paso o desde el selector `ES | EN` de la cabecera):

1. **Idioma y carpeta de proyectos:** elige el idioma y señala la carpeta donde guardas tus repositorios (p. ej. `~/Projects` o `~/workspace`).
2. **Registrar proyectos:** el asistente escanea la carpeta, detecta el stack y el analizador adecuado (Flutter, Spring Boot, JS/TS, Python, Go, Rust, .NET, Laravel, Django, etc.) y asigna un color a cada proyecto.
   - Tras registrar, Spec2Ship construye la **Red de casos de uso** con los módulos y dependencias de tu código.
   - Si tu lenguaje no está incluido, puedes crear un analizador declarativo en **Ajustes › Analizadores** sin programar.
3. **Añadir agentes:** selecciona las herramientas que usas (**Claude Code**, **Antigravity**, **OpenCode**, Cursor, Codex, Gemini CLI o un agente personalizado).
   - **Entrega automática** (Claude Code, Antigravity y OpenCode): instala un hook/plugin en la configuración del agente para que reciba tus mensajes y aprobaciones del panel al inicio de cada turno. Antes de tocar ningún archivo verás una vista previa con el diff y se guardará una copia `.orch-bak`.
   - **Indicaciones de Spec2Ship:** añade un bloque delimitado en el archivo global de instrucciones del agente (`~/.claude/CLAUDE.md`, `~/.gemini/GEMINI.md` o `~/.config/opencode/AGENTS.md`) para que sepa dónde están las reglas y cómo reportar con `orch`. Nunca sobrescribe tus instrucciones existentes.
4. **Integraciones (opcional):** conecta GitLab, GitHub o Basecamp. Las claves se guardan en el llavero del sistema (macOS Keychain, Secret Service en Linux o Administrador de credenciales en Windows).
5. **Reglas de partida:** aplica un paquete base (Neutro, Flutter, Web o Python) sin sobrescribir archivos existentes.
6. **Resumen y arranque automático (opcional):** activa si deseas que el backend arranque al iniciar sesión.

---

## 4. Conectar integraciones

Puedes configurar o probar integraciones en cualquier momento desde **Ajustes › Integraciones**:

- **GitLab:** dirección de tu instancia (p. ej. `https://gitlab.com`) y un *Personal Access Token* con permiso `read_api`. Habilita la vista de ramas remotas, merge requests abiertas y pipelines en **Repositorio**. Si al token le falta un permiso, la prueba lo dice y enlaza a la página para crear uno correcto. Si tu empresa usa un proxy que inspecciona HTTPS y su certificado no está instalado en el equipo, «Probar ruta» te deja confiar en él para esa conexión (ver `docs/git-egress.md`).
- **GitHub:** dirección de la API (`https://api.github.com`) y un *Personal Access Token* de solo lectura (`repo` / `actions:read`). Muestra pull requests abiertas y ejecuciones de GitHub Actions en **Repositorio**.
- **Basecamp:** credenciales OAuth (`client_id`, `client_secret`, `refresh_token`) e ID de cuenta. Permite publicar reportes mensuales como tareas en un sprint desde **Artefactos** (siempre con vista previa y confirmación explícita).

**Proyectos en distintos servidores o cuentas.** Con «+ Otra conexión de GitLab/GitHub» añades tantas conexiones como necesites, cada una con su nombre, dirección y clave (p. ej. `gitlab.com` y el GitLab de tu empresa, o dos cuentas de GitHub). Cada proyecto usa automáticamente la conexión cuyo servidor coincide con su remoto. Si hace falta otra (dos cuentas en el mismo servidor, un alias SSH…), elígela en **Repositorio › Conexión**. Cada clave solo se envía al servidor de su conexión.

---

## 5. Flujo de trabajo con tareas y aprobación de planes

El flujo recomendado para coordinar agentes y mantener control sobre los cambios es:

1. **Crear una tarea** desde **Tablero de tareas** (o desde la terminal con `orch task new "Añadir paginación" --priority high --agent "Claude Code"`).
2. **Plan técnico:** el agente registra su propuesta con:
   ```bash
   orch plan <código> -f plan.md
   ```
   La tarea queda en espera de revisión (`pending_review`) y aparece en **Requiere tu atención** en el Dashboard.
3. **Revisar y aprobar desde el panel:** abre la tarea en el tablero, lee el plan técnico en el panel lateral y elige:
   - **Aprobar plan:** la tarea pasa a **Implementación** y el agente recibe un mensaje `Plan aprobado` en su buzón (automáticamente si tiene entrega automática activa).
   - **Pedir cambios:** escribe tus observaciones; la tarea vuelve a planificación y el agente recibe tus comentarios.
4. **Implementación, tests y relevos:**
   - El agente reporta avances (`orch log`), resultados de pruebas (`orch test`) y, si pasa el testigo a otro agente, un relevo (`orch handoff`).
   - Puedes conversar directamente con cualquier agente desde **Agentes** o desde la pestaña **Conversación** de cada tarea.
5. **Artefactos:** los planes, reportes de QA, mapas del proyecto o documentos que guarde el agente (`orch artifact save`) aparecen en **Artefactos**, listos para previsualizar y exportar a **PDF**, **Word (DOCX)** o **Markdown**.

---

## 6. Comandos diarios

| Comando | Qué hace |
| :--- | :--- |
| `orch open [carpeta]` | Arranca el backend si está detenido y abre el panel web (en el proyecto de la carpeta actual). |
| `orch status` | Muestra las tareas activas y si tienes mensajes pendientes. |
| `orch tasks` | Lista las tareas del proyecto actual (`--all` para todos). |
| `orch inbox` | Lee los mensajes pendientes para el agente activo (`ORCH_AGENT`). |
| `orch version` | Muestra la versión instalada y la del backend en ejecución. |
| `orch update` | Descarga la última versión, actualiza dependencias, recompila el panel y reinicia. |
| `~/.ai-orchestrator/start.sh` / `stop.sh` | Arranca o detiene el backend en macOS y Linux (`start.ps1` / `stop.ps1` en Windows). |
| `orch-test` | Ejecuta las pruebas automáticas (backend + frontend) sobre una copia temporal sin tocar tus datos. |

---

## 7. Copias de seguridad y papelera

- **Papelera (**Ajustes › Papelera**):** las tareas y artefactos eliminados se conservan 30 días y pueden restaurarse con un clic.
- **Copias de seguridad (**Ajustes › Copias de seguridad**):** se realiza una copia automática al día en `~/.ai-orchestrator/backups` y se conservan las 14 últimas.

---

## 8. Solución de problemas

- **`orch: command not found`:** abre una terminal nueva para cargar el `PATH` (o ejecuta `~/.ai-orchestrator/bin/orch`).
- **El puerto 8000 ya está ocupado:** fija `"port": 8080` en `~/.ai-orchestrator/config.json` (o instala con `ORCH_PORT=8080`) y reinicia con `stop.sh && start.sh`.
- **No se puede exportar a PDF:** comprueba en **Ajustes › Sistema** que Chrome, Chromium o Edge esté instalado y detectado.
- **El agente no recibe mensajes solos:** revisa el estado del hook en **Ajustes › Sistema** y usa **Instalar** o **Reparar** (o lee el buzón manualmente con `orch inbox`).
