# Instalador interactivo multiplataforma de Spec2Ship Project Assistant para Windows (PowerShell 5.1+ / 7+).
#
# No se ejecuta directamente: lo lanza el arranque install.ps1 (ASCII y sin BOM, para que funcione con irm | iex),
# que lo ejecuta como archivo. Este script necesita el BOM UTF-8: sin él, Windows PowerShell 5.1 lo lee como ANSI.
#
# Uso recomendado:
#   irm https://raw.githubusercontent.com/oniereduardo/Spec2Ship-Project-Assistant/main/install.ps1 | iex
#   .\install.ps1 [-Resume | --resume] [-WhatIf | --what-if] [-NoStart | --no-start] [-NoPause | --no-pause] [-NoPath | --no-path] [-Branch main]
#   .\scripts\install-windows.ps1 -ConfigurePostgres   solo deja PostgreSQL listo para Spec2Ship (contraseña, base spec2ship)
#   .\scripts\install-windows.ps1 -ConfigurePostgres -ResetPassword   igual, sin preguntas: restablece la contraseña de
#                                                    «postgres» con una generada (lo lanza el panel, Ajustes › Sistema)
#
# Variables de entorno opcionales:
#   ORCH_ROOT       carpeta de datos (por defecto %USERPROFILE%\.ai-orchestrator)
#   ORCH_REPO       repositorio Git a clonar
#   ORCH_BRANCH     rama a instalar (por defecto main)
#   ORCH_PORT       puerto del backend (se guarda en config.json)
#   ORCH_STATE_DIR  directorio alternativo para install_state.json (útil para tests aislados)
#   ORCH_NO_START=1 no arrancar al terminar
#   ORCH_NO_PAUSE=1 no esperar tecla al fallar

param(
  [switch]$Resume,
  [Alias('what-if')]
  [switch]$WhatIf,
  [Alias('no-start')]
  [switch]$NoStart,
  [Alias('no-pause')]
  [switch]$NoPause,
  [Alias('no-path')]
  [switch]$NoPath,
  [Alias('configure-postgres')]
  [switch]$ConfigurePostgres,
  [Alias('reset-password')]
  [switch]$ResetPassword,
  [string]$Branch = '',
  [Parameter(ValueFromRemainingArguments = $true)]
  [string[]]$ExtraArgs
)

$ErrorActionPreference = 'Stop'

# Normaliza argumentos estilo POSIX (--resume, --what-if, --no-start, --no-pause, --no-path, --branch <rama>)
if ($ExtraArgs) {
  for ($i = 0; $i -lt $ExtraArgs.Count; $i++) {
    switch -Regex ($ExtraArgs[$i]) {
      '^--?resume$'   { $Resume = $true }
      '^--?what-?if$'  { $WhatIf = $true }
      '^--?no-?start$' { $NoStart = $true }
      '^--?no-?pause$' { $NoPause = $true }
      '^--?no-?path$'  { $NoPath = $true }
      '^--?configure-?postgres$' { $ConfigurePostgres = $true }
      '^--?reset-?password$' { $ResetPassword = $true }
      '^--?branch$'   {
        if ($i + 1 -lt $ExtraArgs.Count) {
          $Branch = $ExtraArgs[$i + 1]
          $i++
        }
      }
    }
  }
}

# Compatibilidad con variables de entorno heredadas
if (-not $Branch) {
  $Branch = if ($env:ORCH_BRANCH) { $env:ORCH_BRANCH } else { 'main' }
}
if ($env:ORCH_NO_START -eq '1') { $NoStart = $true }
if ($env:ORCH_NO_PAUSE -eq '1') { $NoPause = $true }

function Get-OrchHomeDir {
  if ($env:USERPROFILE) { return $env:USERPROFILE }
  if ($HOME) { return $HOME }
  return [Environment]::GetFolderPath('UserProfile')
}

function Get-OrchStateDir {
  if ($env:ORCH_STATE_DIR) { return $env:ORCH_STATE_DIR }
  if ($env:LOCALAPPDATA) { return (Join-Path $env:LOCALAPPDATA 'orquestador') }
  return (Join-Path (Get-OrchHomeDir) '.local/state/orquestador')
}

$script:HomeDir   = Get-OrchHomeDir
$script:Root      = if ($env:ORCH_ROOT) { $env:ORCH_ROOT } else { Join-Path $script:HomeDir '.ai-orchestrator' }
$script:Repo      = if ($env:ORCH_REPO) { $env:ORCH_REPO } else { 'https://github.com/oniereduardo/Spec2Ship-Project-Assistant.git' }
$script:App       = Join-Path $script:Root 'app'
$script:Bin       = Join-Path $script:Root 'bin'
$script:LogDir    = Join-Path $script:Root 'logs'
# Un registro por ejecución: la ventana elevada (UAC) y los reintentos tras reiniciar no pisan el anterior
$script:LogFile   = Join-Path $script:LogDir ('install-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.log')
$script:StateDir  = Get-OrchStateDir
$script:StateFile = Join-Path $script:StateDir 'install_state.json'
# «Piped»: lanzado desde irm | iex (directamente o a través del arranque install.ps1): no se cierra la ventana al terminar
$script:Piped     = [string]::IsNullOrEmpty($PSCommandPath) -or $env:ORCH_BOOTSTRAP_PIPED -eq '1'
$script:StartedAt = Get-Date
$script:TaskResumeName = 'OrchestratorInstallResume'

$script:MinVersions = @{
  python     = '3.11.0'
  node       = '18.0.0'
  # S2S-122: el repositorio usa SHA-256; un Git anterior a 2.29 no lo entiende y «git clone» falla con
  # «protocol error: unexpected '<64 caracteres> HEAD'». Comprobado en CI (job «Git mínimo» de ci.yml).
  git        = '2.29.0'
  postgresql = '16.0.0'
}

# ============================================================================
# Utilidades base (UTF-8 sin BOM, prompts, comparador SemVer, estado JSON)
# ============================================================================

function Fail([string]$Message) {
  throw $Message
}

function Write-Info([string]$Message)    { Write-Host $Message }
function Write-Ok([string]$Message)      { Write-Host "  ✓ $Message" -ForegroundColor Green }
function Write-Warn([string]$Message)    { Write-Host "  ⚠ $Message" -ForegroundColor Yellow }
function Write-Err([string]$Message)     { Write-Host "  ✗ $Message" -ForegroundColor Red }
function Write-Section([string]$Title) {
  Write-Host ''
  Write-Host "═══ $Title ═══" -ForegroundColor Cyan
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
  if ($parent -and -not (Test-Path $parent)) {
    New-Item -ItemType Directory -Force -Path $parent | Out-Null
  }
  [System.IO.File]::WriteAllText($Path, $Text, (New-Object System.Text.UTF8Encoding($false)))
}

function Test-IsWindowsPlatform {
  if ($env:OS -eq 'Windows_NT') { return $true }
  try { return [System.Runtime.InteropServices.RuntimeInformation]::IsOSPlatform([System.Runtime.InteropServices.OSPlatform]::Windows) } catch { return $true }
}

function Test-InteractiveConsole {
  if ($env:CI -or $NoPause) { return $false }
  try { return (-not [Console]::IsInputRedirected) } catch { return $true }
}

function Test-YesResponse([string]$InputText, [bool]$DefaultYes = $true) {
  if ($null -eq $InputText) { return $DefaultYes }
  $trimmed = $InputText.Trim()
  if ($trimmed -eq '') { return $DefaultYes }
  return ($trimmed -match '^(?i)(s|si|sí|y|yes)$')
}

function Read-YesNoPrompt([string]$Question, [bool]$DefaultYes = $true) {
  $suffix = if ($DefaultYes) { '[S/n]' } else { '[s/N]' }
  if ($WhatIf) {
    Write-Host "  [WHATIF] $Question $suffix → $(if ($DefaultYes) { 'Sí (simulado)' } else { 'No (simulado)' })" -ForegroundColor DarkGray
    return $DefaultYes
  }
  if (-not (Test-InteractiveConsole)) {
    Write-Host "  (modo no interactivo) $Question $suffix → $(if ($DefaultYes) { 'Sí' } else { 'No' })" -ForegroundColor DarkGray
    return $DefaultYes
  }
  try {
    $ans = Read-Host "  $Question $suffix"
    return (Test-YesResponse -InputText $ans -DefaultYes $DefaultYes)
  } catch {
    return $DefaultYes
  }
}

function Compare-SemVer([string]$VersionA, [string]$VersionB) {
  # Devuelve 1 si A > B, 0 si A == B, -1 si A < B
  $numsA = [regex]::Matches([string]$VersionA, '\d+') | ForEach-Object { [int]$_.Value }
  $numsB = [regex]::Matches([string]$VersionB, '\d+') | ForEach-Object { [int]$_.Value }
  $a = @($numsA); while ($a.Count -lt 3) { $a += 0 }
  $b = @($numsB); while ($b.Count -lt 3) { $b += 0 }
  for ($i = 0; $i -lt 3; $i++) {
    if ($a[$i] -gt $b[$i]) { return 1 }
    if ($a[$i] -lt $b[$i]) { return -1 }
  }
  return 0
}

function Test-VersionGte([string]$Actual, [string]$Required) {
  if ([string]::IsNullOrWhiteSpace($Actual)) { return $false }
  return ((Compare-SemVer $Actual $Required) -ge 0)
}

function Get-DefaultInstallState {
  return @{
    schema_version             = 1
    selected_tools             = @{
      python     = $true
      node       = $true
      git        = $true
      postgresql = $false
      wsl        = $false
    }
    installed_tools            = @{
      python     = $false
      node       = $false
      git        = $false
      postgresql = $false
      wsl        = $false
    }
    wsl_pending_reboot         = $false
    resume_after_reboot        = $false
    auto_start_pending_cleanup = $false
    org_in_path                = $false
    launcher_created           = $false
    timestamp                  = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
  }
}

function ConvertTo-HashtableRecursive($InputObject) {
  if ($null -eq $InputObject) { return $null }
  if ($InputObject -is [System.Collections.IDictionary]) {
    $ht = @{}
    foreach ($k in $InputObject.Keys) {
      $ht[$k] = ConvertTo-HashtableRecursive $InputObject[$k]
    }
    return $ht
  }
  if ($InputObject -is [System.Management.Automation.PSCustomObject]) {
    $ht = @{}
    foreach ($prop in $InputObject.PSObject.Properties) {
      $ht[$prop.Name] = ConvertTo-HashtableRecursive $prop.Value
    }
    return $ht
  }
  if (($InputObject -is [System.Collections.IEnumerable]) -and -not ($InputObject -is [string])) {
    $arr = @()
    foreach ($item in $InputObject) {
      $arr += ,(ConvertTo-HashtableRecursive $item)
    }
    return $arr
  }
  return $InputObject
}

function Merge-InstallState([hashtable]$Base, [hashtable]$Loaded) {
  foreach ($k in $Loaded.Keys) {
    if ($Base.ContainsKey($k) -and ($Base[$k] -is [hashtable]) -and ($Loaded[$k] -is [hashtable])) {
      foreach ($subK in $Loaded[$k].Keys) {
        $Base[$k][$subK] = $Loaded[$k][$subK]
      }
    } else {
      $Base[$k] = $Loaded[$k]
    }
  }
  return $Base
}

function Load-InstallState([string]$Path = $script:StateFile) {
  $defaults = Get-DefaultInstallState
  if (-not (Test-Path $Path)) { return $defaults }
  try {
    # Sin -Depth en ConvertFrom-Json para mantener compatibilidad total con Windows PowerShell 5.1
    $raw = Get-Content -Raw -Encoding UTF8 $Path
    if ([string]::IsNullOrWhiteSpace($raw)) { return $defaults }
    $parsed = $raw | ConvertFrom-Json
    $loaded = ConvertTo-HashtableRecursive $parsed
    if ($loaded -is [hashtable]) {
      return (Merge-InstallState -Base $defaults -Loaded $loaded)
    }
  } catch {
    Write-Warn "No se pudo leer $Path ($($_.Exception.Message)); se usará el estado por defecto."
  }
  return $defaults
}

function Save-InstallState($State, [string]$Path = $script:StateFile, [switch]$ForceWrite) {
  $normalized = ConvertTo-HashtableRecursive $State
  $normalized['schema_version'] = 1
  $normalized['timestamp'] = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
  if ($WhatIf -and -not $ForceWrite) {
    Write-Host "  [WHATIF] Guardaría estado en $Path" -ForegroundColor DarkGray
    return $normalized
  }
  $json = $normalized | ConvertTo-Json -Depth 10
  Write-Utf8NoBom -Path $Path -Text $json
  return $normalized
}

# Ayuda si la instalación falla: incidencia ya rellenada y guía de instalación manual
$script:RepoWeb      = 'https://github.com/oniereduardo/Spec2Ship-Project-Assistant'
# Ancla codificada (%C3%B3 = ó): algunas terminales cortan los enlaces en caracteres no ASCII
$script:ManualDocUrl = "$script:RepoWeb/blob/main/docs/windows-install.md#instalaci%C3%B3n-manual"

function Get-InstallIssueUrl([string]$ErrorText) {
  # La ruta del perfil (con el nombre de usuario) no se publica en la incidencia
  $clean = [string]$ErrorText
  foreach ($p in @($env:USERPROFILE, $HOME) | Where-Object { $_ }) { $clean = $clean.Replace($p, '%USERPROFILE%') }
  $clean = $clean.Trim()
  if ($clean.Length -gt 600) { $clean = $clean.Substring(0, 600) + '…' }
  $short = ($clean -split "`n")[0]
  if ($short.Length -gt 80) { $short = $short.Substring(0, 80) + '…' }
  $query = [ordered]@{
    template   = 'error-instalacion.yml'
    title      = "[Instalación Windows] $short"
    so         = "Windows $([Environment]::OSVersion.Version)"
    powershell = "$($PSVersionTable.PSVersion) ($($PSVersionTable.PSEdition))"
    error      = $clean
  }
  $pairs = foreach ($k in $query.Keys) { "$k=" + [Uri]::EscapeDataString([string]$query[$k]) }
  return "$script:RepoWeb/issues/new?" + ($pairs -join '&')
}

function Show-InstallHelp([string]$ErrorText) {
  Write-Host ''
  Write-Host '  ¿Necesitas ayuda?' -ForegroundColor Cyan
  Write-Host '  · Informa del error (el formulario ya lleva el mensaje; adjunta la carpeta logs):'
  Write-Host "    $(Get-InstallIssueUrl $ErrorText)"
  Write-Host '  · O instálalo a mano, paso a paso:'
  Write-Host "    $script:ManualDocUrl"
}

function Invoke-Step([string]$What, [scriptblock]$Block) {
  if ($WhatIf) {
    Write-Host "  [WHATIF] Ejecutaría: $What" -ForegroundColor DarkGray
    return
  }
  Write-Host "  · $What…"
  $log = Join-Path ([System.IO.Path]::GetTempPath()) ('s2s-install-' + [guid]::NewGuid().ToString('N') + '.log')
  $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'; $global:LASTEXITCODE = 0
  try { & $Block *> $log; $code = $LASTEXITCODE } finally { $ErrorActionPreference = $prev }
  if ($code -ne 0) {
    Get-Content $log -Tail 40 -ErrorAction SilentlyContinue | ForEach-Object { Write-Host $_ }
    $keep = Join-Path $script:LogDir 'ultimo-paso-fallido.log'
    if (Test-Path $script:LogDir) {
      Copy-Item $log $keep -Force -ErrorAction SilentlyContinue
    }
    Remove-Item $log -ErrorAction SilentlyContinue
    throw "Falló: $What. Salida completa en $keep"
  }
  Remove-Item $log -ErrorAction SilentlyContinue
}

# ============================================================================
# Elevación UAC y persistencia del script (compatible con irm ... | iex)
# ============================================================================

function Test-IsAdmin {
  if (-not (Test-IsWindowsPlatform)) { return $false }
  try {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
  } catch {
    return $false
  }
}

function Get-PersistableInstallerPath {
  # Ruta en disco de este instalador para relanzarlo con UAC o reanudarlo tras reiniciar. El arranque install.ps1
  # siempre lo ejecuta como archivo (copia local o descargada en %LOCALAPPDATA%\orquestador\installer\).
  if ($PSCommandPath -and (Test-Path $PSCommandPath)) {
    return $PSCommandPath
  }
  $appScript = Join-Path $script:App 'scripts\install-windows.ps1'
  if (Test-Path $appScript) {
    return $appScript
  }
  Fail 'No se encuentra el instalador en disco. Ejecútalo con: irm https://raw.githubusercontent.com/oniereduardo/Spec2Ship-Project-Assistant/main/install.ps1 | iex'
}

function Request-UacElevation([string]$Reason = 'Instalar herramientas del sistema y registrar org en el PATH global') {
  if (-not (Test-IsWindowsPlatform) -or (Test-IsAdmin)) { return $false }
  Write-Warn "Se requieren privilegios de administrador para: $Reason"
  if (-not (Read-YesNoPrompt '¿Deseas elevar el instalador como Administrador ahora (UAC)?' -DefaultYes $true)) {
    Write-Info '  Continuando sin elevación (se usará configuración a nivel de usuario donde sea posible).'
    return $false
  }
  $scriptPath = Get-PersistableInstallerPath
  $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$scriptPath`"")
  if ($Resume)  { $argList += '-Resume' }
  if ($WhatIf)  { $argList += '-WhatIf' }
  if ($NoStart) { $argList += '-NoStart' }
  if ($NoPause) { $argList += '-NoPause' }
  if ($NoPath)  { $argList += '-NoPath' }
  if ($ConfigurePostgres) { $argList += '-ConfigurePostgres' }
  if ($ResetPassword) { $argList += '-ResetPassword' }
  if ($Branch)  { $argList += @('-Branch', $Branch) }

  if ($WhatIf) {
    Write-Host "  [WHATIF] Relanzaría con UAC: powershell.exe $($argList -join ' ')" -ForegroundColor DarkGray
    return $false
  }
  Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList $argList
  Write-Ok 'Instalador relanzado en una ventana con permisos de Administrador.'
  Write-Host ''
  Write-Host '  → La instalación continúa en la ventana de Administrador que se acaba de abrir.' -ForegroundColor Cyan
  Write-Host '    Sigue allí los pasos; esta ventana ya no hace nada y puedes cerrarla.' -ForegroundColor Cyan
  Write-Info "  Su registro quedará en $script:LogDir (install-<fecha>-admin.log)."
  return $true
}

function Refresh-SessionPath {
  if (-not (Test-IsWindowsPlatform)) { return }
  $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
  $user    = [Environment]::GetEnvironmentVariable('Path', 'User')
  $parts   = @($machine, $user, $script:Bin) | Where-Object { $_ }
  $env:Path = ($parts -join ';')
}

# ============================================================================
# CA-01: Escáner previo de versiones (Python, Node.js, Git, PostgreSQL, WSL)
# ============================================================================

function Find-PythonInfo {
  $candidates = @(
    @{ cmd = 'py';      args = @('-3') },
    @{ cmd = 'python';  args = @() },
    @{ cmd = 'python3'; args = @() }
  )
  $bestFound = $null
  foreach ($c in $candidates) {
    if (-not (Get-Command $c.cmd -ErrorAction SilentlyContinue)) { continue }
    $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try {
      # Sin comillas dobles: Windows PowerShell 5.1 las elimina al pasar argumentos a programas nativos
      $verOut = & $c.cmd @($c.args + @('-c', 'import platform; print(platform.python_version())')) 2>$null
      $exitCode = $LASTEXITCODE
      if ($exitCode -ne 0 -or [string]::IsNullOrWhiteSpace($verOut)) { continue }
      $ver = ($verOut | Select-Object -First 1).ToString().Trim()
      & $c.cmd @($c.args + @('-c', 'import venv')) 2>$null
      $hasVenv = ($LASTEXITCODE -eq 0)
      $info = @{
        installed = $true
        command   = $c.cmd
        args      = $c.args
        version   = $ver
        has_venv  = $hasVenv
        ok        = ((Test-VersionGte $ver $script:MinVersions.python) -and $hasVenv)
        outdated  = (-not (Test-VersionGte $ver $script:MinVersions.python))
      }
      if ($info.ok) { return $info }
      if (-not $bestFound) { $bestFound = $info }
    } catch {
      continue
    } finally {
      $ErrorActionPreference = $prev
    }
  }
  if ($bestFound) { return $bestFound }
  return @{ installed = $false; command = $null; args = @(); version = $null; has_venv = $false; ok = $false; outdated = $false }
}

function Find-NodeInfo {
  if (-not (Get-Command 'node' -ErrorAction SilentlyContinue)) {
    return @{ installed = $false; version = $null; has_npm = $false; ok = $false; outdated = $false }
  }
  $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  try {
    $raw = (& node -v 2>$null | Select-Object -First 1)
    $ver = if ($raw) { $raw.ToString().Trim().TrimStart('v') } else { '' }
    $hasNpm = [bool](Get-Command 'npm' -ErrorAction SilentlyContinue)
    $meets = Test-VersionGte $ver $script:MinVersions.node
    return @{
      installed = $true
      version   = $ver
      has_npm   = $hasNpm
      ok        = ($meets -and $hasNpm)
      outdated  = (-not $meets)
    }
  } catch {
    return @{ installed = $false; version = $null; has_npm = $false; ok = $false; outdated = $false }
  } finally {
    $ErrorActionPreference = $prev
  }
}

function Find-GitInfo {
  if (-not (Get-Command 'git' -ErrorAction SilentlyContinue)) {
    return @{ installed = $false; version = $null; ok = $false; outdated = $false }
  }
  $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  try {
    $raw = (& git --version 2>$null | Select-Object -First 1)
    $m = [regex]::Match([string]$raw, '\d+\.\d+(\.\d+)?')
    $ver = if ($m.Success) { $m.Value } else { '' }
    $meets = Test-VersionGte $ver $script:MinVersions.git
    return @{
      installed = $true
      version   = $ver
      path      = (Get-Command 'git' -ErrorAction SilentlyContinue | Select-Object -First 1).Source
      ok        = $meets
      outdated  = (-not $meets)
    }
  } catch {
    return @{ installed = $false; version = $null; ok = $false; outdated = $false }
  } finally {
    $ErrorActionPreference = $prev
  }
}

# S2S-122: por qué el Git encontrado no sirve y cómo arreglarlo (antes de llegar a un «git clone» que falla)
function Get-GitRequirementMessage($Info) {
  $min = $script:MinVersions.git
  if (-not $Info.installed) { return "Falta Git $min o superior. Instálalo desde https://git-scm.com/download/win y vuelve a ejecutar el instalador." }
  $msg = "Git $($Info.version) es anterior a $min y no puede descargar Spec2Ship (su repositorio usa SHA-256)."
  $bundled = 'C:\Program Files\Git\cmd\git.exe'
  if ($Info.path -and (Test-Path $bundled) -and ($Info.path -ne $bundled)) {
    $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $other = [regex]::Match([string](& $bundled --version 2>$null), '\d+\.\d+(\.\d+)?').Value
    $ErrorActionPreference = $prev
    if ($other -and (Test-VersionGte $other $min)) {
      return "$msg Tienes Git $other en $bundled, pero el PATH usa antes $($Info.path). Quita esa carpeta del PATH (o desinstala ese Git) y vuelve a ejecutar el instalador."
    }
  }
  return "$msg Actualízalo (winget upgrade --id Git.Git -e, o https://git-scm.com/download/win) y vuelve a ejecutar el instalador."
}

function Find-PostgresInfo {
  $psqlCmd = Get-Command 'psql' -ErrorAction SilentlyContinue
  $psqlPath = if ($psqlCmd) { $psqlCmd.Source } else { $null }
  if (Test-IsWindowsPlatform) {
    # S2S-123: la versión más nueva de Program Files, aunque el PATH tenga el psql de un PostgreSQL más antiguo
    # (con 14 y 16 instalados, el 16 recién instalado no debe verse como «desactualizado»)
    $pgDirs = Get-ChildItem 'C:\Program Files\PostgreSQL' -Directory -ErrorAction SilentlyContinue |
      Sort-Object { [int]($_.Name -replace '[^0-9].*$', '0') } -Descending
    foreach ($d in $pgDirs) {
      $cand = Join-Path $d.FullName 'bin\psql.exe'
      if (-not (Test-Path $cand)) { continue }
      if (-not $psqlPath) { $psqlPath = $cand; break }
      $pathMajor = [int]((Get-PostgresMajorFromPath $psqlPath) -replace '[^0-9].*$', '0')
      if ([int]($d.Name -replace '[^0-9].*$', '0') -gt $pathMajor) { $psqlPath = $cand }
      break
    }
  }
  if (-not $psqlPath) {
    return @{ installed = $false; version = $null; path = $null; ok = $false; outdated = $false }
  }
  $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  try {
    $raw = (& $psqlPath --version 2>$null | Select-Object -First 1)
    $m = [regex]::Match([string]$raw, '\d+(\.\d+)*')
    $ver = if ($m.Success) { $m.Value } else { '' }
    $meets = Test-VersionGte $ver $script:MinVersions.postgresql
    return @{
      installed = $true
      version   = $ver
      path      = $psqlPath
      ok        = $meets
      outdated  = (-not $meets)
    }
  } catch {
    return @{ installed = $false; version = $null; path = $null; ok = $false; outdated = $false }
  } finally {
    $ErrorActionPreference = $prev
  }
}

function Find-WslInfo {
  if (-not (Test-IsWindowsPlatform)) {
    return @{ installed = $false; version = $null; ok = $false; supported = $false }
  }
  $wslCmd = Get-Command 'wsl' -ErrorAction SilentlyContinue
  if (-not $wslCmd) {
    return @{ installed = $false; version = $null; ok = $false; supported = $true }
  }
  $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  try {
    $statusOut = (& wsl --status 2>$null)
    $ok = ($LASTEXITCODE -eq 0)
    return @{
      installed = $ok
      version   = if ($ok) { 'WSL2' } else { $null }
      ok        = $ok
      supported = $true
    }
  } catch {
    return @{ installed = $false; version = $null; ok = $false; supported = $true }
  } finally {
    $ErrorActionPreference = $prev
  }
}

function Scan-Requirements {
  return @{
    python     = Find-PythonInfo
    node       = Find-NodeInfo
    git        = Find-GitInfo
    postgresql = Find-PostgresInfo
    wsl        = Find-WslInfo
  }
}

function Show-ScanReport([hashtable]$Scan) {
  Write-Section 'Diagnóstico de requisitos del sistema (CA-01)'
  $rows = @(
    @{ name = 'Python';     key = 'python';     req = ">= $($script:MinVersions.python)";     mandatory = $true  },
    @{ name = 'Node.js';    key = 'node';       req = ">= $($script:MinVersions.node) + npm"; mandatory = $true  },
    @{ name = 'Git';        key = 'git';        req = ">= $($script:MinVersions.git)";        mandatory = $true  },
    @{ name = 'PostgreSQL'; key = 'postgresql'; req = ">= $($script:MinVersions.postgresql)"; mandatory = $false },
    @{ name = 'WSL 2';      key = 'wsl';        req = 'Windows Subsystem for Linux';          mandatory = $false }
  )
  foreach ($r in $rows) {
    $info = $Scan[$r.key]
    $tag = if ($r.mandatory) { 'obligatorio' } else { 'opcional/recomendado' }
    if ($info.ok) {
      Write-Ok ("{0,-12} {1,-12} (requerido {2}, {3})" -f $r.name, $info.version, $r.req, $tag)
    } elseif ($info.installed -and $info.outdated) {
      Write-Warn ("{0,-12} {1,-12} DESACTUALIZADO (requerido {2}, {3})" -f $r.name, $info.version, $r.req, $tag)
    } elseif ($info.installed) {
      Write-Warn ("{0,-12} {1,-12} INCOMPLETO (falta módulo venv o npm)" -f $r.name, $info.version)
    } else {
      if ($r.mandatory) {
        Write-Err ("{0,-12} NO INSTALADO (requerido {1}, {2})" -f $r.name, $r.req, $tag)
      } else {
        Write-Warn ("{0,-12} NO INSTALADO ({1}, {2})" -f $r.name, $r.req, $tag)
      }
    }
  }
}

# ============================================================================
# CA-02: Prompts educativos + instalación asistida con winget / WSL
# ============================================================================

function Get-ToolEducation([string]$Tool) {
  switch ($Tool) {
    'python' {
      return @{
        title       = 'Python 3.11+ (entorno FastAPI y CLI)'
        purpose     = 'Ejecuta el backend FastAPI, las migraciones de base de datos, el motor de grafo de memoria y el comando CLI org/orch.'
        performance = 'Python 3.11+ introduce mejoras de rendimiento del 25-60% en asyncio y parseo AST respecto a versiones anteriores.'
        url         = 'https://www.python.org/downloads/'
        winget_id   = 'Python.Python.3.12'
      }
    }
    'node' {
      return @{
        title       = 'Node.js 18+ LTS y npm (panel web React/Vite)'
        purpose     = 'Compila y sirve la interfaz gráfica interactiva de Spec2Ship (React Flow, red neuronal de arquitectura y tablero Kanban).'
        performance = 'Node.js 18+ aprovecha el motor V8 moderno y bundlers Vite rápidos para compilar el panel en segundos.'
        url         = 'https://nodejs.org'
        winget_id   = 'OpenJS.NodeJS.LTS'
      }
    }
    'git' {
      return @{
        title       = 'Git 2.x (control de versiones y análisis de repositorios)'
        purpose     = 'Clona y actualiza Spec2Ship Project Assistant, y permite a los agentes inspeccionar ramas, diffs y commits de tus proyectos.'
        performance = 'Imprescindible para detectar cambios incrementales y evitar re-analizar proyectos completos.'
        url         = 'https://git-scm.com'
        winget_id   = 'Git.Git'
      }
    }
    'postgresql' {
      return @{
        title       = 'PostgreSQL 16 (base de datos relacional recomendada)'
        purpose     = 'Almacena tareas, eventos, contratos cross-project y el grafo de memoria compartida con integridad transaccional real.'
        performance = 'Elimina bloqueos de escritura concurrente de SQLite cuando varios agentes trabajan en paralelo y habilita índices JSONB/CTE rápidos.'
        url         = 'https://www.postgresql.org/download/windows/'
        winget_id   = 'PostgreSQL.PostgreSQL.16'
      }
    }
    'wsl' {
      return @{
        title       = 'WSL 2 — Windows Subsystem for Linux (opcional)'
        purpose     = 'Permite ejecutar herramientas Linux, scripts Bash, PostgreSQL 16 nativo en Linux y contenedores directamente desde Windows.'
        performance = 'Mejora notablemente el rendimiento de I/O en repositorios grandes y la compatibilidad con agentes CLI orientados a Unix.'
        url         = 'https://learn.microsoft.com/windows/wsl/install'
        winget_id   = $null
      }
    }
  }
}

function Show-ToolEducation([string]$Tool, [string]$Reason = 'no está instalado') {
  $edu = Get-ToolEducation $Tool
  Write-Host ''
  Write-Host "  ┌─ $($edu.title) ($Reason)" -ForegroundColor Yellow
  Write-Host "  │  ¿Para qué sirve?: $($edu.purpose)"
  Write-Host "  │  Rendimiento:      $($edu.performance)"
  Write-Host "  └─ Descarga manual:  $($edu.url)" -ForegroundColor DarkGray
}

# Tiempo habitual de cada instalación con winget, para la barra de progreso (S2S-113)
$script:ToolSeconds = @{ git = 90; node = 90; python = 120; postgresql = 300 }
$script:ToolTimeText = @{ git = '1-2 min'; node = '1-2 min'; python = '1-3 min'; postgresql = '3-6 min' }
# winget: «ya instalado» o «sin actualización aplicable» no son fallos
$script:WingetOkCodes = @(0, -1978335189, -1978335135)
# S2S-122: herramientas instaladas pero antiguas: «winget install» respondería «ya instalado» sin actualizar
$script:UpgradeTools = @()
# winget upgrade sin nada que hacer: el paquete no lo instaló winget (-1978335212) o no ve actualización (-1978335189)
$script:WingetUpgradeFallbackCodes = @(-1978335212, -1978335189)

function Format-Elapsed([int]$Seconds) {
  if ($Seconds -lt 60) { return "$Seconds s" }
  return ('{0} min {1:D2} s' -f [math]::Floor($Seconds / 60), ($Seconds % 60))
}

# Avanza en línea recta hasta el 90 % en el tiempo habitual y después se acerca al 95 % sin llegar:
# el 100 % solo se muestra cuando winget termina de verdad.
function Get-EstimatedPercent([double]$Elapsed, [double]$Expected) {
  if ($Expected -le 0 -or $Elapsed -le 0) { return 0 }
  if ($Elapsed -le $Expected) { return [int][math]::Floor(90 * $Elapsed / $Expected) }
  return [int][math]::Min(94, 90 + [math]::Floor(5 * (1 - [math]::Exp(-($Elapsed - $Expected) / $Expected))))
}

# Comillas para la línea de comandos de Windows (Start-Process une los argumentos sin citarlos en PowerShell 5.1)
function ConvertTo-CmdArg([string]$Value) {
  if ($Value -notmatch '[\s"]') { return $Value }
  return '"' + ($Value -replace '"', '\"') + '"'
}

# Opciones del instalador de EDB para una instalación desatendida con contraseña conocida. La contraseña va en un
# archivo de opciones temporal (no en la línea de comandos, que ven otros procesos); se borra al terminar.
function New-PostgresOptionFile([string]$Password) {
  $file = Join-Path ([System.IO.Path]::GetTempPath()) ('s2s-pg-' + [guid]::NewGuid().ToString('N') + '.ini')
  Write-Utf8NoBom -Path $file -Text ("superpassword=$Password`nserverport=$($script:PgPort)`n")
  return $file
}

function Install-ToolWithWinget {
  param(
    [string]$Tool,
    [int]$Index = 1,
    [int]$Total = 1,
    [int]$HeartbeatSeconds = 30,
    [int]$PollMilliseconds = 1000,
    [switch]$NoUpgrade
  )
  $edu = Get-ToolEducation $Tool
  $verb = if (-not $NoUpgrade -and $script:UpgradeTools -contains $Tool) { 'upgrade' } else { 'install' }
  if (-not $edu.winget_id) { return $false }
  $timeText = $script:ToolTimeText[$Tool]
  if ($WhatIf) {
    Write-Host "  [WHATIF] Ejecutaría: winget $verb --id $($edu.winget_id) --exact --accept-source-agreements --accept-package-agreements ($timeText)" -ForegroundColor DarkGray
    return $true
  }
  if (-not (Get-Command 'winget' -ErrorAction SilentlyContinue)) {
    Write-Warn "winget no está disponible en este equipo. Instala $($edu.title) manualmente desde: $($edu.url)"
    return $false
  }
  $wingetArgs = @($verb, '--id', $edu.winget_id, '--exact', '--source', 'winget',
    '--accept-source-agreements', '--accept-package-agreements')
  $optionFile = $null
  if ($Tool -eq 'postgresql' -and $script:PgNewPassword) {
    $optionFile = New-PostgresOptionFile $script:PgNewPassword
    $wingetArgs += @('--override', "--mode unattended --unattendedmodeui none --optionfile `"$optionFile`"")
  } else {
    $wingetArgs += '--silent'
  }
  $logDir = if (Test-Path $script:LogDir) { $script:LogDir } else { [System.IO.Path]::GetTempPath() }
  $log = Join-Path $logDir "install-$Tool.log"
  $errLog = Join-Path $logDir "install-$Tool.err.log"
  $expected = [double]$script:ToolSeconds[$Tool]
  $titleShort = ($edu.title -split ' \(')[0]

  Write-Host ''
  $doing = if ($verb -eq 'upgrade') { 'Actualizando' } else { 'Instalando' }
  Write-Host "  → $doing $titleShort ($Index de $Total) con winget · suele tardar $timeText." -ForegroundColor Cyan
  Write-Host '    No cierres esta ventana: aunque no veas cambios, la instalación sigue en marcha.' -ForegroundColor Yellow
  $started = Get-Date
  $code = 1
  try {
    $argLine = ($wingetArgs | ForEach-Object { ConvertTo-CmdArg $_ }) -join ' '
    $proc = Start-Process -FilePath 'winget' -ArgumentList $argLine -NoNewWindow -PassThru `
      -RedirectStandardOutput $log -RedirectStandardError $errLog
    $null = $proc.Handle  # PowerShell 5.1: sin leer Handle, ExitCode queda vacío al terminar
    $lastBeat = 0
    while (-not $proc.HasExited) {
      $elapsed = [int]((Get-Date) - $started).TotalSeconds
      $pct = Get-EstimatedPercent $elapsed $expected
      $overall = [int][math]::Floor((($Index - 1) + $pct / 100) / $Total * 100)
      Write-Progress -Id 1 -Activity 'Instalando herramientas' -Status "$titleShort ($Index de $Total) · $overall %" -PercentComplete $overall
      Write-Progress -Id 2 -ParentId 1 -Activity "Instalando $titleShort" `
        -Status "$pct % · $(Format-Elapsed $elapsed) · suele tardar $timeText · No cierres esta ventana" -PercentComplete $pct
      if ($elapsed - $lastBeat -ge $HeartbeatSeconds) {
        $lastBeat = $elapsed
        Write-Host "    … $titleShort · $pct % · $(Format-Elapsed $elapsed) (suele tardar $timeText)" -ForegroundColor DarkGray
      }
      Start-Sleep -Milliseconds $PollMilliseconds
    }
    $proc.WaitForExit()
    $code = $proc.ExitCode
  } finally {
    if ($optionFile) { Remove-Item $optionFile -Force -ErrorAction SilentlyContinue }
    Write-Progress -Id 2 -ParentId 1 -Activity "Instalando $titleShort" -Completed
  }
  $overallDone = [int][math]::Floor($Index / $Total * 100)
  Write-Progress -Id 1 -Activity 'Instalando herramientas' -Status "$titleShort ($Index de $Total) · $overallDone %" -PercentComplete $overallDone
  if ($Index -ge $Total) { Write-Progress -Id 1 -Activity 'Instalando herramientas' -Completed }
  Refresh-SessionPath
  $took = Format-Elapsed ([int]((Get-Date) - $started).TotalSeconds)
  if ($verb -eq 'upgrade' -and $script:WingetUpgradeFallbackCodes -contains [int]$code) {
    # No lo instaló winget o no ve actualización: se instala la versión actual de Git for Windows
    Write-Info "    winget no puede actualizar esa instalación ($code); se instala la versión actual."
    return (Install-ToolWithWinget -Tool $Tool -Index $Index -Total $Total -HeartbeatSeconds $HeartbeatSeconds `
      -PollMilliseconds $PollMilliseconds -NoUpgrade)
  }
  $ok = $script:WingetOkCodes -contains [int]$code
  if ($ok) {
    Write-Ok "$titleShort instalado · 100 % · $took."
  } else {
    Write-Warn "winget devolvió el código $code para $($edu.winget_id) tras $took. Puedes instalarlo manualmente en $($edu.url)."
    Get-Content $log, $errLog -Tail 15 -ErrorAction SilentlyContinue | ForEach-Object { Write-Host "    $_" -ForegroundColor DarkGray }
    Write-Info "    Registro completo: $log"
  }
  return $ok
}

# Instala con winget, en orden, las herramientas aceptadas; devuelve las que quedaron instaladas.
function Install-ToolQueue([string[]]$Tools) {
  $done = @()
  if (-not $Tools -or $Tools.Count -eq 0) { return $done }
  $names = ($Tools | ForEach-Object { (((Get-ToolEducation $_).title) -split ' \(')[0] }) -join ', '
  Write-Section "Instalando $($Tools.Count) herramienta(s): $names"
  for ($i = 0; $i -lt $Tools.Count; $i++) {
    if (Install-ToolWithWinget -Tool $Tools[$i] -Index ($i + 1) -Total $Tools.Count) { $done += $Tools[$i] }
  }
  return $done
}

# ============================================================================
# S2S-113: PostgreSQL configurado de verdad (contraseña, credenciales guardadas, base spec2ship)
# ============================================================================

$script:PgNewPassword = $null
$script:DbResult = $null
# S2S-123: puerto del PostgreSQL de Spec2Ship. 5432 salvo que otro PostgreSQL (u otro programa) ya lo ocupe: entonces
# PostgreSQL 16 se instala en el primer puerto libre de 5433-5440 y el puerto se guarda en config.json («pg_port»),
# donde lo leen start.ps1 (bin\_env.ps1), el backend y el panel. El PostgreSQL que ya había no se toca.
$script:PgPort = 5432
$script:PgPortCandidates = 5433..5440

function Get-OrchPgUrl { return "postgresql+psycopg://localhost:$($script:PgPort)/spec2ship" }

function Get-SavedPgPort {
  if ($env:ORCH_PG_PORT -match '^\d+$') { return [int]$env:ORCH_PG_PORT }
  $cfgPath = Join-Path $script:Root 'config.json'
  if (Test-Path $cfgPath) {
    try { $v = (Get-Content -Raw -Encoding UTF8 $cfgPath | ConvertFrom-Json).pg_port; if ($v) { return [int]$v } } catch { }
  }
  return 5432
}

# Guarda el puerto en config.json (conserva el resto de claves) y lo exporta para los pasos siguientes.
function Save-OrchPgPort([int]$Port) {
  $script:PgPort = $Port
  $env:ORCH_PG_PORT = [string]$Port
  if ($WhatIf) { return }
  $cfgPath = Join-Path $script:Root 'config.json'
  $cfg = $null
  if (Test-Path $cfgPath) { try { $cfg = Get-Content -Raw -Encoding UTF8 $cfgPath | ConvertFrom-Json } catch { $cfg = $null } }
  if (-not $cfg) {
    if ($Port -eq 5432) { return }  # nada que guardar: 5432 es el valor por defecto
    $cfg = [pscustomobject]@{}
  }
  if ($cfg.PSObject.Properties['pg_port'] -and [int]$cfg.pg_port -eq $Port) { return }
  New-Item -ItemType Directory -Force -Path $script:Root | Out-Null
  $cfg | Add-Member -Force -NotePropertyName pg_port -NotePropertyValue $Port
  Write-Utf8NoBom -Path $cfgPath -Text ($cfg | ConvertTo-Json -Depth 10)
}

# Qué escucha en un puerto TCP local: @{ pid; name; path } o $null si está libre.
function Get-PortListener([int]$Port) {
  if (-not (Test-IsWindowsPlatform)) { return $null }
  $c = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue | Select-Object -First 1
  if (-not $c) { return $null }
  $proc = Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue
  $path = if ($proc) { try { $proc.Path } catch { $null } } else { $null }
  return @{ pid = [int]$c.OwningProcess; name = $(if ($proc) { $proc.ProcessName } else { '?' }); path = $path }
}

# Versión mayor de un PostgreSQL a partir de la ruta de su postgres.exe (…\PostgreSQL\14\bin\postgres.exe → '14').
function Get-PostgresMajorFromPath([string]$Path) {
  $m = [regex]::Match([string]$Path, '[\\/]PostgreSQL[\\/](\d+(\.\d+)?)[\\/]', 'IgnoreCase')
  if ($m.Success) { return $m.Groups[1].Value }
  return ''
}

# Elige el puerto para un PostgreSQL 16 nuevo: 5432 si está libre; si no, el primero libre de 5433-5440 ($null si no
# queda ninguno). Explica qué ocupa el 5432.
function Select-PostgresPort {
  $owner = Get-PortListener 5432
  if (-not $owner) { return 5432 }
  $free = $script:PgPortCandidates | Where-Object { -not (Get-PortListener $_) } | Select-Object -First 1
  $isPg = ("$($owner.name)" -match '^postgres') -or ("$($owner.path)" -match 'postgres')
  $what = if ($isPg) {
    $ver = Get-PostgresMajorFromPath $owner.path
    if ($ver) { "PostgreSQL $ver" } else { 'otro PostgreSQL' }
  } else { "el programa «$($owner.name)»" }
  if (-not $free) {
    Write-Warn "El puerto 5432 lo usa $what y los puertos 5433-5440 también están ocupados: PostgreSQL 16 no tiene dónde escuchar."
    return $null
  }
  Write-Info "  Ya hay $what en el puerto 5432: PostgreSQL 16 se instalará en el puerto $free y no se tocará lo que ya tienes."
  return [int]$free
}

# Puerto en el que escucha de verdad un servicio en marcha: el de su proceso (pg_ctl) o el de sus hijos (postgres.exe).
function Get-ServiceListenPort([string]$Name) {
  if (-not (Test-IsWindowsPlatform)) { return $null }
  $svcPid = (Get-CimInstance Win32_Service -Filter "Name='$Name'" -ErrorAction SilentlyContinue).ProcessId
  if (-not $svcPid) { return $null }
  $pids = @([int]$svcPid) + @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$svcPid" -ErrorAction SilentlyContinue |
    ForEach-Object { [int]$_.ProcessId })
  $c = Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $pids -contains $_.OwningProcess } |
    Sort-Object LocalPort | Select-Object -First 1
  if ($c) { return [int]$c.LocalPort }
  return $null
}

# Servicios de PostgreSQL de Windows con su versión, carpeta de datos y puerto: el que escucha si está en marcha, si no
# el de postgresql.conf. «port» queda vacío si no se sabe (nunca se supone 5432: pisaría el puerto elegido, S2S-123).
function Get-PostgresServices {
  if (-not (Test-IsWindowsPlatform)) { return @() }
  $list = @()
  foreach ($svc in @(Get-Service -Name 'postgresql*' -ErrorAction SilentlyContinue)) {
    $image = [string](Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Services\$($svc.Name)" -ErrorAction SilentlyContinue).ImagePath
    $data = [regex]::Match($image, '-D\s+"([^"]+)"').Groups[1].Value
    $ver = Get-PostgresMajorFromPath $image
    if (-not $ver) { $ver = ($svc.Name -replace '^postgresql-(x64-)?', '') -replace '[^0-9.].*$', '' }
    $port = if ("$($svc.Status)" -eq 'Running') { Get-ServiceListenPort $svc.Name } else { $null }
    $conf = if ($data) { Join-Path $data 'postgresql.conf' } else { '' }
    if (-not $port -and $conf -and (Test-Path $conf)) {
      $line = Get-Content $conf -ErrorAction SilentlyContinue | Where-Object { $_ -match '^\s*port\s*=\s*(\d+)' } | Select-Object -Last 1
      if ($line -and $line -match '^\s*port\s*=\s*(\d+)') { $port = [int]$Matches[1] }
    }
    $major = 0; [void][int]::TryParse(($ver -split '\.')[0], [ref]$major)
    $list += [pscustomobject]@{ name = $svc.Name; status = "$($svc.Status)"; major = $major; data = $data; port = $port }
  }
  return $list
}

# Puerto del PostgreSQL 16 o posterior ya instalado (el más nuevo); $null si no hay ninguno.
# Con varios PostgreSQL >= 16 (p. ej. un 17 parado que trae el equipo), manda el que está en marcha, luego el del
# puerto elegido y por último la versión más alta: un servicio parado nunca impone su puerto.
function Get-InstalledPostgresPort {
  $pg = Get-PostgresServices | Where-Object { $_.major -ge 16 -and $_.port } |
    Sort-Object @{ Expression = { $_.status -eq 'Running' }; Descending = $true },
                @{ Expression = { [int]$_.port -eq [int]$script:PgPort }; Descending = $true },
                @{ Expression = { $_.major }; Descending = $true } |
    Select-Object -First 1
  if ($pg -and $pg.port) { return [int]$pg.port }
  return $null
}

# Antes de configurar PostgreSQL: usa el puerto real del PostgreSQL 16 instalado (si lo hay) y lo guarda.
function Sync-OrchPgPort {
  $installed = Get-InstalledPostgresPort
  $port = if ($installed) { $installed } else { $script:PgPort }
  if ($port -ne 5432) { Write-Info "  PostgreSQL de Spec2Ship: puerto $port." }
  Save-OrchPgPort $port
}
$script:PgReadyWaitSeconds = 30  # tras instalar, el servicio tarda unos segundos en aceptar conexiones

function New-RandomPassword([int]$Length = 24) {
  $chars = 'abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'
  $bytes = New-Object byte[] $Length
  $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
  try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
  return -join ($bytes | ForEach-Object { $chars[$_ % $chars.Length] })
}

function Read-SecretText([string]$Prompt) {
  $sec = Read-Host $Prompt -AsSecureString
  if (-not $sec -or $sec.Length -eq 0) { return '' }
  $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
  try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
}

# Contraseña del usuario «postgres» para una instalación nueva: la elige el usuario o se genera una segura.
# Nunca se muestra: Spec2Ship la guarda en pgpass.conf.
function Read-NewPostgresPassword {
  if ($WhatIf -or -not (Test-InteractiveConsole)) { return (New-RandomPassword) }
  Write-Info '  Contraseña del usuario «postgres» de PostgreSQL. Pulsa Enter para que Spec2Ship genere una segura;'
  Write-Info '  la guardará en tu perfil (pgpass.conf) para no pedírtela nunca más.'
  for ($i = 0; $i -lt 3; $i++) {
    $a = Read-SecretText '  Contraseña (Enter = generar)'
    if (-not $a) { Write-Ok 'Se generará una contraseña segura.'; return (New-RandomPassword) }
    $b = Read-SecretText '  Repítela'
    if ($a -ceq $b) { return $a }
    Write-Warn 'Las contraseñas no coinciden. Prueba otra vez.'
  }
  Write-Warn 'Se generará una contraseña segura.'
  return (New-RandomPassword)
}

# Carpeta bin de PostgreSQL: PATH o instalación estándar de EDB en Program Files (prefiere la versión en marcha).
function Get-OrchPostgresBin {
  $cmd = Get-Command 'pg_isready' -ErrorAction SilentlyContinue
  if (-not (Test-IsWindowsPlatform)) { if ($cmd) { return (Split-Path -Parent $cmd.Source) } else { return $null } }
  # S2S-123: con un PostgreSQL antiguo en el PATH, las herramientas del 16 de Program Files tienen prioridad
  $pg16 = Get-ChildItem 'C:\Program Files\PostgreSQL' -Directory -ErrorAction SilentlyContinue |
    Where-Object { [int]($_.Name -replace '[^0-9].*$', '0') -ge 16 -and (Test-Path (Join-Path $_.FullName 'bin\pg_isready.exe')) } |
    Sort-Object { [int]($_.Name -replace '[^0-9].*$', '0') } -Descending | Select-Object -First 1
  if ($pg16) { return (Join-Path $pg16.FullName 'bin') }
  if ($cmd) { return (Split-Path -Parent $cmd.Source) }
  $dirs = @(Get-ChildItem 'C:\Program Files\PostgreSQL' -Directory -ErrorAction SilentlyContinue |
    Sort-Object { [int]($_.Name -replace '[^0-9].*$', '0') } -Descending)
  $running = @(Get-Service -Name 'postgresql*' -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'Running' } |
    ForEach-Object { ($_.Name -replace '^postgresql-(x64-)?', '') -replace '[^0-9].*$', '' })
  if ($running.Count -gt 0) {
    $dirs = @($dirs | Where-Object { $running -contains ($_.Name -replace '[^0-9].*$', '') }) +
      @($dirs | Where-Object { $running -notcontains ($_.Name -replace '[^0-9].*$', '') })
  }
  foreach ($d in $dirs) {
    $bin = Join-Path $d.FullName 'bin'
    if (Test-Path (Join-Path $bin 'pg_isready.exe')) { return $bin }
  }
  return $null
}

function Get-PgTool([string]$Bin, [string]$Name) {
  $ext = if (Test-IsWindowsPlatform) { '.exe' } else { '' }
  return (Join-Path $Bin "$Name$ext")
}

function Get-PostgresService {
  if (-not (Test-IsWindowsPlatform)) { return $null }
  # S2S-123: con varias versiones, el servicio que escucha en el puerto de Spec2Ship (nunca el PostgreSQL ajeno)
  $mine = Get-PostgresServices | Where-Object { $_.port -eq $script:PgPort } | Sort-Object major -Descending | Select-Object -First 1
  if ($mine) { return (Get-Service -Name $mine.name -ErrorAction SilentlyContinue) }
  $all = @(Get-Service -Name 'postgresql*' -ErrorAction SilentlyContinue | Sort-Object Name -Descending)
  if ($all.Count -eq 0) { return $null }
  $run = @($all | Where-Object { $_.Status -eq 'Running' })
  if ($run.Count -gt 0) { return $run[0] }
  return $all[0]
}

# Arranca el servicio si una instalación interrumpida (o un reinicio) lo dejó parado.
function Start-PostgresServiceIfStopped {
  $svc = Get-PostgresService
  if (-not $svc -or $svc.Status -eq 'Running') { return }
  if (-not (Test-IsAdmin)) {
    Write-Warn "El servicio $($svc.Name) está parado y arrancarlo necesita permisos de administrador."
    return
  }
  try {
    Start-Service -Name $svc.Name -ErrorAction Stop
    Write-Ok "Servicio $($svc.Name) arrancado."
  } catch {
    Write-Warn "No se pudo arrancar el servicio $($svc.Name): $($_.Exception.Message)"
  }
}

function Wait-PostgresReady([string]$Bin, [int]$Seconds = 30) {
  $ready = Get-PgTool $Bin 'pg_isready'
  $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  try {
    for ($i = 0; $i -lt $Seconds; $i++) {
      $global:LASTEXITCODE = 0
      & $ready -h localhost -p $script:PgPort -q 2>$null | Out-Null
      if ($LASTEXITCODE -eq 0) { return $true }
      Start-Sleep -Seconds 1
    }
    return $false
  } finally { $ErrorActionPreference = $prev }
}

# Ejecuta psql sin pedir nunca contraseña (-w). Con -Password la pasa por el entorno de este proceso (PGPASSWORD),
# nunca por la línea de comandos. Devuelve @{ code; out; err }.
function Invoke-OrchPsql {
  param([string]$Bin, [string]$User, [string]$Database = 'postgres', [string]$Sql, [string]$Password, [string]$StdinSql)
  $psql = Get-PgTool $Bin 'psql'
  $prevPwd = $env:PGPASSWORD; $prevTimeout = $env:PGCONNECT_TIMEOUT; $prevEnc = $env:PGCLIENTENCODING
  $prevOut = $OutputEncoding
  $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  try {
    if ($Password) { $env:PGPASSWORD = $Password }
    # Windows PowerShell 5.1 manda ASCII por la tubería a los ejecutables: una contraseña con tildes se estropearía
    if ($StdinSql) { $OutputEncoding = New-Object System.Text.UTF8Encoding $false; $env:PGCLIENTENCODING = 'UTF8' }
    if (-not $env:PGCONNECT_TIMEOUT) { $env:PGCONNECT_TIMEOUT = '5' }
    $global:LASTEXITCODE = 0
    $psqlArgs = @('-w', '-h', 'localhost', '-p', [string]$script:PgPort, '-U', $User, '-d', $Database, '-v', 'ON_ERROR_STOP=1', '-tA')
    if ($StdinSql) { $raw = @($StdinSql | & $psql @psqlArgs -q -f - 2>&1) } else { $raw = @(& $psql @psqlArgs -c $Sql 2>&1) }
    $code = $LASTEXITCODE
    $err = ($raw | Where-Object { $_ -is [System.Management.Automation.ErrorRecord] } | ForEach-Object { "$_" }) -join ' '
    $out = ($raw | Where-Object { $_ -isnot [System.Management.Automation.ErrorRecord] } | ForEach-Object { "$_".Trim() }) -join "`n"
    return @{ code = $code; out = $out; err = $err }
  } finally {
    $ErrorActionPreference = $prev
    $OutputEncoding = $prevOut
    $env:PGPASSWORD = $prevPwd
    $env:PGCONNECT_TIMEOUT = $prevTimeout
    $env:PGCLIENTENCODING = $prevEnc
  }
}

# Motivo de un fallo de conexión de psql (mensajes en inglés o en español, según el idioma del servidor).
function Get-PostgresFailReason([string]$ErrText) {
  if ($ErrText -match 'role ".+" does not exist|el rol .+ no existe') { return 'role' }
  if ($ErrText -match 'password|contrase|autentifica|autentica|fe_sendauth') { return 'auth' }
  if ($ErrText -match 'could not connect|Connection refused|no se pudo conectar|timeout') { return 'no-server' }
  return 'error'
}

function Get-DbReasonText([string]$Reason, [string]$User = 'postgres') {
  switch ($Reason) {
    'declined'  { return 'elegiste no usar PostgreSQL' }
    'no-bin'    { return 'no se encuentran las herramientas de PostgreSQL (psql, pg_isready)' }
    'no-server' { return "el servidor PostgreSQL no responde en localhost:$($script:PgPort) (¿servicio parado?)" }
    'auth'      { return "PostgreSQL rechazó la contraseña del usuario «$User» o no hay ninguna guardada" }
    'role'      { return "PostgreSQL no tiene el usuario «$User»" }
    'no-db'     { return 'no se pudo crear la base spec2ship' }
    'skipped'   { return 'elegiste seguir con SQLite' }
    'not-installed' { return 'PostgreSQL no quedó instalado' }
    'no-port'   { return 'no hay ningún puerto libre entre 5432 y 5440 para PostgreSQL 16' }
    default     { return 'PostgreSQL devolvió un error inesperado' }
  }
}

function Get-PgPassFile {
  if ($env:APPDATA) { return (Join-Path $env:APPDATA 'postgresql\pgpass.conf') }
  return (Join-Path (Get-OrchHomeDir) '.pgpass')
}

function ConvertTo-PgPassField([string]$Value) {
  return (($Value -replace '\\', '\\') -replace ':', '\:')
}

# Guarda la contraseña en pgpass.conf (lo leen psql, pg_dump y el backend) y PGUSER como variable de usuario.
# Sustituye solo las líneas de localhost con el puerto de Spec2Ship de ese usuario; conserva las demás.
function Save-PostgresCredential([string]$User, [string]$Password) {
  $file = Get-PgPassFile
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $file) | Out-Null
  $u = ConvertTo-PgPassField $User
  $p = ConvertTo-PgPassField $Password
  $keep = @()
  if (Test-Path $file) {
    $pattern = '^(localhost|127\.0\.0\.1):' + $script:PgPort + ':\*:' + [regex]::Escape($u) + ':'
    $keep = @(Get-Content $file -ErrorAction SilentlyContinue | Where-Object { $_ -and $_ -notmatch $pattern })
  }
  $lines = $keep + @("localhost:$($script:PgPort):*:${u}:$p", "127.0.0.1:$($script:PgPort):*:${u}:$p")
  Write-Utf8NoBom -Path $file -Text (($lines -join "`n") + "`n")
  if (-not (Test-IsWindowsPlatform)) { try { & chmod 600 $file 2>$null } catch { } }
  $env:PGUSER = $User
  if (Test-IsWindowsPlatform) {
    [Environment]::SetEnvironmentVariable('PGUSER', $User, 'User')
    # Una PGPASSWORD de usuario antigua tendría prioridad sobre pgpass.conf: se actualiza en lugar de dejarla obsoleta
    if ([Environment]::GetEnvironmentVariable('PGPASSWORD', 'User')) {
      [Environment]::SetEnvironmentVariable('PGPASSWORD', $Password, 'User')
    }
  }
  if ($env:PGPASSWORD) { $env:PGPASSWORD = $Password }
  Write-Ok "Credenciales de PostgreSQL guardadas para «$User» en $file"
  # S2S-124: una PGPASSWORD de sistema (todos los usuarios) no se toca, pero tendría prioridad sobre pgpass.conf:
  # Spec2Ship la ignorará si PostgreSQL la rechaza
  if ((Test-IsWindowsPlatform) -and -not [Environment]::GetEnvironmentVariable('PGPASSWORD', 'User')) {
    $machinePwd = [Environment]::GetEnvironmentVariable('PGPASSWORD', 'Machine')
    if ($machinePwd -and $machinePwd -ne $Password) {
      Write-Warn "La variable de sistema PGPASSWORD tiene otra contraseña: Spec2Ship la ignorará y usará $file. Bórrala o actualízala si otro programa la usa."
    }
  }
}

# Restablece la contraseña de «postgres» con acceso local temporal (trust solo para 127.0.0.1 y ::1) y deja
# pg_hba.conf como estaba. Necesita permisos de administrador.
function Reset-PostgresPassword([string]$Bin, [string]$NewPassword) {
  $svc = Get-PostgresService
  if (-not $svc) { Write-Warn 'No se encuentra el servicio de PostgreSQL.'; return $false }
  if (-not (Test-IsAdmin)) { Write-Warn 'Restablecer la contraseña necesita permisos de administrador.'; return $false }
  $image = (Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Services\$($svc.Name)" -ErrorAction SilentlyContinue).ImagePath
  $m = [regex]::Match([string]$image, '-D\s+"([^"]+)"')
  if (-not $m.Success) { Write-Warn "No se encuentra la carpeta de datos de $($svc.Name)."; return $false }
  $hba = Join-Path $m.Groups[1].Value 'pg_hba.conf'
  $backup = "$hba.s2s-bak"
  if (-not (Test-Path $hba)) { Write-Warn "No existe $hba."; return $false }
  Write-Info "  → Restableciendo la contraseña de «postgres» (servicio $($svc.Name))…"
  $original = [System.IO.File]::ReadAllText($hba)
  Copy-Item $hba $backup -Force
  $ok = $false
  try {
    $trust = "host all postgres 127.0.0.1/32 trust`r`nhost all postgres ::1/128 trust`r`n"
    [System.IO.File]::WriteAllText($hba, $trust + $original)
    Restart-Service -Name $svc.Name -Force -ErrorAction Stop
    if (-not (Wait-PostgresReady $Bin 30)) { throw 'el servidor no volvió a responder' }
    $sql = "ALTER USER postgres WITH PASSWORD '" + ($NewPassword -replace "'", "''") + "';"
    $r = Invoke-OrchPsql -Bin $Bin -User 'postgres' -StdinSql $sql
    $ok = ($r.code -eq 0)
    if (-not $ok) { Write-Warn "psql no pudo cambiar la contraseña: $($r.err)" }
  } catch {
    Write-Warn "No se pudo restablecer la contraseña: $($_.Exception.Message)"
  } finally {
    [System.IO.File]::WriteAllText($hba, $original)
    Remove-Item $backup -Force -ErrorAction SilentlyContinue
    try { Restart-Service -Name $svc.Name -Force -ErrorAction Stop } catch { Write-Warn "Reinicia el servicio $($svc.Name) a mano." }
    $null = Wait-PostgresReady $Bin 30
  }
  if ($ok) { Write-Ok 'Contraseña de «postgres» restablecida; pg_hba.conf quedó como estaba.' }
  return $ok
}

function Read-PostgresChoice([string]$ReasonText) {
  Write-Warn "Spec2Ship no puede entrar en PostgreSQL: $ReasonText."
  Write-Info '  ¿Qué quieres hacer?'
  Write-Info '    1) Escribir la contraseña del usuario «postgres»'
  Write-Info '    2) Restablecerla (necesita administrador; otros programas que la usen tendrán que usar la nueva)'
  Write-Info '    3) Seguir con SQLite (podrás pasar a PostgreSQL más tarde)'
  $ans = "$(Read-Host '  Opción [1]')".Trim()
  if ($ans -eq '') { return '1' }
  return $ans
}

function New-DbResult([string]$Engine, [string]$Reason = '', [string]$User = 'postgres') {
  $text = if ($Reason) { Get-DbReasonText $Reason $User } else { '' }
  return @{ engine = $Engine; reason = $Reason; reason_text = $text }
}

# Deja PostgreSQL listo para Spec2Ship o explica por qué se usará SQLite. Devuelve @{ engine; reason; reason_text }.
#   -NewPassword: contraseña con la que se acaba de instalar PostgreSQL (se prueba primero y se guarda)
function Initialize-OrchPostgres([string]$NewPassword) {
  Write-Section 'Base de datos PostgreSQL'
  if ($WhatIf) {
    Write-Host '  [WHATIF] Comprobaría la conexión, guardaría las credenciales y crearía la base spec2ship.' -ForegroundColor DarkGray
    return (New-DbResult 'postgresql')
  }
  Sync-OrchPgPort
  $bin = Get-OrchPostgresBin
  if (-not $bin) { return (New-DbResult 'sqlite' 'no-bin') }
  Start-PostgresServiceIfStopped
  Write-Info "  → Comprobando que PostgreSQL responde en localhost:$($script:PgPort)…"
  if (-not (Wait-PostgresReady $bin $script:PgReadyWaitSeconds)) { return (New-DbResult 'sqlite' 'no-server') }

  $user = if ($NewPassword) { 'postgres' } elseif ($env:PGUSER) { $env:PGUSER } else { 'postgres' }
  # 1) Lo que ya hay configurado (PGUSER/PGPASSWORD, pgpass.conf) o la contraseña de la instalación nueva
  $r = Invoke-OrchPsql -Bin $bin -User $user -Sql 'SELECT 1' -Password $NewPassword
  $password = if ($r.code -eq 0) { $NewPassword } else { $null }
  $reason = if ($r.code -eq 0) { '' } else { Get-PostgresFailReason $r.err }
  if ($reason -eq 'no-server') { return (New-DbResult 'sqlite' 'no-server' $user) }
  if ($reason -and $user -ne 'postgres') {
    $user = 'postgres'  # un PGUSER que no existe o no entra: se intenta con el superusuario
    $r = Invoke-OrchPsql -Bin $bin -User $user -Sql 'SELECT 1'
    $reason = if ($r.code -eq 0) { '' } else { Get-PostgresFailReason $r.err }
  }

  # 2) Sin acceso: escribir la contraseña, restablecerla o seguir con SQLite
  $tries = 0
  while ($reason) {
    if (-not (Test-InteractiveConsole)) { return (New-DbResult 'sqlite' $reason $user) }
    $choice = Read-PostgresChoice (Get-DbReasonText $reason $user)
    if ($choice -eq '1') {
      $tries++
      $typed = Read-SecretText '  Contraseña de «postgres»'
      if (-not $typed) { continue }
      $r = Invoke-OrchPsql -Bin $bin -User 'postgres' -Sql 'SELECT 1' -Password $typed
      if ($r.code -eq 0) { $user = 'postgres'; $password = $typed; $reason = ''; break }
      $reason = Get-PostgresFailReason $r.err
      if ($tries -ge 3) { Write-Warn 'Tres intentos fallidos.' }
    } elseif ($choice -eq '2') {
      $newPwd = Read-NewPostgresPassword
      if (Reset-PostgresPassword $bin $newPwd) { $user = 'postgres'; $password = $newPwd; $reason = ''; break }
    } elseif ($choice -eq '3') {
      return (New-DbResult 'sqlite' 'skipped' $user)
    } else {
      Write-Warn 'Elige 1, 2 o 3.'
    }
  }

  # 3) Guardar las credenciales usadas (nunca se muestran) y crear la base
  if ($password) { Save-PostgresCredential $user $password }
  $has = Invoke-OrchPsql -Bin $bin -User $user -Sql "SELECT 1 FROM pg_database WHERE datname='spec2ship'"
  if ($has.code -eq 0 -and $has.out -ne '1') {
    $mk = Invoke-OrchPsql -Bin $bin -User $user -Sql 'CREATE DATABASE spec2ship'
    if ($mk.code -ne 0) {
      Write-Warn "No se pudo crear la base spec2ship: $($mk.err)"
      return (New-DbResult 'sqlite' 'no-db' $user)
    }
    Write-Ok 'Base spec2ship creada.'
  }
  # 4) Comprobación final como la hará start.ps1: solo con lo guardado (PGUSER y pgpass.conf o PGPASSWORD)
  $final = Invoke-OrchPsql -Bin $bin -User $user -Database 'spec2ship' -Sql 'SELECT 1'
  if ($final.code -ne 0) {
    $why = Get-PostgresFailReason $final.err
    Write-Warn "La conexión con las credenciales guardadas falló: $($final.err)"
    return (New-DbResult 'sqlite' $why $user)
  }
  Write-Ok "Spec2Ship usará PostgreSQL (base spec2ship, usuario «$user»)."
  return (New-DbResult 'postgresql' '' $user)
}

function Get-OrchVenvPython {
  $rel = if (Test-IsWindowsPlatform) { 'backend\.venv\Scripts\python.exe' } else { 'backend/.venv/bin/python' }
  return (Join-Path $script:App $rel)
}

# Ejecuta `python -m app.db.migration …` del backend y devuelve su línea JSON como objeto ($null si no la hay).
function Invoke-OrchMigrationCli([string[]]$CliArgs) {
  $py = Get-OrchVenvPython
  $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  Push-Location (Join-Path $script:App 'backend')
  try {
    $global:LASTEXITCODE = 0
    $lines = @(& $py -m app.db.migration @CliArgs 2>$null)
    $json = $lines | Where-Object { "$_".TrimStart().StartsWith('{') } | Select-Object -Last 1
    if (-not $json) { return $null }
    return ($json | ConvertFrom-Json)
  } catch {
    return $null
  } finally {
    Pop-Location
    $ErrorActionPreference = $prev
  }
}

# Si Spec2Ship tenía sus datos en SQLite y la base spec2ship de PostgreSQL está vacía, ofrece copiarlos: sin esto,
# al pasar a PostgreSQL el panel se vería vacío (S2S-113). SQLite se conserva intacto.
function Invoke-OrchDataMigration {
  if (-not $script:DbResult -or $script:DbResult.engine -ne 'postgresql') { return }
  if ($WhatIf) {
    Write-Host '  [WHATIF] Comprobaría si hay datos en SQLite y ofrecería copiarlos a PostgreSQL.' -ForegroundColor DarkGray
    return
  }
  $sqlite = if ($env:ORCH_DB) { $env:ORCH_DB } else { Join-Path $script:Root 'projects\orchestrator.db' }
  if (-not (Test-Path $sqlite) -or -not (Test-Path (Get-OrchVenvPython))) { return }
  $url = Get-OrchPgUrl
  $st = Invoke-OrchMigrationCli @('status', '--sqlite', $sqlite, '--pg', $url)
  if (-not $st -or -not $st.ok) {
    Write-Warn 'No se pudo comprobar si hay datos que copiar de SQLite a PostgreSQL.'
    return
  }
  if (($st.sqlite_projects + $st.sqlite_tasks) -eq 0) { return }
  if ($st.postgres_projects -gt 0) {
    Write-Info '  PostgreSQL ya tiene datos de Spec2Ship: no se copia nada desde SQLite.'
    return
  }
  Write-Host ''
  Write-Warn "Tus datos están en SQLite ($($st.sqlite_projects) proyectos y $($st.sqlite_tasks) tareas) y la base de PostgreSQL está vacía."
  Write-Info '  Si no los copias, al arrancar con PostgreSQL el panel se verá vacío (tus datos seguirán en SQLite).'
  if (-not (Read-YesNoPrompt '¿Copiarlos ahora a PostgreSQL? SQLite se conserva como copia' -DefaultYes $true)) {
    Write-Info "  Puedes copiarlos más tarde con el §5 de $(Join-Path $script:App 'docs\windows-postgresql-wsl2.md')."
    return
  }
  if (Test-IsWindowsPlatform) {
    $stop = Join-Path $script:App 'stop.ps1'
    # Con Spec2Ship parado, nada se escribe en SQLite mientras se copia
    if (Test-Path $stop) { try { & $stop *> $null } catch { } }
  }
  Write-Info '  → Copiando proyectos, tareas, historial y memoria a PostgreSQL (puede tardar un minuto)…'
  $cfg = Join-Path $script:Root 'config.json'
  $cliArgs = @('migrate', '--sqlite', $sqlite, '--pg', $url)
  if (Test-Path $cfg) { $cliArgs += @('--config', $cfg) }
  $r = Invoke-OrchMigrationCli $cliArgs
  if ($r -and $r.ok) {
    Write-Ok "Datos copiados a PostgreSQL: $($r.target_counts.projects) proyectos y $($r.target_counts.tasks) tareas."
  } else {
    $why = if ($r -and $r.errors) { ($r.errors | Select-Object -First 3) -join ' · ' } else { 'sin respuesta del backend' }
    Write-Warn "No se pudieron copiar los datos: $why"
    Write-Info "  Tus datos siguen en SQLite. Cópialos a mano con el §5 de $(Join-Path $script:App 'docs\windows-postgresql-wsl2.md')."
  }
}

function Get-ConfigurePostgresCommand {
  $installer = Join-Path $script:App 'scripts\install-windows.ps1'
  return "powershell -ExecutionPolicy Bypass -File `"$installer`" -ConfigurePostgres"
}

function Show-DatabaseSummary($Result) {
  if (-not $Result) { return }
  if ($Result.engine -eq 'postgresql') {
    Write-Ok 'Base de datos: PostgreSQL 16 (spec2ship)'
    return
  }
  Write-Warn "Base de datos: SQLite, porque $($Result.reason_text)."
  if ($Result.reason -ne 'declined') {
    Write-Info '  Para pasar a PostgreSQL cuando quieras, ejecuta como administrador:'
    Write-Info "    $(Get-ConfigurePostgresCommand)"
  }
}

# ============================================================================
# CA-04: Gestión de reinicio por WSL y tarea programada temporal (--resume)
# ============================================================================

function Register-ResumeScheduledTask([string]$ScriptPath) {
  if ($WhatIf) {
    Write-Host "  [WHATIF] Registraría ScheduledTask '$script:TaskResumeName' (AtLogOn) → $ScriptPath --resume" -ForegroundColor DarkGray
    return $true
  }
  if (-not (Test-IsWindowsPlatform)) { return $false }
  try {
    $actionArgs = "-NoProfile -ExecutionPolicy Bypass -File `"$ScriptPath`" --resume"
    $action   = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $actionArgs
    $trigger  = New-ScheduledTaskTrigger -AtLogOn
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
    $runLevel = if (Test-IsAdmin) { 'Highest' } else { 'Limited' }
    $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel $runLevel
    Register-ScheduledTask -TaskName $script:TaskResumeName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
    Write-Ok "Tarea temporal '$script:TaskResumeName' programada para reanudar automáticamente al iniciar sesión."
    return $true
  } catch {
    Write-Warn "No se pudo registrar la tarea programada temporal ($($_.Exception.Message))."
    Write-Info "  Tras reiniciar, ejecuta manualmente: powershell -File `"$ScriptPath`" --resume"
    return $false
  }
}

function Unregister-ResumeScheduledTask {
  if ($WhatIf) {
    Write-Host "  [WHATIF] Eliminaría ScheduledTask '$script:TaskResumeName' si existiera." -ForegroundColor DarkGray
    return
  }
  if (-not (Test-IsWindowsPlatform)) { return }
  try {
    if (Get-ScheduledTask -TaskName $script:TaskResumeName -ErrorAction SilentlyContinue) {
      Unregister-ScheduledTask -TaskName $script:TaskResumeName -Confirm:$false -ErrorAction SilentlyContinue
      Write-Ok "Tarea temporal '$script:TaskResumeName' eliminada tras completar la reanudación."
    }
  } catch { }
}

function Invoke-WslInstallFlow([hashtable]$State) {
  Show-ToolEducation -Tool 'wsl' -Reason 'componente opcional para entorno Linux nativo'
  if (-not (Read-YesNoPrompt '¿Deseas instalar WSL 2 ahora?' -DefaultYes $false)) {
    $State.selected_tools.wsl = $false
    return @{ rebooting = $false; state = $State }
  }

  $State.selected_tools.wsl = $true
  if (-not $WhatIf) {
    if (-not (Test-IsAdmin)) {
      Write-Warn 'Instalar WSL 2 normalmente requiere permisos de Administrador.'
    }
    Write-Host '  → Ejecutando wsl --install --no-distribution…'
    $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try {
      & wsl --install --no-distribution
      $wslExit = $LASTEXITCODE
    } finally {
      $ErrorActionPreference = $prev
    }
    if ($wslExit -ne 0) {
      Write-Warn "wsl --install finalizó con código $wslExit. Si el sistema solicita reinicio, sigue las indicaciones."
    }
  } else {
    Write-Host '  [WHATIF] Ejecutaría: wsl --install --no-distribution' -ForegroundColor DarkGray
  }

  $State.installed_tools.wsl = $true
  $State.wsl_pending_reboot = $true

  Write-Host ''
  Write-Warn 'WSL 2 requiere reiniciar Windows para activar la virtualización y finalizar su instalación.'
  if (Read-YesNoPrompt '¿Deseas reiniciar el equipo ahora y reanudar automáticamente al iniciar sesión?' -DefaultYes $true) {
    $State.resume_after_reboot = $true
    $State = Save-InstallState -State $State
    $scriptPath = Get-PersistableInstallerPath
    Register-ResumeScheduledTask -ScriptPath $scriptPath | Out-Null
    if ($WhatIf) {
      Write-Host '  [WHATIF] Ejecutaría Restart-Computer -Force y detendría el flujo hasta el reinicio.' -ForegroundColor DarkGray
      return @{ rebooting = $true; state = $State }
    }
    Write-Host '  → Reiniciando Windows en 5 segundos… (el instalador continuará automáticamente al iniciar sesión)' -ForegroundColor Cyan
    Start-Sleep -Seconds 5
    Restart-Computer -Force
    return @{ rebooting = $true; state = $State }
  } else {
    $State.resume_after_reboot = $false
    $State = Save-InstallState -State $State
    Write-Warn 'Reinicio pospuesto: wsl_pending_reboot=true guardado en install_state.json.'
    Write-Info '  Continuaremos instalando el resto de herramientas; recuerda reiniciar antes de arrancar Spec2Ship.'
    return @{ rebooting = $false; state = $State }
  }
}

# ============================================================================
# CA-03: Creación de lanzadores CLI (org + orch*) y registro global en PATH
# ============================================================================

function Create-CliLaunchers {
  if ($WhatIf) {
    Write-Host "  [WHATIF] Crearía lanzadores org.cmd, orch.cmd, orch-open.cmd, orch-test.cmd, orch-update.cmd en $script:Bin" -ForegroundColor DarkGray
    return
  }
  New-Item -ItemType Directory -Force -Path $script:Bin | Out-Null

  $orchCmdBody = "@echo off`r`n" +
    "if not defined ORCH_ROOT set `"ORCH_ROOT=%~dp0..`"`r`n" +
    "`"%~dp0..\app\backend\.venv\Scripts\python.exe`" `"%~dp0..\app\bin\orch`" %*"

  # Comando global principal 'org' (CA-03) y alias compatible 'orch'
  Set-Content -Encoding ASCII -Path (Join-Path $script:Bin 'org.cmd')  -Value $orchCmdBody
  Set-Content -Encoding ASCII -Path (Join-Path $script:Bin 'orch.cmd') -Value $orchCmdBody

  Set-Content -Encoding ASCII -Path (Join-Path $script:Bin 'orch-test.cmd') -Value ("@echo off`r`n" +
    "setlocal`r`n" +
    "pushd `"%~dp0..\app\backend`" && `".venv\Scripts\python.exe`" -m pytest -q -p no:cacheprovider tests`r`n" +
    "set ERR=%ERRORLEVEL%`r`n" +
    "popd`r`n" +
    "if not %ERR%==0 exit /b %ERR%`r`n" +
    "pushd `"%~dp0..\app\frontend`" && npm test`r`n" +
    "set ERR=%ERRORLEVEL%`r`n" +
    "popd`r`n" +
    "exit /b %ERR%")

  Set-Content -Encoding ASCII -Path (Join-Path $script:Bin 'orch-open.cmd') -Value ("@echo off`r`n" +
    "setlocal`r`n" +
    "if not defined ORCH_ROOT set `"ORCH_ROOT=%~dp0..`"`r`n" +
    "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"%~dp0..\app\start.ps1`" %*`r`n" +
    "if errorlevel 1 exit /b %errorlevel%`r`n" +
    "if not defined ORCH_PORT set `"ORCH_PORT=8000`"`r`n" +
    "start `"`" `"http://127.0.0.1:%ORCH_PORT%/`"")

  Set-Content -Encoding ASCII -Path (Join-Path $script:Bin 'orch-update.cmd') -Value ("@echo off`r`n" +
    "setlocal`r`n" +
    "git -C `"%~dp0..\app`" pull --ff-only`r`n" +
    "if errorlevel 1 exit /b %errorlevel%`r`n" +
    "`"%~dp0..\app\backend\.venv\Scripts\python.exe`" -m pip install -q -r `"%~dp0..\app\backend\requirements.txt`"")

  foreach ($f in 'start.ps1', 'stop.ps1') {
    # Con BOM: la ruta puede llevar tildes (perfil "maría") y Windows PowerShell 5.1 lee como ANSI los .ps1 sin BOM
    [IO.File]::WriteAllText((Join-Path $script:Root $f), ("# Lanzador: el código vive en $script:App.`r`n" +
      "`$orchRootBefore = `$env:ORCH_ROOT`r`n" +
      "if (-not `$env:ORCH_ROOT) { `$env:ORCH_ROOT = `$PSScriptRoot }`r`n" +
      "# S2S-132: la consola queda como estaba (este lanzador corre en ella)`r`n" +
      "try { & (Join-Path `$PSScriptRoot 'app\$f') @args } finally { `$env:ORCH_ROOT = `$orchRootBefore }"), (New-Object System.Text.UTF8Encoding $true))
  }
  Set-Content -Encoding ASCII -Path (Join-Path $script:Root 'start.bat') -Value ("@echo off`r`n" +
    "if not defined ORCH_ROOT set `"ORCH_ROOT=%~dp0`"`r`n" +
    "call `"%~dp0app\start.bat`" %*")

  Write-Ok "Lanzadores CLI creados en $script:Bin (org, orch, orch-open, orch-test, orch-update)."
}

function Register-OrgInPath([hashtable]$State) {
  if ($NoPath) {
    Write-Info '  Registro en PATH omitido por --no-path.'
    return $State
  }
  Write-Section "Registro global del comando 'org' en PATH (CA-03)"
  if (-not (Read-YesNoPrompt "¿Deseas registrar el comando global 'org' en el PATH para usarlo desde cualquier terminal?" -DefaultYes $true)) {
    return $State
  }
  if ($WhatIf) {
    Write-Host "  [WHATIF] Añadiría $script:Bin al PATH del sistema/usuario." -ForegroundColor DarkGray
    $State.org_in_path = $true
    return $State
  }
  if (-not (Test-IsWindowsPlatform)) {
    $State.org_in_path = $true
    return $State
  }

  $scope = if (Test-IsAdmin) { 'Machine' } else { 'User' }
  $current = [Environment]::GetEnvironmentVariable('Path', $scope)
  if ($null -eq $current) { $current = '' }
  $entries = $current -split ';' | Where-Object { $_ }
  if (-not ($entries | Where-Object { $_.TrimEnd('\') -ieq $script:Bin.TrimEnd('\') })) {
    $updated = if ($current) { $current.TrimEnd(';') + ';' + $script:Bin } else { $script:Bin }
    [Environment]::SetEnvironmentVariable('Path', $updated, $scope)
    Write-Ok "Añadido $script:Bin al PATH ($scope). Abre una nueva terminal para ejecutar 'org'."
  } else {
    Write-Ok "$script:Bin ya estaba registrado en el PATH ($scope)."
  }
  Refresh-SessionPath
  $State.org_in_path = $true
  return $State
}

# ============================================================================
# CA-05: Icono oficial (.ico) y lanzador visual (.bat + acceso directo .lnk)
# ============================================================================

function Convert-PngToIco([string]$PngPath, [string]$IcoPath) {
  # Fallback si no existiera spec2ship.ico precompilado: genera ICO válido (0 representa 256px en el spec ICO)
  Add-Type -AssemblyName System.Drawing
  $src = [System.Drawing.Image]::FromFile($PngPath)
  try {
    $sizes = @(16, 32, 48, 64, 128, 256)
    $pngBlobs = @()
    foreach ($sz in $sizes) {
      $bmp = New-Object System.Drawing.Bitmap($sz, $sz)
      $g = [System.Drawing.Graphics]::FromImage($bmp)
      try {
        $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
        $g.DrawImage($src, 0, 0, $sz, $sz)
        $ms = New-Object System.IO.MemoryStream
        $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
        $pngBlobs += ,@($sz, $ms.ToArray())
        $ms.Dispose()
      } finally {
        $g.Dispose()
        $bmp.Dispose()
      }
    }
    $out = New-Object System.IO.MemoryStream
    $bw = New-Object System.IO.BinaryWriter($out)
    $bw.Write([uint16]0)                   # Reserved
    $bw.Write([uint16]1)                   # Type = ICO
    $bw.Write([uint16]$pngBlobs.Count)     # Image count
    $offset = 6 + (16 * $pngBlobs.Count)
    foreach ($entry in $pngBlobs) {
      $sz = [int]$entry[0]
      $bytes = [byte[]]$entry[1]
      $dimByte = if ($sz -ge 256) { [byte]0 } else { [byte]$sz }
      $bw.Write($dimByte)                  # Width (0 = 256)
      $bw.Write($dimByte)                  # Height (0 = 256)
      $bw.Write([byte]0)                   # ColorCount
      $bw.Write([byte]0)                   # Reserved
      $bw.Write([uint16]1)                 # Planes
      $bw.Write([uint16]32)                # BitCount
      $bw.Write([uint32]$bytes.Length)     # BytesInRes
      $bw.Write([uint32]$offset)           # ImageOffset
      $offset += $bytes.Length
    }
    foreach ($entry in $pngBlobs) {
      $bw.Write([byte[]]$entry[1])
    }
    $bw.Flush()
    [System.IO.File]::WriteAllBytes($IcoPath, $out.ToArray())
    $bw.Dispose()
    $out.Dispose()
  } finally {
    $src.Dispose()
  }
}

function Create-VisualLauncher([hashtable]$State) {
  Write-Section 'Lanzador visual con icono oficial (CA-05)'
  if (-not (Read-YesNoPrompt '¿Deseas crear el acceso directo con icono en el Escritorio y Menú Inicio para lanzar Spec2Ship sin abrir consola manual?' -DefaultYes $true)) {
    return $State
  }

  $targetIco = Join-Path $script:Root 'spec2ship.ico'
  $launcherBat = Join-Path $script:Root 'Spec2Ship.bat'

  if ($WhatIf) {
    Write-Host "  [WHATIF] Copiaría icono oficial a $targetIco y crearía $launcherBat + accesos directos .lnk." -ForegroundColor DarkGray
    $State.launcher_created = $true
    return $State
  }

  $preBuiltIco = Join-Path $script:App 'docs\brand\spec2ship.ico'
  $sourcePng   = Join-Path $script:App 'docs\brand\spec2ship-isotipo-512.png'
  if (Test-Path $preBuiltIco) {
    Copy-Item -Path $preBuiltIco -Destination $targetIco -Force
  } elseif (Test-Path $sourcePng) {
    try { Convert-PngToIco -PngPath $sourcePng -IcoPath $targetIco } catch { Write-Warn "No se pudo convertir icono PNG→ICO: $($_.Exception.Message)" }
  }

  # Lanzador .bat que delega en start.bat (con pre-flight check) y abre el panel web
  Set-Content -Encoding ASCII -Path $launcherBat -Value ("@echo off`r`n" +
    "setlocal`r`n" +
    "set `"ORCH_ROOT=%~dp0`"`r`n" +
    "call `"%~dp0app\start.bat`" --open`r`n" +
    "if errorlevel 1 pause`r`n")

  if (Test-IsWindowsPlatform) {
    try {
      $shell = New-Object -ComObject WScript.Shell
      $desktop = [Environment]::GetFolderPath('Desktop')
      $startMenu = Join-Path ([Environment]::GetFolderPath('Programs')) 'Spec2Ship Project Assistant'
      New-Item -ItemType Directory -Force -Path $startMenu | Out-Null
      # Accesos directos con el nombre anterior del producto (Spec2Ship AI Assistant): se sustituyen por los nuevos
      Remove-Item -LiteralPath (Join-Path $desktop 'Spec2Ship AI Assistant.lnk') -Force -ErrorAction SilentlyContinue
      Remove-Item -LiteralPath (Join-Path ([Environment]::GetFolderPath('Programs')) 'Spec2Ship AI Assistant') -Recurse -Force -ErrorAction SilentlyContinue

      foreach ($lnkPath in @(
        (Join-Path $desktop 'Spec2Ship Project Assistant.lnk'),
        (Join-Path $startMenu 'Spec2Ship Project Assistant.lnk')
      )) {
        $sc = $shell.CreateShortcut($lnkPath)
        $sc.TargetPath = $launcherBat
        $sc.WorkingDirectory = $script:Root
        $sc.Description = 'Spec2Ship Project Assistant — Asistente de proyectos gestionado con IA'
        $sc.WindowStyle = 7  # Minimizado para lanzamiento limpio sin consola visible
        if (Test-Path $targetIco) { $sc.IconLocation = "$targetIco,0" }
        $sc.Save()
      }
      Write-Ok 'Accesos directos creados en el Escritorio y el Menú Inicio con el icono oficial.'
    } catch {
      Write-Warn "Se creó $launcherBat, pero falló la creación de accesos directos .lnk: $($_.Exception.Message)"
    }
  }
  $State.launcher_created = $true
  return $State
}

# ============================================================================
# Flujo principal de instalación / reanudación
# ============================================================================

function Install-Orch {
  Show-S2SBanner
  Write-Host "🛰  Spec2Ship Project Assistant — Instalador interactivo para Windows" -ForegroundColor Cyan
  Write-Host "   Carpeta de datos: $script:Root"
  Write-Host "   Estado:           $script:StateFile"
  if ($WhatIf) { Write-Host '   Modo:             SIMULACIÓN (-WhatIf, sin cambios en disco)' -ForegroundColor DarkGray }

  $state = Load-InstallState

  # --- Modo --resume tras reinicio por WSL (CA-04) --------------------------
  if ($Resume) {
    Write-Section 'Reanudando instalación tras reinicio por WSL (--resume)'
    $state.wsl_pending_reboot = $false
    $state.resume_after_reboot = $false
    $state = Save-InstallState -State $state
    Unregister-ResumeScheduledTask
    Write-Ok 'Estado de reinicio de WSL limpiado. Continuando con la instalación…'
  }

  # --- Paso 1: Escaneo de requisitos (CA-01) --------------------------------
  $scan = Scan-Requirements
  Show-ScanReport -Scan $scan

  # ¿Necesitamos elevar por UAC si faltan herramientas o se va a instalar WSL/PATH global?
  $needsSystemInstall = (-not $scan.python.ok) -or (-not $scan.node.ok) -or (-not $scan.git.ok) -or (-not $scan.postgresql.ok) -or (-not $scan.wsl.ok)
  if ($needsSystemInstall -and (Test-IsWindowsPlatform) -and (-not (Test-IsAdmin)) -and (-not $Resume) -and (-not $WhatIf)) {
    if (Request-UacElevation -Reason 'instalar dependencias del sistema y registrar org globalmente en PATH') {
      return
    }
  }

  # --- Paso 2: Instalación interactiva y educativa (CA-02) ------------------
  # Primero se pregunta por todas las herramientas y después se instalan seguidas, con barra de progreso (S2S-113).
  Write-Section 'Resolución interactiva de dependencias (CA-02)'
  $queue = @()

  # Herramientas obligatorias: Git, Node.js, Python
  foreach ($tool in @('git', 'node', 'python')) {
    $info = $scan[$tool]
    $state.selected_tools[$tool] = $true
    if ($info.ok) {
      $state.installed_tools[$tool] = $true
      continue
    }
    $reason = if ($info.outdated) { "versión $($info.version) desactualizada" } elseif ($info.installed) { 'instalación incompleta' } else { 'no instalado' }
    Show-ToolEducation -Tool $tool -Reason $reason
    if ($tool -eq 'git' -and $info.outdated) {
      Write-Host "  Git $($info.version) no puede descargar Spec2Ship: hace falta $($script:MinVersions.git) o superior (repositorio SHA-256)." -ForegroundColor Yellow
    }
    if (Read-YesNoPrompt "¿Deseas instalar/actualizar $tool automáticamente ahora?" -DefaultYes $true) {
      if ($info.outdated) { $script:UpgradeTools += $tool }
      $queue += $tool
    } else {
      $edu = Get-ToolEducation $tool
      if (-not $WhatIf) {
        Fail "Falta $tool (requisito obligatorio). Instálalo desde $($edu.url) y vuelve a ejecutar el instalador."
      }
    }
  }

  # PostgreSQL 16 (opcional/recomendado). La contraseña de «postgres» se decide antes de instalarlo.
  $pgWanted = $false
  if ($scan.postgresql.ok) {
    $state.selected_tools.postgresql = $true
    $state.installed_tools.postgresql = $true
    $pgWanted = $true
  } else {
    $pgReason = if ($scan.postgresql.outdated) { "versión $($scan.postgresql.version) anterior a 16" } else { 'motor recomendado para grafo relacional cross-project' }
    Show-ToolEducation -Tool 'postgresql' -Reason $pgReason
    $pgPort = if ($WhatIf) { 5432 } else { Select-PostgresPort }
    if (-not $pgPort) {
      $state.selected_tools.postgresql = $false
      $script:DbResult = New-DbResult 'sqlite' 'no-port'
    } elseif (Read-YesNoPrompt '¿Deseas instalar/actualizar PostgreSQL 16 ahora?' -DefaultYes $true) {
      $script:PgPort = $pgPort
      $state.selected_tools.postgresql = $true
      $script:PgNewPassword = Read-NewPostgresPassword
      $queue += 'postgresql'
      $pgWanted = $true
    } else {
      $state.selected_tools.postgresql = $false
      $script:DbResult = New-DbResult 'sqlite' 'declined'
    }
  }

  $installedNow = @(Install-ToolQueue -Tools $queue)
  foreach ($tool in $installedNow) { $state.installed_tools[$tool] = $true }

  # Re-validar requisitos obligatorios reales (fuera de -WhatIf)
  if (-not $WhatIf) {
    $scan = Scan-Requirements
    if (-not $scan.git.ok)    { Fail (Get-GitRequirementMessage $scan.git) }
    if (-not $scan.node.ok)   { Fail 'Hace falta Node.js 18 o superior y npm (https://nodejs.org).' }
    if (-not $scan.python.ok) { Fail 'Hace falta Python 3.11 o superior con módulo venv (https://www.python.org/downloads/).' }
    $state.installed_tools.git = $true
    $state.installed_tools.node = $true
    $state.installed_tools.python = $true
  }

  # PostgreSQL listo para Spec2Ship: contraseña guardada y base spec2ship (o el motivo para usar SQLite)
  if ($pgWanted) {
    if (-not $WhatIf -and -not $scan.postgresql.ok) {
      $script:DbResult = New-DbResult 'sqlite' 'not-installed'
    } else {
      $script:DbResult = Initialize-OrchPostgres -NewPassword $script:PgNewPassword
    }
    $script:PgNewPassword = $null
    if ($script:DbResult.engine -ne 'postgresql') { Show-DatabaseSummary $script:DbResult }
  }

  # WSL 2 (opcional en Windows, con flujo de reinicio y reanudación CA-04)
  if ($scan.wsl.supported) {
    if ($scan.wsl.ok) {
      $state.selected_tools.wsl = $true
      $state.installed_tools.wsl = $true
    } elseif (-not $Resume) {
      $wslRes = Invoke-WslInstallFlow -State $state
      $state = $wslRes.state
      if ($wslRes.rebooting) {
        return
      }
    }
  }

  $state = Save-InstallState -State $state

  # --- Paso 3: Descarga o actualización del código --------------------------
  Write-Section 'Código fuente y dependencias de Spec2Ship'
  if (-not $WhatIf) {
    New-Item -ItemType Directory -Force -Path $script:Root | Out-Null
    $env:GIT_TERMINAL_PROMPT = '0'
    if (Test-Path (Join-Path $script:App '.git')) {
      Write-Info '→ Actualizando el código existente…'
      Invoke-Step 'git fetch'    { git -C $script:App fetch --quiet origin $Branch }
      Invoke-Step 'git checkout' { git -C $script:App checkout --quiet $Branch }
      Invoke-Step 'git pull'     { git -C $script:App pull --ff-only --quiet }
    } elseif (Test-Path $script:App) {
      Fail "$script:App existe y no es un repositorio git. Muévelo o bórralo antes de continuar."
    } else {
      Write-Info '→ Descargando el código…'
      Invoke-Step 'git clone' { git clone --quiet --branch $Branch $script:Repo $script:App }
    }
  } else {
    Write-Host "  [WHATIF] Clonaría/actualizaría $script:Repo ($Branch) en $script:App" -ForegroundColor DarkGray
  }

  # --- Paso 4: Backend Python y compilación del panel React/Vite ------------
  $pyInfo = if ($WhatIf) { @{ command = 'python'; args = @() } } else { $scan.python }
  $venvDir = Join-Path $script:App 'backend\.venv'
  $venvPy  = Join-Path $venvDir 'Scripts\python.exe'
  Write-Info '→ Preparando el backend (Python)…'
  if (-not (Test-Path $venvPy)) {
    Invoke-Step "crear entorno Python ($($pyInfo.command))" { & $pyInfo.command @($pyInfo.args + @('-m', 'venv', $venvDir)) }
  }
  Invoke-Step 'pip install --upgrade pip' { & $venvPy -m pip install --upgrade pip }
  Invoke-Step 'pip install -r requirements.txt' { & $venvPy -m pip install -r (Join-Path $script:App 'backend\requirements.txt') }

  Write-Info '→ Compilando el panel web…'
  $frontDir = Join-Path $script:App 'frontend'
  Invoke-Step 'npm ci'        { npm --prefix $frontDir ci --no-audit --no-fund }
  Invoke-Step 'npm run build' { npm --prefix $frontDir run build }

  # Datos de una instalación anterior en SQLite → PostgreSQL recién configurado (S2S-113)
  Invoke-OrchDataMigration

  # --- Paso 5: Lanzadores CLI, puerto, PATH global (CA-03) y acceso directo (CA-05) ---
  Create-CliLaunchers

  if ($env:ORCH_PORT -and (-not $WhatIf)) {
    $cfgPath = Join-Path $script:Root 'config.json'
    $cfg = if (Test-Path $cfgPath) { Get-Content -Raw -Encoding UTF8 $cfgPath | ConvertFrom-Json } else { [pscustomobject]@{} }
    $cfg | Add-Member -Force -NotePropertyName port -NotePropertyValue ([int]$env:ORCH_PORT)
    Write-Utf8NoBom -Path $cfgPath -Text ($cfg | ConvertTo-Json -Depth 10)
    Write-Ok "Puerto $($env:ORCH_PORT) guardado en $cfgPath"
  }

  $state = Register-OrgInPath -State $state
  $state = Create-VisualLauncher -State $state
  $state = Save-InstallState -State $state

  $verLabel = if (Test-Path (Join-Path $script:App 'VERSION')) { (Get-Content (Join-Path $script:App 'VERSION') -Raw).Trim() } else { '' }
  Write-Host ''
  Write-Ok "Spec2Ship Project Assistant $verLabel instalado correctamente"
  Write-Info "  Código: $script:App"
  Write-Info "  Datos:  $script:Root"
  Show-DatabaseSummary $script:DbResult

  # --- Paso 6: Arranque inicial (omitido si hay reinicio WSL pendiente) -----
  if ($state.wsl_pending_reboot) {
    Write-Host ''
    Write-Warn 'WSL quedó pendiente de reinicio (wsl_pending_reboot=true).'
    Write-Info '  Reinicia Windows y luego inicia Spec2Ship desde el acceso directo del Escritorio o ejecutando start.ps1.'
    return
  }

  if (-not $NoStart -and (-not $WhatIf)) {
    $env:ORCH_ROOT = $script:Root
    $startPs1 = Join-Path $script:Root 'start.ps1'
    try {
      $env:ORCH_BANNER_SHOWN = '1'  # start.ps1 no repite la cabecera al arrancar desde el instalador
      & $startPs1
      Remove-Item Env:\ORCH_BANNER_SHOWN -ErrorAction SilentlyContinue
      $port = if ($env:ORCH_PORT) { $env:ORCH_PORT } else { '8000' }
      $url = "http://127.0.0.1:$port/"
      Start-Process $url
      Write-Ok "Panel abierto en: $url"
    } catch {
      Write-Host ''
      Write-Warn 'El código quedó instalado, pero el backend no arrancó automáticamente.'
      Write-Info "  Motivo: $($_.Exception.Message)"
      Write-Info "  Inícialo cuando quieras con: $startPs1"
    }
  }
}

# Solo PostgreSQL (-ConfigurePostgres): para pasar a PostgreSQL después de instalar o reparar una instalación a medias.
# S2S-117: sin preguntas (lo lanza el panel con UAC). Restablece la contraseña de «postgres» con una generada, la
# guarda en pgpass.conf y crea la base. Los datos de SQLite los copia el arranque siguiente (start.ps1). Lanza una
# excepción si algo falla: el proceso sale con código 1 y el panel lo muestra.
function Invoke-ResetPostgresUnattended {
  Sync-OrchPgPort
  $bin = Get-OrchPostgresBin
  if (-not $bin) { throw 'No se encuentra PostgreSQL en este equipo.' }
  Start-PostgresServiceIfStopped
  if (-not (Wait-PostgresReady $bin $script:PgReadyWaitSeconds)) { throw "PostgreSQL no responde en localhost:$($script:PgPort)." }
  $newPwd = New-RandomPassword
  if (-not (Reset-PostgresPassword $bin $newPwd)) { throw 'No se pudo restablecer la contraseña de «postgres».' }
  $script:DbResult = Initialize-OrchPostgres -NewPassword $newPwd
  if ($script:DbResult.engine -ne 'postgresql') { throw "PostgreSQL sigue sin estar listo: $($script:DbResult.reason_text)" }
  Show-DatabaseSummary $script:DbResult
}

function Invoke-ConfigurePostgresOnly {
  Write-Host "🛰  Spec2Ship Project Assistant — Configurar PostgreSQL" -ForegroundColor Cyan
  if ((Test-IsWindowsPlatform) -and -not (Test-IsAdmin) -and -not $WhatIf) {
    if (Request-UacElevation -Reason 'arrancar el servicio de PostgreSQL o restablecer su contraseña') { return }
  }
  if ($ResetPassword) { Invoke-ResetPostgresUnattended; return }
  $script:DbResult = Initialize-OrchPostgres
  Invoke-OrchDataMigration
  Write-Host ''
  Show-DatabaseSummary $script:DbResult
  if ($script:DbResult.engine -eq 'postgresql') {
    Write-Info '  Arranca Spec2Ship para usarla: stop.ps1 y start.ps1 en la carpeta de datos, o el acceso directo del Escritorio.'
  }
}

# Solo ejecuta el flujo principal si NO está siendo dot-sourced (permite pruebas unitarias limpias)
if ($MyInvocation.InvocationName -ne '.') {
  try {
    if (-not $WhatIf) {
      New-Item -ItemType Directory -Force -Path $script:Root | Out-Null
      New-Item -ItemType Directory -Force -Path $script:LogDir | Out-Null
      if (Test-IsAdmin) { $script:LogFile = $script:LogFile -replace '\.log$', '-admin.log' }
      try {
        Start-Transcript -Path $script:LogFile -Force | Out-Null
        Write-Host "  Registro de esta instalación: $script:LogFile" -ForegroundColor DarkGray
      } catch {
        Write-Host "  ! No se pudo crear el registro $script:LogFile`: $($_.Exception.Message)" -ForegroundColor Yellow
      }
    }
    $script:PgPort = Get-SavedPgPort  # S2S-123: el puerto guardado en una instalación anterior, o 5432
    if ($ConfigurePostgres) { Invoke-ConfigurePostgresOnly } else { Install-Orch }
    $global:LASTEXITCODE = 0
  } catch {
    Write-Host ''
    Write-Host "✗ $($_.Exception.Message)" -ForegroundColor Red
    if (-not $WhatIf -and (Test-Path $script:LogFile)) {
      Write-Host "  Registro completo: $script:LogFile"
    }
    $failedStep = Join-Path $script:LogDir 'ultimo-paso-fallido.log'
    if (-not $WhatIf -and (Test-Path $failedStep) -and (Get-Item $failedStep).LastWriteTime -ge $script:StartedAt) {
      Write-Host "  Salida del último paso fallido: $failedStep"
    }
    Show-InstallHelp $_.Exception.Message
    if ($script:Piped) {
      $global:LASTEXITCODE = 1
      Write-Host '  La ventana queda abierta; revisa el error y vuelve a intentarlo.' -ForegroundColor Yellow
    } elseif ($env:CI -or $NoPause) {
      exit 1
    } else {
      try { Read-Host 'Pulsa Enter para cerrar' | Out-Null } catch { }
      exit 1
    }
  } finally {
    if (-not $WhatIf) {
      try { Stop-Transcript | Out-Null } catch { }
    }
  }
}
