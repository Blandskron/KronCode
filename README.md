# KronCode

*Your Code. Your Models. Your Agents.*

KronCode evoluciona Blandskron AI hacia un entorno de desarrollo asistido por IA que se ejecuta en el equipo del usuario. Es una aplicación local sobre Django 5.2, Uvicorn y SQLite que se abre en una ventana nativa (`pywebview`) o en el navegador.

Hoy incluye:

- un gestor de modelos GGUF locales y de proveedores remotos;
- chat por streaming con cancelación;
- un IDE por workspace: explorador, editor Monaco con pestañas, comparación de versiones, apertura rápida, búsqueda global con reemplazo previsualizado, Panel de Problemas y terminales del sistema;
- un motor de contexto incremental: índice SQLite `FTS5`, AST Tree-sitter, *Repo-Map* y búsqueda híbrida con `sqlite-vec`;
- un agente con aprobación por paso y auditoría.

El [roadmap](docs/roadmap/ROADMAP.md) indica la etapa actual, la siguiente tarea y lo que falta hasta la versión 1.0. Los cambios ya entregados están en el [CHANGELOG](CHANGELOG.md).

## Arquitectura

KronCode es un monolito modular Django. Uvicorn sirve la interfaz, los archivos estáticos, los eventos SSE y el WebSocket de la terminal en loopback. Los datos persistentes residen en SQLite. El paquete `desktop/` prepara la instalación local, arranca el servidor embebido y abre la ventana nativa.

La [arquitectura actual](docs/architecture/current_architecture.md) describe módulos, rutas y flujos en funcionamiento. Las decisiones están en los [ADR](docs/decisions/).

## Preparar el entorno

Requisitos: Python 3.12 o posterior y Git.

```bash
git clone https://github.com/Blandskron/KronCode.git
cd KronCode
python -m venv venv
# Windows:
.\venv\Scripts\activate
# Mac/Linux:
source venv/bin/activate
pip install -r requirements.txt
```

Prepara los directorios de usuario, migra la base y recopila los estáticos:

```bash
python manage.py prepare_local_data
python manage.py migrate --noinput
python manage.py collectstatic --noinput
```

## Ejecutar

`start.ps1` y `start.sh` preparan los directorios, actualizan la base y los estáticos, y ejecutan `python manage.py run_local_web`. Ese comando inicia Uvicorn y el worker supervisado. Abre `http://127.0.0.1:8000` para entrar en la aplicación. El worker escribe su salida en `worker.log` dentro del directorio local de logs.

También puedes ejecutar Uvicorn directamente desde el directorio de `manage.py`. Con `DJANGO_DEBUG=False`, el servidor ASGI entrega los archivos recopilados en `STATIC_ROOT`.

```bash
python -m uvicorn config.asgi:application --host 127.0.0.1 --no-proxy-headers --ws wsproto
```

Crea un administrador, si lo necesitas, con `python manage.py createsuperuser`. Si una instalación anterior conserva el administrador de demostración, usa `python manage.py changepassword admin` para actualizar su contraseña.

Si omites `DJANGO_SECRET_KEY`, el primer arranque genera una clave y la guarda en `django-secret-key` dentro del directorio de configuración del usuario. Con `KRONCODE_DATA_DIR`, se usa su subdirectorio `config/`. Conserva ese archivo si trasladas una instalación.

### Datos locales

KronCode usa `platformdirs` para ubicar `kroncode.sqlite3`, los modelos y los logs en los directorios del usuario. `KRONCODE_DATA_DIR` permite configurar otra carpeta de datos. `LLM_MODEL_PATH` selecciona un archivo GGUF concreto.

La interfaz usa español. Configura `KRONCODE_TIME_ZONE` con un identificador IANA como `America/Santiago` para mostrar fechas locales. El valor predeterminado es UTC y SQLite conserva las marcas temporales en UTC.

Las conexiones a bases persistentes usan WAL con SQLite 3.51.3 o posterior, o con los parches de las ramas 3.44 y 3.50. Las versiones afectadas por el fallo de reinicio de WAL conservan el journal de reversión. [Documentación de SQLite](https://sqlite.org/wal.html#the_wal_reset_bug)

Cuando se usa la ubicación predeterminada y todavía no existe `kroncode.sqlite3`, `prepare_local_data` adopta la antigua `db.sqlite3` del proyecto mediante el respaldo de SQLite. La base original se conserva. Con una carpeta personalizada, ejecuta `python manage.py prepare_local_data --import-legacy` antes de migrar para adoptar explícitamente la base anterior.

## Pruebas

```bash
python manage.py test
python tests/smoke/local_asgi.py
```

La prueba de arranque usa una base temporal, un backend simulado y un puerto local efímero. Con Node y Chrome instalados, puedes incluir las comprobaciones de interfaz con `python tests/smoke/local_asgi.py --chrome "<ruta de Chrome>"`.

Para revisar la interfaz, usa `tests/smoke/ui_quality.py` como indica [Quality Gates](docs/quality/quality_gates.md#7-interfaz-y-kron-design-system). Con `DJANGO_DEBUG=True`, `/api/core/design-system/` muestra el catálogo de componentes.

Ejecuta `python manage.py test tests.desktop` para probar el arranque en directorios temporales. En Windows, la prueba del archivo privado comprueba la ACL del usuario que ejecuta la suite.

Ejecuta `python manage.py test apps.runtime` para verificar reinicios, heartbeats, filtrado del entorno, terminales y cierre de árboles reales. La prueba usa procesos Python temporales y mata exclusivamente al padre que creó como parte del escenario de cierre abrupto.

## Escritorio

Ejecuta `python -m desktop` para preparar y migrar una instalación Desktop. El comando termina tras preparar la base de datos. Devuelve código 2 si otro launcher ya tiene el bloqueo.

El launcher guarda la última versión inicializada en `desktop.toml`. Ante un cambio de versión, SQLite crea `kroncode.sqlite3.bak-<versión>` antes de migrar. Usa `bak-pre-desktop` para la primera adopción de una base existente. Si falla la migración, el archivo de respaldo se conserva para recuperación. Los logs rotativos quedan en `launcher.log` dentro del directorio local de logs.

Para probar el servidor Desktop con una cuenta local que tenga contraseña, ejecuta `python -m desktop --serve --desktop-user <usuario>`. El launcher muestra la URL local de inicio de sesión y conserva el bloqueo hasta que cierres el servidor. El perfil y el bloqueo por contraseña se guardan en `desktop.toml`. En el siguiente arranque puedes usar `python -m desktop --serve` para reutilizar el perfil guardado.

Para abrir la ventana nativa, ejecuta `python kroncode_app.py`. Usa `--desktop-user <usuario>` para elegir el perfil y `--require-password` o `--no-password` para cambiar el bloqueo guardado. Si el arranque falla, la ventana muestra el diagnóstico, el registro y los respaldos de la base. Al cerrar la ventana se detienen el servidor y los procesos supervisados.

`python kroncode_app.py --headless-check` verifica el arranque, la sesión y el cierre sin interfaz gráfica. `python tests/smoke/desktop_window.py` abre la ventana real con una instalación temporal y requiere un escritorio gráfico. En Linux sin pantalla, usa `xvfb-run`.

### Bundle de escritorio

Instala `packaging/requirements-build.txt` y ejecuta `python packaging/build_bundle.py` para compilar `dist/KronCode/`. El script recopila los estáticos, compila con PyInstaller y verifica que no entren `.env`, bases SQLite, claves ni modelos GGUF. Después arranca `KronCode --headless-check` con una instalación temporal y guarda el reporte en `dist/KronCode-bundle-report.json`. Usa `--verify` para revisar un bundle existente y `--no-smoke` para omitir el arranque. Windows puede bloquear el ejecutable sin firma cuando Smart App Control está activo.

Con el bundle compilado, define `KRONCODE_FROZEN_SMOKE=1` y ejecuta `python manage.py test tests.packaging.test_frozen_smoke` para probar el ejecutable sin Python en el `PATH`. En Windows la prueba abre y cierra la ventana real. El workflow `Desktop smoke` hace lo mismo en runners limpios de GitHub Actions.

### Instaladores

Con el bundle compilado, `python packaging/build_installer.py` crea los instaladores del sistema actual en `dist/installers/`, cada uno con su `.sha256`. La versión sale de `apps/core/__version__.py`.

- **Windows:** requiere Inno Setup 6. El instalador es por usuario y no pide permisos de administrador.
- **Linux:** compila en Ubuntu 22.04 con `libgirepository1.0-dev`, `libcairo2-dev`, `pkg-config`, `gir1.2-gtk-3.0` y `gir1.2-webkit2-4.1`. Para la AppImage, define `APPIMAGETOOL` y `APPIMAGE_RUNTIME` con las rutas de los archivos verificados. El workflow indica sus versiones y hashes.
- **macOS:** `packaging/macos/build_dmg.sh` es un esqueleto sin probar ni firmar.

Al desinstalar se conservan los datos y los modelos. En Windows, el desinstalador ofrece borrarlos y la respuesta predeterminada es no. `KRONCODE_INSTALLER_SMOKE=1` activa la prueba que instala y desinstala de verdad: úsala sólo en un equipo desechable.

`packaging/windows/kroncode.ico` se regenera con `python packaging/make_icon.py`.

## Catálogo de activos

Regenera el catálogo cuando cambien los activos del repositorio. Usa `--check` en una comprobación de CI para detectar diferencias sin reescribir el archivo.

```bash
python manage.py generate_asset_catalog
python manage.py generate_asset_catalog --check
python manage.py test tests.security
```

El generador toma la etapa y la próxima tarea del roadmap. Los metadatos editoriales se mantienen en [asset-catalog.metadata.json](docs/asset-catalog.metadata.json). La suite Django también revisa la sincronización del catálogo y analiza el código Python del repositorio para detectar llamadas prohibidas.

## Contribuir

1. **Empieza con un Issue.** Documenta el problema o la mejora y discute allí el enfoque antes de abrir un Pull Request. Para vulnerabilidades, usa el [canal de reporte de seguridad](SECURITY.md#reporte-de-vulnerabilidades).
2. **Agentes de IA:** lee [`AGENTS.md`](AGENTS.md) y las skills de `.agents/skills/` antes de actuar sobre su dominio. En modo asistido, crea un `implementation_plan.md` para la tarea y espera su aprobación antes de modificar código; retíralo cuando termine su función.
3. **Pruebas:** ejecuta las de la sección [Pruebas](#pruebas) y adjunta las evidencias aplicables de los [Quality Gates](docs/quality/quality_gates.md). Los cambios en rutas y herramientas requieren pruebas de los controles afectados.
4. **Decisiones y dependencias:** los cambios estructurales, las dependencias nuevas y las desviaciones de los principios del proyecto requieren un ADR en [`docs/decisions/`](docs/decisions/).
5. **Commits:** usamos Conventional Commits (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `chore:`).
6. **Licencia:** la licencia del código está pendiente de definición (`KC-12`). Las bibliotecas de terceros conservan las licencias registradas en el [manifiesto de recursos locales](static/vendor/manifest.json).

## Documentación

| Área | Documentos |
|---|---|
| Plan | [Roadmap](docs/roadmap/ROADMAP.md) (fuente única de verdad) · [Backlog](docs/roadmap/backlog.md) · [Fases pendientes](docs/roadmap/phases/) |
| Producto | [Visión, principios y glosario](docs/product/vision.md) |
| Arquitectura | [Actual](docs/architecture/current_architecture.md) · [Motor de contexto](docs/architecture/context_engine.md) · [Núcleo agéntico, multiagente, skills y MCP](docs/architecture/agentic_architecture.md) · [ADR](docs/decisions/) |
| Seguridad | [Política](SECURITY.md) · [Modelo de amenazas](docs/security/threat_model.md) · [Modelo de permisos](docs/security/permission_model.md) · [Requisitos](docs/security/security_requirements.md) |
| Calidad | [Quality Gates](docs/quality/quality_gates.md) · [Criterios de aceptación](docs/quality/acceptance_criteria.md) |
| Distribución | [Empaquetado, compatibilidad y CI/CD](docs/distribution/packaging_strategy.md) |
| Interfaz | [Kron Design System](docs/design-system/DESIGN_SYSTEM.md) · [Tokens](docs/design-system/DESIGN_TOKENS.md) · [Componentes](docs/design-system/COMPONENT_CATALOG.md) · [Guía UX/UI](docs/design-system/UX_UI_GUIDELINES.md) |
| Agentes | [`AGENTS.md`](AGENTS.md) · [Catálogo de activos](docs/generated/asset-catalog.json) |
