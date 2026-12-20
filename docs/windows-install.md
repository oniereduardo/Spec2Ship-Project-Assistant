# Instalar Spec2Ship en Windows

Hay dos formas de instalarlo. Elige la que prefieras:

- **[Instalación automática](#instalación-automática):** un solo comando que comprueba los requisitos, te ofrece instalar los que falten y deja todo listo.
- **[Instalación manual](#instalación-manual):** los mismos pasos, uno a uno, para quien quiera controlar cada uno o si el instalador automático falla.

Requisitos: Windows 10 22H2 u 11 y PowerShell 5.1 o superior (viene con Windows). PostgreSQL 16 es opcional: sin él, Spec2Ship usa SQLite (consulta [windows-postgresql-wsl2.md](windows-postgresql-wsl2.md)).

## Instalación automática

Abre **PowerShell** (no hace falta que sea como administrador: si lo necesita, el instalador lo pide) y ejecuta:

```powershell
irm https://raw.githubusercontent.com/oniereduardo/Spec2Ship-Project-Assistant/main/install.ps1 | iex
```

El instalador:

1. Comprueba Python 3.11+, Node.js 18+, Git 2.29+, PostgreSQL 16 y WSL 2, y te ofrece instalar con `winget` lo que falte, explicando para qué sirve cada cosa. Primero te pregunta por todas y después las instala seguidas, con una barra de progreso, el tiempo que lleva cada una y lo que suele tardar (PostgreSQL, 3-6 minutos). **No cierres la ventana** aunque parezca que no avanza.
2. Deja PostgreSQL listo para Spec2Ship: te pide una contraseña para el usuario `postgres` (o genera una segura), la guarda en `%APPDATA%\postgresql\pgpass.conf`, define `PGUSER` y crea la base `spec2ship`. Si PostgreSQL ya estaba instalado y no tiene la contraseña, te deja escribirla, restablecerla o seguir con SQLite. La contraseña nunca se muestra.
3. Descarga el código en `%USERPROFILE%\.ai-orchestrator\app` y separa tus datos (configuración, reglas, artefactos y copias) en `%USERPROFILE%\.ai-orchestrator`.
4. Prepara el backend (Python) y compila el panel web.
5. Crea el comando `org` (y `orch`), un acceso directo en el Escritorio y arranca el panel en `http://127.0.0.1:8000`.

Al terminar te dice qué base de datos usará Spec2Ship y, si es SQLite, por qué.

**¿Ya tienes otro PostgreSQL?** Si otro PostgreSQL (por ejemplo, un 14 de otra aplicación) u otro programa usa el puerto 5432, el instalador te lo dice e instala PostgreSQL 16 en el primer puerto libre entre 5433 y 5440, sin tocar el que ya tenías. El puerto queda guardado en `%USERPROFILE%\.ai-orchestrator\config.json` (`"pg_port"`), y lo usan el arranque, el panel (*Ajustes › Sistema › Base de datos* lo muestra) y la desinstalación.

Si el instalador pide permisos de administrador, abre una ventana nueva y la instalación continúa en ella: la ventana original te lo indica y ya puedes cerrarla.

Si instalas WSL 2, Windows pide reiniciar: el instalador continúa solo al volver a iniciar sesión.

### Pasar a PostgreSQL más tarde o reparar una instalación a medias

Cada vez que Spec2Ship arranca (también al terminar una actualización desde el panel), comprueba PostgreSQL antes de abrir la base:

- Si PostgreSQL responde y las credenciales guardadas funcionan, crea la base `spec2ship` si falta.
- Si PostgreSQL no tiene proyectos y SQLite sí tiene datos, los copia. SQLite se conserva intacto como copia, y el panel avisa con el número de proyectos y tareas copiados.
- Si PostgreSQL ya tiene proyectos, no copia ni borra nada.
- Si algo falla, sigue con SQLite y el panel explica el motivo.

Lo único que no puede hacer solo es averiguar la contraseña de `postgres`. En ese caso, ve a **Ajustes › Sistema › Base de datos** en el panel:

- **Escribe la contraseña** y pulsa «Guardar y pasar a PostgreSQL». Spec2Ship la comprueba, la guarda en `%APPDATA%\postgresql\pgpass.conf` y se reinicia. Al arrancar copia tus datos.
- **¿No la recuerdas?** Pulsa «Restablecer la contraseña». Windows pide permiso de administrador (UAC). Spec2Ship genera una contraseña nueva, la guarda, crea la base y se reinicia. Los programas que usen la contraseña antigua de `postgres` tendrán que usar la nueva.

El navegador tiene que estar emparejado con el panel (Ajustes › General).

Desde PowerShell también puedes hacerlo, con el mismo resultado:

```powershell
powershell -ExecutionPolicy Bypass -File "$env:USERPROFILE\.ai-orchestrator\app\scripts\install-windows.ps1" -ConfigurePostgres
```

Para copiar los datos a mano, sigue el [§5 de la guía de PostgreSQL](windows-postgresql-wsl2.md#5-migrar-datos-desde-sqlite).

### Si algo falla

El instalador muestra el error en rojo, dónde está el registro y dos enlaces: uno para [informar del error](https://github.com/oniereduardo/Spec2Ship-Project-Assistant/issues/new?template=error-instalacion.yml) (con el error ya rellenado) y otro a la [instalación manual](#instalación-manual).

Al informar del error, adjunta los registros. Este comando los comprime en el Escritorio:

```powershell
Compress-Archive "$env:USERPROFILE\.ai-orchestrator\logs","$env:LOCALAPPDATA\orquestador\install_state.json" "$env:USERPROFILE\Desktop\spec2ship-logs.zip" -Force
```

| Archivo | Contenido |
| :--- | :--- |
| `logs\install-<fecha>.log` | Todo lo que mostró el instalador (`-admin.log` si se ejecutó como administrador) |
| `logs\db_switch.log` | Paso a PostgreSQL lanzado desde el panel (Ajustes › Sistema › Base de datos) |
| `logs\ultimo-paso-fallido.log` | Salida completa del paso que falló (`git`, `pip`, `npm`…) |
| `logs\install-<herramienta>.log` | Salida de `winget` al instalar esa herramienta (`postgresql`, `python`…) |
| `logs\backend.log`, `logs\backend.err.log` | Arranque del backend, si llegó a arrancar |
| `%LOCALAPPDATA%\orquestador\install_state.json` | Qué herramientas eligió instalar y en qué paso se quedó |

Puedes volver a ejecutar el comando cuando quieras: retoma lo que falte y no borra tus datos.

## Desinstalar

```powershell
powershell -ExecutionPolicy Bypass -File "$env:USERPROFILE\.ai-orchestrator\app\uninstall.ps1"
```

Quita la carpeta de datos, la entrada del `PATH`, los accesos directos, la tarea programada, el arranque automático y lo que Spec2Ship instaló en tus agentes y repositorios. Con `-KeepData` conserva tus datos; con `-DryRun` solo muestra qué quitaría. Más detalles en el [README](../README.md#desinstalar).

## Instalación manual

Usa **PowerShell** en todos los pasos. Los comandos asumen la carpeta por defecto, `%USERPROFILE%\.ai-orchestrator`.

### 1. Requisitos

Instala lo que no tengas (o descárgalo de [python.org](https://www.python.org/downloads/), [nodejs.org](https://nodejs.org/) y [git-scm.com](https://git-scm.com/download/win)):

```powershell
winget install --id Python.Python.3.12 --exact
winget install --id OpenJS.NodeJS.LTS --exact
winget install --id Git.Git --exact
```

**Cierra y vuelve a abrir PowerShell** para que reconozca los programas nuevos, y comprueba las versiones:

```powershell
py -3 --version     # 3.11 o superior
node --version      # 18 o superior
git --version   # 2.29 o superior: el repositorio usa SHA-256 y un Git anterior no puede clonarlo
```

> Si `py` no existe, usa `python`. Si `python` abre la Microsoft Store, desactiva su alias en *Configuración › Aplicaciones › Configuración avanzada de aplicaciones › Alias de ejecución de aplicaciones*.

### 2. Descargar el código

```powershell
$root = "$env:USERPROFILE\.ai-orchestrator"
git clone https://github.com/oniereduardo/Spec2Ship-Project-Assistant.git "$root\app"
cd "$root\app"
```

### 3. Backend (Python)

```powershell
py -3 -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install --upgrade pip
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

### 4. Panel web

```powershell
npm --prefix frontend ci --no-audit --no-fund
npm --prefix frontend run build
```

### 5. Arrancar

```powershell
$env:ORCH_ROOT = "$env:USERPROFILE\.ai-orchestrator"
.\start.ps1
```

Abre `http://127.0.0.1:8000`: el asistente de primer uso te guía. Para detenerlo, `.\stop.ps1`.

> Si PowerShell no deja ejecutar scripts, permítelo solo para tu usuario: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

### 6. Opcional

- **PostgreSQL 16:** créalo y conéctalo siguiendo [windows-postgresql-wsl2.md](windows-postgresql-wsl2.md). `start.ps1` lo detecta solo.
- **Comando `orch` para los agentes:** `backend\.venv\Scripts\python.exe bin\orch <comando>` desde la carpeta `app`. El instalador automático crea además `org.cmd` y `orch.cmd` en `%USERPROFILE%\.ai-orchestrator\bin` y los añade al `PATH`.
- **Actualizar:** `git pull` en la carpeta `app` y repite los pasos 3 y 4.
