param(
  [Parameter(Mandatory=$true)][string]$AppRoot,
  [Parameter(Mandatory=$true)][string]$OrchRoot,
  [string]$OldPid = "",
  [switch]$ResetPostgres
)
# S2S-117: pasa Spec2Ship a PostgreSQL desde el panel sin ejecutar scripts a mano.
#   -ResetPostgres  restablece la contraseña de «postgres» con el instalador elevado (el usuario solo acepta UAC)
# Después reinicia Spec2Ship: start.ps1 crea la base y copia los datos de SQLite (python -m app.db.migration auto).
# El progreso queda en db_switch.json, que el panel consulta.
$ErrorActionPreference = "Stop"
$StateFile = Join-Path $OrchRoot "db_switch.json"

function Set-SwitchState([string]$Status, [string]$Step, [string]$Err = "") {
  $data = @{ status = $Status; step = $Step; error = $Err; at = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ") }
  # Sin BOM: el backend (Python) lo lee como UTF-8.
  [System.IO.File]::WriteAllText($StateFile, ($data | ConvertTo-Json), (New-Object System.Text.UTF8Encoding($false)))
}

try {
  if ($ResetPostgres) {
    # Si Spec2Ship ya es administrador, Windows no muestra UAC (el usuario lo confirmó en el panel)
    $isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    $step = if ($isAdmin) { "Restableciendo el acceso a PostgreSQL…" } else { "Acepta el aviso de Windows (UAC) para restablecer la contraseña de PostgreSQL…" }
    Set-SwitchState "waiting-admin" $step
    $installer = Join-Path $AppRoot "scripts\install-windows.ps1"
    $argList = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$installer`"", "-ConfigurePostgres", "-ResetPassword", "-NoPause")
    try {
      $p = Start-Process -FilePath "powershell.exe" -Verb RunAs -Wait -PassThru -ArgumentList $argList
    } catch {
      throw "No se concedió el permiso de administrador: Spec2Ship sigue con SQLite."
    }
    if ($p.ExitCode -ne 0) {
      throw "No se pudo restablecer la contraseña de PostgreSQL (código $($p.ExitCode)). Revisa logs\install-*-admin.log en $OrchRoot."
    }
  }
  Set-SwitchState "restarting" "Reiniciando Spec2Ship para pasar a PostgreSQL…"
  Start-Sleep -Milliseconds 600
  if ($OldPid) {
    Stop-Process -Id ([int]$OldPid) -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 1
  }
  Set-SwitchState "done" ""
  & (Join-Path $AppRoot "start.ps1")
} catch {
  Set-SwitchState "error" "" $_.Exception.Message
  exit 1
}
