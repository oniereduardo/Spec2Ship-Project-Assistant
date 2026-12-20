# Detiene el backend (y el frontend de desarrollo) arrancados con start.ps1 (Windows).
$App = $PSScriptRoot
. (Join-Path $App 'bin\_env.ps1')
try {
foreach ($svc in 'backend', 'frontend') {
  $pidfile = Join-Path $env:ORCH_ROOT "logs\$svc.pid"
  if (Test-Path $pidfile) {
    $id = [int](Get-Content $pidfile)
    try { Stop-Process -Id $id -Force -ErrorAction Stop; Write-Host "✓ $svc detenido" } catch { Write-Host "• $svc no estaba corriendo" }
    Remove-Item $pidfile -Force
  }
}
# Por si se arrancó a mano o con el arranque automático: lo que escuche en el puerto de Spec2Ship.
try {
  Get-NetTCPConnection -LocalPort ([int]$env:ORCH_PORT) -State Listen -ErrorAction Stop |
    ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
} catch { }
} finally {
  Restore-OrchEnv  # S2S-132: la consola queda como estaba
}
