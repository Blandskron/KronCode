<#
.SYNOPSIS
Script para iniciar el servidor web local de Blandskron AI en Windows.
#>

$ErrorActionPreference = "Stop"

if (!(Test-Path "venv")) {
    Write-Host "El entorno virtual no existe. Ejecuta primero .\setup.ps1" -ForegroundColor Red
    exit 1
}

$kronPython = (Resolve-Path -LiteralPath ".\venv\Scripts\python.exe").Path
& $kronPython manage.py prepare_local_data
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $kronPython manage.py migrate --noinput
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $kronPython manage.py collectstatic --noinput
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$kronLogDir = & $kronPython -c 'from config.settings import LOCAL_PATHS; print(LOCAL_PATHS.logs)'
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$kronWorker = Start-Process -FilePath $kronPython -ArgumentList @("manage.py", "run_ai_worker") `
    -RedirectStandardOutput (Join-Path $kronLogDir "worker.log") `
    -RedirectStandardError (Join-Path $kronLogDir "worker-error.log") -WindowStyle Hidden -PassThru

try {
    & $kronPython -m uvicorn config.asgi:application --host 127.0.0.1 --no-proxy-headers
    exit $LASTEXITCODE
} finally {
    if (!$kronWorker.HasExited) { $kronWorker.Kill() }
}
