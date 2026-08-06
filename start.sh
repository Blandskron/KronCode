#!/bin/bash
set -e

if [ ! -d "venv" ]; then
    echo -e "\033[0;31mEl entorno virtual no existe. Ejecuta primero ./setup.sh\033[0m"
    exit 1
fi

echo -e "\033[0;36mIniciando servidor web y AI Task Worker de Blandskron AI...\033[0m"
source venv/bin/activate

# Trap para matar procesos hijos (el worker) al hacer Ctrl+C
trap 'kill $(jobs -p)' EXIT

echo "Levantando AI Worker en segundo plano (logs en worker.log)..."
python manage.py run_ai_worker > worker.log 2>&1 &

python manage.py runserver
