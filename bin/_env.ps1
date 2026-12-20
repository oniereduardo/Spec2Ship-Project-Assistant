# Variables comunes de los scripts de Spec2Ship Project Assistant en Windows (se carga con «. _env.ps1»).
#   ORCH_ROOT  carpeta de datos (por defecto %USERPROFILE%\.ai-orchestrator)
#   ORCH_PORT  puerto del backend: variable de entorno, «port» en config.json o 8000
#   $OrchPgPort  puerto de PostgreSQL: ORCH_PG_PORT, «pg_port» en config.json o 5432 (no se exporta, S2S-132)
#
# S2S-132: «& start.ps1» (y stop, uninstall, orch-update) corre en la consola del usuario, no en un proceso aparte: lo
# que el script escribe en $env: se quedaba en ella. Una ORCH_DATABASE_URL o un ORCH_PORT viejos mandaban después en el
# siguiente arranque, y el PATH crecía en cada uno. Aquí se guardan los valores de antes; cada script los devuelve al
# terminar con «try { … } finally { Restore-OrchEnv }» (también si sale con exit o con un error). Los procesos que
# lanza (el backend) ya los heredaron.
$OrchEnvNames = 'ORCH_ROOT', 'ORCH_PORT', 'ORCH_DATABASE_URL', 'PATH', 'PGCONNECT_TIMEOUT', 'ORCH_UNINSTALL_ROOT_BY_CALLER'
if (-not (Get-Variable -Name OrchEnvSaved -Scope Script -ErrorAction SilentlyContinue)) {
  $script:OrchEnvSaved = @{}
  foreach ($n in $OrchEnvNames) { $script:OrchEnvSaved[$n] = [Environment]::GetEnvironmentVariable($n) }
}
function Restore-OrchEnv {
  foreach ($n in $script:OrchEnvSaved.Keys) {
    $v = $script:OrchEnvSaved[$n]
    # Sin valor antes: se quita (PowerShell convierte $null en "" al pasarlo a SetEnvironmentVariable)
    if ($null -eq $v) { Remove-Item -Path "Env:$n" -ErrorAction SilentlyContinue } else { Set-Item -Path "Env:$n" -Value $v }
  }
}
if (-not $env:ORCH_ROOT) {
  $baseHome = if ($env:USERPROFILE) { $env:USERPROFILE } else { $HOME }
  $env:ORCH_ROOT = Join-Path $baseHome '.ai-orchestrator'
}
if (-not $env:ORCH_PORT) {
  $env:ORCH_PORT = '8000'
  $cfg = Join-Path $env:ORCH_ROOT 'config.json'
  if (Test-Path $cfg) {
    try { $p = (Get-Content -Raw -Encoding UTF8 $cfg | ConvertFrom-Json).port; if ($p) { $env:ORCH_PORT = [string]$p } } catch { }
  }
}
# S2S-123/S2S-132: puerto del PostgreSQL de Spec2Ship en $OrchPgPort: ORCH_PG_PORT si la puso el usuario, «pg_port» en
# config.json o 5432. No se escribe en $env:ORCH_PG_PORT: «& start.ps1» corre en la consola del usuario, la variable se
# quedaba fija en ella y mandaba sobre config.json aunque este cambiara. El backend lee config.json por su cuenta.
function Get-OrchConfigPgPort {
  $cfg = Join-Path $env:ORCH_ROOT 'config.json'
  if (-not (Test-Path $cfg)) { return $null }
  try { $p = (Get-Content -Raw -Encoding UTF8 $cfg | ConvertFrom-Json).pg_port } catch { return $null }
  if ("$p" -match '^\d+$') { return [int]$p }
  return $null
}
function Get-OrchPgPort {
  if ($env:ORCH_PG_PORT -match '^\d+$') { return [int]$env:ORCH_PG_PORT }
  $p = Get-OrchConfigPgPort
  if ($p) { return $p }
  return 5432
}
$OrchPgPort = Get-OrchPgPort

# S2S-132: puerto del servicio de PostgreSQL 16 o posterior que está en marcha (Windows), sin permisos de administrador:
# el proceso del servicio (pg_ctl) y sus hijos, con su puerto de escucha. Con varios, el del puerto -Prefer y después la
# versión más alta. $null si no hay ninguno o no se puede saber.
function Find-OrchRunningPgPort([int]$Prefer = 0) {
  $found = @()
  try {
    foreach ($svc in @(Get-CimInstance -ClassName Win32_Service -Filter "Name LIKE 'postgresql%' AND State='Running'" -ErrorAction Stop)) {
      $m = [regex]::Match([string]$svc.PathName, '[\\/]PostgreSQL[\\/](\d+)', 'IgnoreCase')
      if (-not $m.Success -or [int]$m.Groups[1].Value -lt 16 -or -not $svc.ProcessId) { continue }
      $pids = @([int]$svc.ProcessId) + @(Get-CimInstance -ClassName Win32_Process -Filter "ParentProcessId=$($svc.ProcessId)" -ErrorAction SilentlyContinue |
        ForEach-Object { [int]$_.ProcessId })
      $conn = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $pids -contains [int]$_.OwningProcess } |
        Sort-Object LocalPort)
      if ($conn.Count -gt 0) { $found += [pscustomobject]@{ major = [int]$m.Groups[1].Value; port = [int]$conn[0].LocalPort } }
    }
  } catch { return $null }
  $best = $found | Sort-Object @{ Expression = { $_.port -eq $Prefer }; Descending = $true }, @{ Expression = { $_.major }; Descending = $true } |
    Select-Object -First 1
  if ($best) { return [int]$best.port }
  return $null
}
$OrchApi = if ($env:ORCH_API) { $env:ORCH_API } else { "http://127.0.0.1:$($env:ORCH_PORT)" }

function Test-OrchHealth([int]$TimeoutSec = 2) {
  try { Invoke-RestMethod -Uri "$OrchApi/api/health" -TimeoutSec $TimeoutSec -ErrorAction Stop } catch { $null }
}
