#!/bin/bash
set -e

if [ ! -d "venv" ]; then
    echo -e "\033[0;31mEl entorno virtual no existe. Ejecuta primero ./setup.sh\033[0m"
    exit 1
fi

echo -e "\033[0;36mEjecutando pruebas de Blandskron AI...\033[0m"
source venv/bin/activate
python manage.py test

echo -e "\033[0;32mTodas las pruebas pasaron exitosamente.\033[0m"
