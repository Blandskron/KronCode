$ErrorActionPreference = "Stop"

$kronPython = ".\venv\Scripts\python.exe"
if (!(Test-Path -LiteralPath $kronPython)) { $kronPython = "python" }
$modelFile = & $kronPython -c 'from pathlib import Path; from config.settings import LLM_MODEL_PATH; print(Path(LLM_MODEL_PATH).resolve())'
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$modelDir = Split-Path -Parent $modelFile
# Usaremos un TinyLlama muy liviano (aprox 400MB) para que la descarga sea rápida y sirva de prueba
$url = "https://huggingface.co/TheBloke/TinyLlama-1.1B-Chat-v1.0-GGUF/resolve/main/tinyllama-1.1b-chat-v1.0.Q2_K.gguf"

if (!(Test-Path $modelDir)) {
    New-Item -ItemType Directory -Path $modelDir | Out-Null
}

if (Test-Path -LiteralPath $modelFile) {
    Write-Host "El modelo ya existe en $modelFile." -ForegroundColor Green
    exit 0
}

Write-Host "Descargando TinyLlama (Q2_K) desde HuggingFace (~400MB)... Por favor, espera." -ForegroundColor Cyan
Invoke-WebRequest -Uri $url -OutFile $modelFile

Write-Host "¡Modelo descargado con éxito en $modelFile!" -ForegroundColor Green
