#!/bin/bash
set -e

echo -e "\033[0;36mInicializando entorno para Blandskron AI...\033[0m"

if ! command -v python3 &> /dev/null; then
    echo -e "\033[0;31mError: No se encontró Python 3 en el PATH. Por favor instala Python 3.12+.\033[0m"
    exit 1
fi

if [ ! -d "venv" ]; then
    echo "Creando entorno virtual (venv)..."
    python3 -m venv venv
else
    echo "El entorno virtual ya existe."
fi

echo "Activando entorno e instalando dependencias..."
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

if [ ! -f ".env" ]; then
    echo "Copiando .env.example a .env..."
    cp .env.example .env
fi

echo "Ejecutando migraciones de base de datos..."
python manage.py prepare_local_data
python manage.py migrate
python manage.py collectstatic --noinput

echo "Creando usuario administrador por defecto (admin/admin)..."
export DJANGO_SUPERUSER_PASSWORD="admin"
python manage.py createsuperuser --noinput --username admin --email admin@example.com 2>/dev/null || true

echo -e "\033[0;32mInstalación completada exitosamente.\033[0m"
echo "Para iniciar el servidor, ejecuta: ./start.sh"
