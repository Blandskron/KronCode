# Arquitectura de Aplicación de Escritorio — KronCode

> **Documento:** Diseño del Desktop Launcher, Gestión de Procesos, Puertos, Directorios y Ciclo de Vida Multiplataforma
> **Versión:** 1.0 (Etapa 0 — Discovery & Architecture)
> **Fecha:** 2026-12-10

---

## 1. Objetivos de Ingeniería Desktop

1. **Cero comandos manuales y cero requisitos previos de Python:** El usuario instala KronCode y lo abre desde el menú de aplicaciones o escritorio como cualquier IDE nativo.
2. **Separación estricta Código (Solo Lectura) vs Datos (Lectura/Escritura):** Compatible con instalaciones en `C:\Program Files`, `/opt/kroncode` o `/Applications/KronCode.app` donde el usuario estándar no tiene permisos de escritura sobre la carpeta del binario.
3. **Cero procesos huérfanos:** Ningún subproceso (`Uvicorn`, `llama-server`, shells `ConPTY`/`PTY`, servidores `MCP`) puede sobrevivir al cierre normal o abrupto de la aplicación principal.
4. **Instalador ligero sin modelos obligatorios:** Los archivos `.gguf` viven fuera de la carpeta de instalación y se conservan intactos entre actualizaciones o reinstalaciones.

---

## 2. Estructura Estándar de Directorios por Sistema Operativo (`platformdirs`)

KronCode utiliza `platformdirs` con `appname="KronCode"` y `appauthor="Blandskron"`:

| Propósito | Función `platformdirs` | Windows | Linux (XDG) | macOS |
|---|---|---|---|---|
| **Base de datos y estado** (`kroncode.sqlite3`, checkpoints globales) | `user_data_dir` | `%LOCALAPPDATA%\Blandskron\KronCode` | `~/.local/share/KronCode` | `~/Library/Application Support/KronCode` |
| **Modelos GGUF descargados y packs `llama-server`** | `user_data_dir / "models"` y `"runtimes"` | `%LOCALAPPDATA%\Blandskron\KronCode\models` | `~/.local/share/KronCode/models` | `~/Library/Application Support/KronCode/models` |
| **Configuración local** (`desktop.toml`, fallback de instancia) | `user_config_dir` | `%LOCALAPPDATA%\Blandskron\KronCode\Config` | `~/.config/KronCode` | `~/Library/Application Support/KronCode/config` |
| **Índices de código (`FTS5`/`Vec`) y descargas `.part`** | `user_cache_dir` | `%LOCALAPPDATA%\Blandskron\KronCode\Cache` | `~/.cache/KronCode` | `~/Library/Caches/KronCode` |
| **Registros de diagnóstico rotados** (`launcher.log`, `django.log`, `inference.log`) | `user_log_dir` | `%LOCALAPPDATA%\Blandskron\KronCode\Logs` | `~/.local/state/KronCode/log` | `~/Library/Logs/KronCode` |

*(El usuario puede cambiar la ruta del almacén de modelos GGUF desde el Model Manager hacia cualquier disco secundario NVMe/SSD externo).*

La Etapa 1 implementa la ubicación de la base, los modelos y los logs del worker. El entorno de desarrollo puede usar `KRONCODE_DATA_DIR` para agrupar esos datos y los estáticos recopilados en otra carpeta.

---

## 3. Responsabilidades y Secuencia del `Desktop Launcher` (`desktop/launcher.py`)

`KC-02-T01` implementa la preparación de escritorio mediante `python -m desktop`. El bloqueo del sistema operativo permanece activo durante la preparación y se libera al salir. El PID se usa para el diagnóstico. `desktop.toml` registra el origen de la clave y la última versión migrada. El archivo de respaldo SQLite se verifica antes de migrar y se conserva si la migración falla.

El launcher elige el llavero nativo y distingue las instalaciones por su directorio de configuración. Usa la clave privada anterior al adoptar el llavero. Cuando recurre al archivo local, verifica los permisos en POSIX y aplica y comprueba la ACL de usuario en Windows. Si una instalación se inició con `DJANGO_SECRET_KEY` explícita, la configuración requiere ese valor en los siguientes arranques.

`KC-02-T02` añade `desktop.server.desktop_server()`, que conserva el bloqueo de la instalación durante el ciclo de vida de Uvicorn. ASGI valida el host y el origen exactos del puerto asignado. El perfil seleccionado y su modo de autenticación se guardan en `desktop.toml`. La cookie Desktop queda asociada al arranque actual. Al volver a autenticarse se cambia el identificador de sesión, de modo que la cookie anterior sigue invalidada. El paquete usa los mismos recursos estáticos y vistas Django que el modo web.

`KC-02-T03` incorpora `ProcessSupervisor` al ciclo de vida de Desktop. `run_local_web` registra el worker existente con hasta dos reintentos y conserva el log local. El supervisor administra PIDs en memoria, puede comprobar heartbeats, filtra las variables heredadas y aplica el cierre al árbol de cada servicio. Uvicorn embebido sigue ejecutándose en un hilo.

`KC-02-T04` añade `kroncode_app.py`, `desktop/shell.py` y `desktop/recovery.py`. La interfaz nativa ocupa el hilo principal y `desktop_server()` corre en un hilo de arranque. El puente `js_api` publica `select_workspace_folder()`, `select_gguf_file()`, `reveal_path(location)` y `set_unsaved(bool)`, y comprueba el origen loopback de la página en cada llamada. `reveal_path` recibe `data`, `logs` o `models`. Si el arranque falla, la misma ventana carga la página local de recuperación. Allí sólo responden los métodos de diagnóstico, restauración y reinicio. El IDE llama a `set_unsaved` cuando hay archivos sin guardar: la ventana pregunta antes de cerrarse y el servidor no se detiene hasta que se confirma. Cada página nueva vuelve a empezar sin aviso. `--headless-check` recorre arranque, ping, sesión y cierre sin interfaz gráfica.

`KC-02-T05` añade el bundle `PyInstaller --onedir`. `python packaging/build_bundle.py` compila `dist/KronCode/` y lo verifica. En el bundle, las plantillas y los estáticos precompilados se leen de `sys._MEIPASS`, mientras que los datos siguen en `platformdirs`.

La siguiente secuencia describe el diseño final del launcher.

```mermaid
stateDiagram-v2
    [*] --> SingleInstanceCheck: Doble clic en KronCode
    SingleInstanceCheck --> FocusExistingWindow: Lock activo detectado
    FocusExistingWindow --> [*]
    SingleInstanceCheck --> BootstrapDirs: Sin instancia activa
    BootstrapDirs --> SecretAndKeyring: Crea dirs platformdirs + rotación logs
    SecretAndKeyring --> DatabaseMigrate: Genera/lee SECRET_KEY + Desktop Boot Token
    DatabaseMigrate --> PortAllocation: Backup automático si cambia versión + manage.py migrate (WAL)
    PortAllocation --> StartASGI: Bind 127.0.0.1:0 -> Puerto libre efímero
    StartASGI --> HealthWait: Inicia Uvicorn programático + Runtime Supervisor
    HealthWait --> RecoveryScreen: Timeout / Error de migración
    HealthWait --> RunningIDE: GET /api/core/ping == 200 OK
    RunningIDE --> GracefulShutdown: Usuario cierra ventana pywebview
    RecoveryScreen --> GracefulShutdown: Usuario cierra diálogo diagnóstico
    GracefulShutdown --> KillProcessTree: Cierra PTYs + MCP + llama-server + Uvicorn
    KillProcessTree --> [*]
```

### Detalle de los 15 Pasos de Inicialización y Cierre:
1. **Control de instancia única (*Single-Instance Lock*):** Archivo `launcher.lock` en `user_config_dir` con PID y puerto activo. Si KronCode ya está abierto, envía señal local para enfocar la ventana existente o abrir una nueva ventana sobre el mismo backend seguro en lugar de corromper SQLite o duplicar procesos.
2. **Resolución de rutas congeladas (`PyInstaller`):** Detecta `getattr(sys, 'frozen', False)` y resuelve `BUNDLE_DIR = Path(sys._MEIPASS)` para plantillas y `STATIC_ROOT` pre-compilados, manteniendo `DATA_DIR` en `platformdirs`.
3. **Creación de directorios de aplicación:** Inicializa `data`, `config`, `cache`, `logs`, `models` y `runtimes` con permisos restrictivos del usuario (`0o700` en POSIX).
4. **Generación de `SECRET_KEY` única por instalación:** En el primer arranque sin clave existente genera `secrets.token_urlsafe(64)` y la almacena en el servicio `KronCode` del llavero del SO, con un identificador derivado de la configuración local. Si el llavero es inaccesible en una instalación nueva, usa un archivo privado en `user_config_dir`.
5. **Código efímero de sesión Desktop:** El cliente del launcher recibe una URL local de arranque con el código de 256 bits en el fragmento. El script local borra ese fragmento y envía el código mediante POST protegido por CSRF. El servidor lo acepta durante 30 segundos y lo invalida al usarlo. La sesión se entrega en una cookie `HttpOnly; SameSite=Strict`. En modo bloqueado el arranque dirige al login del perfil seleccionado.
6. **Inicialización y migración segura de SQLite:** Si la versión difiere de la registrada en `desktop.toml` y ya existe la base, publica `kroncode.sqlite3.bak-<version>` antes de ejecutar `call_command('migrate', interactive=False)`. La versión registrada se actualiza después de migrar.
7. **Selección dinámica de puerto disponible:** El launcher liga un socket TCP en `('127.0.0.1', 0)` y pasa el mismo socket a Uvicorn. ASGI valida la autoridad completa y Django usa `ALLOWED_HOSTS = ["127.0.0.1"]` y el origen con puerto en `CSRF_TRUSTED_ORIGINS`.
8. **Arranque del servidor ASGI local (`Uvicorn`):** El launcher inicia `uvicorn.Server` en un hilo dedicado, escucha exclusivamente en loopback y verifica `/api/core/ping/` antes de entregar el control. El apagado tiene límites de espera para las conexiones activas.
9. **Inicialización del `Runtime Manager` y procesos de inferencia:** Levanta el supervisor de workers en segundo plano; la carga efectiva del modelo GGUF en `llama-server` es **diferida (*lazy/background*)** tras pintar la ventana para que el IDE arranque en < 3 segundos aunque el modelo pese 8 GB.
10. **Comprobación de disponibilidad del backend (*Readiness Probe*):** Sondea `http://127.0.0.1:<port>/api/core/ping/` con backoff de 50 ms hasta recibir `200 OK` (límite 10 s).
11. **Apertura de la ventana nativa (`pywebview`):** Crea la ventana con título `KronCode`, dimensiones restauradas desde `desktop.toml`, tamaño mínimo `1024x640`, soporte de descarga de archivos y puente `js_api` estrictamente limitado a `select_workspace_folder()`, `select_gguf_file()` y `reveal_path()` (más los métodos de recuperación, inactivos mientras el IDE funciona).
12. **Gestión de errores de arranque y recuperación:** Si ocurre una excepción antes de que Django responda (ej. disco lleno o base de datos corrupta), `pywebview` abre una página HTML estática local de diagnóstico embebida con opciones claras: *"Ver registro de errores"*, *"Restaurar respaldo automático de BD"* o *"Reiniciar en modo seguro (sin cargar modelos)"*.
13. **Secuencia de apagado limpio (`window.events.closing`):**
    - Si hay archivos sin guardar en el editor, la ventana pide confirmación con un diálogo nativo (`set_unsaved`, `KC-05-T03`). Las descargas y sesiones agénticas activas todavía no piden confirmación.
    - Señaliza a `RuntimeManager.shutdown(timeout=5.0)`: cierra sesiones PTY, detiene servidores MCP, envía terminación a `llama-server` y pausa descargas `.part` guardando su offset.
    - Detiene `uvicorn_server.should_exit = True` y cierra conexiones SQLite (`WAL checkpoint`).
14. **Cierre de árboles supervisados:**
    - **Windows:** Cada proceso nace suspendido y asignado a un Job Object no heredable. El último handle cierra el árbol con `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`. Si Windows rechaza la asignación, el ejecutable no llega a correr. [Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects) · [Asignación en la creación](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-updateprocthreadattribute)
    - **POSIX:** Un guardián permanece fuera del grupo de la carga y detecta la pérdida del canal de control del launcher. Envía `SIGTERM` y `SIGKILL` al grupo dentro del plazo de cierre. En Linux, el guardián puede recoger descendientes adoptados y el hijo directo recibe una señal si el guardián muere. El cierre por grupo cubre a los procesos que permanecen en él. [Señal de muerte del padre](https://man7.org/linux/man-pages/man2/PR_SET_PDEATHSIG.2const.html)
15. **Gestión de actualizaciones (`Update Manager`):** Verificación periódica opcional (desactivable para entornos offline) contra el manifiesto firmado de GitHub Releases; descarga en segundo plano verificada con SHA-256 + firma digital, notificando al usuario para aplicar al reiniciar.

---

## 4. Priorización de Plataformas y Arquitecturas

La priorización se fundamenta en disponibilidad de runners oficiales en GitHub Actions, madurez de motores WebView nativos y tracción de motores de inferencia local:

| Nivel | Plataforma y Arquitectura | Motor WebView (`pywebview`) | Aceleración Local Prioritaria | Estado Objetivo |
|---|---|---|---|---|
| **Tier 1 (MVP Desktop)** | **Windows 10/11 `x64`** | Microsoft Edge WebView2 | CPU (AVX2) + NVIDIA CUDA + Vulkan (AMD/Intel) | Soporte primario y validación CI automatizada desde Etapa 2 |
| **Tier 1 (MVP Desktop)** | **Linux `x64` (Ubuntu 22.04/24.04, Debian 12+)** | WebKitGTK 4.1 (`PyGObject`) | CPU (AVX2) + NVIDIA CUDA + AMD ROCm / Vulkan | Soporte primario (`AppImage` + `.deb`) y CI automatizada |
| **Tier 1 (Beta Desktop)** | **macOS `arm64` (Apple Silicon M1–M4, macOS 13+)** | Apple WKWebView (`pyobjc`) | Apple Metal + Memoria Unificada | Soporte nativo de alto rendimiento local (`.app` / `.dmg`) |
| **Tier 2 (v1.0)** | **Linux `arm64`** | WebKitGTK 4.1 | CPU (NEON) + Vulkan | Empaquetado en matriz multi-arch CI |
| **Tier 2 (v1.0)** | **Windows 11 `ARM64`** | Edge WebView2 ARM64 | CPU ARM64 + Vulkan | Compilación nativa o compatibilidad verificada en Etapa 12 |
| **Tier 3 (Best-Effort / Legacy)** | **macOS `x86_64` (Intel)** | Apple WKWebView | CPU (sin soporte Metal moderno en `llama.cpp` reciente) | Solo CPU + proveedores remotos; documentado con transparencia |
