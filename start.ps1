<#
.SYNOPSIS
Script para iniciar el servidor web local de Blandskron AI en Windows.
#>

$ErrorActionPreference = "Stop"

if (!(Test-Path "venv")) {
    Write-Host "El entorno virtual no existe. Ejecuta primero .\setup.ps1" -ForegroundColor Red
    exit 1
}

Write-Host "Iniciando servidor web y AI Task Worker de Blandskron AI..." -ForegroundColor Cyan
Write-Host "Levantando AI Worker en una nueva ventana..."
Start-Process -FilePath ".\venv\Scripts\python.exe" -ArgumentList "manage.py run_ai_worker" -WindowStyle Normal -Title "Blandskron AI - Worker"
.\venv\Scripts\python.exe manage.py runserver
