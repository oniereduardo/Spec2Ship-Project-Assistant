# Desinstala Spec2Ship Project Assistant de este equipo (Windows). S2S-114
#   .\uninstall.ps1                  pide confirmación y lo quita todo, también tus datos (%USERPROFILE%\.ai-orchestrator)
#   .\uninstall.ps1 -KeepData        conserva la carpeta de datos (proyectos, tareas, artefactos y copias)
#   .\uninstall.ps1 -DropDatabase    borra también la base spec2ship de PostgreSQL (pide confirmación aparte)
#   .\uninstall.ps1 -DryRun          muestra qué se quitaría sin tocar nada
#   .\uninstall.ps1 -Yes             no pregunta
# Quita también la entrada del PATH, los accesos directos, la tarea programada del instalador, el arranque automático,
# los hooks e instrucciones de los agentes, el MCP de Spec2Ship y los hooks de git de la protección de commits.
# Nunca desinstala Python, Node.js, Git ni PostgreSQL.
param(
  [Alias('keep-data')][switch]$KeepData,
  [Alias('drop-database')][switch]$DropDatabase,
  [Alias('dry-run')][switch]$DryRun,
  [Alias('y')][switch]$Yes,
  [Parameter(ValueFromRemainingArguments = $true)][string[]]$ExtraArgs
)
foreach ($a in @($ExtraArgs)) {
  switch -Regex ($a) {
    '^--?keep-?data$'     { $KeepData = $true }
    '^--?drop-?database$' { $DropDatabase = $true }
    '^--?dry-?run$'       { $DryRun = $true }
    '^--?(yes|y)$'        { $Yes = $true }
    default               { if ($a) { Write-Host "Opción desconocida: $a" -ForegroundColor Yellow; exit 2 } }
  }
}

$App = $PSScriptRoot
. (Join-Path $App 'bin\_env.ps1')
try {
$Py = Join-Path $App 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $Py)) { $Py = 'python' }
$Orch = Join-Path $App 'bin\orch'
$orchArgs = @('uninstall')
if ($KeepData) { $orchArgs += '--keep-data' }

function Test-Yes([string]$Answer) { return ("$Answer".Trim() -match '^(?i)(s|si|sí|y|yes)$') }

if ($DryRun) {
  if ($DropDatabase) { $orchArgs += '--drop-database' }
  & $Py $Orch @orchArgs --dry-run
  exit $LASTEXITCODE
}

if (-not $Yes) {
  $what = if ($KeepData) { "conservando tus datos en $env:ORCH_ROOT" } else { "y BORRAR $env:ORCH_ROOT (proyectos, tareas, artefactos y copias)" }
  if (-not (Test-Yes (Read-Host "¿Desinstalar Spec2Ship de este equipo $what? [s/N]"))) { Write-Host 'Cancelado.'; exit 0 }
  if ($DropDatabase -and -not (Test-Yes (Read-Host '¿Borrar también la base spec2ship de PostgreSQL? No se puede deshacer. [s/N]'))) {
    $DropDatabase = $false
  }
}
if ($DropDatabase) { $orchArgs += '--drop-database' }

Write-Host '→ Deteniendo Spec2Ship…'
& (Join-Path $App 'stop.ps1') *> $null
# Fuera de la carpeta de datos: Windows no deja borrar una carpeta que es el directorio actual de un proceso
Set-Location $env:USERPROFILE

# Quién usa la carpeta. Además de lo que se ejecuta desde ella (el backend, su Python, npm), los procesos con una DLL
# o un .pyd cargado de ella (el Python base que lanza el python.exe del venv, p. ej. el MCP que abrió un agente) y los
# que tienen archivos abiertos: el Restart Manager de Windows, el mismo que usa el Explorador para «está en uso por…».
Add-Type -ErrorAction SilentlyContinue -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
public static class S2SFileLocks {
  [StructLayout(LayoutKind.Sequential)]
  struct RM_UNIQUE_PROCESS { public int dwProcessId; public System.Runtime.InteropServices.ComTypes.FILETIME ProcessStartTime; }
  [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
  struct RM_PROCESS_INFO {
    public RM_UNIQUE_PROCESS Process;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 256)] public string strAppName;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 64)] public string strServiceShortName;
    public int ApplicationType;
    public uint AppStatus;
    public uint TSSessionId;
    [MarshalAs(UnmanagedType.Bool)] public bool bRestartable;
  }
  [DllImport("rstrtmgr.dll", CharSet = CharSet.Unicode)]
  static extern int RmStartSession(out uint pSessionHandle, int dwSessionFlags, StringBuilder strSessionKey);
  [DllImport("rstrtmgr.dll")]
  static extern int RmEndSession(uint pSessionHandle);
  [DllImport("rstrtmgr.dll", CharSet = CharSet.Unicode)]
  static extern int RmRegisterResources(uint pSessionHandle, uint nFiles, string[] rgsFilenames, uint nApplications,
                                        RM_UNIQUE_PROCESS[] rgApplications, uint nServices, string[] rgsServiceNames);
  [DllImport("rstrtmgr.dll")]
  static extern int RmGetList(uint dwSessionHandle, out uint pnProcInfoNeeded, ref uint pnProcInfo,
                              [In, Out] RM_PROCESS_INFO[] rgAffectedApps, ref uint lpdwRebootReasons);
  public static int[] Holders(string[] files) {
    List<int> ids = new List<int>();
    uint handle;
    if (files.Length == 0 || RmStartSession(out handle, 0, new StringBuilder(64)) != 0) { return ids.ToArray(); }
    try {
      if (RmRegisterResources(handle, (uint)files.Length, files, 0, null, 0, null) != 0) { return ids.ToArray(); }
      uint needed = 0, count = 0, reasons = 0;
      int rc = RmGetList(handle, out needed, ref count, null, ref reasons);
      if (rc == 234 && needed > 0) {
        RM_PROCESS_INFO[] info = new RM_PROCESS_INFO[needed];
        count = needed;
        if (RmGetList(handle, out needed, ref count, info, ref reasons) == 0) {
          for (int i = 0; i < count; i++) { ids.Add(info[i].Process.dwProcessId); }
        }
      }
    } finally { RmEndSession(handle); }
    return ids.ToArray();
  }
}
'@

# Procesos de Spec2Ship (o que trabajan para él) que se pueden cerrar; el resto solo se nombra
$Ours = '^(python|pythonw|py|node|uvicorn|git|git-remote-https?|ssh)$'

# Este desinstalador y quien lo lanzó (p. ej. «powershell -File …\app\uninstall.ps1» desde cmd) no se tocan
$Self = @{}
$procs = @{}
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | ForEach-Object { $procs[[int]$_.ProcessId] = [int]$_.ParentProcessId }
for ($id = $PID; $id -and -not $Self.ContainsKey($id); $id = $procs[$id]) { $Self[$id] = $true }

function Get-FolderUsers([string]$Root, [switch]$Deep) {
  $found = @{}
  Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object { -not $Self.ContainsKey([int]$_.ProcessId) -and (("$($_.ExecutablePath)" -like "$Root\*") -or ("$($_.CommandLine)" -like "*$Root\*")) } |
    ForEach-Object { $found[[int]$_.ProcessId] = 'path' }
  if ($Deep) {
    foreach ($p in Get-Process -ErrorAction SilentlyContinue) {
      if ($Self.ContainsKey($p.Id) -or $found.ContainsKey($p.Id)) { continue }
      try {
        if (@($p.Modules | Where-Object { "$($_.FileName)" -like "$Root\*" }).Count -gt 0) { $found[$p.Id] = 'module' }
      } catch { }
    }
    $files = @(Get-ChildItem -LiteralPath $Root -Recurse -File -Force -ErrorAction SilentlyContinue |
               Select-Object -First 400 -ExpandProperty FullName)
    try {
      foreach ($id in [S2SFileLocks]::Holders([string[]]$files)) { if (-not $Self.ContainsKey($id) -and -not $found.ContainsKey($id)) { $found[$id] = 'file' } }
    } catch { }
  }
  return $found
}

function Stop-OurUsers([string]$Root, [hashtable]$Users) {
  # Lo que se ejecuta desde la carpeta es de Spec2Ship; lo demás, solo si es un Python, Node o git
  $others = @()
  foreach ($id in @($Users.Keys)) {
    $p = Get-Process -Id $id -ErrorAction SilentlyContinue
    if (-not $p) { continue }
    if ($Users[$id] -eq 'path' -or $p.ProcessName -match $Ours) { Stop-Process -Id $id -Force -ErrorAction SilentlyContinue }
    else { $others += $p }
  }
  return $others
}

function Format-Proc($p) {
  $t = if ($p.MainWindowTitle) { " — $($p.MainWindowTitle)" } else { '' }
  return "    $($p.ProcessName) (PID $($p.Id))$t"
}

# Antes de quitar nada: si otro programa (un editor, una terminal) tiene archivos de la carpeta abiertos, no se
# podría borrar y quedaría a medias, sin el propio desinstalador. Lo de Spec2Ship se cierra; lo demás se nombra.
if (-not $KeepData -and (Test-Path $env:ORCH_ROOT)) {
  $rootPre = (Resolve-Path $env:ORCH_ROOT).Path.TrimEnd('\')
  while ($true) {
    $others = @(Stop-OurUsers $rootPre (Get-FolderUsers $rootPre -Deep))
    if ($others.Count -gt 0) { Start-Sleep -Seconds 1; $others = @(Stop-OurUsers $rootPre (Get-FolderUsers $rootPre -Deep)) }
    if ($others.Count -eq 0) { break }
    Write-Host "⚠ Estos programas tienen abiertos archivos de ${rootPre}:" -ForegroundColor Yellow
    $others | ForEach-Object { Format-Proc $_ } | Sort-Object -Unique | ForEach-Object { Write-Host $_ }
    if ($Yes) {
      Write-Host '  Ciérralos y vuelve a ejecutar el desinstalador. No se ha quitado nada.' -ForegroundColor Yellow
      exit 1
    }
    $ans = Read-Host '  Ciérralos y pulsa Enter para seguir (o escribe n para cancelar)'
    if ("$ans".Trim() -match '^(?i)n') { Write-Host 'Cancelado. No se ha quitado nada.'; exit 0 }
  }
}

# S2S-121: la carpeta la borra este script (no un proceso aparte) para poder comprobar que no queda nada
$env:ORCH_UNINSTALL_ROOT_BY_CALLER = '1'
& $Py $Orch @orchArgs --yes
$code = $LASTEXITCODE
if ($KeepData -or -not (Test-Path $env:ORCH_ROOT)) { exit $code }

$root = (Resolve-Path $env:ORCH_ROOT).Path.TrimEnd('\')

Write-Host "→ Borrando $root…"
for ($i = 0; $i -lt 30 -and (Test-Path $root); $i++) {
  Stop-OurUsers $root (Get-FolderUsers $root -Deep:($i % 5 -eq 1)) | Out-Null
  Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
  if (Test-Path $root) { Start-Sleep -Seconds 1 }
}
if (Test-Path $root) {
  $left = Get-ChildItem -LiteralPath $root -Recurse -File -Force -ErrorAction SilentlyContinue | Select-Object -First 10 -ExpandProperty FullName
  Write-Host "⚠ No se pudo borrar ${root}: hay archivos en uso." -ForegroundColor Yellow
  $named = @(Stop-OurUsers $root (Get-FolderUsers $root -Deep) | ForEach-Object { Format-Proc $_ })
  # El resto de la desinstalación ya está hecho y la carpeta puede haber quedado a medias: solo queda borrarla a mano
  if ($named.Count) {
    Write-Host '  Los están usando estos programas. Ciérralos y borra la carpeta a mano (lo demás ya está desinstalado):' -ForegroundColor Yellow
    $named | Sort-Object -Unique | ForEach-Object { Write-Host $_ }
  } else {
    Write-Host '  Suele ser una terminal, el Explorador o un editor (VS Code, Claude Code) abiertos DENTRO de esa carpeta.' -ForegroundColor Yellow
    Write-Host '  Ciérralos y borra la carpeta a mano: lo demás ya está desinstalado.' -ForegroundColor Yellow
  }
  if ($left) {
    Write-Host '  Algunos de los archivos que quedan:'
    $left | ForEach-Object { Write-Host "    $_" }
  }
  exit 1
}
Write-Host "✓ Carpeta $root borrada"
exit $code
} finally {
  Restore-OrchEnv  # S2S-132: la consola queda como estaba
}
