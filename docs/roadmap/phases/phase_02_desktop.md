# Etapa 2 — Desktop Foundation

> **Estado de la Etapa:** `En progreso` (`29 SP` · 7 tareas · Hito objetivo: `v0.3.0-alpha.1`)
> **Objetivo de la Etapa:** Transformar KronCode en una aplicación de escritorio nativa autónoma mediante el `Desktop Launcher`, `pywebview`, `Uvicorn` ASGI en puerto loopback dinámico, almacenamiento seguro en `keyring`, supervisión de procesos sin huérfanos y empaquetado reproducible con `PyInstaller --onedir` e instaladores iniciales.
> **Siguiente tarea ejecutable:** **`KC-02-T05`**.

---

## Épica E2.1 — Desktop Launcher, Ciclo de Vida Local y Supervisión de Procesos
### Historia Técnica H2.1 — Bootstrap Autónomo, Servidor Loopback y Cierre Limpio Sin Huérfanos

#### `KC-02-T01` — Bootstrap `Desktop Launcher`: single-instance lock, `SECRET_KEY` en `keyring` y migración con backup
- **Identificador único:** `KC-02-T01`
- **Título:** Bootstrap `Desktop Launcher`: single-instance lock, `SECRET_KEY` en `keyring` y migración con backup
- **Descripción:** Crear el paquete `desktop/` (`desktop/launcher.py`, `desktop/config.py`, `desktop/lock.py`) encargado de verificar instancia única (`launcher.lock`), inicializar directorios `platformdirs`, generar/recuperar `SECRET_KEY` única por instalación en `keyring` (con fallback local `0o600`), rotar logs y ejecutar `migrate --noinput` creando copia de respaldo automática de `kroncode.sqlite3` cuando detecte salto de versión.
- **Objetivo:** Permitir inicialización cero-comandos y segura de Django fuera de entornos de desarrollo.
- **Justificación técnica:** Cumple los primeros 5 requisitos del Desktop Launcher (`ADR-0007`).
- **Estado actual:** `Terminado`
- **Dependencias:** `KC-01-T04`, `KC-01-T05`.
- **Archivos o componentes afectados:** `desktop/__init__.py`, `desktop/launcher.py`, `desktop/config.py`, `desktop/lock.py`, `requirements.txt` (`keyring`), `tests/desktop/test_bootstrap.py`.
- **Cambios requeridos:** Gestión de lockfile con verificación de PID vivo (`psutil.pid_exists`), integración `keyring`, backup atómico `sqlite3.Connection.backup()` antes de migrar.
- **Riesgos:** Entornos Linux minimalistas sin demonio DBus SecretService (mitigado con fallback de archivo local con permisos estrictos de propietario `0o600`).
- **Consideraciones de seguridad:** Nunca escribir `SECRET_KEY` ni tokens en logs de diagnóstico (`launcher.log`).
- **Criterios de aceptación:** Dos invocaciones simultáneas del launcher detectan la instancia activa sin corromper la BD; el cambio de versión genera respaldo verificable `.bak` antes de migrar.
- **Pruebas requeridas:** Tests de bloqueo de doble instancia, generación de `SECRET_KEY`, backup pre-migración y fallo simulado de `keyring`.
- **Evidencia del 2026-12-11:** Las 9 pruebas de `python manage.py test tests.desktop` pasaron en Windows y Linux. Verifican exclusión entre procesos y recuperación tras terminación, conservación de la clave, permisos privados, rotación de logs, migración real con respaldo y recuperación de fallos. En Windows se verificó además una entrada temporal del llavero nativo. En Linux sin Secret Service, `python -m desktop` creó el archivo de clave con modo `0600`.
- **Verificación de regresiones:** La suite Django en Windows pasó 88 pruebas y omitió una por permisos de enlaces simbólicos. El smoke test ASGI con Chrome verificó el arranque web y SQLite WAL.
- **Definition of Done:** Cumple `ADR-0007` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Desktop Application Engineer`, `Python/Django Engineer`, `Cybersecurity Engineer`.

#### `KC-02-T02` — Servidor `Uvicorn` embebido en puerto loopback dinámico y handshake de sesión Desktop
- **Identificador único:** `KC-02-T02`
- **Título:** Servidor `Uvicorn` embebido en puerto loopback dinámico y handshake de sesión Desktop
- **Descripción:** Implementar en `desktop/server.py` la reserva segura de un puerto TCP disponible en `127.0.0.1`, el arranque programático de `uvicorn.Server` en hilo controlado con `ALLOWED_HOSTS` y `CSRF_TRUSTED_ORIGINS` ajustados exactamente a `127.0.0.1:<port>`, el sondeo de disponibilidad (`/api/core/ping/`) y el endpoint `/accounts/desktop-handshake/` que valida un nonce criptográfico de un solo uso para autenticar automáticamente la ventana `pywebview` en el perfil local del usuario (manteniendo opción de bloqueo por contraseña local si el usuario la activa).
- **Objetivo:** Ofrecer experiencia de escritorio inmediata sin colisiones de puertos y protegida frente a accesos no autorizados de otros procesos/usuarios en el mismo host.
- **Justificación técnica:** Un puerto fijo (ej. `8000`) falla si el desarrollador ya corre otro proyecto Django; un servidor local sin auth expone herramientas del agente a otros procesos locales (`TM-13`).
- **Estado actual:** `Terminado`
- **Dependencias:** `KC-02-T01`.
- **Archivos o componentes afectados:** `desktop/server.py`, `apps/accounts/desktop_auth.py`, `apps/accounts/views.py`, `apps/accounts/urls.py`, `tests/desktop/test_server_handshake.py`.
- **Cambios requeridos:** Controlador `EmbeddedASGIServer` (`start`, `wait_until_ready`, `stop`), generación de `one_time_nonce` en memoria con expiración de 30 s e invalidación inmediata tras el primer consumo.
- **Riesgos:** Reutilización del nonce (mitigado invalidándolo atómicamente en el primer uso y rechazando cualquier segundo intento con `403`).
- **Consideraciones de seguridad:** Cookie de sesión con `HttpOnly=True`, `SameSite='Strict'`; bind exclusivo a `127.0.0.1`.
- **Criterios de aceptación:** El servidor inicia en cualquier puerto libre cuando el `8000` está ocupado, responde `200` en `/api/core/ping/`, autentica el primer uso del nonce y rechaza con `403` el segundo intento o peticiones sin cookie.
- **Pruebas requeridas:** Tests de colisión de puerto, consumo único de nonce, expiración y parada limpia de Uvicorn.
- **Evidencia del 2026-12-11:** Las pruebas de `python manage.py test tests.desktop.test_server_handshake` verificaron puerto 8000 ocupado, validación de host y origen, expiración y consumo concurrente del código, rechazo de una sesión previa, persistencia del bloqueo por contraseña y cierre del socket. En Windows se ejecutó también el intercambio real desde Chrome.
- **Verificación de regresiones:** En Windows pasaron 96 pruebas de Django y se omitió una por permisos de enlaces simbólicos. En Linux pasaron las pruebas del servidor y el handshake con la comprobación de Chrome omitida. La prueba de arranque ASGI y Chrome comprobó el inicio de sesión web, SQLite WAL y SSE.
- **Definition of Done:** Cumple `SEC-NET-01`, `SEC-AUTH-02` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Desktop Application Engineer`, `Cybersecurity Engineer`, `Python/Django Engineer`.

#### `KC-02-T03` — Supervisor de procesos multiplataforma sin huérfanos (Windows Job Objects y POSIX PGID)
- **Identificador único:** `KC-02-T03`
- **Título:** Supervisor de procesos multiplataforma sin huérfanos (Windows Job Objects y POSIX PGID)
- **Descripción:** Refactorizar `apps/runtime` creando `apps/runtime/supervisor.py` (`ProcessSupervisor`), capaz de registrar, monitorear health/heartbeats, reiniciar con backoff controlado y detener todos los procesos hijos (`llama-server`, workers, shells PTY, servidores MCP), vinculándolos a un **Windows Job Object** con `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` (vía `ctypes` `Win32 API`, sin requerir `pywin32` pesado) en Windows y a grupos de procesos (`start_new_session=True` + `os.killpg` + `PR_SET_PDEATHSIG` en Linux) en sistemas POSIX.
- **Objetivo:** Garantizar al 100 % que cerrar o matar KronCode jamás deje procesos huérfanos consumiendo RAM/VRAM en segundo plano.
- **Justificación técnica:** Resuelve el riesgo crítico `RSK-04` y reemplaza el polling desconectado de `run_ai_worker` por supervisión real.
- **Estado actual:** `Terminado`
- **Dependencias:** `KC-02-T01`.
- **Archivos o componentes afectados:** `apps/runtime/supervisor.py`, `apps/runtime/win32_job.py`, `apps/runtime/posix_group.py`, `apps/runtime/models.py`, `apps/runtime/tests.py`.
- **Cambios requeridos:** Abstracción multiplataforma de árbol de procesos, registro de PIDs activos, apagado escalonado (`SIGTERM`/cierre limpio → espera 3 s → `SIGKILL`/`TerminateJobObject`).
- **Riesgos:** Permisos de Job Objects anidados en versiones antiguas de Windows (soportados nativamente desde Windows 8/10+).
- **Consideraciones de seguridad:** Sanitización obligatoria de `env` en todo proceso lanzado por el supervisor.
- **Criterios de aceptación:** Al lanzar 3 subprocesos hijos de larga duración y cerrar el supervisor (tanto por `shutdown()` normal como matando abruptamente un proceso padre en un test), los 3 hijos desaparecen del sistema en < 2 s.
- **Pruebas requeridas:** Pruebas reales con procesos hijos `python -c "import time; time.sleep(60)"` verificando limpieza normal y por muerte abrupta del padre.
- **Evidencias esperadas:** `python manage.py test apps.runtime` en verde con `0` procesos residuales.
- **Evidencia del 2026-12-11:** Las pruebas de `apps.runtime` pasaron en Windows y Linux, con una omisión específica de plataforma en cada suite. Se verificaron tres procesos y un descendiente que dejaron de ejecutarse en menos de dos segundos tanto al cerrar el supervisor como al terminar abruptamente al padre. `run_local_web` respondió al ping, procesó un trabajo en SQLite con su worker y lo cerró al perder al padre. La verificación nativa de macOS queda pendiente.
- **Definition of Done:** Cumple `ADR-0007` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Desktop Application Engineer`, `Python/Django Engineer`, `DevOps Engineer`.

---

## Épica E2.2 — Ventana Nativa `pywebview` y Empaquetado Base
### Historia Técnica H2.2 — Shell Nativo, Recuperación de Errores y Congelado `PyInstaller --onedir`

#### `KC-02-T04` — Ventana nativa `pywebview`, pantalla de recuperación de arranque y `js_api` mínima segura
- **Identificador único:** `KC-02-T04`
- **Título:** Ventana nativa `pywebview`, pantalla de recuperación de arranque y `js_api` mínima segura
- **Descripción:** Implementar `desktop/shell.py` y `desktop/recovery.py` con `pywebview`: apertura de ventana nativa persistiendo geometría/estado maximizado, diálogo nativo seguro `js_api` (`select_workspace_folder`, `select_gguf_file`, `reveal_path`), pantalla HTML local embebida de diagnóstico/recuperación si el backend fallase al iniciar (con visor de logs y restauración de `.bak`), e interceptación de cierre (`closing`) conectada a `ProcessSupervisor.shutdown()` y `EmbeddedASGIServer.stop()`.
- **Objetivo:** Entregar la experiencia completa de ventana nativa de escritorio sin intervención por consola.
- **Justificación técnica:** Permite seleccionar carpetas locales con el explorador nativo del SO (superando la limitación de los navegadores web que ocultan la ruta absoluta real por sandbox).
- **Estado actual:** `Terminado`
- **Dependencias:** `KC-02-T02`, `KC-02-T03`.
- **Archivos o componentes afectados:** `desktop/shell.py`, `desktop/recovery.py`, `kroncode_app.py` (entry point desktop), `requirements.txt` (`pywebview`), `static/js/app.js`, `templates/projects/list.html`, `tests/desktop/test_shell_api.py`.
- **Cambios requeridos:** Entry point `kroncode_app.py` (con flag `--headless-check` para CI sin display gráfico), botón *"Examinar carpeta…"* en registro de workspace cuando `window.pywebview` está presente y degradación limpia a input de texto en modo navegador dev.
- **Riesgos:** Runners CI Linux sin servidor X11/Wayland (mitigado con `xvfb-run` en E2E y modo `--headless-check` en smoke tests rápidos).
- **Consideraciones de seguridad:** `SEC-WEB-03`: `js_api` jamás acepta rutas desde JS para leer archivos arbitrarios; `select_workspace_folder` abre el diálogo nativo del SO donde **el humano** elige la carpeta.
- **Criterios de aceptación:** `python kroncode_app.py` abre la ventana nativa KronCode autenticada, permite elegir carpeta con diálogo nativo del SO, muestra pantalla de recuperación ante error simulado de BD y cierra todos los hilos/procesos al pulsar la `X`.
- **Pruebas requeridas:** Tests unitarios de `js_api`, flujo de recuperación ante BD corrupta simulada y test `--headless-check`.
- **Evidencias esperadas:** Logs limpios de ciclo completo de arranque y apagado + tests en verde.
- **Implementación:** `kroncode_app.py` abre la ventana con una pantalla de inicio y arranca `desktop_server()` en un hilo, que conserva el bloqueo de la instalación. El puente publica `select_workspace_folder`, `select_gguf_file` y `reveal_path`. Los diálogos sólo responden en el origen loopback del arranque y `reveal_path` acepta los nombres `data`, `logs` y `models`, no rutas. Los métodos de recuperación (`recovery_details`, `read_log`, `restore_backup`, `restart`) sólo responden en la pantalla de recuperación. Los métodos internos del shell se marcan para que pywebview no los publique. La geometría y el estado maximizado se guardan en `[window]` de `desktop.toml`. Al cerrar la ventana se guarda la geometría, se detiene Uvicorn, se apaga el `ProcessSupervisor` y se libera el bloqueo.
- **Recuperación:** La pantalla muestra el error de arranque sin detalles internos, el final redactado de `launcher.log`, la carpeta de registros y los respaldos `kroncode.sqlite3.bak-*`. Al restaurar se verifica el respaldo, la base actual y sus archivos `-wal`/`-shm` se renombran a `.damaged-<fecha>` y `desktop.toml` vuelve a la versión del respaldo para que el siguiente arranque migre. *Reintentar inicio* abre un proceso nuevo. Aún no existe la opción de modo seguro sin modelos, porque el arranque todavía no carga modelos.
- **Evidencia del 2026-12-11:** Las 25 pruebas de `python manage.py test tests.desktop.test_shell_api` pasaron en Windows. Cubren la lista de métodos que pywebview publica, el rechazo de páginas ajenas y de rutas, los diálogos simultáneos, la geometría con eventos desordenados y pantallas desconectadas, la restauración con el bloqueo ocupado y el flujo `--headless-check` con una base dañada. `python tests/smoke/desktop_window.py` abrió WebView2 dos veces. El arranque sano completó la sesión Desktop, mostró *Examinar carpeta…* y cerró en 6,3 s, sin procesos supervisados residuales. El arranque con la base dañada mostró la recuperación y restauró el respaldo. La elección manual de una carpeta en el diálogo del sistema y las pruebas en Linux y macOS quedan pendientes.
- **Verificación de regresiones:** La suite Django en Windows ejecutó 130 pruebas y omitió 3 por plataforma o permisos. Antes de regenerar el catálogo, sólo falló su comprobación de sincronización.
- **Definition of Done:** Cumple `ADR-0007` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Desktop Application Engineer`, `UX/UI Engineer`, `Cybersecurity Engineer`.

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
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-02-T05`.
- **Archivos o componentes afectados:** `tests/packaging/test_frozen_smoke.py`, `.github/workflows/ci-desktop-smoke.yml`.
- **Cambios requeridos:** Script de prueba de caja negra sobre el ejecutable compilado y workflow inicial de GitHub Actions.
- **Riesgos:** Falsos positivos por timeout en runners lentos (usar timeout holgado de 25 s con polling cada 100 ms).
- **Consideraciones de seguridad:** El modo `--headless-check` cierra el servidor inmediatamente tras completar el autodiagnóstico local, nunca deja puertos abiertos.
- **Criterios de aceptación:** El binario congelado pasa el smoke-test completo con Python eliminado del `PATH` en < 15 s.
- **Pruebas requeridas:** Ejecución del propio `test_frozen_smoke.py` en local y en GitHub Actions.
- **Evidencias esperadas:** Log del workflow / test mostrando bootstrap limpio, ping 200 y cierre sin huérfanos.
- **Definition of Done:** Cumple `QG-05` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `1` (`XS`)
- **Skills requeridas:** `QA Engineer`, `DevOps Engineer`.
