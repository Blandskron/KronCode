# Desarrollo (DEVELOPMENT.md)

Este documento guía la configuración del entorno de desarrollo de Blandskron AI.

## Prerrequisitos
- Python 3.12+
- Git

## Instalación del Entorno
1. Clona el repositorio:
   ```bash
   git clone https://github.com/tu-usuario/blandskron-ai.git
   cd blandskron-ai
   ```
2. Crea el entorno virtual:
   ```bash
   python -m venv venv
   # Windows:
   .\venv\Scripts\activate
   # Mac/Linux:
   source venv/bin/activate
   ```
3. Instala las dependencias (por definir, pero usarán `requirements.lock`):
   ```bash
   pip install -r requirements.txt
   ```
4. Inicia las bases de datos locales:
   ```bash
   python manage.py migrate
   ```

## Ejecución del Entorno Local
Deberás levantar dos procesos en dos terminales separadas.
**Terminal 1 (Servidor Web):**
```bash
python manage.py runserver
```

**Terminal 2 (AI Task Worker):**
```bash
python manage.py run_ai_worker
```

*(Nota: En el Sprint 1.1 se proveerán scripts como `start.ps1` para unificar esto localmente).*

## Ejecución de Pruebas
```bash
pytest
```
o
```bash
python manage.py test
```
