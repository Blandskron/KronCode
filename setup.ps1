<#
.SYNOPSIS
Script de instalación de Blandskron AI para Windows.
.DESCRIPTION
Crea un entorno virtual, instala dependencias y prepara la base de datos inicial.
#>

$ErrorActionPreference = "Stop"

Write-Host "Inicializando entorno para Blandskron AI..." -ForegroundColor Cyan

if (!(Get-Command python -ErrorAction SilentlyContinue)) {
    Write-Host "Error: No se encontró Python en el PATH. Por favor instala Python 3.12+." -ForegroundColor Red
    exit 1
}
if (!(Test-Path "venv")) {
    Write-Host "Creando entorno virtual (venv)..."
    python -m venv venv
} else {
    Write-Host "El entorno virtual ya existe."
}

Write-Host "Activando entorno e instalando dependencias..."
.\venv\Scripts\python.exe -m pip install --upgrade pip
.\venv\Scripts\pip.exe install -r requirements.txt

if (!(Test-Path ".env")) {
    Write-Host "Copiando .env.example a .env..."
    Copy-Item .env.example .env
}

Write-Host "Ejecutando migraciones de base de datos..."
.\venv\Scripts\python.exe manage.py prepare_local_data
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
.\venv\Scripts\python.exe manage.py migrate
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
.\venv\Scripts\python.exe manage.py collectstatic --noinput
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Instalación completada exitosamente." -ForegroundColor Green
Write-Host "Para agregar un administrador, ejecuta .\venv\Scripts\python.exe manage.py createsuperuser"
Write-Host "Para iniciar el servidor, ejecuta: .\start.ps1"
