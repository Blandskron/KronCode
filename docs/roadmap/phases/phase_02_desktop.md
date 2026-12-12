# Etapa 2 — Desktop Foundation

> **Estado de la Etapa:** `En progreso` (`9 SP` pendientes · 3 tareas · Hito objetivo: `v0.3.0-alpha.1`)
> **Tareas terminadas:** `KC-02-T01` a `KC-02-T04` (launcher, servidor loopback, supervisor de procesos y ventana nativa). Su resumen está en [`CHANGELOG.md`](../../../CHANGELOG.md) y su detalle en el historial de Git.
> **Objetivo de la Etapa:** Transformar KronCode en una aplicación de escritorio nativa autónoma mediante el `Desktop Launcher`, `pywebview`, `Uvicorn` ASGI en puerto loopback dinámico, almacenamiento seguro en `keyring`, supervisión de procesos sin huérfanos y empaquetado reproducible con `PyInstaller --onedir` e instaladores iniciales.

---

## Épica E2.2 — Ventana Nativa `pywebview` y Empaquetado Base
### Historia Técnica H2.2 — Shell Nativo, Recuperación de Errores y Congelado `PyInstaller --onedir`

#### `KC-02-T05` — Especificación `PyInstaller --onedir` reproducible (`kroncode.spec`) y `collectstatic` integrado
- **Identificador único:** `KC-02-T05`
- **Título:** Especificación `PyInstaller --onedir` reproducible (`kroncode.spec`) y `collectstatic` integrado
- **Descripción:** Crear `packaging/pyinstaller/kroncode.spec` y el script de compilación multiplataforma `packaging/build_bundle.py` que construye el bundle autónomo `--onedir` en entorno limpio: ejecuta `collectstatic --noinput`, incluye `templates/`, `STATIC_ROOT`, migraciones de todas las `apps/*` e imports ocultos requeridos por `uvicorn`/`django`/`sqlite3`/`pywebview`, excluyendo paquetes de desarrollo/test y directorios `models/` o `db.sqlite3`.
- **Objetivo:** Producir el binario autónomo de KronCode ejecutable sin Python instalado en el sistema.
- **Justificación técnica:** `--onedir` evita la penalización de descompresión en `%TEMP%` de `--onefile` y garantiza carga instantánea de plantillas y estáticos de Django.
- **Estado actual:** `Presentar`
- **Dependencias:** `KC-02-T04`, `KC-01-T07`.
- **Archivos o componentes afectados:** `packaging/pyinstaller/kroncode.spec`, `packaging/build_bundle.py`, `.gitignore` (ajuste selectivo para permitir `packaging/pyinstaller/kroncode.spec` manteniendo ignorados specs temporales raíz).
- **Cambios requeridos:** Ajuste de `sys._MEIPASS` en `apps/core/paths.py` para localizar `TEMPLATES['DIRS']` y `STATIC_ROOT` dentro del bundle congelado.
- **Riesgos:** Módulos dinámicos de Django o `uvicorn.loops`/`protocols` omitidos por el analizador estático de PyInstaller (mitigado declarándolos explícitamente en `hiddenimports`).
- **Consideraciones de seguridad:** Verificar automáticamente en `build_bundle.py` que ningún `.env`, `db.sqlite3` ni `.gguf` haya ingresado a `dist/KronCode/`.
- **Criterios de aceptación:** El ejecutable generado en `dist/KronCode/KronCode(.exe)` pesa < 180 MB comprimido, no contiene modelos ni secretos y arranca Django ASGI con todos sus estilos e iconos.
- **Pruebas requeridas:** Verificación automatizada del contenido del directorio `dist/KronCode/`.
- **Evidencias esperadas:** Reporte de tamaño y árbol del artefacto compilado.
- **Implementación:** `packaging/build_bundle.py` recopila los estáticos con un entorno de compilación mínimo y `PYTHONHASHSEED=0`, compila `packaging/pyinstaller/kroncode.spec` y verifica `dist/KronCode/`. La verificación rechaza `.env`, bases SQLite y sus respaldos, archivos `.gguf`, claves, `desktop.toml` y directorios `models/` con contenido, exige los estáticos y plantillas principales y limita el tamaño comprimido a 180 MiB. Después ejecuta `KronCode --headless-check` con una instalación temporal y sin Python en el `PATH`, y escribe `dist/KronCode-bundle-report.json`. El `.spec` enumera los submódulos de `apps`, `config`, `desktop`, las aplicaciones de `django.contrib` instaladas, los comandos de gestión, `uvicorn` y los backends de `keyring` sin importarlos, y excluye `llama_cpp`, las pruebas y las herramientas de compilación. `packaging/pyinstaller/hooks/hook-django.py` sustituye al hook de PyInstaller, que copiaba la `db.sqlite3` del repositorio y el código fuente de Django como datos. En modo congelado, `apps/core/paths.py` resuelve las plantillas y `staticfiles` desde `sys._MEIPASS`. En ese modo no se lee `.env`, no se adopta la base anterior del repositorio y el servidor Desktop no ejecuta `collectstatic`. El ejecutable no tiene consola y conecta `stdout` y `stderr` a `os.devnull`.
- **Evidencia del 2026-12-11:** En Windows x64 con Python 3.12.14 y PyInstaller 6.22.3, el bundle tiene 1.047 archivos y 41,8 MB. Comprimido ocupa 19,9 MB. La primera compilación detectó y rechazó `db.sqlite3` y el código de Django copiados por el hook estándar. Tras sustituir el hook, la verificación de contenido pasó. `--headless-check` del código con `sys.frozen` y `sys._MEIPASS` apuntando a `dist/KronCode/_internal` sirvió las plantillas, `base.css`, `app.js` y el icono del bundle sin recopilar estáticos. Las 8 pruebas de `tests.packaging` pasaron.
- **Pendiente para `Terminado`:** Smart App Control de Windows bloqueó el ejecutable sin firma en el equipo de desarrollo, así que el arranque real de `KronCode.exe` no se verificó. Falta ejecutar `python packaging/build_bundle.py` en un equipo o runner sin esa política, o con firma de código, para comprobar el descubrimiento congelado de migraciones y comandos y la ventana con estilos. Tampoco se compiló en Linux ni macOS. El icono `.ico` del ejecutable queda para `KC-02-T06`.
- **Definition of Done:** Cumple `RNF-PKG-01` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Desktop Application Engineer`, `DevOps Engineer`.

#### `KC-02-T06` — Constructores iniciales de instaladores Tier 1 (Inno Setup Windows y AppImage/DEB Linux)
- **Identificador único:** `KC-02-T06`
- **Título:** Constructores iniciales de instaladores Tier 1 (Inno Setup Windows y AppImage/DEB Linux)
- **Descripción:** Crear las definiciones versionadas de empaquetado para plataformas Tier 1: `packaging/windows/kroncode.iss` (Inno Setup 6: instalación por usuario sin UAC obligatorio, detección WebView2, accesos directos y desinstalación que preserva modelos/datos salvo confirmación explícita) y `packaging/linux/` (generadores de `.AppImage` y paquete `.deb` con entrada `.desktop`, icono SVG y dependencia `gir1.2-webkit2-4.1`), más esqueleto `.app`/`.dmg` en `packaging/macos/`.
- **Objetivo:** Entregar los primeros instaladores funcionales de doble clic desde la etapa Alpha.
- **Justificación técnica:** Validar tempranamente las restricciones reales de permisos de carpetas de instalación y librerías gráficas del SO en lugar de posponerlo todo al final del proyecto.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-02-T05`.
- **Archivos o componentes afectados:** `packaging/windows/kroncode.iss`, `packaging/linux/build_deb.sh`, `packaging/linux/build_appimage.sh`, `packaging/macos/build_dmg.sh`, `docs/distribution/packaging_strategy.md`.
- **Cambios requeridos:** Scripts parametrizados por versión semántica leída desde `apps/core/__version__.py`.
- **Riesgos:** Borrado accidental de modelos GGUF al desinstalar/actualizar (mitigado: los modelos viven en `platformdirs.user_data_dir`, fuera de `{app}` de Inno Setup y `/opt/kroncode`).
- **Consideraciones de seguridad:** Permisos de solo lectura para binarios instalados y generación de archivo `.sha256` junto a cada instalador construido.
- **Criterios de aceptación:** Compilación limpia del instalador en el entorno objetivo generando artefacto instalable y desinstalable sin tocar `user_data_dir/models`.
- **Pruebas requeridas:** Validación de sintaxis/ejecución del constructor de instalador en CI Tier 1.
- **Evidencias esperadas:** Artefacto instalador Alpha + checksum SHA-256 verificado.
- **Definition of Done:** Cumple `DoD-01` a `DoD-10`.
- **Prioridad:** `P1`
- **Story Points:** `3` (`M`)
- **Skills requeridas:** `Desktop Application Engineer`, `DevOps Engineer`.

#### `KC-02-T07` — Arnés automatizado de smoke-test de arranque congelado sin Python en PATH
- **Identificador único:** `KC-02-T07`
- **Título:** Arnés automatizado de smoke-test de arranque congelado sin Python en PATH
- **Descripción:** Implementar `tests/packaging/test_frozen_smoke.py` que lanza el binario `dist/KronCode/KronCode(.exe) --headless-check` con un `PATH` limpio (sin ningún intérprete Python externo accesible) y un `KRONCODE_DATA_DIR` temporal virgen, verificando que crea la BD SQLite en modo WAL, aplica todas las migraciones, levanta Uvicorn, responde `200 OK` en `/api/core/ping/` y estáticos, y termina con `exit code 0` y `0` procesos hijos residuales.
- **Objetivo:** Automatizar la puerta `QG-05` desde la Etapa 2 para impedir que futuras etapas rompan silenciosamente el ejecutable congelado.
- **Justificación técnica:** La mayoría de regresiones en PyInstaller ocurren cuando una nueva dependencia introduce un import dinámico no detectado hasta el día del release.
- **Estado actual:** `En progreso`
- **Dependencias:** `KC-02-T05`.
- **Archivos o componentes afectados:** `tests/packaging/test_frozen_smoke.py`, `.github/workflows/ci-desktop-smoke.yml`.
- **Cambios requeridos:** Script de prueba de caja negra sobre el ejecutable compilado y workflow inicial de GitHub Actions.
- **Riesgos:** Falsos positivos por timeout en runners lentos (usar timeout holgado de 25 s con polling cada 100 ms).
- **Consideraciones de seguridad:** El modo `--headless-check` cierra el servidor inmediatamente tras completar el autodiagnóstico local, nunca deja puertos abiertos.
- **Criterios de aceptación:** El binario congelado pasa el smoke-test completo con Python eliminado del `PATH` en < 15 s.
- **Pruebas requeridas:** Ejecución del propio `test_frozen_smoke.py` en local y en GitHub Actions.
- **Evidencias esperadas:** Log del workflow / test mostrando bootstrap limpio, ping 200 y cierre sin huérfanos.
- **Implementación:** `tests/packaging/test_frozen_smoke.py` se activa con `KRONCODE_FROZEN_SMOKE=1`. El primer caso ejecuta `--headless-check` en una instalación virgen y sin Python en el `PATH`. Comprueba el código de salida, el journal de SQLite, que las migraciones aplicadas coincidan con las del código fuente y que no queden procesos hijos. El segundo, sólo en Windows, abre la ventana real, confirma por la depuración de WebView2 que llega al perfil autenticado, la cierra con `WM_CLOSE` y exige un cierre limpio. `.github/workflows/ci-desktop-smoke.yml` compila el bundle y ejecuta la prueba en `windows-latest` y `ubuntu-22.04`.
- **Evidencia del 2026-12-11:** Los dos casos pasaron en Windows 11 x64 contra `kroncode_app.py` sin congelar, lo que valida el arnés pero no el ejecutable.
- **Pendiente para `Presentar`:** La primera ejecución del workflow con el binario congelado, que también aporta la evidencia que falta en `KC-02-T05`.
- **Definition of Done:** Cumple `QG-05` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `1` (`XS`)
- **Skills requeridas:** `QA Engineer`, `DevOps Engineer`.
