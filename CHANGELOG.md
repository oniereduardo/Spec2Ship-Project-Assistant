# Changelog

Todos los cambios relevantes de **Spec2Ship Project Assistant** se documentan en este archivo.
El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y el versionado usa [Semantic Versioning](https://semver.org/).

## [Sin publicar]

## [0.3.1] - 2026-12-20

### Añadido
- **Salida de red por conexión de GitLab/GitHub (`S2S-126`):**
  - Cada conexión elige por dónde sale hacia su servidor: **Sistema** (como hasta ahora), **Red concreta** (Wi-Fi, Ethernet o VPN) o **Proxy** (sin autenticación, Basic, Digest o NTLM, y opcionalmente «llegar al proxy por la red…»). Dos conexiones pueden usar rutas distintas a la vez, aunque apunten al mismo servidor.
  - La ruta vale para la prueba de conexión, las consultas de MR/PR, pipelines e issues, la publicación y el `git fetch` HTTPS y SSH. Con varios remotos, cada uno sale por la ruta de su conexión.
  - Falla cerrada: si la red no está (VPN desconectada) o el proxy rechaza el acceso, el error nombra la conexión y la ruta, y nunca se usa otra salida.
  - «Probar ruta» muestra la red, la IP local, la latencia, el proxy y la llamada a la API. Si hay una VPN activa y la ruta sale por otra red, el panel avisa.
  - La contraseña del proxy va al llavero del sistema y nunca sale en la API, los registros ni la línea de comandos. Funciona sin permisos de administrador en macOS, Linux y Windows. Detalles en `docs/git-egress.md`.
  - El proxy también puede pedir **NTLM** (`S2S-127`), como los de empresa con Active Directory. El usuario se escribe como `DOMINIO\usuario` o `usuario@dominio` y se usa solo NTLMv2. Si el proxy pide otro método, el error dice cuáles ofrece.
  - Si la ruta funciona pero falla la API, el mensaje dice el motivo:
    - el servidor no completó el saludo TLS;
    - no respondió a tiempo;
    - el certificado no se acepta;
    - la conexión se cortó;
    - el nombre no se resuelve.
  - El campo de la contraseña del proxy tiene un botón para verla mientras la escribes.
- **«Red concreta» con una VPN de túnel completo (`S2S-134`):**
  - El nombre del servidor se pregunta al DNS de la red elegida, por esa red: un GitLab que solo conoce el DNS de la oficina funciona aunque la VPN haya puesto el suyo. Si ese DNS no lo conoce, el error lo dice con el nombre y el DNS consultado, y nunca se usa otro DNS.
  - En macOS, si la VPN se lleva todo el tráfico, «Probar ruta» lo explica y ofrece «Permitir salir por en0 aunque haya VPN». Con la contraseña de administrador, una sola vez, un servicio de sistema mantiene una ruta que solo usan las conexiones de Spec2Ship por esa red. La VPN y el resto de programas siguen igual.
  - El servicio rehace la ruta al cambiar de red o reconectar la VPN, y se desinstala solo cuando ya no hace falta. Detalles en `docs/git-egress.md`.
  - Si la VPN bloquea el DNS fuera de su túnel (OpenVPN en Windows, `block-outside-dns`), «Probar ruta» lo dice en lugar de «el DNS no responde». La conexión puede fijar la **IP del servidor**: va a esa IP por la red elegida sin preguntar el nombre, y el certificado se sigue comprobando con el nombre (`S2S-135`).
- **Certificados de confianza y permisos del token en las conexiones GitLab/GitHub (`S2S-128`):**
  - Spec2Ship confía en los certificados del sistema (llavero de macOS, almacén de Windows, OpenSSL en Linux): con el raíz del proxy de la empresa instalado en el equipo, la API y el `git fetch` funcionan sin hacer nada más.
  - Si el certificado no se acepta, «Probar ruta» lo muestra (emisor, sujeto, validez y huella SHA-256) con «Confiar en este certificado», «Importar certificado raíz (.pem/.cer)» y «Dejar de confiar». La confianza es de una sola conexión, solo se da desde un navegador emparejado y nunca desactiva la verificación del certificado ni del nombre del servidor.
  - Si el servidor cambia de certificado, vuelve a fallar con el nuevo a la vista.
  - El aviso de permisos dice qué le falta al token (`read_api` en GitLab, `repo` en GitHub) aunque la prueba pase, y enlaza a la página para crear uno con los permisos marcados. Detalles en `docs/git-egress.md`.
- **Preparar el acceso a PostgreSQL desde el panel en macOS y Linux (`S2S-120`):**
  - En Ajustes › Sistema › Base de datos, «Preparar el acceso» crea tu usuario de PostgreSQL con una contraseña nueva y la base `spec2ship`, guarda la contraseña en `~/.pgpass` y reinicia Spec2Ship, que copia tus datos de SQLite.
  - Pide permiso con el diálogo del sistema: la contraseña de administrador en macOS (no hace falta con PostgreSQL de Homebrew) y polkit (`pkexec`) en Linux. Sin escritorio, el panel muestra el comando para la terminal.
  - La contraseña nunca va en la línea de comandos de ningún proceso.
- **Proyectos lógicos y nuevo OnboardingWizard (`#1180`, `#1181`, `#1182`):**
  - Modelo, migraciones SQLite/PostgreSQL, metodologías por proyecto lógico, endpoints y representación en el grafo.
  - Pestaña *Ajustes › Configurar Proyectos* con autoconfiguración y estado por proyecto, más un `OnboardingWizard` modular de 8 pasos con detección real de 20 agentes, importación de reglas/skills y servidores MCP (incluyendo Codex TOML) y creación manual de guías.
- **Memoria, artefactos y grafo en vivo (`S2S-104`, `S2S-089`):**
  - Lecciones persistidas al cerrar tareas, búsqueda híbrida y acceso vía MCP y CLI (`orch docs`, `orch skills`, `orch artifact show`) a artefactos, guías y skills.
  - Iluminación de arista principal → objetivo y pulso en nodos ante llamadas HTTP de agentes.
- **Orquestación de autoejecución multi-agente y adaptadores CLI (`#1177`):**
  - Cola FIFO, revisión cruzada, barrera de commit y bloqueos de archivos entre agentes.
  - Ejecutor CLI sin interfaz configurable por proyecto en *Ajustes › Configurar agentes*: soporte para Antigravity CLI (`agy -p` priorizando el CLI real sobre el shim Electron del IDE), OpenCode (`opencode run --format json` heredando el modelo activo de la TUI), Kilo CLI (`kilo run --auto`), puente PTY + herramientas MCP (`check_inbox`, `reply_inbox`) para Freebuff CLI y agentes TUI.
  - Formulario de añadir/editar agentes alineado con los 20 perfiles reales del backend (modos **Automático Hook/Plugin**, **MCP / CLI**, **Manual** y **Sin buzón**, y estado del binario CLI detectado).
- **Chat interactivo con agentes (`S2S-103`, `#1177`):**
  - Conversión de orientaciones del chat en tareas desde el panel y asignación automática de mensajes a «cualquier agente».
  - Respuesta automática desde el chat con animación tipo WhatsApp persistente al cerrar/reabrir la ventana, estado real **En línea** / **Pensando** en tarjetas y cabecera del chat, respuestas limpias sin trazas de terminal ni duplicados y marcado de lectura en 1 s (incluidos mensajes largos).

### Corregido
- **Chat y paneles laterales (`#1177`):**
  - Eliminado el *tile blanking* en macOS al hacer scroll rápido en el panel del chat retirando el `backdrop-filter` redundante sobre `.liquid-glass.panel-overlay`.
  - Corregido el cuelgue de `opencode run` eliminando `api.session.synthetic(...)` del plugin `orch-inbox.js` de OpenCode 2.x.
  - Normalización y fusión de alias cortos (ej. `Kilo` → `Kilo CLI`) en `touch()` y `list_agents()` para evitar tarjetas duplicadas.
- **Compatibilidad Windows, macOS y CI (`#1177`, `S2S-114`):**
  - Imports opcionales de `fcntl`/`termios` en `runner.py`, rutas POSIX en `docs_router.py`, expansión segura `${ARGS[@]+"${ARGS[@]}"}` en `uninstall.sh` (Bash 3.2 en macOS), filtro de proyectos lógicos sin `path` en `bin/orch`, traducciones `errors_i18n.py` completas y aislamiento de `agent_runner_permissions` en tests.
- **Windows: Spec2Ship no arrancaba tras el asistente de bienvenida si un proyecto tenía «·», tildes o ñ (`S2S-133`).** El asistente guardaba `project.json` con la codificación del sistema (cp1252) y el siguiente arranque fallaba al leerlo como UTF-8 («Application startup failed»). Ahora se guarda en UTF-8; los que ya estaban en cp1252 se leen y se reescriben en UTF-8 al arrancar, y un `project.json` ilegible ya no impide arrancar (se omite con un aviso en el log). Una prueba comprueba que ninguna lectura o escritura de texto del backend deja la codificación al sistema.
- **Restablecer el acceso a PostgreSQL pide confirmación en el panel (`S2S-117`).** En Windows, «Restablecer la contraseña» cambiaba la contraseña de «postgres» y pasaba los datos a PostgreSQL sin dar opción de cancelar: la única pregunta era el aviso de UAC, y Windows no lo muestra cuando Spec2Ship se ejecuta como administrador. Ahora el panel explica qué va a pasar (contraseña nueva, reinicio y copia de proyectos y tareas; SQLite se conserva) y espera a que lo aceptes; si Spec2Ship es administrador, avisa de que el sistema no volverá a preguntar. Lo mismo para «Preparar el acceso» en macOS y Linux. El backend no hace nada sin esa confirmación.
- **Salida por red concreta o proxy: la API de GitLab/GitHub ya no se corta (`S2S-126`).** Por la pasarela local, las peticiones HTTPS llevaban la cabecera `Host` de la pasarela (`127.0.0.1:<puerto>`) en lugar de la del servidor. Un servidor que cierra las peticiones a hosts desconocidos (nginx con `444`) cortaba la conexión sin responder: «el servidor o el proxy cortaron la conexión», en cualquier red y con cualquier proxy.
- **«Probar ruta» dice qué respondió el proxy cuando no abre la conexión (`S2S-126`).** Antes solo decía «el proxy no abrió la conexión con el servidor». Ahora indica el código del proxy y, si es Squid, su motivo, con qué hacer: destino no permitido (403, `ERR_ACCESS_DENIED`), nombre que el proxy no resuelve (`ERR_DNS_FAIL`) o servidor que no alcanza (502/503/504, `ERR_CONNECT_FAIL`), que suele ser un servidor que solo existe en otra red.
- **Windows: los scripts ya no dejan variables en la consola (`S2S-132`).** `start.ps1`, `stop.ps1`, `uninstall.ps1` y `orch-update.ps1` corren en la consola del usuario y dejaban en ella `ORCH_ROOT`, `ORCH_PORT`, `ORCH_DATABASE_URL` y la carpeta de PostgreSQL en el `PATH`. Una `ORCH_DATABASE_URL` vieja hacía que el siguiente arranque en esa consola se saltara la detección de la base de datos. Ahora cada script devuelve la consola a como estaba al terminar, también si sale con un error; el backend sigue heredando lo que necesita.
- **Puerto de PostgreSQL en Windows (`S2S-132`):** `start.ps1` y `stop.ps1` ya no dejan `ORCH_PG_PORT` fijada en la consola, que mandaba sobre `config.json` aunque este cambiara (Spec2Ship buscaba PostgreSQL en el 5432 estando en el 5433). Si se instaló con el PostgreSQL 16 parado, al arrancar se detecta el puerto del PostgreSQL 16 o posterior en marcha y se guarda. La comprobación de respaldo de `start.ps1` y su mensaje usan el puerto de `config.json`.
- **Selector de proyecto con la barra lateral contraída (`S2S-131`):** ya no expande la barra; la lista de proyectos se abre como menú flotante a su derecha y se cierra al elegir, al pulsar fuera o con Escape.
- **Tirador de la barra lateral (`S2S-130`):** al contraer o expandir el menú, el botón del borde se desplaza a la vez que la barra; antes saltaba de golpe a su sitio porque otra regla de estilos le quitaba la animación. Con la ventana a 820 px o menos, donde no hay tirador, vuelve a estar el botón «Contraer menú» en el pie.
- **Emparejar el navegador en Windows (`S2S-129`):** la ventana con el código no aparecía, porque PowerShell fallaba en silencio, y el panel pedía un código que nunca llegó. Ahora la abre el propio Spec2Ship, encima del navegador y con los acentos bien, y si Windows no puede mostrarla el panel lo dice. Sin emparejar, la tarjeta de la base de datos no dejaba poner la contraseña.
- **Paso de SQLite a PostgreSQL (`S2S-117`):** si la copia de los datos falla con un error de PostgreSQL (por ejemplo, una base de solo lectura), el panel dice «falló la copia de los datos de SQLite a PostgreSQL» con el error real; antes decía «no se pudo comprobar PostgreSQL».
- **`uninstall.ps1` no podía borrar la carpeta de datos (`S2S-114`):** parar el backend no bastaba. Seguían usando la carpeta el Python base que lanza el `python.exe` del venv (p. ej. el MCP de Spec2Ship abierto por un agente), procesos con una DLL o un `.pyd` cargado de ella y programas con archivos abiertos.
  - Antes de quitar nada, el desinstalador busca quién usa la carpeta: por ruta, por módulos cargados y con el Restart Manager de Windows para los archivos abiertos.
  - Cierra lo que es de Spec2Ship (Python, Node, git) y nombra el resto con su PID y su ventana. Con `-Yes` sale sin tocar nada; sin `-Yes` espera a que lo cierres.
  - Si aun así queda la carpeta, por ejemplo porque una terminal o un editor está abierto dentro, lo explica y lista los archivos que quedan.
  - El CI lo prueba con un programa ajeno que tiene un archivo abierto y con un Python que tiene una DLL cargada de la carpeta.
- **«Preparar el acceso» a PostgreSQL en macOS (`S2S-120`):** solo se da por PostgreSQL de Homebrew (sin pedir contraseña de administrador) el del puerto que usa Spec2Ship. Con Homebrew en el 5432 y Spec2Ship en otro PostgreSQL de sistema, ahora sí aparece el diálogo de administrador; antes fallaba.
- **Acceso temporal de administración a PostgreSQL (`S2S-120`):** al preparar el acceso con permisos de administrador, el `pg_hba.conf` que se abre temporalmente es el del PostgreSQL del puerto de Spec2Ship. Antes era el del primer PostgreSQL en marcha, que con Homebrew en el 5432 podía ser otro.
- **Tarjeta de la base de datos (`S2S-120`):** cuando Spec2Ship ya está en PostgreSQL, el panel deja de mostrar el error de un intento anterior. Antes, tras ejecutar a mano el comando que el panel indicó (Linux sin escritorio) y reiniciar, la tarjeta seguía en rojo pidiendo ese comando.
- **Instalador de macOS y Linux (`S2S-119`):**
  - En Fedora y Arch sin systemd (contenedores, WSL), el PostgreSQL del sistema se inicializa con `initdb` y se arranca con `pg_ctl`; antes quedaba parado. En Fedora, los paquetes `postgresql16-server` solo se usan si se añadió el repositorio de postgresql.org. El CI lo prueba en contenedores `fedora` y `archlinux`.
  - Igual que en Windows, pregunta primero por todo lo que falta y después lo instala con una barra de progreso: porcentaje, tiempo y lo que suele tardar.
  - Sin terminal (CI, registro) muestra un aviso cada 30 s. Las dependencias del backend y del panel también muestran progreso; antes pasaban minutos sin que se viera nada.
  - Cada paso guarda su registro en `logs/install-<paso>.log`.
  - `sudo` pide la contraseña una sola vez, al principio.
  - Con `curl … | bash` ahora sí pregunta: lee las respuestas desde la terminal. Antes nunca ofrecía instalar lo que faltaba.
  - Deja PostgreSQL listo para Spec2Ship: arranca el servicio (en Fedora y Arch también inicializa el clúster), crea en Linux tu usuario con una contraseña generada en `~/.pgpass`, permite su acceso por contraseña en `pg_hba.conf` cuando hace falta (Fedora usa `ident`) y crea la base `spec2ship`. Antes quedaba instalado pero inaccesible y Spec2Ship se quedaba en SQLite.
  - Nuevo `install.sh --configure-postgres` para repararlo sin reinstalar, y `ORCH_ASSUME_YES=1` para instalaciones desatendidas.
- **PostgreSQL 16 junto a otro PostgreSQL en el puerto 5432 (`S2S-123`):**
  - En un Windows con PostgreSQL 14 en el 5432, la instalación de PostgreSQL 16 fallaba con «el puerto ya está ocupado» y Spec2Ship se quedaba en SQLite.
  - Ahora el instalador dice qué ocupa el 5432 e instala PostgreSQL 16 en el primer puerto libre entre 5433 y 5440, sin tocar el otro PostgreSQL ni sus credenciales. En Debian/Ubuntu usa el puerto del clúster nuevo (`pg_lsclusters`), y en Homebrew mueve `postgresql@16` a un puerto libre.
  - Si PostgreSQL 16 ya estaba instalado en otro puerto, lo detecta.
  - El puerto se guarda en `config.json` (`pg_port`, o la variable `ORCH_PG_PORT`). Lo usan el arranque, el paso automático de SQLite a PostgreSQL, `pgpass`, la tarjeta *Base de datos* (que lo muestra), el restablecimiento del acceso y la desinstalación. Sin puerto guardado todo sigue en el 5432.
  - Con un `psql` antiguo en el PATH, el instalador de Windows usa las herramientas del PostgreSQL 16, y ya no ve como «desactualizado» al 16 recién instalado.
- **Git mínimo 2.29 (`S2S-122`):**
  - El repositorio de Spec2Ship usa SHA-256, y un Git anterior a 2.29 no lo entiende: con Git 2.22, `git clone` fallaba con «protocol error: unexpected '…' HEAD». Los instaladores lo daban por bueno porque pedían Git 2.0.
  - Los instaladores de Windows, macOS y Linux piden ahora Git 2.29 o superior y ofrecen actualizarlo antes de descargar el código. En Windows usan `winget upgrade` (o instalan la versión actual si ese Git no lo instaló winget). Si el PATH usa antes un Git antiguo, dicen cuál es y cómo quitarlo.
  - `orch update` y la actualización desde el panel avisan de un Git antiguo en lugar de fallar al descargar.
  - El CI comprueba con Git real que el mínimo clona, trae los tags, se ancla a uno y hace `pull`, y que la 2.28 no lo consigue.
- **PostgreSQL 16 y Git 2.29 en cualquier Linux habitual (`S2S-125`):**
  - En Ubuntu 22.04 (PostgreSQL 14), Debian 12 (15) y RHEL, Rocky y AlmaLinux 9 (13), el instalador instalaba esa versión, avisaba de que no era la 16 y Spec2Ship se quedaba en SQLite.
  - Ahora añade el repositorio oficial de postgresql.org e instala PostgreSQL 16 junto al que ya hubiera. El antiguo no se toca. Antes de instalar dice qué repositorio va a añadir, y solo lo añade si aceptas.
  - En Ubuntu 20.04, Git 2.25 no podía descargar Spec2Ship. Ahora se actualiza desde el PPA oficial `git-core`.
  - Si postgresql.org ya no publica para tu versión del sistema, avisa y no deja una fuente rota en apt.
  - El repositorio se añade siempre con su clave (`signed-by`). Ya no se usa el script de `postgresql-common`: el de Ubuntu 22.04 necesitaba `gnupg` y, si faltaba, dejaba una fuente sin clave que hacía fallar todos los `apt-get update`. Si `apt-get update` falla con la fuente nueva, se quita.
  - Si al instalar PostgreSQL 16 junto a otro no se crea su clúster, el instalador lo crea. Antes Spec2Ship acababa en el PostgreSQL antiguo del puerto 5432.
  - Con `systemctl` instalado pero sin systemd en marcha (contenedores, WSL), PostgreSQL arranca con su script de inicio. Antes la preparación se cortaba ahí.
  - El instalador usa el `psql` del PostgreSQL 16 aunque el del `PATH` sea más antiguo.
  - Con dos PostgreSQL en el mismo equipo, el usuario y la base `spec2ship` se crean en el de Spec2Ship. Antes podían acabar en el que ocupaba el 5432.
  - En macOS y Linux la pregunta de PostgreSQL viene marcada en «Sí», como en Windows.
  - El CI lo comprueba en contenedores limpios de Debian 12, Ubuntu 22.04 (con un PostgreSQL 14 en el 5432), AlmaLinux 9 y Ubuntu 20.04.
- **Una `PGPASSWORD` antigua ya no deja a Spec2Ship en SQLite (`S2S-124`):**
  - PostgreSQL usa antes la variable de entorno `PGPASSWORD` que la contraseña guardada en `pgpass`. Si el equipo tenía una `PGPASSWORD` de sistema con otra contraseña, Spec2Ship se quedaba en SQLite con «PostgreSQL rechaza la contraseña», y guardarla desde el panel no lo arreglaba.
  - Ahora, si PostgreSQL rechaza esa variable pero acepta la contraseña guardada, Spec2Ship la ignora y avisa en la tarjeta *Base de datos*. No borra ni cambia la variable: puede usarla otro programa.
  - El instalador de Windows avisa si encuentra una `PGPASSWORD` de sistema distinta.

## [0.3.0] - 2026-12-08

### Añadido
- **Paso automático de SQLite a PostgreSQL (`S2S-117`):**
  - Al arrancar, también al terminar una actualización desde el panel, Spec2Ship crea la base `spec2ship` si PostgreSQL responde con las credenciales guardadas. Si PostgreSQL está vacío y SQLite tiene datos, los copia, conserva SQLite intacto y lo avisa en el panel.
  - Si la copia falla o falta la contraseña, sigue con SQLite y explica el motivo. Si PostgreSQL ya tiene proyectos, no copia nada.
  - Nueva tarjeta **Ajustes › Sistema › Base de datos**: muestra la base en uso y permite escribir la contraseña de `postgres` y pasar a PostgreSQL sin ejecutar scripts. En Windows permite también restablecerla: solo hay que aceptar el aviso de UAC (nuevo `install-windows.ps1 -ConfigurePostgres -ResetPassword`, sin preguntas).
  - Antes, `start.sh` y `start.ps1` pasaban a PostgreSQL en cuanto existía la base, aunque estuviera vacía, y el panel arrancaba sin proyectos.
- **Asignación automática y trabajo en paralelo entre agentes (`S2S-108`):**
  - Las tareas llevan **rol requerido** (`required_role`, del catálogo de Agentes) y se asignan solas al crearlas o planificarlas: agente **activo** con ese rol y menos carga; si los del rol están inactivos, el activo disponible; si no hay activos, el inactivo con el rol. Nunca a un agente deshabilitado. Ajuste «Asignar tareas automáticamente» y aviso en el buzón del agente.
  - **Reservas de archivos:** una tarea en implementación reserva los archivos de su plan, sus commits y sus relevos. `orch files check|claim|locks`, aviso en `orch claim` y hook `pre-commit` opcional (un solo interruptor en Ajustes para todos los proyectos, también los que se registren después) que impide a un agente commitear archivos reservados por otro.
  - **Agentes deshabilitados:** sus tareas sin terminar pasan al agente disponible con relevo registrado (también al arrancar).
  - `orch next` desempata por dependencias (primero la que desbloquea a la otra) y por tarea en curso, y explica el motivo.
  - Nueva regla `core-rules/06-multi-agent-coordination-standard.md`; la regla 05 y la skill `task-classification` incluyen el rol requerido.
- **Complejidad de tarea y plan obligatorio (`S2S-107`):**
  - Campo `complexity` (`low` ≤ 2 h · `medium` 2–6 h · `high` 6–16 h · `critical` 16–40 h) en tareas, panel (selector, distintivo, filtro) y `orch` (`task new|set|plan --complexity`). Las bases existentes reciben la columna al arrancar, sin cambiar la necesidad de aprobación de las tareas abiertas. Horas fuera de rango: se aceptan con aviso y log.
  - La **aprobación del plan** depende ahora de la complejidad (Ajustes: alta y crítica por defecto), no de la prioridad. La **prioridad** decide el orden: `orch next` / `GET /api/tasks/next` y `orch tasks --order priority` (a igual prioridad, mayor complejidad primero).
  - Las tareas que crea un agente llegan con plan, complejidad y prioridad (si falta algo, 422) y ninguna tarea se empieza sin plan (`claim` y paso a `in_progress` devuelven 409). Las tareas generadas por OpenAPI y API Managers llegan con plan de plantilla y complejidad según el número de endpoints.
  - Nueva regla `core-rules/05-task-classification-standard.md` y skill `task-classification`; las instalaciones existentes reciben solo los archivos nuevos que falten, sin tocar los del usuario.
- **Contexto por tarea con menos tokens (`S2S-088`):**
  - `orch context <TAREA>` y la herramienta MCP `get_task_context`: parten de los módulos que toca la tarea, ordenan por relevancia para su título y descripción, incluyen la memoria de las tareas anteriores en esos módulos (decisiones, relevos, reaperturas, fallos de pruebas y QA, commits) y caben en ~1.500 tokens. Con `since_version` responden solo «sin cambios» si nada cambió. `read_memory_node` lee una tarea entera con `task:<código>`.
  - El contexto mide sus tokens reales y respeta `max_tokens` en toda la respuesta; formato compacto (sin campos vacíos ni metadatos pesados) y reglas obligatorias como referencia con `known_rules` (de ≈7.440 a ≈2.000 tokens en spec2ship).
  - Grafo: módulos Python por subpaquete (`app/modules/*`), aristas `IMPLEMENTS` módulo → contrato y proyectos registrados dentro de otro sin módulos duplicados.
- **Esquema de Licenciamiento Dual y guía empresarial (`S2S-094`):**
  - Reemplazada la licencia anterior en `LICENSE` por **PolyForm Noncommercial License 1.0.0** (aplicable exclusivamente a la **Community Edition** de uso individual no comercial).
  - Creados `LICENSE-COMMERCIAL.md` y `backend/app/enterprise/LICENSE` junto con cabeceras de derechos reservados en `backend/app/enterprise/` y `frontend/src/enterprise/` para regular el uso corporativo, multi-usuario y comercial (**Enterprise Edition**).
  - Creada la guía dedicada `docs/ENTERPRISE.md` detallando despliegue centralizado, modelo de seguridad, roles, metodologías y separación explícita entre cimientos actuales y `[Roadmap / Enterprise]`.
- **Migración a PostgreSQL 16 con SQLAlchemy 2 y Alembic:**
  - Esquema relacional unificado con migraciones Alembic (`backend/app/db/migrations/versions/0001_initial_enterprise_schema.py`), autodetección de PostgreSQL 16 en `start.sh` / `start.ps1`, bases de datos aisladas en `bin/orch-test`, soporte de migración desde SQLite (`app.db.migration`) y guía para Windows/WSL2 (`docs/windows-postgresql-wsl2.md`).
- **Grafo de Memoria Relacional Cross-Project e Identidad Canónica (`canonical_key`):**
  - Resolución canónica cross-project con aristas tipadas (`EXPOSES`, `CONSUMES`, `IMPLEMENTS`, `GOVERNED_BY`, `DEPENDS_ON`), extractores políglotas Tree-sitter + OpenAPI/Swagger, watcher local de Git `HEAD`, búsqueda híbrida RRF y sincronización de reglas y habilidades al grafo con protocolo *Memory-First*.
  - Visualización de Red Neuronal 2D en `EnterpriseMemoryGraph` (`react-force-graph-2d` + `d3-force`) con anillos concéntricos, curvas Bézier, pulsos selectivos en vivo ante eventos SSE `graph.activity`, panel de impacto y modal `ContextBuilder` con recálculo en segundo plano (`S2S-089`–`S2S-092`).
- **`ContextBuilder` relacional y Servidor MCP local (`/api/mcp`):**
  - Construcción de contexto priorizado por profundidad (1–3 saltos) y rol con prioridad garantizada para reglas obligatorias (`mandatory_rules`) y contenido Markdown legible vía `read_memory_node` y `orch graph read` (`S2S-088`).
  - Servidor MCP HTTP/stdio con 9 herramientas (`get_ecosystem_neighbors`, `inspect_contract`, `check_integration_compatibility`, `get_project_context`, `search_memory_graph`, `sync_api_contracts`, `test_api_endpoint`, `plan_missing_api_endpoints`, `read_memory_node`) e instalación automática con cabeceras locales en Antigravity, Claude Code y OpenCode (`S2S-084`–`S2S-086`).
- **Integrador unificado de API Managers y Swaggers (`S2S-087`):**
  - Conexiones configurables por proyecto a Swagger/OpenAPI, WSO2 API Manager, API Gateways y archivos locales con autenticación multi-IdP en llavero, enriquecimiento de contratos en el grafo, pruebas en vivo de endpoints y planificación automática de tareas faltantes.
- **Metodologías y cimientos multi-tenant / por rol (`S2S-078`–`S2S-082`):**
  - Catálogo de metodologías configurables por proyecto (`spec_driven`, `scrum`, `kanban`, `enterprise_hybrid`).
  - Cimientos multi-tenant (`workspace_id`, `users`, `project_members`) con 7 roles (`architect`, `pm`, `backend_dev`, `frontend_dev`, `mobile_dev`, `qa_engineer`, `devops`).
  - Frontera modular `ORCH_EDITION` (`community` por defecto | `enterprise`) con dependencia unidireccional estricta (`backend/app/enterprise/` y `frontend/src/enterprise/`), montaje condicional en `app/main.py`, cimientos de Auth SSO/JWT (`ORCH_JWT_SECRET`), Gate reproducible Apache AGE/`pgvector`, retención por workspace y exportación/importación multi-tenant sin secretos.
- **Modularización universal de Spec2Ship (S2S-025):**
  - **Diseño de artefactos y Configurar integraciones:** separado «Reporte y Basecamp» en dos secciones independientes de Ajustes —**Diseño de artefactos** (idioma, título, acento de color, tipografía, densidad, cabecera/pie con vista previa A4 en vivo aplicada a la exportación PDF) y **Configurar integraciones** (reglas y parámetros agrupados por conector).
  - **Botón genérico «Publicar» y «Redactar tareas» en Artefactos:** «Publicar en Basecamp» pasa a **Publicar** con selector de integraciones configuradas con capacidad de publicación (deshabilitado si no hay ninguna); «Pedir redacción a Claude Code» pasa a **Redactar tareas** con selector del agente destino.
  - **Tiempo estimado por tarea (`estimated_hours`):** eliminado el tope fijo de 160 h; cada tarea/subtarea admite estimación de horas desde UI, API y CLI (`orch task new/sub --hours`, `orch plan --hours`), y el reporte mensual suma las horas reales estimadas.
  - **Perfiles declarativos de agentes y entrega automática ampliada:** contrato extensible (`~/.ai-orchestrator/agents/*.json` + API `/api/agents/profiles`) y adaptadores integrados de hooks e instrucciones para Claude Code, Antigravity, OpenCode, Codex CLI, Gemini CLI, Cursor, Windsurf y GitHub Copilot.
  - **Interfaz común de proveedores e integración real con Jira:** soporte plug-and-play para **Jira** (prueba, consulta JQL, importación como tareas y publicación), **Linear**, **Bitbucket** y **Slack** bajo `/api/integrations/{id}/{test,items,import,publish}`.
  - **Comando `orch uninstall`:** desinstalación limpia (`--dry-run`, `--keep-data`, `--yes`) de hooks, bloques de instrucciones, arranque automático, secretos y carpeta de datos.
  - **Plantillas de módulos multi-lenguaje:** añadidas plantillas integradas para React + Vite, Python + FastAPI, Node.js + Express y Go Clean Package junto a Flutter y Spring Boot.
  - **Limpieza de legado y logos versionados:** eliminada la migración del llavero antiguo de Basecamp y los alias heredados (`notify_macos`, `sync_agents.sh`), y versionados los logos de agentes en `frontend/public/agents/`.
- **Iconos de stack tecnológico en tarjetas de proyecto:** nuevo componente `StackBadges` que muestra cada tecnología del stack de un proyecto junto a su icono correspondiente (Java, Spring Boot, React, Vite, Tailwind, Flutter, Isar, BLE, NFC, Python, FastAPI, etc.) en el Dashboard, Ajustes › General, Red de casos de uso y el Asistente.
- **Logos de integraciones y conectores:** Ajustes › Integraciones, el asistente inicial y MCPs muestran el logo de GitLab, GitHub, Basecamp, Jira, Dart, Google Stitch, Banani, WSO2, OpenAPI y MCP (en `public/integrations/`, reconocidos por proveedor, nombre, etiquetas u origen del contrato). Los logos monocromo se invierten en tema oscuro y, si no hay logo, se mantienen las iniciales.
- **Botón de tema en cristal líquido con amanecer y atardecer:** el botón de cambio de tema es una cápsula de vidrio con brillo índigo lunar (tema oscuro, con destellos de estrellas) o ámbar solar (tema claro). Al pasar el ratón se insinúa el tema contrario y al pulsarlo el sol y la luna se cruzan sobre un horizonte cálido, como un amanecer o un atardecer. Respeta `prefers-reduced-motion`.
- **Indicador «En vivo · SSE» en estilo glass con animación activa y efecto de apagado:** rediseñado el botón de estado en vivo del encabezado (`LivePill`) en cápsula de cristal líquido (tema oscuro y claro) con resplandor esmeralda, barrido de luz, pulso radar en el LED y microbarras de señal animadas; al pulsarlo para pausar ejecuta una secuencia progresiva de apagado (parpadeo y drenado de luz, colapso del radar y caída en cascada de las barras) hasta asentarse en tono apagado (`Pausado`), y pulso suave de encendido al reanudar, respetando `prefers-reduced-motion`.
- **Interruptores y selector de idioma de cristal líquido:** rediseñados todos los `Switch` (Ajustes, Agentes y modales) y el selector de idioma `ES / EN` del encabezado en cápsula ovalada de vidrio transparente con bisel especular y gota translúcida deslizante (calibrados para tema oscuro y claro).
- **Transición de ola con desvanecimiento al cambiar de tema:** alternar entre tema oscuro y claro (desde el botón del encabezado o Ajustes › General) despliega una ola radial con frente difuminado de 160 px desde el punto de clic usando View Transitions API (`@property --wave-r` + máscara radial) con giro suave del icono Sol/Luna, respaldo radial para navegadores sin soporte y cambio instantáneo cuando `prefers-reduced-motion: reduce` está activo.
- **Efecto liquid glass en filtros y toggles, y elevación en tarjetas del Dashboard:** nuevo componente `GlassTabs` (carril `.glass-bar` + píldora `.glass-pill` deslizante) aplicado en los filtros de MCPs, la barra de proyectos de Repositorio, el toggle Lectura/Edición de Guías y reglas, el toggle Kanban/Lista del Tablero de tareas y los tabs de Acciones; píldoras `.pill` con acabado liquid glass en Acciones, Habilidades y Artefactos; y elevación en capas (`.dash-card`) en todas las tarjetas del Dashboard.
- **Fondo de pantalla glass con degradado de marca (oscuro y claro):** el degradado ambiental con los colores principales de Spec2Ship (índigo `#7C7CF0`, azul `#4C8DFF` y esmeralda `#2FB67C`) se extiende a pantalla completa detrás del área principal (`.main-glass`), la cabecera (`.topbar-glass`) y tarjetas translúcidas (`.card`), con variantes calibradas para tema oscuro y tema claro y respetando `prefers-reduced-motion`.
- **Iconos de robot, documentos, lenguajes y selector de mes en vidrio:** la pestaña «Agentes» (barra lateral, Ajustes y estado vacío) adopta un icono de robot; Artefactos usa iconos reales de documento, PDF, Word y Markdown; Ajustes › Analizadores muestra los iconos de cada lenguaje y sus tecnologías asociadas (con alto contraste en modo oscuro); y el selector de mes de Acciones reemplaza el `<input type="month">` nativo por un `MonthPicker` `.glass` homogéneo con cuadrícula de meses y atajos («Mes pasado» / «Este mes»).
- **Transiciones de vista, arrastrar y soltar, microinteracciones, sombras de scroll y tooltips de vidrio (S2S-024 · Fase 9):** fundido con desplazamiento de 6 px al cambiar de pantalla, elevación/resaltado/rebote al arrastrar tareas en Kanban, pulsación `:active` en botones, elevación en tarjetas, botones Copiar con cambio a check (`CopyBtn`), aparición escalonada en listas (≤ 60 elementos), sombras interiores de scroll (`.scroll-shadows`) y tooltips flotantes `.glass` (`GlassTip`) con retardo de 400 ms en la barra contraída.
- **Contadores numéricos animados con `tabular-nums` (S2S-024 · Fase 7):** `CountUp` (`useCountUp`) aplicado a los KPI y métricas por proyecto del Dashboard, contadores de columna del Tablero, contadores de la barra lateral (solo al cambiar) y cifras de Artefactos, preservando formato sin saltos de dígitos.
- **Barras de progreso y gráficos SVG animados (S2S-024 · Fase 6):** barras de progreso con `scaleX` en Dashboard, Tablero y asistente, barra indeterminada en `ResultConsole` al ejecutar, gráficos `WeeklyBars` y `PhaseBars` con crecimiento escalonado y tooltips `.glass`, y fundido al cargar la Red de casos de uso.
- **Menús flotantes de vidrio y selectores `.glass-field` (S2S-024 · Fase 3):** el menú de proyectos y la paleta ⌘K usan `.glass`, escala desde el ancla (`usePresence`) y `.glass-pill` deslizante entre opciones; los `<select>` nativos reciben disparador de vidrio con chevron propio y queda preparado `.glass-field` para futuros campos de fecha y hora.
- **Interruptor de vidrio líquido, selector segmentado deslizante y casillas animadas (S2S-024 · Fase 4):** `Switch` incorpora pomo de vidrio con efecto squash & stretch y resplandor en el carril (sin animación cuando está bloqueado), `Seg` desliza una `.glass-pill` entre opciones, y casillas/radios dibujan su marca con transición suave.
- **Banners con entrada/salida fluida y toasts de vidrio con progreso (S2S-024 · Fase 8):** el aviso de conexión perdida, `PairBanner` e `InfoNote` entran y colapsan con `grid-template-rows` vía `usePresence`; al reconectar se muestra un destello verde («Conexión recuperada»); los toasts incorporan superficie `.glass`, barra de tiempo restante y pausa al pasar el ratón.
- **Temblor de error, mensajes deslizantes y check de éxito en formularios (S2S-024 · Fase 5):** `Field` y `ErrorLine` reinician un temblor amortiguado (`useShake`) en cada validación o error del servidor, los mensajes `role="alert"` entran deslizándose, el foco en campos transiciona suavemente y `Btn` admite `success` (morph de spinner a check verde al guardar).
- **Modales y ventanas emergentes con vidrio líquido y escala de entrada/salida (S2S-024 · Fase 2):** `Modal`, `Confirm`, `Palette` (⌘K) y `Onboarding` adoptan `.glass-strong`, fondo desenfocado progresivo, animación de escala al abrir (`--ease-spring`) y al cerrar (`usePresence`), y devolución del foco al elemento anterior.
- **Botones con estado de carga sin saltos y esqueletos con brillo (S2S-024 · Fase 1):** `Btn` incorpora la propiedad `loading` (spinner centrado que conserva el ancho del botón y activa `aria-busy`), `Spinner` admite `size` y `tone`, se migran los botones con carga en modales, conectores, acciones, red, artefactos, tareas y ajustes, y `.skel` recorre un brillo suave respetando `prefers-reduced-motion`.
- **Tokens de movimiento y utilidades de vidrio líquido (S2S-024 · Fase 0):** duraciones (`--dur-fast`, `--dur`, `--dur-slow`), curvas (`--ease-out`, `--ease-in`, `--ease-spring`), clases `.glass`, `.glass-strong` y `.glass-pill` para tema oscuro y claro, bloqueo global de `prefers-reduced-motion` y hooks `useReducedMotion`, `usePresence` y `useCountUp` en `src/lib/motion.js`.
- **Logos de los agentes:** los avatares de Agentes, Ajustes, el asistente inicial, el chat y el pie de la barra lateral muestran el logo de Claude Code, Antigravity, Codex, Cursor, Gemini, OpenCode, OpenRouter y Windsurf (se reconocen por el nombre). Los demás siguen con sus iniciales.
- **Barra lateral contraíble:** se reduce a una columna de iconos y muestra el nombre y el contador al pasar el ratón. Se alterna con el tirador redondo del borde, con el botón «Contraer menú» o con ⌘B / Ctrl+B, y el navegador lo recuerda.
- **Vidrio líquido en la barra lateral:**
  - La barra es translúcida y desenfoca y satura unas manchas de color de la marca que se mueven despacio detrás.
  - Lleva brillo superior, borde de luz y una pastilla de vidrio para el apartado activo.
  - Tiene versión para el tema claro y el oscuro, y se queda quieta si el sistema pide reducir el movimiento.
- **Indicador líquido con la barra contraída:** al cambiar de pantalla, el botón anterior se vacía como un envase y el nuevo se llena, con la superficie ondulada y burbujas. Respeta «reducir movimiento».

### Cambiado
- **Nuevo nombre: Spec2Ship Project Assistant** (antes «Spec2Ship AI Assistant»), presentado como asistente de proyectos de software gestionado con IA (`S2S-010`).
  - El repositorio pasa a `Spec2Ship-Project-Assistant`. Instalación: `curl -fsSL https://raw.githubusercontent.com/oniereduardo/Spec2Ship-Project-Assistant/main/install.sh | bash` o, en Windows, `irm https://raw.githubusercontent.com/oniereduardo/Spec2Ship-Project-Assistant/main/install.ps1 | iex`.
  - `orch update` y la actualización desde el panel apuntan el remoto `origin` al nombre nuevo (solo el repositorio oficial; los forks no se tocan).
  - El arranque automático de Windows, los accesos directos y la app de macOS con el nombre anterior se sustituyen por los nuevos. La carpeta de datos `~/.ai-orchestrator` y el comando `orch` no cambian.
- **Cambio de licencia a Licenciamiento Dual (`S2S-094`):** sustituida la licencia anterior por **PolyForm Noncommercial License 1.0.0** (`LICENSE`, uso individual no comercial en Community Edition) y **Licencia Comercial Enterprise** (`LICENSE-COMMERCIAL.md` y `backend/app/enterprise/LICENSE`).
- **Persistencia desacoplada con SQLAlchemy 2 y DTOs Pydantic:** reemplazo de acceso directo a `sqlite3` por `backend/app/db/session.py` sobre PostgreSQL 16 (conservando respaldo/rollback SQLite vía `ORCH_USE_SQLITE=1`), migración segura de configuración no secreta (manteniendo secretos fuera de BD en el llavero del sistema o `config.json` con permisos `0600`) y arquitectura modular por dominios (`backend/app/modules/` y `frontend/src/features/`).
- **Interfaz sin rutas ni jerga técnica y nombres legibles:** eliminados los breadcrumbs de la barra de título (solo queda el título de la pantalla), las rutas de carpetas/archivos en Ajustes, Red de casos de uso, Guías y reglas, Paleta de comandos y el Asistente, las columnas «Comando / endpoint» y «Parámetros» en la tabla de MCPs, y las referencias visibles a archivos internos (`config.json`, `actions.json`, `mcps.json`, `start.sh`). Los nombres de habilidades en Habilidades y Paleta de comandos se muestran en lenguaje legible sin guiones ni guiones bajos (`humanSkillName`).
- **Tablero:** las tarjetas y la lista muestran siempre el código y el número de la tarea (p. ej. «S2S-020 · #731»).
- **El repositorio se llama ahora `Spec2Ship-AI-Assistant`** (antes `AI-Orquestor`).
  - Instalación: `curl -fsSL https://raw.githubusercontent.com/oniereduardo/Spec2Ship-AI-Assistant/main/install.sh | bash`.
  - Las URL antiguas siguen funcionando por la redirección de GitHub, y `orch update` cambia el remoto de las instalaciones existentes al nombre nuevo.
  - La carpeta de datos sigue siendo `~/.ai-orchestrator`.

### Corregido
- **Actualizar desde el panel (`S2S-116`):**
  - `orch-update` vuelve a la rama de la instalación (la recuerda `git config spec2ship.branch`, por defecto `main`) cuando el panel la dejó en el tag publicado. Antes, `git pull` fallaba.
  - Si hay cambios locales que bloquean «Aplicar actualización», el panel nombra los archivos.
  - En Windows, una actualización cuyo `git checkout`, `pip` o `npm` falla queda en error con el paso que falló. Antes se daba por completada.
  - La actualización ejecuta siempre `npm ci`: una versión con dependencias nuevas del panel compila. El arranque sin `node_modules` también usa `npm ci` y no reescribe `package-lock.json`, que bloqueaba la siguiente actualización.
  - `apply_update.sh` ya no aborta sin locale UTF-8 (`$TAG…` leía el byte de «…» como parte del nombre de la variable).
- **Desinstalación (`S2S-114`):** `orch uninstall` fallaba siempre (importaba `app.services.uninstall`, que ya no existe). Ahora también retira el MCP de Spec2Ship de los agentes, los hooks de git de la protección de commits (nunca uno ajeno), la entrada del `PATH`, los accesos directos y la tarea programada en Windows, y los lanzadores, enlaces de `/usr/local/bin` y la línea del perfil de shell en macOS/Linux. Nuevos `uninstall.ps1` y `uninstall.sh` (paran Spec2Ship, piden confirmación y, en Windows, borran la carpeta al terminar), opción `--drop-database` y sección «Desinstalar» en el README.
- **Instalador de Windows (`S2S-113`):**
  - Muestra una barra de progreso al instalar con `winget` (global «N de M» y por herramienta, con el tiempo que lleva, lo que suele tardar y «No cierres esta ventana») y un aviso en texto cada 30 s. Antes, PostgreSQL tardaba minutos sin mostrar nada y parecía colgado.
  - Deja PostgreSQL listo para Spec2Ship: contraseña de `postgres` elegida o generada, guardada en `pgpass.conf` con `PGUSER`, y base `spec2ship` creada. Antes se instalaba sin credenciales y Spec2Ship pasaba a SQLite sin explicar por qué.
  - Con PostgreSQL ya instalado o a medias: arranca el servicio si está parado y deja escribir o restablecer la contraseña, o seguir con SQLite con el motivo. Nuevo modo `install-windows.ps1 -ConfigurePostgres` para hacerlo después. Si los datos estaban en SQLite y la base de PostgreSQL está vacía, ofrece copiarlos (`python -m app.db.migration status|migrate`).
  - `start.ps1` explica por qué usa SQLite (servicio parado, contraseña, usuario, falta la base) y cómo arreglarlo. La ventana original indica que la instalación continúa en la de administrador.
- **Asistente (Paso 2 · Proyectos):** sustituido el `<select>` nativo de analizador por un menú desplegable `.glass` (`AnalyzerSelect`) alineado exactamente con el ancho y borde de cada tarjeta de proyecto (sin desfase ni desbordamiento, y con apertura hacia arriba si falta espacio abajo).
- **Tablero:** con nombres de proyecto largos o ventanas estrechas, el código de la tarea bajaba a una segunda línea. Ahora la cabecera de la tarjeta ocupa una línea, la etiqueta del proyecto se recorta con «…» (nombre completo al pasar el ratón) y el código y el número quedan arriba a la derecha.
- **Instalador:**
  - Si falla un paso (pip, npm, git), se muestran las últimas líneas de su salida y la ruta del registro completo; antes la instalación se detenía sin explicar por qué.
  - En Windows, un fallo de npm o pip ya no deja continuar la instalación como si nada.
  - En macOS se usa un Python moderno de Homebrew (`python3.14` a `python3.11`) aunque `python3` sea el 3.9 de Xcode.

## [0.2.0] - 2026-12-02

### Añadido
- **Conector «Contrato OpenAPI → tareas»** (MCPs): compara el contrato de una API —por URL (p. ej. `/v3/api-docs` de springdoc), archivo JSON/YAML o WSO2 API Manager— con el código del proyecto y crea una tarea por etiqueta, con subtareas por capa configurables, para los endpoints que el código aún no usa. Autenticación ninguna, bearer, basic, client credentials o WSO2 (con registro DCR opcional); credenciales en el llavero. Distingue método HTTP, entiende `@RequestMapping` de Spring y plantillas de TS/Dart, reconoce endpoints ya planificados en tareas existentes y no planifica dos veces. Deja un informe en Artefactos.
- **Plantillas de módulo** (MCPs › Plantillas de módulo): crean las carpetas y archivos de un módulo nuevo con vista previa y sin sobrescribir nunca. De serie: Flutter Clean Architecture (data/domain/presentation, barrels e inyección con GetIt) y Spring Boot por capas (api, aplicacion, dominio, infraestructura/persistencia y prueba del servicio). Detectan el paquete (pubspec, clase `@SpringBootApplication`) y el componente en monorepos (`backend/`). Las tuyas van en `~/.ai-orchestrator/templates/<id>/` (`template.json` + `files/` con marcadores `{{name}}`, `{{Name}}`, `{{name_snake}}`…).
- **Marca (v2):** logotipo e isotipo de Spec2Ship AI Assistant —un agente: robot en el centro de una red neuronal— en la barra lateral, el asistente de primer uso, el favicon (versión simple) y los README; archivos y normas de uso en `docs/brand/`.
- **Varias conexiones de GitLab y GitHub y una por proyecto:** proyectos en distintos servidores (`gitlab.com`, el GitLab de tu empresa…) o con distintas cuentas ya no chocan. Cada proyecto usa la conexión cuyo servidor coincide con su remoto, o la que elijas en Repositorio; cada clave solo va a su servidor. Ajustes › Integraciones muestra qué proyectos usa cada conexión.
- **Analizadores en subcarpetas:** la detección recorre todo el proyecto (monorepos con `backend/` y `frontend/`, paquetes locales…), sin contar dependencias, pruebas, documentación ni las carpetas de plataforma de Flutter. Varios lenguajes se muestran como «multi».
- **`orch map` para cualquier lenguaje:** el mapa usa las carpetas y extensiones del analizador detectado (Flutter, JS/TS, Python y los 17 declarativos) y añade la tabla de módulos y dependencias.
- **Publicación en Basecamp integrada** (`services/basecamp_client.py`): ya no hace falta un script externo; funciona en macOS, Linux y Windows con las credenciales de Ajustes › Integraciones.

### Cambiado
- Retirados los conectores y acciones de script que dependían de un proyecto concreto (publicación en Basecamp, importador de `TEAM_WORKFLOW.md`, migración, sincronización Swagger y generador de módulos en PowerShell): los sustituyen el cliente de Basecamp integrado, el conector de contrato OpenAPI y las plantillas de módulo.
- **Nuevo nombre: Spec2Ship AI Assistant** (antes «Spec2Ship AI Orquestor»). El repositorio y la carpeta de datos `~/.ai-orchestrator` no cambian. En Windows el lanzador de arranque automático pasa a llamarse «Spec2Ship AI Assistant.cmd»; el anterior se reconoce y se retira al activar o desactivar.
- El mapa del proyecto indica `orch -p <id> map` para regenerarse (el `curl` anterior no llevaba token y era rechazado).

### Seguridad
- **Acciones propias y de repositorio** (revisión de la tarea #727):
  - Las acciones de `.spec2ship/actions.json` ya no pueden leer secretos del llavero (`secret:`). Se ignoran con un aviso; si las necesitas, cópialas a tus acciones.
  - Las acciones externas y las de repositorio solo se confirman desde un **navegador emparejado** (#728). La primera vez, el panel te muestra un código de 6 dígitos en una ventana del sistema, o en la terminal si no hay escritorio. Al escribirlo, el navegador recibe una cookie de sesión que el JavaScript no puede leer y que dura 30 días. Un agente tiene la clave Bearer, pero no ve el código ni la cookie, así que `orch action run --confirm` y las cabeceras falsificadas reciben 403. En Ajustes › Conexión puedes desemparejar el navegador o cerrar todas las sesiones.
  - `GET /api/settings` ya no entrega la clave Bearer a cualquiera cuando hay navegadores emparejados. Los agentes la siguen leyendo de `config.json`.
  - Lo que se ejecuta es lo que revisaste: si la acción del repositorio cambia entre revisarla y ejecutarla, se rechaza.
  - Compartir en el repositorio o exportar nunca copia credenciales. Se omiten los valores de variables sensibles y las referencias `secret:`, y se te avisa de cuáles.
  - Al importar, una acción que lee secretos queda como externa y exige confirmación.
  - Los parámetros de texto no pueden empezar por «-», para que no se lean como opciones del comando. Para permitirlo, marca el parámetro con `allow_dash`.

### Corregido
- **Acciones en monorepos:**
  - Los comandos relativos (`./mvnw`, `./gradlew`) se resuelven en la subcarpeta. Si el archivo no es ejecutable, como ocurre en un clon recién hecho, se lanza con su `#!` o con `sh`.
  - Los presets y las sugerencias aparecen por componente, por ejemplo `npm-build (frontend)`.
  - Las asignaciones del `Makefile` (`CC := gcc`) ya no se toman como objetivos.
  - Se avisa de los ids repetidos.
- **Scroll en MCPs, Acciones, Tareas, Ajustes y documentos:** la rueda no desplazaba la página con el cursor encima de una tabla o un bloque de código con scroll horizontal, por ejemplo con el resultado de «Analizar» abierto bajo la nota informativa.
- **Chat de agentes:** se mantiene pegado al último mensaje aunque el panel cambie de tamaño, y muestra también los mensajes de sus tareas.
- **Plugin de OpenCode 2.x:** OpenCode 2 rechazaba el plugin del buzón; ahora se genera según la versión instalada y los mensajes se ven en el chat.
- **Buzón desde la carpeta padre:** una sesión abierta en la carpeta que contiene proyectos registrados recibe sus mensajes.
- Ejemplos de demostración neutros (sin BLoC ni Flutter).

## [0.1.0] - 2026-12-01

### Añadido
- **Licencia GNU GPLv3** (`LICENSE`) y avisos de terceros (`THIRD_PARTY_NOTICES.md`).
- **Separación de código y datos:** el código vive en `~/.ai-orchestrator/app` (repositorio git) y los datos del usuario (`config.json`, SQLite, proyectos, artefactos, reglas, habilidades, MCPs y copias de seguridad) viven en `ORCH_ROOT` (`~/.ai-orchestrator` por defecto).
- **Contenido inicial neutro (`defaults/`):** protocolo de orquestación, notas de rol, 11 habilidades genéricas con licencias documentadas en `THIRD_PARTY_NOTICES.md` y registro MCP vacío por defecto.
- **Instalador de un comando:** `install.sh` (macOS y Linux) e `install.ps1` (Windows PowerShell), con puerto configurable (`ORCH_PORT`) y actualización mediante `orch update` / `orch-update`.
- **Asistente de primer uso (6 pasos):** selección de idioma, escaneo y registro de proyectos (incluyendo Spring Boot, Java, Flutter, JS/TS, Python, Go, Rust, .NET, Laravel, Ruby), configuración de agentes, integraciones, paquetes de reglas y arranque automático opcional.
- **Agentes y entrega automática:**
  - Entrega automática del buzón con vista previa diff y copia `.orch-bak` para Claude Code, Antigravity y OpenCode (macOS, Linux y Windows).
  - Instalación opcional de indicaciones globales del orquestador (`CLAUDE.md`, `GEMINI.md`, `AGENTS.md`) sin tocar instrucciones previas.
- **Panel web Mission Control (ES/EN):**
  - Internacionalización completa en español e inglés en todas las vistas, modales y mensajes de error de la API (`X-Orchestrator-Lang`), con selector `ES | EN` en cabecera.
  - Carga diferida por vista (`React.lazy`) manteniendo el bundle principal por debajo de 250 KB.
  - Dashboard con históricos semanales, Tablero de tareas con aprobación de planes, Agentes con chat en vivo, Repositorio (git + GitLab/GitHub), Guías y reglas, Artefactos con exportación a PDF/DOCX/MD y publicación en Basecamp, Habilidades, MCPs, Red de casos de uso, Acciones propias y Ajustes (General, Agentes, Integraciones, Reporte y Basecamp, Sistema, Papelera, Copias de seguridad).
- **20 analizadores para la Red de casos de uso:** Flutter, JS/TS, Python y 17 presets declarativos JSON (Spring Boot, Android, Laravel, Rails, Django, .NET, Go, Rust, Elixir, Scala, Java/Kotlin, Swift, PHP, Ruby, monorepos JS, Dart y C/C++) más editor de analizadores propios.
- **Soporte multiplataforma y CI:** scripts `start/stop/update` para macOS, Linux y Windows, arranque automático opcional (LaunchAgent, systemd usuario, carpeta Inicio), llavero del sistema vía `keyring`, notificaciones nativas, detección de Chrome/Chromium/Edge y flujo CI en GitHub Actions para Ubuntu, macOS y Windows.
- **Pruebas automáticas (`bin/orch-test`):** pruebas de backend (`pytest`) y frontend (`node --test`), incluyendo cobertura de traducción al inglés (`i18n-en.test.mjs`), errores del backend en inglés (`test_errors_i18n.py`), compatibilidad multiplataforma (`test_cross_platform.py`) y recorrido completo de usuario nuevo (`test_fresh_user_flow.py`).
