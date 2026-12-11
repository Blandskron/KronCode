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

exec python manage.py run_local_web
