# Estrategia de Empaquetado, Distribución Multiplataforma y CI/CD — KronCode

> **Documento:** Diseño de Compilación, Instaladores Nativos, Firma, Actualizaciones y Pipelines de GitHub Actions
> **Versión:** 1.0 (Etapa 0 — Discovery & Architecture)
> **Fecha:** 2026-12-10
> **Alcance:** Estrategia de los instaladores previstos. La [guía de desarrollo](../../DEVELOPMENT.md) describe cómo ejecutar la aplicación disponible.

---

## 1. Arquitectura de Distribución (Instalador Base Ligero + Runtimes Modulares)

Para evitar instaladores monolíticos de varios gigabytes y superar las limitaciones reales de empaquetar binarios GPU heterogéneos con `PyInstaller`:

1. **Paquete Base de la Aplicación (`KronCode Desktop`, objetivo ~95–170 MB comprimido):**
   - Runtime Python 3.12 congelado con `PyInstaller --onedir`.
   - Monolito Django (`config/`, `apps/`), plantillas HTML y activos estáticos pre-recolectados (`STATIC_ROOT` con CSS BLANDSKRON, iconos SVG, `Monaco Editor`, `xterm.js`, `marked`, `highlight.js`, `DOMPurify`).
   - Bibliotecas nativas multiplataforma con wheels precompilados: `pywebview`, `uvicorn`, `httpx`, `pydantic`, `psutil`, `platformdirs`, `keyring`, `pathspec`, `watchdog`, `pywinpty` (en Windows) / `ptyprocess` (en POSIX), `tree-sitter` + `tree-sitter-language-pack` y `sqlite-vec`.
   - **NO incluye modelos `.gguf`** (el asistente de bienvenida *First-Run Onboarding* permite vincular una carpeta de modelos existente, conectar Ollama/LM Studio/API Key o descargar un modelo GGUF recomendado según el hardware detectado).
2. **Packs de Motor Local `llama-server` (Modulares y Verificados con SHA-256):**
   - El instalador puede incluir por defecto el binario ligero universal de `llama-server` (**CPU + Vulkan**, ~15–25 MB, que funciona sin drivers propietarios pesados en casi cualquier GPU moderna NVIDIA/AMD/Intel y hace fallback limpio a CPU), y permitir desde el `Hardware Manager` descargar con un clic el pack optimizado específico (**CUDA 12** o **ROCm**) dentro de `user_data_dir/runtimes/` verificado por SHA-256. En macOS Apple Silicon, el binario `llama-server` con soporte **Metal** pesa apenas ~8 MB y se incluye directamente en el `.app`.

---

## 2. Limitaciones Reales Investigadas y Soluciones de Ingeniería

| Componente | Limitación Técnica Real en Producción | Solución Diseñada en KronCode |
|---|---|---|
| **PyInstaller + Django** | Django descubre dinámicamente `apps`, `migrations`, `templatetags` y comandos de `management`; `--onefile` extrae a `%TEMP%` ralentizando el arranque 4–8 s y disparando alertas heurísticas de Windows Defender. | Uso exclusivo de **`--onedir`** con `packaging/pyinstaller/kroncode.spec` versionado. El `.spec` enumera los submódulos sin importarlos y declara plantillas y estáticos recopilados por `collectstatic --noinput` antes de congelar. Un hook propio reemplaza `hook-django` de PyInstaller, que copiaba la `db.sqlite3` del repositorio (`KC-02-T05`). |
| **pywebview en Windows** | Requiere *Microsoft Edge WebView2 Runtime*. Presente de serie en Windows 11 y Windows 10 actualizados, pero puede faltar en instalaciones Windows 10 LTSC/antiguas aisladas. | El script **Inno Setup** comprueba la clave de registro de WebView2; si falta, ofrece ejecutar el *Evergreen Bootstrapper* oficial de Microsoft o informa requisito claro para instalaciones air-gapped con el instalador offline de WebView2. La versión inicial avisa y abre la página oficial; no descarga ni ejecuta nada (`KC-02-T06`). |
| **pywebview en Linux** | `PyGObject` (`gi`) y `WebKitGTK` están estrechamente ligados a las librerías gráficas del sistema (`libwebkit2gtk-4.1-0`, Mesa/Wayland/X11); meter todo GTK/WebKit dentro de un PyInstaller puro suele romper drivers OpenGL del host. | En paquetes **`.deb`** se declaran como dependencias de sistema estándar (`gir1.2-webkit2-4.1`, `python3-gi` puenteado o librerías compartidas del sistema). La **AppImage** usa también el WebKitGTK 4.1 del sistema y avisa si falta. Incluirlo con `linuxdeploy` queda como evolución posterior (`KC-02-T06`). |
| **pywebview + macOS Notarization** | Gatekeeper en macOS 13–15 bloquea cualquier `.app` o dylib interna (como `llama-server` o extensiones `.so` de Python) que no esté firmada con *Hardened Runtime* y notarizada por Apple. | Script de build macOS firma recursivamente todos los binarios `.so`/`.dylib` y `llama-server` con entitlements específicos (`com.apple.security.cs.allow-unsigned-executable-memory` requerido por Python/ctypes) antes de crear el `.dmg`, firmarlo y enviarlo a `xcrun notarytool`. |
| **Binarios GPU (`CUDA` / `ROCm`)** | Las librerías runtime de CUDA (`cublas64_12.dll` / `libcudart`) pesan > 400 MB; incluirlas en el instalador base penalizaría a usuarios de CPU, AMD, Intel o Apple Silicon. | Arquitectura de *Runtime Packs* descargables bajo demanda en `user_data_dir/runtimes/` + motor base **CPU/Vulkan** ligero de fábrica. |

---

## 3. Formatos de Salida por Plataforma

| Plataforma | Artefacto Principal | Herramienta de Construcción | Características de Instalación y Desinstalación |
|---|---|---|---|
| **Windows (`x64` / `ARM64`)** | `KronCode-Setup-<ver>-win-<arch>.exe` (+ `.zip` portable opcional) | `PyInstaller` + **Inno Setup 6** | Instalación por usuario (`PrivilegesRequired=lowest`) con opción por máquina, acceso directo en Menú Inicio, asociación opcional "Abrir carpeta con KronCode", desinstalador firmado que conserva o pregunta si borrar `AppData\Local\Blandskron\KronCode` (para no destruir modelos GGUF accidentalmente). |
| **Linux (`x64` / `arm64`)** | `KronCode-<ver>-linux-<arch>.AppImage` y `kroncode_<ver>_<arch>.deb` | `PyInstaller` + `appimagetool` / `dpkg-deb` (`nfpm`) | Integración `.desktop`, icono SVG escalable y respeto estricto a especificación XDG (`~/.local/share`, `~/.config`, `~/.cache`). |
| **macOS (`arm64` / `x86_64`)** | `KronCode-<ver>-macos-<arch>.dmg` (conteniendo `KronCode.app`) | `PyInstaller` + `create-dmg` + `codesign` + `notarytool` | Bundle `.app` nativo arrastrar-a-Aplicaciones, Hardened Runtime y actualización preservando `~/Library/Application Support/KronCode`. |
| **Desarrolladores Python (CLI / Fuente)** | `kroncode` wheel en **PyPI** *(opcional Etapa 12)* | `pyproject.toml` (`hatchling` / `setuptools`) | Permite `pipx install kroncode` -> comando `kroncode` lanza el mismo `Desktop Launcher` usando el Python del desarrollador. |

---

## 4. Pipeline CI/CD en GitHub Actions, Seguridad de Releases y Migraciones

```mermaid
flowchart LR
    PR["Pull Request / Push"] --> LintSec["Job 1: Hygiene, AST Security\npip-audit & Catalog Sync"]
    LintSec --> MatrixTest["Job 2: Test Matrix (Py 3.12)\nUbuntu | Windows | macOS\nUnit + Integration + E2E Offline"]
    MatrixTest --> Tag{"¿Git Tag vX.Y.Z?"}
    Tag -->|"Sí"| BuildMatrix["Job 3: Build & Package Matrix\nWin (.exe) | Linux (.AppImage/.deb) | macOS (.dmg)"]
    BuildMatrix --> SmokeTest["Job 4: Clean-Install Smoke Test\nSin Python en PATH + Upgrade DB Test"]
    SmokeTest --> SignSBOM["Job 5: Code Signing, Notarization,\nCycloneDX SBOM, Third-Party Licenses & SHA256"]
    SignSBOM --> Release["Job 6: Publicación GitHub Release\n+ Manifiesto Firmado Update Manager"]
```

### Controles de Gobernanza de Distribución:
1. **Reproducibilidad y Versionado Semántico (`SemVer 2.0.0`):** Versiones `MAJOR.MINOR.PATCH` (`0.1.0-alpha.1` → `0.5.0-beta.1` → `1.0.0-rc.1` → `1.0.0`) inyectadas desde una única fuente de verdad (`apps/core/__version__.py`) y dependencias fijadas con hashes criptográficos.
2. **SBOM y Cumplimiento de Licencias de Terceros:** Generación automática en cada release de `sbom.cyclonedx.json` y archivo `THIRD_PARTY_LICENSES.txt` empaquetado dentro de la aplicación (incluyendo textos de licencia BSD/MIT/ISC/Apache-2.0/MPL-2.0 de Django, pywebview, Uvicorn, Monaco, xterm.js, DOMPurify, Lucide, llama.cpp y PyInstaller).
3. **Migración Segura de Datos y Conservación de Modelos en Actualizaciones:**
   - El instalador reemplaza **únicamente** la carpeta de binarios de la aplicación.
   - En el primer arranque tras actualizar, el `Desktop Launcher` detecta el salto de versión, respalda `kroncode.sqlite3` a `backups/kroncode-<old_ver>-<timestamp>.sqlite3`, aplica `migrate --noinput` y verifica la integridad de las rutas de modelos GGUF registradas en `LocalModel`. Si una migración fallase, ofrece restauración automática del backup en 1 clic.
