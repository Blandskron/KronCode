<#
.SYNOPSIS
Script para ejecutar toda la suite de pruebas de Blandskron AI en Windows.
#>

$ErrorActionPreference = "Stop"

if (!(Test-Path "venv")) {
    Write-Host "El entorno virtual no existe. Ejecuta primero .\setup.ps1" -ForegroundColor Red
    exit 1
}

Write-Host "Ejecutando pruebas de Blandskron AI..." -ForegroundColor Cyan
.\venv\Scripts\python.exe manage.py test

if ($LASTEXITCODE -eq 0) {
    Write-Host "Todas las pruebas pasaron exitosamente." -ForegroundColor Green
} else {
    Write-Host "Se encontraron fallos en las pruebas." -ForegroundColor Red
    exit $LASTEXITCODE
}
