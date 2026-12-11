#!/bin/bash
set -e

if [ ! -d "venv" ]; then
    echo -e "\033[0;31mEl entorno virtual no existe. Ejecuta primero ./setup.sh\033[0m"
    exit 1
fi

echo -e "\033[0;36mIniciando servidor web y AI Task Worker de Blandskron AI...\033[0m"
source venv/bin/activate

python manage.py prepare_local_data
python manage.py migrate --noinput
python manage.py collectstatic --noinput

kron_log_dir="$(python -c 'from config.settings import LOCAL_PATHS; print(LOCAL_PATHS.logs)')"
python manage.py run_ai_worker > "$kron_log_dir/worker.log" 2>&1 &
kron_worker_pid=$!
trap 'kill "$kron_worker_pid" 2>/dev/null || true' EXIT

python -m uvicorn config.asgi:application --host 127.0.0.1 --no-proxy-headers
