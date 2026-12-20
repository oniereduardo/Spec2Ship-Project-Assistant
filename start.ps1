# Arranca el backend de Spec2Ship Project Assistant en segundo plano (Windows). Sirve también el panel compilado.
#   .\start.ps1                 solo backend → http://127.0.0.1:$env:ORCH_PORT (por defecto 8000)
#   .\start.ps1 -Dev            además el servidor de desarrollo del panel (Vite, :5173)
#   .\start.ps1 -Open           abre el panel web al terminar de arrancar
#   .\start.ps1 -PreflightOnly  ejecuta solo la validación previa (CA-06) sin levantar servicios
#   .\start.ps1 -DetectDatabaseOnly  muestra qué base usará el backend (PostgreSQL 16 o SQLite) y sale
param(
  [switch]$Dev,
  [switch]$Api,
  [switch]$Open,
  [switch]$PreflightOnly,
  [switch]$DetectDatabaseOnly,
  [Parameter(ValueFromRemainingArguments = $true)]
  [string[]]$ExtraArgs
)

$ErrorActionPreference = 'Stop'

# Normaliza banderas estilo POSIX (--dev, --api, --open, --preflight-only)
if ($ExtraArgs) {
  foreach ($arg in $ExtraArgs) {
    switch ($arg) {
      '--dev'            { $Dev = $true }
      '--api'            { $Api = $true }
      '--open'           { $Open = $true }
      '--preflight-only' { $PreflightOnly = $true }
      '--detect-database-only' { $DetectDatabaseOnly = $true }
    }
  }
}

$App = $PSScriptRoot
. (Join-Path $App 'bin/_env.ps1')  # ORCH_ROOT por defecto y los valores de $env: de la consola (S2S-132)
try {

function Test-IsWindowsPlatform {
  if ($env:OS -eq 'Windows_NT') { return $true }
  try { return [System.Runtime.InteropServices.RuntimeInformation]::IsOSPlatform([System.Runtime.InteropServices.OSPlatform]::Windows) } catch { return $true }
}

function Get-OrchStateFile {
  if ($env:ORCH_STATE_DIR) { return (Join-Path $env:ORCH_STATE_DIR 'install_state.json') }
  if ($env:LOCALAPPDATA)   { return (Join-Path $env:LOCALAPPDATA 'orquestador\install_state.json') }
  $homeDir = if ($env:USERPROFILE) { $env:USERPROFILE } else { $HOME }
  return (Join-Path $homeDir '.local/state/orquestador/install_state.json')
}

# Cabecera de marca (isotipo + «S2S Project Assistant»)
# >>> s2s-banner (generado por scripts/brand/terminal_banner.py --write; no editar a mano)
$script:S2SBannerRows = @(
  '0--0--2a-3a-3a-1ab3b-3b-3b-3b-3b-1bc3c-3c-3c-3c-3c-1cd3d-3d-3d-2d-'
  '2a-3a-3a-1ab3b-3b-3b-3b-3b-1bc1cW3W-3W-1cW3c-1cd3d-3d-3d-3d-1de3e-3e-2e-'
  '3a-1ab3b-3b-3b-3b-3b-1bc3c-3c-3c-1WL1WL1cd3d-3d-3d-3d-1de3e-3e-3e-3e-3e-0--0--0--0--2--3--3--3--3--3--3--2--0--0--2a-3a-3a-1ab3b-3b-1bc2c-0--0--2--3--3--3--3--3--3--2--'
  '3b-3b-3b-3b-3b-1bc3c-1cW1cW1cW1cW1LW1LW1dW1dW1dW1dW3e-3e-3e-3e-3e-1ef3f-0--0--0--0--3--3--0--0--0--0--1--1--0--0--1a-1a-0--0--0--0--3c-1cd0--0--3--3--0--0--0--0--1--1--'
  '3b-3b-1bW1bW3c-3c-3W-3W-3W-3W-3W-3W-3W-3W-3W-3W-3W-3W-3e-3e-1eW1fW3f-3f-0--0--0--0--3--3--0--0--0--0--0--0--0--0--0--0--0--0--0--0--3d-3d-0--0--3--3--'
  '3b-1bc1Wc1Wc1cL3c-3W-3W-3W-1Wd1Wd3W-3W-1We1We3W-3W-3W-1ef1fL1Wf1Wf3f-3f-0--0--0--0--1--3--3--3--3--3--3--2--0--0--2c-3c-3c-1cd3d-3d-1de1e-0--0--1--3--3--3--3--3--3--2--'
  '3c-3c-3c-3c-3W-3W-3W-3W-3W-3d-1de3W-3W-3e-3e-3W-3W-3W-3W-3W-3f-3f-1fg3g-0--0--0--0--0--0--0--0--0--0--3--3--0--0--3c-1cd0--0--0--0--0--0--0--0--0--0--0--0--0--0--3--3--'
  '3c-3c-3c-1cd1WL1Wd3W-3W-3W-1eW1eW3W-3W-1eW1eW3W-3W-3W-1Wf1WL1fg3g-3g-3g-0--0--0--0--2--2--0--0--0--0--3--3--0--0--3d-3d-0--0--0--0--0--0--0--0--2--2--0--0--0--0--3--3--'
  '3c-1cd3W-3W-3d-3d-3W-3W-3W-3W-3W-3W-3W-3W-3W-3W-3W-3W-1fg3g-3W-3W-3g-3g-0--0--0--0--1--3--3--3--3--3--3--1--0--0--1de3e-3e-3e-1ef3f-3f-1fg0--0--1--3--3--3--3--3--3--1--'
  '3d-3d-3d-3d-1de3e-3e-1We1We1We1Wf1Wf1Wf1Wf1Wf1Wf1Wg3g-3g-3g-3g-3g-1gh3h-'
  '1d-3d-1de3e-3e-3e-3e-3e-1ef3f-3f-3f-3f-3f-1fg3g-3g-3g-3g-3g-1gh3h-3h-1h-0--0--0--0--Pa-0a-Ra-0a-Oa-0b-Jb-0b-Eb-0c-Cc-0c-Tc-0d-0d-0d-Ad-0e-Se-0e-Se-0f-If-0f-Sf-0g-Tg-0g-Ag-0h-Nh-0h-Th-'
  '0--0--1e-3e-3e-3e-1ef3f-3f-3f-3f-3f-1fg3g-3g-3g-3g-3g-1gh3h-3h-1h-'
)
$script:S2SBannerWidth = 61
$script:S2SBannerPalette = @{
  'a' = @('147;147;248', 105)
  'b' = @('138;138;243', 105)
  'c' = @('130;130;237', 105)
  'd' = @('121;121;232', 104)
  'e' = @('112;112;227', 62)
  'f' = @('103;103;222', 62)
  'g' = @('95;95;216', 62)
  'h' = @('86;86;211', 62)
  'W' = @('255;255;255', 231)
  'L' = @('228;228;250', 255)
}
# Pinta la cabecera centrada. Solo en una consola con secuencias ANSI (no en logs, redirecciones ni con NO_COLOR).
# ORCH_BANNER=truecolor|256|off fuerza el modo; COLUMNS fija el ancho (tests). Escribe con [Console]::Write para
# que las secuencias ANSI no acaben en el registro de Start-Transcript.
function Get-S2SBannerSgr([string]$Fg, [string]$Bg, [string]$Mode) {
  $parts = foreach ($pair in @(@($Fg, '38', '39'), @($Bg, '48', '49'))) {
    if ($pair[0] -eq '-') { $pair[2] }
    elseif ($Mode -eq 'truecolor') { "$($pair[1]);2;$($script:S2SBannerPalette[$pair[0]][0])" }
    else { "$($pair[1]);5;$($script:S2SBannerPalette[$pair[0]][1])" }
  }
  return "$([char]27)[$($parts -join ';')m"
}
function Show-S2SBanner {
  $mode = $env:ORCH_BANNER
  if (-not $mode) {
    $vt = $false
    try { $vt = [bool]$Host.UI.SupportsVirtualTerminal -and -not [Console]::IsOutputRedirected } catch { }
    if (-not $vt -or $env:NO_COLOR) { return }
    $win = [Environment]::OSVersion.Platform -eq 'Win32NT'
    $mode = if ($env:COLORTERM -in @('truecolor', '24bit') -or $env:WT_SESSION) { 'truecolor' }
            elseif ($win -and [Environment]::OSVersion.Version.Build -ge 15063) { 'truecolor' }
            else { '256' }
  }
  if ($mode -eq 'off') { return }
  $cols = 80
  if ($env:COLUMNS) { $cols = [int]$env:COLUMNS } else { try { $cols = $Host.UI.RawUI.WindowSize.Width } catch { } }
  $pad = ' ' * [Math]::Max(0, [int][Math]::Floor(($cols - $script:S2SBannerWidth) / 2))
  $glyphs = @{ '0' = ' '; '1' = [string][char]0x2580; '2' = [string][char]0x2584; '3' = [string][char]0x2588 }
  $e = [char]27
  $sb = New-Object System.Text.StringBuilder
  [void]$sb.Append("`n")
  foreach ($row in $script:S2SBannerRows) {
    [void]$sb.Append($pad).Append("$e[1m")
    $cur = ''
    for ($i = 0; $i -lt $row.Length; $i += 3) {
      $g = [string]$row[$i]; $fg = [string]$row[$i + 1]; $bg = [string]$row[$i + 2]
      if ("$fg$bg" -cne $cur) { [void]$sb.Append((Get-S2SBannerSgr $fg $bg $mode)); $cur = "$fg$bg" }
      if ($glyphs.ContainsKey($g)) { [void]$sb.Append($glyphs[$g]) } else { [void]$sb.Append($g) }
    }
    [void]$sb.Append("$e[0m`n")
  }
  [void]$sb.Append("`n")
  [Console]::Write($sb.ToString())
}
# <<< s2s-banner

function Write-Utf8NoBom([string]$Path, [string]$Text) {
  $parent = Split-Path -Parent $Path
  if ($parent -and -not (Test-Path $parent)) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
  [System.IO.File]::WriteAllText($Path, $Text, (New-Object System.Text.UTF8Encoding($false)))
}

function ConvertTo-HashtableRecursive($InputObject) {
  if ($null -eq $InputObject) { return $null }
  if ($InputObject -is [System.Collections.IDictionary]) {
    $ht = @{}
    foreach ($k in $InputObject.Keys) { $ht[$k] = ConvertTo-HashtableRecursive $InputObject[$k] }
    return $ht
  }
  if ($InputObject -is [System.Management.Automation.PSCustomObject]) {
    $ht = @{}
    foreach ($p in $InputObject.PSObject.Properties) { $ht[$p.Name] = ConvertTo-HashtableRecursive $p.Value }
    return $ht
  }
  return $InputObject
}

function Compare-SemVer([string]$VersionA, [string]$VersionB) {
  $a = @([regex]::Matches([string]$VersionA, '\d+') | ForEach-Object { [int]$_.Value })
  $b = @([regex]::Matches([string]$VersionB, '\d+') | ForEach-Object { [int]$_.Value })
  while ($a.Count -lt 3) { $a += 0 }
  while ($b.Count -lt 3) { $b += 0 }
  for ($i = 0; $i -lt 3; $i++) {
    if ($a[$i] -gt $b[$i]) { return 1 }
    if ($a[$i] -lt $b[$i]) { return -1 }
  }
  return 0
}

function Test-YesResponse([string]$InputText, [bool]$DefaultYes = $true) {
  if ($null -eq $InputText) { return $DefaultYes }
  $trimmed = $InputText.Trim()
  if ($trimmed -eq '') { return $DefaultYes }
  return ($trimmed -match '^(?i)(s|si|sí|y|yes)$')
}

function Test-PythonAvailable {
  foreach ($cand in @(@{ cmd = 'py'; args = @('-3') }, @{ cmd = 'python'; args = @() }, @{ cmd = 'python3'; args = @() })) {
    if (-not (Get-Command $cand.cmd -ErrorAction SilentlyContinue)) { continue }
    $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try {
      $global:LASTEXITCODE = 0
      # Sin comillas dobles: Windows PowerShell 5.1 las elimina al pasar argumentos a programas nativos
      $out = & $cand.cmd @($cand.args + @('-c', 'import platform; print(platform.python_version())')) 2>$null
      $code = $LASTEXITCODE
      $ver = ($out | Select-Object -First 1)
      if ($code -eq 0 -and $ver -and (Compare-SemVer $ver.ToString().Trim() '3.11.0') -ge 0) {
        return $true
      }
    } catch { continue } finally { $ErrorActionPreference = $prev }
  }
  return $false
}

function Test-NodeAvailable {
  if (-not (Get-Command 'node' -ErrorAction SilentlyContinue)) { return $false }
  if (-not (Get-Command 'npm' -ErrorAction SilentlyContinue))  { return $false }
  $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  try {
    $global:LASTEXITCODE = 0
    $out = & node -v 2>$null
    $code = $LASTEXITCODE
    $raw = ($out | Select-Object -First 1)
    if ($code -ne 0 -or -not $raw) { return $false }
    return ((Compare-SemVer $raw.ToString().Trim().TrimStart('v') '18.0.0') -ge 0)
  } catch { return $false } finally { $ErrorActionPreference = $prev }
}

function Test-PostgresAvailable {
  if (Get-Command 'psql' -ErrorAction SilentlyContinue)       { return $true }
  if (Get-Command 'pg_isready' -ErrorAction SilentlyContinue) { return $true }
  if (Test-IsWindowsPlatform) {
    $pgDirs = Get-ChildItem 'C:\Program Files\PostgreSQL' -Directory -ErrorAction SilentlyContinue
    foreach ($d in $pgDirs) {
      if (Test-Path (Join-Path $d.FullName 'bin\psql.exe')) { return $true }
    }
  }
  return $false
}

# Carpeta bin de PostgreSQL: PATH o instalación estándar (EDB) en Program Files, que no se añade al PATH (S2S-081).
function Get-PostgresBinDir {
  $cmd = Get-Command 'pg_isready' -ErrorAction SilentlyContinue
  if ($cmd) { return (Split-Path -Parent $cmd.Source) }
  if (Test-IsWindowsPlatform) {
    $dirs = @(Get-ChildItem 'C:\Program Files\PostgreSQL' -Directory -ErrorAction SilentlyContinue |
      Sort-Object { [int]($_.Name -replace '[^0-9].*$', '0') } -Descending)
    # Con varias versiones instaladas, las herramientas de la que está en marcha (servicio postgresql-x64-<ver>):
    # un pg_dump más nuevo que el servidor genera volcados que la versión del servidor puede no restaurar.
    $running = @(Get-Service -Name 'postgresql*' -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'Running' } |
      ForEach-Object { ($_.Name -replace '^postgresql-(x64-)?', '') -replace '[^0-9].*$', '' })
    if ($running.Count -gt 0) {
      $dirs = @($dirs | Where-Object { $running -contains ($_.Name -replace '[^0-9].*$', '') }) + @($dirs | Where-Object { $running -notcontains ($_.Name -replace '[^0-9].*$', '') })
    }
    foreach ($d in $dirs) {
      $bin = Join-Path $d.FullName 'bin'
      if (Test-Path (Join-Path $bin 'pg_isready.exe')) { return $bin }
    }
  }
  return $null
}

# URL de PostgreSQL si el servidor responde y existe la base spec2ship; $null para seguir en SQLite.
# Nunca pide contraseña (psql -w) ni aborta: en PowerShell 5.1 la salida de error de un ejecutable nativo con
# ErrorActionPreference=Stop es un error terminante, así que se evalúa con 'Continue'. Las credenciales salen de
# PGUSER/PGPASSWORD o pgpass.conf, igual que las usará psycopg en el backend.
# Deja en $script:OrchDbReason por qué no se usa PostgreSQL (no-server, auth, role, no-db, error) (S2S-113).
$script:OrchDbReason = ''
$script:OrchDbError = ''
# S2S-117: con el backend parado, el backend decide la base (python -m app.db.migration auto): crea «spec2ship» si
# falta y copia los datos de SQLite cuando PostgreSQL está vacío. Devuelve su JSON o $null si no se pudo ejecutar
# (entonces se usa la detección con psql de Resolve-OrchDatabaseUrl).
# S2S-132: guarda «pg_port» en config.json con el propio backend (conserva el resto de claves y los permisos del archivo)
function Save-OrchConfigPgPort([int]$Port) {
  $py = Join-Path $Backend $(if (Test-IsWindowsPlatform) { '.venv\Scripts\python.exe' } else { '.venv/bin/python' })
  if (-not (Test-Path $py)) { return $false }
  $prevPref = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  Push-Location $Backend
  try {
    $global:LASTEXITCODE = 0
    & $py -c "import sys; from app.core import settings; settings.update({'pg_port': int(sys.argv[1])})" $Port 2>$null | Out-Null
    return ($LASTEXITCODE -eq 0)
  } catch {
    return $false
  } finally {
    Pop-Location
    $ErrorActionPreference = $prevPref
  }
}

function Invoke-OrchDatabaseAuto {
  if ($env:ORCH_USE_SQLITE -or $env:ORCH_DATABASE_URL) { return $null }
  $py = Join-Path $Backend $(if (Test-IsWindowsPlatform) { '.venv\Scripts\python.exe' } else { '.venv/bin/python' })
  if (-not (Test-Path $py)) { return $null }
  $prevPref = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  Push-Location $Backend
  try {
    # stdout: una línea JSON; stderr (progreso de la copia) va directo a la consola
    $lines = @(& $py -m app.db.migration auto)
    $json = $lines | Where-Object { "$_".Trim().StartsWith('{') } | Select-Object -Last 1
    if (-not $json) { return $null }
    return ($json | ConvertFrom-Json)
  } catch {
    return $null
  } finally {
    Pop-Location
    $ErrorActionPreference = $prevPref
  }
}

function Resolve-OrchDatabaseUrl {
  $script:OrchDbReason = ''; $script:OrchDbError = ''
  if ($env:ORCH_USE_SQLITE) { return $null }
  if ($env:ORCH_DATABASE_URL) { return $env:ORCH_DATABASE_URL }
  $bin = Get-PostgresBinDir
  if (-not $bin) { return $null }
  $ext = if (Test-IsWindowsPlatform) { '.exe' } else { '' }
  $pgReady = Join-Path $bin "pg_isready$ext"
  $psql = Join-Path $bin "psql$ext"
  if (-not (Test-Path $psql)) { return $null }
  $prevPref = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  $prevTimeout = $env:PGCONNECT_TIMEOUT
  if (-not $env:PGCONNECT_TIMEOUT) { $env:PGCONNECT_TIMEOUT = '3' }
  try {
    $global:LASTEXITCODE = 0
    $pgPort = $script:OrchPgPort  # S2S-132: ORCH_PG_PORT, config.json o 5432 (antes ignoraba config.json)
    & $pgReady -h localhost -p $pgPort -q 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) { $script:OrchDbReason = 'no-server'; return $null }
    $global:LASTEXITCODE = 0
    $raw = @(& $psql -w -h localhost -p $pgPort -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='spec2ship'" 2>&1)
    $code = $LASTEXITCODE
    $hasDb = ($raw | Where-Object { $_ -isnot [System.Management.Automation.ErrorRecord] } | Select-Object -First 1)
    if ($code -eq 0 -and "$hasDb".Trim() -eq '1') {
      return "postgresql+psycopg://localhost:$pgPort/spec2ship"
    }
    $script:OrchDbError = (($raw | Where-Object { $_ -is [System.Management.Automation.ErrorRecord] } | ForEach-Object { "$_" }) -join ' ').Trim()
    $script:OrchDbReason = if ($code -eq 0) { 'no-db' }
      elseif ($script:OrchDbError -match 'role ".+" does not exist|el rol .+ no existe') { 'role' }
      elseif ($script:OrchDbError -match 'password|contrase|autentifica|autentica|fe_sendauth') { 'auth' }
      else { 'error' }
    return $null
  } catch {
    $script:OrchDbReason = 'error'; $script:OrchDbError = $_.Exception.Message
    return $null
  } finally {
    $ErrorActionPreference = $prevPref
    $env:PGCONNECT_TIMEOUT = $prevTimeout
  }
}

# Por qué se usa SQLite habiendo PostgreSQL instalado y cómo arreglarlo (S2S-113)
function Get-OrchSqliteFallbackMessage {
  $pgUser = if ($env:PGUSER) { $env:PGUSER } else { $env:USERNAME }
  $why = switch ($script:OrchDbReason) {
    'no-server' { "PostgreSQL está instalado pero no responde en localhost:$($script:OrchPgPort) (¿servicio parado?)" }
    'auth'      { "PostgreSQL rechazó la contraseña del usuario «$pgUser» o no hay ninguna guardada" }
    'role'      { "PostgreSQL no tiene el usuario «$pgUser» (define PGUSER=postgres)" }
    'no-db'     { 'falta la base spec2ship en PostgreSQL' }
    default     { "PostgreSQL devolvió un error: $($script:OrchDbError)" }
  }
  $fix = "powershell -ExecutionPolicy Bypass -File `"$(Join-Path $App 'scripts\install-windows.ps1')`" -ConfigurePostgres"
  return @("• Se usa SQLite porque $why.", "  Para configurarlo, ejecuta como administrador: $fix")
}

function Register-OneShotAutoStartTask {
  if (-not (Test-IsWindowsPlatform)) { return $false }
  $taskName = 'OrchestratorAutoStart'
  try {
    $scriptPath = Join-Path $App 'start.ps1'
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$scriptPath`" -Open"
    $trigger = New-ScheduledTaskTrigger -AtLogOn
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
    Write-Host "✓ Auto-arranque temporal '$taskName' programado para el próximo inicio de sesión." -ForegroundColor Green
    return $true
  } catch {
    Write-Host "⚠ No se pudo programar el auto-arranque temporal: $($_.Exception.Message)" -ForegroundColor Yellow
    return $false
  }
}

function Clear-OneShotAutoStartTask {
  if (-not (Test-IsWindowsPlatform)) { return }
  $taskName = 'OrchestratorAutoStart'
  try {
    if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
      Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
      Write-Host "✓ Tarea temporal de auto-arranque '$taskName' eliminada tras el reinicio." -ForegroundColor Green
    }
  } catch { }
}

# ============================================================================
# CA-06: Pre-flight check contra install_state.json y herramientas requeridas
# ============================================================================

function Invoke-PreflightCheck {
  $stateFile = Get-OrchStateFile
  if (-not (Test-Path $stateFile)) {
    # Modo retrocompatible: sin install_state.json solo validamos Python >= 3.11 o venv existente
    $uvicorn = Join-Path $App 'backend\.venv\Scripts\uvicorn.exe'
    if (-not (Test-Path $uvicorn) -and -not (Test-PythonAvailable)) {
      Write-Host '✗ Pre-flight check fallido: falta Python 3.11 o superior.' -ForegroundColor Red
      return 1
    }
    return 0
  }

  $state = $null
  try {
    $raw = Get-Content -Raw -Encoding UTF8 $stateFile
    $state = ConvertTo-HashtableRecursive ($raw | ConvertFrom-Json)
  } catch {
    Write-Host "⚠ No se pudo interpretar $stateFile ($($_.Exception.Message)); continuando con validación básica." -ForegroundColor Yellow
    return 0
  }

  # 1) Limpieza de tarea temporal de auto-arranque programada antes del reinicio
  if ($state.auto_start_pending_cleanup -eq $true -and $state.wsl_pending_reboot -ne $true) {
    Clear-OneShotAutoStartTask
    $state.auto_start_pending_cleanup = $false
    $state.timestamp = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    Write-Utf8NoBom -Path $stateFile -Text ($state | ConvertTo-Json -Depth 10)
  }

  # 2) Bloqueo de arranque si WSL quedó pendiente de reinicio (CA-06)
  if ($state.wsl_pending_reboot -eq $true) {
    Write-Host ''
    Write-Host '⚠ ARRANQUE BLOQUEADO: WSL 2 está pendiente de reinicio (wsl_pending_reboot=true).' -ForegroundColor Yellow
    Write-Host '  Debes reiniciar Windows antes de iniciar Spec2Ship Project Assistant para evitar errores de virtualización y red.'
    $interactive = (-not $PreflightOnly) -and (-not $env:CI) -and ($env:ORCH_NON_INTERACTIVE -ne '1')
    try { if ([Console]::IsInputRedirected) { $interactive = $false } } catch { }

    if ($interactive) {
      $ans = Read-Host '  ¿Deseas reiniciar ahora y programar el auto-arranque de Spec2Ship al iniciar sesión? [S/n]'
      if (Test-YesResponse -InputText $ans -DefaultYes $true) {
        $state.wsl_pending_reboot = $false
        $state.auto_start_pending_cleanup = $true
        $state.timestamp = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
        Write-Utf8NoBom -Path $stateFile -Text ($state | ConvertTo-Json -Depth 10)
        Register-OneShotAutoStartTask | Out-Null
        Write-Host '→ Reiniciando Windows en 5 segundos…' -ForegroundColor Cyan
        Start-Sleep -Seconds 5
        Restart-Computer -Force
        return 0
      }
    }
    Write-Host '✗ Reinicia el sistema manualmente y vuelve a ejecutar start.ps1 o el acceso directo.' -ForegroundColor Red
    return 1
  }

  # 3) Verificar todas las herramientas seleccionadas en install_state.json
  $missing = @()
  $sel = if ($state.selected_tools -is [hashtable]) { $state.selected_tools } else { @{} }

  if ($sel.python -eq $true -and -not (Test-PythonAvailable))      { $missing += 'Python >= 3.11' }
  if ($sel.node -eq $true -and -not (Test-NodeAvailable))          { $missing += 'Node.js >= 18 + npm' }
  if ($sel.git -eq $true -and -not (Get-Command 'git' -ErrorAction SilentlyContinue)) { $missing += 'Git' }
  if ($sel.postgresql -eq $true -and -not (Test-PostgresAvailable)) { $missing += 'PostgreSQL (psql / pg_isready)' }
  if ($sel.wsl -eq $true -and (Test-IsWindowsPlatform) -and -not (Get-Command 'wsl' -ErrorAction SilentlyContinue)) { $missing += 'WSL' }

  if ($missing.Count -gt 0) {
    Write-Host ''
    Write-Host '✗ Pre-flight check fallido: faltan herramientas requeridas seleccionadas en install_state.json:' -ForegroundColor Red
    foreach ($m in $missing) { Write-Host "  - $m" -ForegroundColor Red }
    Write-Host '  Ejecuta de nuevo install.ps1 para instalar o reparar las dependencias faltantes.' -ForegroundColor Yellow
    return 1
  }

  return 0
}

if ($DetectDatabaseOnly) {
  $url = Resolve-OrchDatabaseUrl
  if ($url) { Write-Output "postgresql $url" } else { Write-Output 'sqlite' }
  # El motivo va a la salida de error: la salida normal sigue siendo una sola línea (la leen el instalador y CI)
  if (-not $url -and $script:OrchDbReason) { Get-OrchSqliteFallbackMessage | ForEach-Object { [Console]::Error.WriteLine($_) } }
  exit 0
}

$preCode = Invoke-PreflightCheck
if ($preCode -ne 0) {
  exit $preCode
}
if ($PreflightOnly) {
  Write-Host '✓ Pre-flight check completado sin bloqueos.' -ForegroundColor Green
  exit 0
}
if (-not $env:ORCH_BANNER_SHOWN) { Show-S2SBanner }

# ============================================================================
# Arranque del backend FastAPI y frontend Vite (si -Dev)
# ============================================================================

$Logs = Join-Path $env:ORCH_ROOT 'logs'; New-Item -ItemType Directory -Force -Path $Logs | Out-Null

$Backend = Join-Path $App 'backend'
$Uvicorn = Join-Path $Backend '.venv\Scripts\uvicorn.exe'
if (-not (Test-Path $Uvicorn)) {
  Write-Host '→ Creando entorno Python…'
  $py = if (Get-Command py -ErrorAction SilentlyContinue) { 'py' } else { 'python' }
  & $py -m venv (Join-Path $Backend '.venv')
  & (Join-Path $Backend '.venv\Scripts\python.exe') -m pip install -q -r (Join-Path $Backend 'requirements.txt')
}
if (-not (Test-Path $Uvicorn)) { throw "No se encontró $Uvicorn. Vuelve a ejecutar el instalador." }

# Autodetección de PostgreSQL 16 (S2S-081)
$pgBin = Get-PostgresBinDir
if ($pgBin -and (($env:PATH -split [IO.Path]::PathSeparator) -notcontains $pgBin)) {
  # El backend hereda el PATH: así encuentra pg_dump para las copias de seguridad
  $env:PATH = $pgBin + [IO.Path]::PathSeparator + $env:PATH
}
$backendUp = [bool](Test-OrchHealth)
# S2S-132: sin «pg_port» guardado (p. ej. se instaló con el PostgreSQL 16 parado o desactivado), se toma el del
# PostgreSQL 16+ que está en marcha y se guarda en config.json, donde lo lee el backend. Una ORCH_PG_PORT del usuario manda.
if (-not $backendUp -and (Test-IsWindowsPlatform) -and $env:ORCH_PG_PORT -notmatch '^\d+$' -and -not (Get-OrchConfigPgPort)) {
  $runningPg = Find-OrchRunningPgPort -Prefer $script:OrchPgPort
  if ($runningPg -and $runningPg -ne $script:OrchPgPort -and (Save-OrchConfigPgPort $runningPg)) {
    $script:OrchPgPort = $runningPg
    Write-Host "• PostgreSQL de Spec2Ship: puerto $runningPg (guardado en config.json)"
  }
}
$auto = if ($backendUp) { $null } else { Invoke-OrchDatabaseAuto }
if ($auto) {
  # S2S-117: decisión de app.db.migration auto (crea la base y copia los datos de SQLite si hace falta)
  if ($auto.engine -eq 'postgresql' -and $auto.url) {
    $env:ORCH_DATABASE_URL = [string]$auto.url
    Write-Host '• Base de datos: PostgreSQL 16 (spec2ship)'
  } elseif ($auto.message -and $auto.reason -notin @('no-server', 'forced')) {
    Write-Host "⚠ Spec2Ship usa SQLite: $($auto.message). Resuélvelo en el panel: Ajustes › Sistema › Base de datos." -ForegroundColor Yellow
  }
} elseif (-not $backendUp) {
  $dbUrl = Resolve-OrchDatabaseUrl
  if ($dbUrl) {
    $env:ORCH_DATABASE_URL = $dbUrl
    Write-Host '• Base de datos: PostgreSQL 16 (spec2ship)'
  } elseif (-not $env:ORCH_USE_SQLITE -and $pgBin) {
    # S2S-113: el motivo concreto y cómo arreglarlo, en lugar de pasar a SQLite sin explicación
    Get-OrchSqliteFallbackMessage | ForEach-Object { Write-Host $_ -ForegroundColor Yellow }
  }
}

if ($backendUp) {
  Write-Host "• Backend ya escuchando en :$($env:ORCH_PORT)"
} else {
  $proc = Start-Process -WindowStyle Hidden -PassThru -FilePath $Uvicorn `
    -ArgumentList 'app.main:app', '--host', '127.0.0.1', '--port', $env:ORCH_PORT, '--timeout-graceful-shutdown', '3' `
    -WorkingDirectory $Backend -RedirectStandardOutput (Join-Path $Logs 'backend.log') -RedirectStandardError (Join-Path $Logs 'backend.err.log')
  Set-Content -Path (Join-Path $Logs 'backend.pid') -Value $proc.Id
  Write-Host "✓ Backend  → http://127.0.0.1:$($env:ORCH_PORT)  (docs: /docs)"
}

if ($Dev) {
  Push-Location (Join-Path $App 'frontend')
  # npm ci no reescribe package-lock.json: un lock modificado bloquearía la siguiente actualización desde el panel.
  if (-not (Test-Path 'node_modules')) { npm ci --no-audit --no-fund | Out-Null }
  $fe = Start-Process -WindowStyle Hidden -PassThru -FilePath 'cmd.exe' -ArgumentList '/c', 'npm run dev' `
    -RedirectStandardOutput (Join-Path $Logs 'frontend.log') -RedirectStandardError (Join-Path $Logs 'frontend.err.log')
  Set-Content -Path (Join-Path $Logs 'frontend.pid') -Value $fe.Id
  Pop-Location
  Write-Host '✓ Frontend → http://localhost:5173'
}

# En un Windows lento (antivirus, primera importación de FastAPI) 10 s no bastan: se espera hasta 60 s.
$sw = [System.Diagnostics.Stopwatch]::StartNew()
while ($sw.Elapsed.TotalSeconds -lt 60) {
  if (Test-OrchHealth 1) { break }
  Start-Sleep -Milliseconds 1000
}
if (Test-OrchHealth) {
  Write-Host '✓ API saludable'
  if ($Open) { Start-Process "$OrchApi/" }
} else {
  $ErrLog = Join-Path $Logs 'backend.err.log'
  if (Test-Path $ErrLog) {
    Write-Host '--- últimas líneas de backend.err.log ---'
    Get-Content $ErrLog -Tail 25 | ForEach-Object { Write-Host $_ }
  }
  throw "La API no respondió en 60 s; revisa $ErrLog"
}
} finally {
  Restore-OrchEnv  # S2S-132: la consola queda como estaba; el backend ya heredó lo suyo
}
