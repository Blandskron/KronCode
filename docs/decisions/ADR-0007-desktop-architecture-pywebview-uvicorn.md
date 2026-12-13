# ADR 0007: Arquitectura de Escritorio Nativa con pywebview, Uvicorn ASGI, platformdirs, Keyring y PyInstaller

## Estado
Aceptado (Etapa 0 — Evolución a KronCode, 2026-12-10)

## Contexto
Blandskron AI v1.0 requiere que el usuario instale Python 3.12+, abra una consola y ejecute scripts PowerShell/Bash (`setup.ps1`, `start.ps1`) basados en `manage.py runserver`. Para posicionar a **KronCode** como un entorno de desarrollo agéntico de escritorio competitivo frente a Cursor, Antigravity o LM Studio, el usuario final no debe necesitar Python preinstalado ni ejecutar comandos manuales, pero se debe preservar obligatoriamente a **Django + Django Templates + SQLite** como núcleo del sistema (`ADR-0001`).

Asimismo, actualmente `requirements.txt` incluye `channels` y `daphne` sin estar configurados ni usados, mientras que `db.sqlite3` reside dentro del directorio de código (`BASE_DIR`), lo cual falla por permisos de escritura al instalar en rutas protegidas del sistema operativo.

## Decisión
1. **Desktop Shell y Servidor Local:** Construir un `Desktop Launcher` en Python (`desktop/`) que asigne un puerto libre en `127.0.0.1`, inicie programáticamente **`Uvicorn`** sirviendo la aplicación **Django ASGI**, valide su disponibilidad y abra una ventana nativa multiplataforma usando **`pywebview`** (WebView2 en Windows, WKWebView en macOS, WebKitGTK en Linux).
2. **Eliminación de `daphne`:** Retirar `daphne` (y evitar dependencia de Redis) utilizando `Uvicorn` directamente para HTTP, SSE asíncrono y WebSockets ASGI locales (terminal PTY y eventos en tiempo real).
3. **Separación de Datos y Secretos:** Utilizar **`platformdirs`** para ubicar `kroncode.sqlite3` (configurado en modo `WAL`), logs, índices y modelos GGUF en el directorio de datos del usuario, y **`keyring`** para almacenar `SECRET_KEY` única por instalación y credenciales/API keys en el llavero seguro del SO.
4. **Empaquetado y Supervisión de Procesos:** Distribuir mediante **`PyInstaller` en modo `--onedir`** empaquetado en instaladores nativos (**Inno Setup `.exe`**, **`.AppImage` / `.deb`**, **`.dmg`**), garantizando cero procesos huérfanos mediante **Windows Job Objects** (`KILL_ON_JOB_CLOSE`) y grupos de procesos POSIX.

## Consecuencias
- **Positivas:** Instalación limpia de doble clic sin Python previo; instalador ~150 MB más ligero que Electron al usar el WebView nativo del SO; conservación íntegra del monolito Django y de los datos/modelos del usuario durante actualizaciones.
- **Negativas:** Requiere mantener una matriz de compilación CI por sistema operativo (GitHub Actions en Windows, Linux y macOS) y gestionar particularidades de WebKitGTK en Linux y firma/notarización en macOS.

## Dependencia de KC-02-T01

El arranque de escritorio incorpora `keyring>=25.7,<26`, aprobado para acceder a Windows Credential Locker, macOS Keychain y Secret Service. La selección explícita de estas implementaciones mantiene el almacenamiento de la clave en el servicio nativo. Si el servicio no está disponible, el launcher puede reutilizar o crear un archivo privado. La pérdida de acceso al único ejemplar de una clave registrada detiene el arranque. [Implementaciones nativas de keyring](https://keyring.readthedocs.io/en/stable/)

## Dependencias de KC-02-T06

- **`PyGObject==3.50.0` (sólo Linux, compilación):** Es el enlace que pywebview 6.2 necesita para WebKitGTK y la versión que fija en su extra `gtk`. Entra en el bundle; GTK, WebKitGTK y las bibliotecas base se toman del sistema. El paquete `.deb` las declara como dependencias y la AppImage las requiere instaladas. Copiarlas en el bundle mezclaría versiones con los controladores gráficos y los procesos auxiliares de WebKit.
- **Herramientas de compilación:** Inno Setup 6 para Windows, `dpkg-deb` para Debian y `appimagetool` 1.9.1 con un runtime fijado por SHA-256 para AppImage. No forman parte de la aplicación.

## Dependencias de KC-05-T05

La terminal del IDE necesita WebSockets en Uvicorn y una pseudo-terminal nativa. Aprobadas el 2026-12-13:

- **`wsproto>=1.2,<2`:** Implementación WebSocket de Uvicorn (`ws="wsproto"`). Es Python puro y se apoya en `h11`, que Uvicorn ya usa para HTTP. Se prefiere a `websockets` porque no añade extensiones compiladas al bundle.
- **`pywinpty>=2.0.15,<3` (sólo Windows):** Enlace con ConPTY, la pseudo-consola nativa de Windows 10 1809 y posteriores. KronCode usa su API de bajo nivel (`winpty.PTY`) con lecturas no bloqueantes, porque una lectura bloqueante no vuelve si la shell muere, y pone la shell en un Job Object propio.
- **`ptyprocess>=0.7,<1` (sólo Linux y macOS):** Crea la shell en un PTY como líder de su sesión, de modo que su grupo de procesos se puede cerrar entero.

Las tres tienen licencia MIT y funcionan sin conexión. `packaging/pyinstaller/kroncode.spec` las incluye en el bundle.
