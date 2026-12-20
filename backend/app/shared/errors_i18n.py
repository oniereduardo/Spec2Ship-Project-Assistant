"""Mensajes de error de la API en el idioma del panel.

El código lanza los errores en español; si la petición pide inglés (cabecera X-Orchestrator-Lang: en, o el ajuste
«language» de Spec2Ship cuando falta la cabecera), el manejador de excepciones los traduce con este catálogo.
Los mensajes con valores variables se escriben con {} en español y {0}, {1}… en inglés.
tests/test_errors_i18n.py comprueba que todos los mensajes del código tienen traducción.
"""
import re

from ..core import settings

EXACT = {
    "el servidor o el proxy cortaron la conexión": "the server or the proxy closed the connection",
    "Confiar en un certificado solo se puede desde un navegador emparejado con el panel":
        "Trusting a certificate is only possible from a browser paired with the panel",
    "La conexión no usa HTTPS": "The connection does not use HTTPS",
    "Esta integración no tiene dirección de servidor para probar la ruta":
        "This integration has no server URL to test the route",
    "El servidor presenta ahora otro certificado: vuelve a probar la ruta y revísalo":
        "The server now presents a different certificate: test the route again and review it",
    "El archivo no contiene ningún certificado (PEM o DER)": "The file does not contain any certificate (PEM or DER)",
    "rechazó la conexión": "refused the connection",
    "no se encuentra el nombre del servidor": "cannot resolve the server name",
    "Emisión de sesiones desactivada: Enterprise está en vista previa sin validación OIDC del proveedor de identidad (ORCH_ENTERPRISE_PREVIEW=1 solo para pruebas)":
        "Session issuing is disabled: Enterprise is in preview without identity provider OIDC validation (ORCH_ENTERPRISE_PREVIEW=1 for testing only)",
    "No se pudo copiar PostgreSQL: falta pg_dump (instala las herramientas cliente de PostgreSQL 16 o añade su carpeta bin al PATH)":
        "Could not back up PostgreSQL: pg_dump is missing (install the PostgreSQL 16 client tools or add its bin folder to PATH)",
    "Las pruebas que modifican datos (POST, PUT, PATCH, DELETE) solo se lanzan desde un navegador emparejado con el panel; un agente solo puede usar GET, HEAD u OPTIONS":
        "Probes that modify data (POST, PUT, PATCH, DELETE) can only be launched from a browser paired with the panel; an agent can only use GET, HEAD or OPTIONS",
    "No se pudo conectar con Basecamp. Revisa tu conexión a internet.":
        "Could not connect to Basecamp. Check your internet connection.",
    "Falta el id de la cuenta de Basecamp: indícalo en Ajustes › Integraciones › Basecamp":
        "The Basecamp account id is missing: set it in Settings › Integrations › Basecamp",
    "Basecamp rechazó las credenciales (renueva el refresh token en Ajustes › Integraciones)":
        "Basecamp rejected the credentials (renew the refresh token in Settings › Integrations)",
    "Respuesta inesperada de Basecamp al pedir el token": "Unexpected Basecamp response when requesting the token",
    "El token de Basecamp no es válido o caducó": "The Basecamp token is invalid or has expired",
    "La cuenta de Basecamp no tiene permiso para esta acción": "The Basecamp account is not allowed to do this",
    "No se encontró el proyecto, la lista o la cuenta de Basecamp (revisa los ids)":
        "The Basecamp project, list or account was not found (check the ids)",
    "Archivo de papelera no reconocible": "Unrecognised trash file",
    "Escribe la contraseña de PostgreSQL": "Enter the PostgreSQL password",
    "No se encuentra PostgreSQL en este equipo": "PostgreSQL was not found on this computer",
    "faltan «id» o «path»": "“id” or “path” is missing",
    "Spec2Ship ya usa PostgreSQL": "Spec2Ship already uses PostgreSQL",
    "Ya hay un cambio de base de datos en curso": "A database switch is already in progress",
    "Confirma en el panel que quieres restablecer el acceso a PostgreSQL y pasar tus datos a él":
        "Confirm in the panel that you want to reset PostgreSQL access and move your data to it",
    "Cambiar la base de datos solo se puede desde un navegador emparejado con el panel":
        "The database can only be changed from a browser paired with the panel",
    "No se pudo entrar en PostgreSQL": "Could not sign in to PostgreSQL",
    "Arista no existe": "Edge does not exist",
    "Basecamp no está configurado: añade sus credenciales en Ajustes › Integraciones":
        "Basecamp is not configured: add its credentials in Settings › Integrations",
    "Basecamp no respondió en 3 minutos": "Basecamp did not respond within 3 minutes",
    # S2S-126: motivos de fallo de la ruta de salida y validación
    "el sistema": "the system",
    "esa red no está en este equipo (¿VPN desconectada?)": "that network is not on this computer (VPN disconnected?)",
    "esa red está desactivada": "that network is down",
    "esa red no tiene dirección IP": "that network has no IP address",
    "el servidor no tiene direcciones alcanzables por esa red": "the server has no addresses reachable through that network",
    "el sistema no deja salir por esa red hacia ese servidor": "the system does not allow reaching that server through that network",
    "no se pudo resolver el servidor": "the server name could not be resolved",
    "no se pudo conectar con el servidor": "could not connect to the server",
    "el proxy no responde": "the proxy is not responding",
    "el proxy pide usuario y contraseña": "the proxy requires a username and password",
    "el proxy pide otro método de autenticación": "the proxy requires another authentication method",
    "el proxy cortó la conexión durante la autenticación NTLM": "the proxy closed the connection during NTLM authentication",
    "Escribe el usuario como DOMINIO\\usuario o usuario@dominio": "Write the username as DOMAIN\\user or user@domain",
    "el proxy rechaza el usuario o la contraseña": "the proxy rejected the username or password",
    "el proxy no abrió la conexión con el servidor": "the proxy did not open the connection to the server",
    "No se concedió el permiso de administrador a tiempo": "Administrator permission was not granted in time",
    "Se canceló el permiso de administrador: no se cambió nada": "Administrator permission was cancelled: nothing changed",
    "La ruta propia por red solo hace falta y solo existe en macOS":
        "A per-network route of its own is only needed, and only exists, on macOS",
    "Cambiar las rutas del sistema solo se puede desde un navegador emparejado con el panel":
        "Changing the system routes is only possible from a browser paired with the panel",
    "la VPN bloquea las consultas DNS fuera de su túnel: indica la IP del servidor en esta conexión":
        "the VPN blocks DNS queries outside its tunnel: enter the server IP in this connection",
    "Escribe solo una IP (por ejemplo 10.50.0.204), sin nombre ni puerto":
        "Enter only an IP (for example 10.50.0.204), without a name or port",
    "esa red no conoce el servidor: su DNS no lo encuentra": "that network does not know the server: its DNS cannot find it",
    "el DNS de esa red no responde": "that network's DNS does not answer",
    "una VPN se lleva todo el tráfico y esa red no tiene ruta propia para salir de su subred":
        "a VPN takes all the traffic and that network has no route of its own to leave its subnet",
    "la pasarela de salida no respondió": "the outbound gateway did not respond",
    "el cliente SSH configurado no admite ProxyCommand (usa OpenSSH, no plink ni GIT_SSH)":
        "the configured SSH client does not support ProxyCommand (use OpenSSH, not plink or GIT_SSH)",
    "el servidor git no respondió en 45 s": "the git server did not respond within 45 s",
    "La clave no es válida o caducó": "The token is invalid or has expired",
    "La clave no tiene permiso suficiente": "The token does not have enough permissions",
    "No se encontró la cuenta o la dirección": "The account or the address was not found",
    "git fetch falló": "git fetch failed",
    "git commit falló": "git commit failed",
    "git push falló": "git push failed",
    "Hacer commit solo se puede desde un navegador emparejado con el panel":
        "Committing is only possible from a browser paired with the panel",
    "Subir cambios al remoto solo se puede desde un navegador emparejado con el panel":
        "Pushing to the remote is only possible from a browser paired with the panel",
    "Ruta de archivo no válida": "Invalid file path",
    "No se pudo leer el archivo solicitado": "Could not read the requested file",
    "Escribe un mensaje para el commit": "Enter a commit message",
    "Selecciona al menos un archivo para hacer commit": "Select at least one file to commit",
    "git add tardó demasiado": "git add timed out",
    "No se pudieron preparar los archivos": "Could not stage the selected files",
    "git commit tardó demasiado": "git commit timed out",
    "El repositorio no tiene ningún remoto configurado": "This repository has no remote configured",
    "No se puede subir en estado detached HEAD; selecciona una rama primero":
        "Cannot push in detached HEAD state; check out a branch first",
    "Nombre de remoto no válido": "Invalid remote name",
    "El servidor git no respondió en 60 s (revisa tu red: VPN, proxy o cortafuegos)":
        "The git server did not respond within 60 s (check your network: VPN, proxy or firewall)",
    "El remoto tiene cambios más nuevos (non-fast-forward). Trae e integra los cambios antes de subir.":
        "The remote has newer changes (non-fast-forward). Fetch and integrate them before pushing.",
    "Ruta de salida no válida": "Invalid route",
    "Elige una red del equipo": "Choose a network on this computer",
    "Escribe solo el nombre o la IP del proxy, sin http://, ruta ni usuario":
        "Enter only the proxy name or IP, without http://, path or user",
    "El puerto del proxy va de 1 a 65535": "The proxy port must be between 1 and 65535",
    "Escribe el usuario del proxy": "Enter the proxy username",
    "Escribe el usuario del proxy (sin «:»)": "Enter the proxy username (without “:”)",
    "Escribe la contraseña del proxy": "Enter the proxy password",
    "La contraseña del proxy tiene caracteres no válidos": "The proxy password has invalid characters",
    "Cambiar el arranque automático exige confirmación explícita": "Changing start at login requires explicit confirmation",
    "El artefacto no está en la papelera": "The artifact is not in the trash",
    "El agente indicado no está configurado": "The selected agent is not configured",
    "Selecciona al menos un servidor MCP para importar": "Select at least one MCP server to import",
    "No se encontró SKILL.md en el origen indicado": "No SKILL.md file found in the selected source",
    "Origen de importación no válido": "Invalid import source",
    "Origen no encontrado": "Source not found",
    "Selecciona al menos una habilidad para importar": "Select at least one skill to import",
    "No se encontró ningún archivo SKILL.md en el paquete descargado": "No SKILL.md file found in the downloaded archive",
    "Ejecutar un comando de importación exige confirmación explícita": "Running an import command requires explicit confirmation",
    "Comando no permitido (evita operadores como ; | & $ > <)": "Command not allowed (avoid shell operators like ; | & $ > <)",
    "No se pudo interpretar el comando": "Could not parse the command",
    "Indica un comando válido": "Enter a valid command",
    "El comando curl debe incluir una URL http:// o https://": "The curl command must include an http:// or https:// URL",
    "Con git solo se admite «git clone <url>»": "Only “git clone <url>” is supported for git",
    "Falta la URL del repositorio en git clone": "Repository URL is missing in git clone",
    "No se encontró ningún archivo SKILL.md en el repositorio clonado": "No SKILL.md file found in the cloned repository",
    "No se encontró npx instalado en el equipo": "npx was not found on this machine",
    "El comando no generó ningún SKILL.md": "The command did not produce any SKILL.md",
    "Solo se admiten comandos que empiecen por npx, curl o git clone": "Only commands starting with npx, curl, or git clone are supported",
    "El comando debe ser un único ejecutable (los argumentos van aparte)":
        "The command must be a single executable (arguments go separately)",
    "El comando debe ser un único ejecutable (los argumentos van aparte, sin ; | & $ …)":
        "The command must be a single executable (arguments go separately, no ; | & $ …)",
    "El id no se puede cambiar; crea un analizador nuevo": "The id cannot be changed; create a new analyzer",
    "El plan espera la aprobación del usuario. Revisa `orch inbox` y espera el visto bueno.":
        "The plan is waiting for the user's approval. Check `orch inbox` and wait for the go-ahead.",
    "El usuario pidió cambios en el plan: léelos con `orch inbox`, actualiza el plan con `orch plan` y espera la aprobación.":
        "The user asked for changes to the plan: read them with `orch inbox`, update the plan with `orch plan` and wait for approval.",
    "Elige el proyecto en el que ejecutar la acción": "Choose the project to run the action in",
    "En los scripts externos solo se editan nombre, descripción y etiquetas":
        "For external scripts only the name, description and tags can be edited",
    "Esa dependencia crearía un ciclo": "That dependency would create a cycle",
    "Esta acción necesita un proyecto": "This action needs a project",
    "Esta acción toca servicios externos; reenvía con confirm=true": "This action touches external services; resend with confirm=true",
    "Este archivo ya tiene indicaciones de Spec2Ship escritas a mano; no se añade otra copia":
        "This file already has Spec2Ship instructions written by hand; no second copy is added",
    "Este artefacto no tiene el formato del reporte mensual redactado (secciones «### 🔹 Proyecto» con viñetas «* **Tarea (N h):** …»). "
    "Pide al agente que redacte el reporte a partir de esta materia prima.":
        "This artifact is not a written monthly report (sections «### 🔹 Project» with bullets «* **Task (N h):** …»). "
        "Ask the agent to write the report from this raw material.",
    "Este proveedor no admite publicación directa de tareas": "This provider does not support direct task publishing",
    "Explica qué cambios pides": "Explain what changes you want",
    "Falta configurar la dirección o las claves": "The address or the keys are not configured",
    "Falta el id de la tarea": "The task id is missing",
    "El servidor git no respondió en 45 s (revisa tu red: VPN, proxy o cortafuegos)": "The git server did not respond within 45 s (check your network: VPN, proxy or firewall)",
    "Imagen no encontrada en el proyecto": "Image not found in project",
    "Imagen no válida": "Invalid image",
    "Instalación sin Git: actualiza manualmente descargando el ZIP": "Non-Git installation: update manually by downloading the ZIP",
    "No hay una actualización disponible para descargar": "No update available to download",
    "No hay una actualización descargada lista para aplicar": "No downloaded update ready to apply",
    "Falta la etiqueta de la actualización a aplicar": "Missing tag for the update to apply",
    "Indica qué cambio aplicar": "Say which change to apply",
    "La URL de este servidor viene de su configuración con credenciales; edítala allí":
        "This server's URL comes from its credentials configuration; edit it there",
    "La URL debe empezar por http:// o https://": "The URL must start with http:// or https://",
    "La dirección debe empezar por https://": "The address must start with https://",
    "La tarea no está en la papelera": "The task is not in the trash",
    "La tarea no tiene plan que revisar": "The task has no plan to review",
    "Las pruebas tardaron más de 10 minutos": "The tests took more than 10 minutes",
    "MCP deshabilitado": "MCP disabled",
    "Modificar la configuración del agente exige confirmación explícita": "Changing the agent's configuration requires explicit confirmation",
    "El mensaje no puede quedar vacío": "The message cannot be empty",
    "El mensaje al que respondes no existe": "The message you are replying to does not exist",
    "Mensaje no existe": "Message does not exist",
    "Solo puedes editar tus propios mensajes": "You can only edit your own messages",
    "Modificar las instrucciones del agente exige confirmación explícita": "Changing the agent's instructions requires explicit confirmation",
    "No existe": "Does not exist",
    "No hay tareas que publicar": "There are no tasks to publish",
    "No se encontraron las credenciales antiguas de Basecamp en el llavero": "The old Basecamp credentials were not found in the keychain",
    "Nodo no existe": "Node does not exist",
    "Nombre de archivo no válido": "Invalid file name",
    "Nombre de archivo no válido (minúsculas, números, - _ .)": "Invalid file name (lowercase, numbers, - _ .)",
    "Nombre de artefacto no válido": "Invalid artifact name",
    "Nombre no válido": "Invalid name",
    "Proyecto sin icono": "Project has no icon",
    "Publicar exige confirmación explícita": "Publishing requires explicit confirmation",
    "Registra antes un proyecto": "Register a project first",
    "Restaura primero la tarea principal": "Restore the parent task first",
    "Ruta excluida": "Excluded path",
    "Ruta fuera de ~/.ai-orchestrator": "Path outside ~/.ai-orchestrator",
    "Selecciona al menos una tarea": "Select at least one task",
    "Sin proyectos que sincronizar": "No projects to sync",
    "Skill no encontrada": "Skill not found",
    "Solo archivos .md": "Only .md files",
    "Solo archivos dentro de ~/Downloads": "Only files inside ~/Downloads",
    "Solo direcciones locales (localhost / 127.0.0.1)": "Only local addresses (localhost / 127.0.0.1)",
    "Solo se pueden borrar tus analizadores (los incluidos no se borran)": "Only your own analyzers can be deleted (built-in ones cannot)",
    "Un servidor HTTP necesita una URL": "An HTTP server needs a URL",
    "Un servidor stdio necesita un comando": "A stdio server needs a command",
    "Un use_case necesita project_id": "A use_case needs project_id",
    "Una tarea no puede depender de sí misma": "A task cannot depend on itself",
    "Tipo de tarea no válido (usa: feature/Nueva Funcionalidad, modification/Modificación, bugfix/Bugfix, refactor/Refactor)":
        "Invalid task type (use: feature/New Feature, modification/Modification, bugfix/Bugfix, refactor/Refactor)",
    "Ya existe un proyecto con ese id o ruta": "A project with that id or path already exists",
    "cross_project_link exige nodos de proyectos distintos": "cross_project_link requires nodes from different projects",
    "depends_on/triggers son internas; usa cross_project_link": "depends_on/triggers are internal; use cross_project_link",
    "source o target no existe (crea antes los nodos)": "source or target does not exist (create the nodes first)",
    # Middleware de seguridad
    "Falta la cabecera X-Orchestrator-Client": "The X-Orchestrator-Client header is missing",
    "Token inválido o ausente (Authorization: Bearer …). Ver ~/.ai-orchestrator/config.json":
        "Invalid or missing token (Authorization: Bearer …). See ~/.ai-orchestrator/config.json",
    # Conector de contrato OpenAPI
    "Este conector se configura en su propio formulario (/api/openapi)": "This connector is configured in its own form (/api/openapi)",
    "El conector no tiene proyecto": "The connector has no project",
    "Elige el proyecto del contrato": "Choose the project of the contract",
    "Indica el archivo del contrato (ruta absoluta o relativa al proyecto)": "Enter the contract file (absolute or relative to the project)",
    "Indica la dirección del API Manager de WSO2 (https://…)": "Enter the WSO2 API Manager address (https://…)",
    "La URL del contrato debe empezar por http:// o https://": "The contract URL must start with http:// or https://",
    "La respuesta no es un contrato OpenAPI/Swagger (faltan «openapi»/«swagger» o «paths»)":
        "The response is not an OpenAPI/Swagger contract (missing “openapi”/“swagger” or “paths”)",
    "El servidor de identidad rechazó el client_id/client_secret": "The identity server rejected the client_id/client_secret",
    "Faltan el client_id o el client_secret (Conectores › configurar)": "The client_id or client_secret is missing (Connectors › configure)",
    "Falta la dirección del token (token_url) para client credentials": "The token address (token_url) for client credentials is missing",
    "Falta la dirección del API Manager de WSO2 (am_url)": "The WSO2 API Manager address (am_url) is missing",
    "WSO2 responde 503 (Service Unavailable) a todas las peticiones: revisa la VPN —algunos servidores solo responden con ella y otros sin ella— o prueba más tarde":
        "WSO2 answers 503 (Service Unavailable) to every request: check the VPN —some servers only answer with it and others without it— or try again later",
    "WSO2 no devolvió el contrato con ninguna estrategia (revisa usuario, cliente y api_id, y si el servidor solo responde con o sin VPN)":
        "WSO2 did not return the contract with any strategy (check user, client and api_id, and whether the server only answers with or without VPN)",
    "WSO2 rechazó la autenticación en el API Manager (401) y aún no hay un cliente DCR registrado: activa «Permitir registro DCR en WSO2» al probar o sincronizar para obtener acceso a las APIs privadas":
        "WSO2 rejected authentication on the API Manager (401) and no DCR client is registered yet: enable “Allow WSO2 DCR registration” when testing or syncing to access private APIs",
    # Acciones propias y de repositorio
    "La subcarpeta debe ser relativa al proyecto y sin «..»": "Subfolder must be relative to the project and without “..”",
    "Esta acción viene del repositorio; reenvía con confirm=true": "This action comes from the repository; resend with confirm=true",
    "Las acciones del repositorio se editan en .spec2ship/actions.json o copiándolas a tus acciones":
        "Repository actions are edited in .spec2ship/actions.json or by copying them to your own actions",
    "Escribir en .spec2ship/actions.json exige confirmación explícita": "Writing to .spec2ship/actions.json requires explicit confirmation",
    "Las acciones del repositorio no pueden leer secretos del llavero; cópiala a tus acciones":
        "Repository actions cannot read keychain secrets; copy it to your own actions",
    # Emparejamiento del panel
    "Espera unos segundos antes de pedir otro código": "Wait a few seconds before requesting another code",
    "No hay forma de mostrarte el código: sin escritorio ni terminal interactiva. Arranca Spec2Ship desde una terminal (./start.sh) y vuelve a intentarlo":
        "There is no way to show you the code: no desktop or interactive terminal. Start Spec2Ship from a terminal (./start.sh) and try again",
    "El código ha caducado o no se ha pedido; pide otro": "The code has expired or was not requested; request another one",
    "Demasiados intentos; pide otro código": "Too many attempts; request another code",
    "La acción cambió en el repositorio desde que la revisaste; vuelve a abrirla y revísala":
        "The action changed in the repository since you reviewed it; open it and review it again",
}

TEMPLATES = [
    ("{} solo se confirma desde un navegador emparejado con el panel (Acciones › Ejecutar); un agente no puede autoconfirmarla",
     "{0} can only be confirmed from a browser paired with the panel (Actions › Run); an agent cannot confirm it by itself"),
    ("El remoto «{}» no existe en este repositorio", "Remote “{0}” does not exist in this repository"),
    ("No se pudo autenticar con el remoto usando las credenciales Git del equipo: {}",
     "Could not authenticate with the remote using your local Git credentials: {0}"),
    ("Código incorrecto; quedan {} intentos", "Wrong code; {0} attempts left"),
    ("PostgreSQL rechaza la contraseña de «{}»", "PostgreSQL rejected the password for “{0}”"),
    ("PostgreSQL no responde en localhost:{}: comprueba que su servicio está arrancado",
     "PostgreSQL is not responding on localhost:{0}: check that its service is running"),
    ("El usuario «{}» no existe en PostgreSQL", "The user “{0}” does not exist in PostgreSQL"),
    ("Hay cambios locales sin guardar en el repositorio de Spec2Ship: {}",
     "There are unsaved local changes in the Spec2Ship repository: {0}"),
    ("Git {} es anterior a {} y no puede descargar las actualizaciones de Spec2Ship: actualiza Git",
     "Git {0} is older than {1} and cannot download Spec2Ship updates: update Git"),
    ("«{}» no puede empezar por «-» (se interpretaría como una opción del comando)",
     "“{0}” cannot start with “-” (it would be read as a command option)"),
    ("No existe la conexión «{}»: créala en Ajustes › Integraciones",
     "Connection “{0}” does not exist: create it in Settings › Integrations"),
    ("Proveedor desconocido: {}", "Unknown provider: {0}"),
    ("Plantilla '{}' no existe", "Template '{0}' does not exist"),
    ("Marcador sin valor: {}", "Placeholder without value: {0}"),
    ("Falta «{}»", "“{0}” is missing"),
    ("«{}» no es válido: {}", "“{0}” is not valid: {1}"),
    ("La plantilla «{}» no encaja con ningún componente del proyecto ({})", "Template “{0}” does not fit any component of the project ({1})"),
    ("La carpeta «{}» no es un componente válido para esta plantilla", "Folder “{0}” is not a valid component for this template"),
    ("Ruta fuera del componente: {}", "Path outside the component: {0}"),
    ("La plantilla genera más de {} archivos", "The template generates more than {0} files"),
    ("'{}' no es un conector de contrato OpenAPI", "'{0}' is not an OpenAPI contract connector"),
    ("Las carpetas a revisar son relativas al proyecto: «{}»", "Folders to scan are relative to the project: “{0}”"),
    ("Patrón de ignorar no válido «{}»: {}", "Invalid ignore pattern “{0}”: {1}"),
    ("El servidor respondió {}: revisa la autenticación del conector", "The server answered {0}: check the connector authentication"),
    ("El servidor respondió {} al pedir el contrato", "The server answered {0} when requesting the contract"),
    ("No existe el archivo del contrato: {}", "The contract file does not exist: {0}"),
    ("{} no es un contrato OpenAPI/Swagger", "{0} is not an OpenAPI/Swagger contract"),
    ("WSO2 no devolvió el contrato en {} s (revisa la red: algunos servidores solo responden con o sin VPN)",
     "WSO2 did not return the contract within {0} s (check the network: some servers only answer with or without VPN)"),
    ("No se pudo conectar con {}: {}", "Could not connect to {0}: {1}"),
    ("Basecamp respondió {} al pedir el token", "Basecamp answered {0} when requesting the token"),
    ("Basecamp respondió {} en {}", "Basecamp answered {0} on {1}"),
    ("Acción '{}' no existe", "Action '{0}' does not exist"),
    ("Analizador '{}' no existe", "Analyzer '{0}' does not exist"),
    ("Campo no válido para un servidor {}", "Invalid field for a {0} server"),
    ("El agente {} no está configurado", "Agent {0} is not configured"),
    ("El arranque automático no está disponible en {}", "Start at login is not available on {0}"),
    ("El tipo de entrega «{}» no se instala automáticamente", "Delivery type «{0}» cannot be installed automatically"),
    ("El tipo de entrega «{}» no tiene archivo de instrucciones conocido; añádelas a mano",
     "Delivery type «{0}» has no known instructions file; add them by hand"),
    ("Este conector necesita project_id ({})", "This connector needs project_id ({0})"),
    ("Integración '{}' no existe", "Integration '{0}' does not exist"),
    ("Los argumentos {} producen efectos externos; reenvía con confirm=true", "Arguments {0} have external effects; resend with confirm=true"),
    ("MCP '{}' no registrado", "MCP '{0}' is not registered"),
    ("No existe el artefacto {}/{}", "Artifact {0}/{1} does not exist"),
    ("No existe el paquete «{}»", "Pack «{0}» does not exist"),
    ("No existe el script {}", "Script {0} does not exist"),
    ("No existe la carpeta del proyecto: {}", "The project folder does not exist: {0}"),
    ("No existe la carpeta {}", "Folder {0} does not exist"),
    ("No existe la ruta {}", "Path {0} does not exist"),
    ("No existe {} en {}", "{0} does not exist in {1}"),
    ("No se encuentra '{}' en este equipo", "'{0}' was not found on this computer"),
    ("No se pudo exportar: {}", "Could not export: {0}"),
    ("Proyecto '{}' no existe", "Project '{0}' does not exist"),
    ("Contrato '{}' no encontrado en el grafo", "Contract '{0}' was not found in the graph"),
    ("Contrato '{}' no encontrado en el entorno '{}'", "Contract '{0}' was not found in environment '{1}'"),
    ("Herramienta MCP desconocida: {}", "Unknown MCP tool: {0}"),
    ("Tarea {} no existe", "Task {0} does not exist"),
    ("La tarea {} no existe", "Task {0} does not exist"),
    ("Tipo no ejecutable: {}", "Type cannot be run: {0}"),
    ("Ya existe el agente {}", "Agent {0} already exists"),
    ("Ya existe la tarea {} en {}", "Task {0} already exists in {1}"),
    ("Ya existe un conector con id '{}'", "A connector with id '{0}' already exists"),
    ("Ya existe una acción con id '{}'", "An action with id '{0}' already exists"),
    ("Ya existe una tarea activa con el código {}", "There is already an active task with code {0}"),
    ("Ya tienes un analizador «{}»", "You already have an analyzer «{0}»"),
    ("Zona no permitida: {}", "Area not allowed: {0}"),
    ("{} estará disponible próximamente", "{0} will be available soon"),
    ("{} está deshabilitado: no se le pueden asignar relevos (Agentes → activar).",
     "{0} is disabled: handoffs cannot be assigned to it (Agents → enable)."),
    ("{} no es un repositorio git", "{0} is not a git repository"),
    ("{} no es JSON válido; corrígelo antes de instalar ({})", "{0} is not valid JSON; fix it before installing ({1})"),
    ("«{}» está reservado", "«{0}» is reserved"),
    # Middleware de seguridad
    ("Host no local rechazado: {}", "Non-local host rejected: {0}"),
    ("Origen no permitido: {}", "Origin not allowed: {0}"),
    # Acciones propias y de repositorio
    ("Parámetro duplicado: {}", "Duplicate parameter: {0}"),
    ("El parámetro «{}» de tipo lista necesita al menos una opción", "Select parameter “{0}” needs at least one option"),
    ("Variable de entorno no válida: {}", "Invalid environment variable: {0}"),
    ("Falta el parámetro obligatorio «{}»", "Missing required parameter “{0}”"),
    ("Valor no permitido para «{}»: {}", "Value not allowed for “{0}”: {1}"),
    ("Parámetro desconocido en los argumentos: {}", "Unknown parameter in arguments: {0}"),
    ("No se encontró el secreto «{}» en el llavero", "Secret “{0}” was not found in the keychain"),
    ("No se pudo ejecutar '{}': {}", "Could not run '{0}': {1}"),
    ("Origen no válido: {}", "Invalid source: {0}"),
    ("Esta acción pertenece al proyecto '{}'", "This action belongs to project '{0}'"),
    # Perfiles declarativos de agentes y proveedores plug-and-play
    ("El id «{}» está reservado", "Id “{0}” is reserved"),
    ("El perfil integrado «{}» no se puede eliminar", "Built-in profile “{0}” cannot be deleted"),
    ("Perfil inválido: se requiere id (a-z, 0-9, -, _) y name", "Invalid profile: id (a-z, 0-9, -, _) and name are required"),
    ("Perfil «{}» no encontrado", "Profile “{0}” not found"),
    ("Tipo de entrega no reconocido: {}", "Unrecognized delivery type: {0}"),
    ("Error al consultar {}: {}", "Error querying {0}: {1}"),
    ("Error al publicar en {}: {}", "Error publishing to {0}: {1}"),
    ("{} no está configurado", "{0} is not configured"),
    ("El proveedor «{}» no soporta importar elementos", "Provider “{0}” does not support importing items"),
    ("El proveedor «{}» no soporta publicación directa desde este endpoint", "Provider “{0}” does not support direct publishing from this endpoint"),
    ("Indica un Team ID de Linear para publicar", "Provide a Linear Team ID to publish"),
    ("Indica una clave de proyecto Jira (project_key) para publicar", "Provide a Jira project key (project_key) to publish"),
    ("Notificación {} no existe", "Notification {0} does not exist"),
    ("Proyecto '{}' no tiene icono", "Project '{0}' has no icon"),
    ("No se pudo descargar desde la URL: {}", "Could not download from URL: {0}"),
    ("No se pudo clonar el repositorio: {}", "Could not clone repository: {0}"),
    ("El comando no generó ningún SKILL.md ({})", "The command did not produce any SKILL.md ({0})"),
    # Catálogo de roles de agente
    ("Ya existe un role con id «{}»", "A role with id “{0}” already exists"),
    ("Role «{}» no encontrado", "Role “{0}” not found"),
    ("No se puede modificar el role builtin «{}»", "The built-in role “{0}” cannot be modified"),
    ("No se puede borrar el role builtin «{}»", "The built-in role “{0}” cannot be deleted"),
    ("Rol no válido: {}", "Invalid role: {0}"),
    ("Rol duplicado: {}", "Duplicate role: {0}"),
    ("Metodología desconocida: {}", "Unknown methodology: {0}"),
    ("Usuario '{}' no existe", "User '{0}' does not exist"),
    ("No se pudo resolver el proyecto para este webhook", "Could not resolve project for this webhook"),
    ("Consulta rechazada: solo se permiten operaciones de lectura acotadas", "Query rejected: only bounded read-only operations are allowed"),
    ("La operación 'neighbors' requiere project_id", "Operation 'neighbors' requires project_id"),
    ("La operación 'hybrid_search' requiere una consulta de al menos 2 caracteres", "Operation 'hybrid_search' requires a query of at least 2 characters"),
    ("La consulta debe tener al menos 2 caracteres", "Query must be at least 2 characters long"),
    ("Token SSO/JWT malformado", "Malformed SSO/JWT token"),
    ("Token SSO/JWT inválido", "Invalid SSO/JWT token"),
    ("Firma JWT inválida", "Invalid JWT signature"),
    ("Sesión SSO/JWT expirada", "Expired SSO/JWT session"),
    ("Dominio de correo no autorizado por la política SSO: {}", "Email domain not authorized by SSO policy: {0}"),
    ("Versión de esquema no soportada: {}", "Unsupported schema version: {0}"),
    ("El agente '{}' no tiene una ruta MCP soportada", "Agent '{0}' does not have a supported MCP config path"),
    ("Solo se pueden instalar servidores MCP stdio o http en agentes (tipo actual: {})", "Only stdio or http MCP servers can be installed in agents (current type: {0})"),
    ("El archivo de configuración MCP del agente no es un JSON válido", "The agent MCP configuration file is not valid JSON"),
    ("Integración API Manager '{}' no encontrada", "API Manager integration '{0}' not found"),
    ("La URL base del API Manager debe empezar por http:// o https://", "The API Manager base URL must start with http:// or https://"),
    ("Indica la URL de token del proveedor de identidad (https://…)", "Specify the identity provider token URL (https://…)"),
    ("Esta integración no tiene URL base configurada para probar endpoints en vivo", "This integration has no base URL configured to test live endpoints"),
    ("La sonda solo puede llamar a la URL base de la integración ({}); no se envían credenciales a otros dominios",
     "The probe can only call the integration base URL ({0}); credentials are never sent to other domains"),
    ("El proyecto '{}' no tiene ningún API Manager o Swagger configurado", "Project '{0}' has no API Manager or Swagger configured"),
    ("Nodo '{}' no encontrado en la memoria", "Node '{0}' not found in memory"),
    ("Tarea '{}' no encontrada", "Task '{0}' not found"),
    ("Indica la tarea (código o id)", "Give the task (code or id)"),
    ("No se pudo copiar PostgreSQL con pg_dump: {}", "Could not back up PostgreSQL with pg_dump: {0}"),
    ("No se puede cerrar: depende de tareas abiertas ({}). Ciérralas antes o indica el motivo para cerrarla igualmente.",
     "Cannot close: it depends on open tasks ({0}). Close them first or give a reason to close it anyway."),
    # S2S-107: plan, complejidad y prioridad obligatorios para las tareas de los agentes
    ("Las tareas que redacta un agente llegan con plan de implementación, complejidad y prioridad ({}). Falta: {}",
     "Tasks written by an agent must include an implementation plan, complexity and priority ({0}). Missing: {1}"),
    ("El plan debe indicar la complejidad en la ficha («**Estimación, Complejidad y Prioridad:** 6 h · Complejidad "
     "**Alta** · Prioridad **Media**») ({})",
     "The plan must state the complexity in its summary («**Estimación, Complejidad y Prioridad:** 6 h · Complejidad "
     "**Alta** · Prioridad **Media**») ({0})"),
    ("{} no tiene plan de implementación: regístralo con `orch plan {} -f plan.md` (y espera la aprobación si su "
     "complejidad lo pide) antes de empezar.",
     "{0} has no implementation plan: register it with `orch plan {1} -f plan.md` (and wait for approval if its "
     "complexity requires it) before starting."),
    # S2S-108: rol requerido y hook pre-commit
    ("Rol «{}» desconocido. Roles válidos: {}", "Unknown role «{0}». Valid roles: {1}"),
    ("Nombre de base no válido: {}", "Invalid database name: {0}"),  # S2S-114
    # S2S-126: ruta de salida por conexión (los valores se traducen a su vez: ruta y motivo)
    ("Remoto «{}»: {}", "Remote “{0}”: {1}"),
    ("Conectado como {}", "Connected as {0}"),
    ("El servicio respondió {}", "The service responded {0}"),
    ("No se pudo conectar con {}. Revisa la dirección o tu conexión.",
     "Could not connect to {0}. Check the address or your connection."),
    ("Conexión «{}», salida por {}: {}", "Connection “{0}”, route {1}: {2}"),
    # Motivo concreto de un fallo de red al llamar a la API (net_reason)
    ("su certificado no es válido ({}). Si la ruta pasa por un proxy que inspecciona HTTPS, instala su certificado "
     "raíz en el sistema o confía en él en esta conexión (Probar ruta)",
     "its certificate is not valid ({0}). If the route goes through a proxy that inspects HTTPS, install its root "
     "certificate on the system or trust it in this connection (Test route)"),
    # S2S-128: certificado de confianza por conexión
    ("Conexión «{}»: el servidor presenta un certificado que no es de confianza ({})",
     "Connection “{0}”: the server presents a certificate that is not trusted ({1})"),
    ("No se pudo leer el certificado de {}: {}", "Could not read the certificate of {0}: {1}"),
    ("Confiar en ese certificado no basta: {}", "Trusting that certificate is not enough: {0}"),
    ("La clave no tiene permiso suficiente: le falta «{}»", "The token does not have enough permissions: it lacks “{0}”"),
    ("Al token de «{}» le falta el permiso «{}»", "The token of “{0}” lacks the “{1}” permission"),
    ("Al token le falta el permiso «{}»: no podrá leer merge requests ni pipelines",
     "The token lacks the “{0}” permission: it will not be able to read merge requests or pipelines"),
    ("El token no tiene el permiso «{}»: solo verá repositorios públicos",
     "The token does not have the “{0}” permission: it will only see public repositories"),
    ("la conexión se abrió, pero el servidor no completó el saludo TLS en {} s (suele ser la red de destino: VPN o "
     "cortafuegos)",
     "the connection opened, but the server did not complete the TLS handshake within {0} s (usually the "
     "destination network: VPN or firewall)"),
    ("no respondió en {} s", "did not answer within {0} s"),
    ("el proxy no permite conectar con ese servidor (respondió {}): pide que lo autoricen en el proxy o usa otra ruta "
     "para esta conexión",
     "the proxy does not allow connecting to that server (it answered {0}): ask for it to be allowed on the proxy or "
     "use another route for this connection"),
    ("el proxy no encuentra ese servidor (respondió {}): su nombre no se resuelve desde el proxy; puede que solo exista "
     "en otra red",
     "the proxy cannot find that server (it answered {0}): its name does not resolve from the proxy; it may only exist "
     "on another network"),
    ("el proxy no llega a ese servidor (respondió {}): puede que solo sea accesible desde otra red",
     "the proxy cannot reach that server (it answered {0}): it may only be reachable from another network"),
    ("el proxy no abrió la conexión con el servidor (respondió {})",
     "the proxy did not open the connection to the server (it answered {0})"),
    ("el proxy no abrió la conexión con el servidor ({})", "the proxy did not open the connection to the server ({0})"),
    ("esa red no conoce el servidor: su DNS no lo encuentra ({})",
     "that network does not know the server: its DNS cannot find it ({0})"),
    ("el DNS de esa red no responde ({})", "that network's DNS does not answer ({0})"),
    ("la VPN bloquea las consultas DNS fuera de su túnel: indica la IP del servidor en esta conexión ({})",
     "the VPN blocks DNS queries outside its tunnel: enter the server IP in this connection ({0})"),
    ("el proxy pide otro método de autenticación (ofrece: {})", "the proxy requires another authentication method (it offers: {0})"),
    ("el proxy pide usuario y contraseña (ofrece: {})", "the proxy requires a username and password (it offers: {0})"),
    ("falló el TLS ({})", "TLS failed ({0})"),
    ("no se encuentra el nombre {}", "cannot resolve the name {0}"),
    ("el proxy {} (por la red {})", "proxy {0} (through network {1})"),
    ("el proxy {}", "proxy {0}"),
    ("la red {}", "network {0}"),
    ("No se pudo pedir el permiso de administrador: {}", "Could not ask for administrator permission: {0}"),
    ("No se pudo preparar la ruta propia: {}", "Could not set up the route of its own: {0}"),
    ("La red «{}» no está en este equipo", "Network “{0}” is not on this computer"),
    ("La red «{}» no está en este equipo (¿VPN desconectada?)", "Network “{0}” is not on this computer (VPN disconnected?)"),
    ("Modo de salida desconocido: {}", "Unknown route mode: {0}"),
    ("Autenticación desconocida: {}", "Unknown authentication: {0}"),
    # Autoconfiguración, barrera de commit, bloqueos de archivos y runner (#1177, #1182, S2S-098, S2S-101, S2S-105)
    ("Agente '{}' no encontrado", "Agent '{0}' not found"),
    ("Pieza desconocida: {}", "Unknown piece: {0}"),
    ("{} requiere configuración manual de hook", "{0} requires manual hook configuration"),
    ("{} requiere configuración manual de instrucciones", "{0} requires manual instructions configuration"),
    ("Carpeta del proyecto no encontrada: {}", "Project folder not found: {0}"),
    ("Debes indicar un mensaje de commit", "You must provide a commit message"),
    ("No se permite --no-verify en la barrera de commit", "--no-verify is not allowed in the commit barrier"),
    ("Proyecto «{}» no encontrado", "Project “{0}” not found"),
    ("Ruta de repositorio inválida: {}", "Invalid repository path: {0}"),
    ("Conector no soportado: {}", "Unsupported connector: {0}"),
    ("Indica project_id", "Specify project_id"),
    ("Selecciona un proyecto para guardar la regla", "Select a project to save the rule"),
    ("Ya existe una guía o regla en {}", "A guide or rule already exists at {0}"),
    ("Debes indicar el agente solicitante", "You must specify the requesting agent"),
    ("El agente «{}» no posee la reserva activa de `{}`", "Agent “{0}” does not hold the active lock on `{1}`"),
    ("Escape de directorio ('..') no permitido: {}", "Directory traversal ('..') is not allowed: {0}"),
    ("Ruta absoluta o fuera del proyecto no permitida: {}", "Absolute path or path outside project is not allowed: {0}"),
    ("Ruta fuera del proyecto no permitida: {}", "Path outside project is not allowed: {0}"),
    ("Ruta vacía o inválida", "Empty or invalid path"),
    ("No se permite escribir reglas importadas en core-rules", "Writing imported rules into core-rules is not allowed"),
    ("Selecciona al menos una guía o regla para importar", "Select at least one guide or rule to import"),
    ("Capa no válida: {}", "Invalid layer: {0}"),
    ("Proyecto lógico '{}' no existe", "Logical project '{0}' does not exist"),
    ("Ya existe un proyecto lógico con id '{}'", "A logical project with id '{0}' already exists"),
    ("El cuerpo de la respuesta no puede estar vacío", "The reply body cannot be empty"),
    ("Indica el parámetro `agent` o la cabecera `X-Orch-Agent`", "Provide the `agent` parameter or `X-Orch-Agent` header"),
    ("La tarea «{}» no tiene ninguna issue externa vinculada", "Task “{0}” has no linked external issue"),
    ("Skill '{}' no encontrada", "Skill '{0}' not found"),
    ("El archivo TOML de configuración MCP del agente no es válido", "The agent MCP TOML configuration file is not valid"),
    ("Evento no soportado: {} (válidos: {})", "Unsupported event: {0} (valid: {1})"),
    ("Indica proveedor e identificador externo", "Specify provider and external identifier"),
    ("Proveedor no soportado: {} (válidos: {})", "Unsupported provider: {0} (valid: {1})"),
    ("Basecamp no está configurado en el llavero", "Basecamp is not configured in the keyring"),
    ("El proveedor «{}» no admite actualización de estado", "Provider “{0}” does not support status updates"),
    ("El proveedor «{}» no soporta búsqueda de issues", "Provider “{0}” does not support issue search"),
    ("El proveedor «{}» no soporta lectura de issues", "Provider “{0}” does not support reading issues"),
    ("Estado Linear «{}» no encontrado", "Linear state “{0}” not found"),
    ("Falta el token de GitLab en el llavero", "GitLab token is missing from the keyring"),
    ("Issue Linear «{}» no encontrada", "Linear issue “{0}” not found"),
    ("Jira no está configurado (url, email y token en el llavero)", "Jira is not configured (url, email and token in keyring)"),
    ("Linear no está configurado (token en el llavero)", "Linear is not configured (token in keyring)"),
    ("No hay ninguna conexión de GitLab configurada", "No GitLab connection is configured"),
    ("Slack no está configurado (webhook en el llavero)", "Slack is not configured (webhook in keyring)"),
    ("Transición Jira «{}» no encontrada (disponibles: {})", "Jira transition “{0}” not found (available: {1})"),
    ("Debes indicar project_id, author y reviewer", "You must specify project_id, author and reviewer"),
    ("El agente revisor debe ser distinto al autor", "The reviewer agent must be different from the author"),
    ("El ciclo debe estar en READY_FOR_REVIEW (actual: {})", "Cycle must be in READY_FOR_REVIEW (current: {0})"),
    ("El ciclo está en ESCALATED y requiere intervención humana", "Cycle is in ESCALATED and requires human intervention"),
    ("El ciclo ya está en ESCALATED y el bucle fue detenido", "Cycle is already in ESCALATED and the loop was stopped"),
    ("No se puede emitir veredicto en estado {}", "Cannot issue verdict in state {0}"),
    ("No se puede enviar a revisión desde el estado {}", "Cannot submit for review from state {0}"),
    ("Solo se puede retomar trabajo desde CHANGES_REQUESTED (actual: {})", "Work can only resume from CHANGES_REQUESTED (current: {0})"),
    ("Ejecución no encontrada", "Run not found"),
    ("Regla no encontrada", "Rule not found"),
    ("Vínculo no encontrado", "Link not found"),
    ("El agente «{}» no tiene un comando CLI no interactivo configurado", "Agent “{0}” has no non-interactive CLI command configured"),
    ("El ejecutor de agentes está desactivado para «{}» en el proyecto «{}». Actívalo en Ajustes › Configurar agentes.",
     "Agent runner is disabled for “{0}” in project “{1}”. Enable it in Settings › Configure agents."),
    ("Indica project_id y agent", "Specify project_id and agent"),
    ("La carpeta del proyecto no existe: {}", "Project folder does not exist: {0}"),
    ("Debes indicar target_task_id para añadir una subtarea", "You must specify target_task_id to add a subtask"),
    ("Debes indicar target_task_id para reabrir una tarea", "You must specify target_task_id to reopen a task"),
    ("Debes indicar un proyecto para crear la tarea", "You must specify a project to create the task"),
    ("El plan espera aprobación del usuario antes de avanzar.", "The plan is awaiting user approval before proceeding."),
    ("El plan tiene cambios pedidos: actualiza el plan y espera aprobación.", "The plan has requested changes: update the plan and await approval."),
    ("Transición no permitida: {} → {}. Transiciones válidas desde {}: {}. Indica force_reason para forzarla.",
     "Transition not allowed: {0} → {1}. Valid transitions from {2}: {3}. Provide force_reason to force it."),
]

_COMPILED = [(re.compile("^" + "(.+?)".join(re.escape(p) for p in es.split("{}")) + "$", re.S), en) for es, en in TEMPLATES]


def to_en(msg: str) -> str:
    """Traducción al inglés; si el mensaje no está en el catálogo se devuelve tal cual. Los valores de una plantilla
    se traducen también (p. ej. la ruta y el motivo de un fallo de salida), y los tramos unidos por « · », cada uno."""
    if msg in EXACT:
        return EXACT[msg]
    for rx, en in _COMPILED:
        m = rx.match(msg)
        if m and not any(" · " in g for g in m.groups()):
            return en.format(*(to_en(g) for g in m.groups()))
    if " · " in msg:
        return " · ".join(to_en(part) for part in msg.split(" · "))
    return msg


def lang_of(headers) -> str:
    """Idioma pedido: cabecera X-Orchestrator-Lang o, si falta, el ajuste «language»."""
    h = (headers.get("x-orchestrator-lang") or "").lower()[:2]
    if h in ("es", "en"):
        return h
    try:
        return settings.load().get("language", "es")
    except Exception:  # noqa: BLE001 - nunca romper una respuesta de error por esto
        return "es"


def localize(msg, headers):
    if lang_of(headers) != "en":
        return msg
    if isinstance(msg, str):
        return to_en(msg)
    if isinstance(msg, list):  # errores por campo (422): se traduce cada «msg»
        return [{**d, "msg": to_en(d["msg"])} if isinstance(d, dict) and isinstance(d.get("msg"), str) else d
                for d in msg]
    return msg
