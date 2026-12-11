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
5. **Token efímero de sesión Desktop (`KRONCODE_DESKTOP_TOKEN`):** Genera un token aleatorio de 256 bits en memoria en cada arranque. Solo `pywebview` recibe la URL de bootstrap `http://127.0.0.1:<port>/accounts/desktop-handshake/?token=<one_time_nonce>`, intercambiándolo una única vez por una cookie `HttpOnly; SameSite=Strict` de sesión Django. Esto impide que otro proceso o navegador local no autorizado en una máquina multiusuario acceda sin autenticarse.
6. **Inicialización y migración segura de SQLite:** Si la versión difiere de la registrada en `desktop.toml` y ya existe la base, publica `kroncode.sqlite3.bak-<version>` antes de ejecutar `call_command('migrate', interactive=False)`. La versión registrada se actualiza después de migrar.
7. **Selección dinámica de puerto disponible:** Abre un socket TCP en `('127.0.0.1', 0)` con `SO_EXCLUSIVEADDRUSE` (Windows) / `SO_REUSEADDR` desactivado durante el sondeo para obtener un puerto libre garantizado del kernel y pasarlo a `ALLOWED_HOSTS` y `CSRF_TRUSTED_ORIGINS = [f"http://127.0.0.1:{port}"]`.
8. **Arranque del servidor ASGI local (`Uvicorn`):** Inicia `uvicorn.Server` en un hilo dedicado del launcher escuchando **exclusivamente en `127.0.0.1`** (jamás `0.0.0.0`), con `ws="wsproto"` para máxima estabilidad de empaquetado.
9. **Inicialización del `Runtime Manager` y procesos de inferencia:** Levanta el supervisor de workers en segundo plano; la carga efectiva del modelo GGUF en `llama-server` es **diferida (*lazy/background*)** tras pintar la ventana para que el IDE arranque en < 3 segundos aunque el modelo pese 8 GB.
10. **Comprobación de disponibilidad del backend (*Readiness Probe*):** Sondea `http://127.0.0.1:<port>/api/core/ping/` con backoff de 50 ms hasta recibir `200 OK` (límite 10 s).
11. **Apertura de la ventana nativa (`pywebview`):** Crea la ventana con título `KronCode`, dimensiones restauradas desde `desktop.toml`, tamaño mínimo `1024x640`, soporte de descarga de archivos y puente `js_api` estrictamente limitado a `select_folder_dialog()`, `select_gguf_file_dialog()` y `reveal_in_file_explorer()`.
12. **Gestión de errores de arranque y recuperación:** Si ocurre una excepción antes de que Django responda (ej. disco lleno o base de datos corrupta), `pywebview` abre una página HTML estática local de diagnóstico embebida con opciones claras: *"Ver registro de errores"*, *"Restaurar respaldo automático de BD"* o *"Reiniciar en modo seguro (sin cargar modelos)"*.
13. **Secuencia de apagado limpio (`window.events.closing`):**
    - Si hay un archivo sin guardar en Monaco o una descarga/sesión agéntica activa, solicita confirmación en el diálogo nativo del IDE.
    - Señaliza a `RuntimeManager.shutdown(timeout=5.0)`: cierra sesiones PTY, detiene servidores MCP, envía terminación a `llama-server` y pausa descargas `.part` guardando su offset.
    - Detiene `uvicorn_server.should_exit = True` y cierra conexiones SQLite (`WAL checkpoint`).
14. **Prevención garantizada de procesos huérfanos a nivel de SO:**
    - **Windows:** El `Desktop Launcher` crea un **Windows Job Object** con la bandera `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` y asigna todos los subprocesos hijos (`llama-server.exe`, shells, MCP). Incluso si `KronCode.exe` es terminado forzosamente desde el Administrador de Tareas (`TerminateProcess`), el kernel de Windows mata instantáneamente todo el árbol de procesos hijos.
    - **Linux y macOS:** Cada subproceso se lanza en su propio grupo controlado o con `prctl(PR_SET_PDEATHSIG, SIGTERM)` en Linux + un hilo *watchdog* en los workers que monitorea `os.getppid()`; al cerrar el launcher se envía `SIGTERM` al grupo de procesos (`os.killpg`) seguido de `SIGKILL` tras 3 segundos de gracia.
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
