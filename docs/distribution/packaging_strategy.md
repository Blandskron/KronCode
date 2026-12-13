# Distribución de KronCode: Empaquetado, Compatibilidad y CI/CD

> **Documento:** Compilación, instaladores nativos, firma, actualizaciones, pipelines de GitHub Actions y matriz de plataformas y hardware
> **Última actualización:** 2026-12-12
> **Alcance:** Estrategia de los instaladores previstos. La [guía de desarrollo](../../DEVELOPMENT.md) describe cómo ejecutar la aplicación disponible.
> **Transparencia:** Ninguna combinación de la sección 5 se declara validada en producción antes de probarla en el pipeline o en hardware real.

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

---

## 5. Matriz de Compatibilidad de Plataformas y Hardware

### 5.1 Sistemas Operativos y Arquitecturas

| Sistema Operativo | Arquitectura | Versión Mínima Soportada | WebView Nativo (`pywebview`) | Terminal Backend | Sandboxing `Autonomous Mode` | Formato de Distribución | Tier / Prioridad | Estado Actual → Etapa de Validación |
|---|---|---|---|---|---|---|---|---|
| **Windows** | `x64` (`AMD64`) | Windows 10 (21H2+) / Windows 11 | Microsoft Edge WebView2 | ConPTY (`pywinpty`) | Job Objects + Git Worktree *(comandos libres requieren aprobación)* | Instalador `.exe` (Inno Setup) + `.zip` | **Tier 1 (P0)** | Probado (Etapa 2): launcher, servidor, supervisor y ventana WebView2 probados en Windows 11 x64; instalador, bundle y ventana probados en el runner Windows Server 2025. Smart App Control bloquea el ejecutable sin firma |
| **Linux** | `x64` (`x86_64`) | Ubuntu 22.04+, Debian 12+, Fedora 39+ (`glibc >= 2.35`) | WebKitGTK 4.1 (`PyGObject`) | POSIX PTY (`ptyprocess`) | `bubblewrap` / Landlock + `--unshare-net` + Git Worktree | `.AppImage` y `.deb` | **Tier 1 (P0)** | Probado (Etapa 2): pruebas del launcher, servidor y supervisor aprobadas; `.deb`, AppImage y ventana probados en Ubuntu 22.04; arranque sin interfaz del `.deb` en Debian 12 y Ubuntu 24.04. Fedora sin probar |
| **macOS** | `arm64` (Apple Silicon M1–M4) | macOS 13 Ventura+ | Apple WKWebView (`pyobjc`) | POSIX PTY (`ptyprocess`) | Seatbelt (`sandbox-exec`) + Git Worktree | `.dmg` (`KronCode.app` firmado/notarizado) | **Tier 1 (P1)** | Planificado → **Etapa 12** (Runner `macos-14`/`15` ARM64 CI) |
| **Linux** | `arm64` (`aarch64`) | Ubuntu 22.04+ ARM64 / Debian 12+ ARM64 | WebKitGTK 4.1 | POSIX PTY (`ptyprocess`) | `bubblewrap` / Landlock + Git Worktree | `.AppImage` y `.deb` | **Tier 2 (P2)** | Planificado → **Etapa 12** (Runner `ubuntu-24.04-arm` CI) |
| **Windows** | `ARM64` | Windows 11 ARM64 (Snapdragon X / VM) | Edge WebView2 ARM64 | ConPTY (`pywinpty`) | Job Objects + Git Worktree | Instalador `.exe` | **Tier 2 (P2)** | Planificado → **Etapa 12** (Sujeto a disponibilidad de wheels nativos `pywinpty`/runtimes ARM64; fallback documentado x64 Prism si falta algún wheel) |
| **macOS** | `x86_64` (Intel) | macOS 13 Ventura+ | Apple WKWebView | POSIX PTY (`ptyprocess`) | Seatbelt + Git Worktree | `.dmg` (`x86_64`) | **Tier 3 (P3)** | Planificado → **Etapa 12** (Solo inferencia CPU local + Proveedores Remotos) |

### 5.2 Motores de Aceleración Local (GGUF)

| Backend de Aceleración | Hardware Objetivo | Sistemas Operativos Aplicables | Requisitos del Host | Mecanismo de Entrega en KronCode | Estrategia de Fallback | Estado de Validación |
|---|---|---|---|---|---|---|
| **CPU (SIMD: AVX2 / AVX-512 / ARM NEON)** | Cualquier procesador moderno 64-bit | Windows, Linux, macOS | Mínimo 8 GB RAM (recomendado 16+ GB RAM) | **Incluido de base** (`llama-server` CPU + `mmap`) | Nivel base universal (si falta AVX2, binario genérico x86-64/NEON) | Verificada con `llama-cpp-python` en Windows. El adaptador de `llama-server` está implementado y probado sólo con un servidor simulado |
| **Vulkan 1.2+** | GPUs NVIDIA, AMD Radeon e Intel Arc / Iris Xe | Windows (`x64`/`ARM64`), Linux (`x64`/`arm64`) | Driver gráfico estándar con soporte Vulkan 1.2+ (sin exigir CUDA Toolkit ni ROCm gigante) | Pack ligero prioritario multi-GPU (~20 MB) | Si `llama-server` Vulkan falla al iniciar o falta VRAM → **Fallback automático a CPU** | Detección probada con una Intel Iris Xe en Windows; inferencia sin probar |
| **NVIDIA CUDA (12.x)** | NVIDIA RTX serie 20/30/40/50 y GTX 16xx+ (Compute >= 6.1) | Windows `x64`, Linux `x64` | Driver NVIDIA actualizado compatible con CUDA 12 | Runtime Pack descargable bajo demanda en `user_data_dir/runtimes/cuda12` | Si driver < CUDA 12 → Prueba Vulkan → **Fallback a CPU** | Detección implementada, sin probar con una tarjeta real. El pack descargable sigue planificado |
| **Apple Metal** | Apple Silicon M1, M2, M3, M4 (Memoria Unificada) | macOS `arm64` | macOS 13+ | **Incluido de serie** en el bundle `KronCode.app` ARM64 | Si falla shader Metal → **Fallback a CPU ARM NEON** | Detección implementada, sin probar en un Mac. Inclusión en el bundle → **Etapa 12** |
| **AMD ROCm (HIP)** | GPUs AMD Radeon / Instinct soportadas oficialmente por ROCm | Linux `x64` (y Windows HIP en GPUs soportadas) | Runtime ROCm 6.x instalado en el sistema | Runtime Pack opcional `rocm` (en Windows/GPUs Radeon de consumo se recomienda **Vulkan** por mayor cobertura de modelos) | Si ROCm no soporta la tarjeta (`gfx` no listado) → **Vulkan** → **CPU** | Detección implementada, sin probar con una tarjeta real. Pack → **Etapa 12** |
| **Intel SYCL** | Intel Arc / Data Center GPU Max | Windows `x64`, Linux `x64` | Requiere Intel oneAPI Base Toolkit preinstalado por el usuario | Experimental / BYOE; para usuarios finales con GPU Intel se recomienda **Vulkan** de fábrica | **Vulkan** → **CPU** | Evaluado (Opcional en **Etapa 13**, solo se habilita si oneAPI está presente y validado) |

### 5.3 Orientación de Modelos según los Recursos

Orientación para elegir un modelo. KronCode no aplica esta tabla: calcula el ajuste de cada modelo con la memoria libre (`apps/inference/optimizer.py`).

| Perfil Detectado en el Equipo | Memoria Disponible para IA | Recomendación Local GGUF Predeterminada | `n_ctx` Seguro Sugerido | Advertencia del Sistema |
|---|---|---|---|---|
| **Equipo Ligero (< 8 GB RAM total, sin GPU dedicada)** | < 4.5 GB libres | Modelos **1.5B – 3B** (`Q4_K_M`, ~1.1–2.0 GB) o **Proveedores Remotos BYOK** | `4096` | Bloquea carga directa de modelos >= 7B y sugiere modelo ligero o conexión remota explícita. |
| **Laptop Estándar (16 GB RAM, CPU / iGPU)** | ~8–10 GB RAM libres | Modelos **7B – 8B** (`Q4_K_M`, ~4.7 GB) | `8192` | Advierte latencia moderada en prompts largos; activa *Repo-Map* compacto en `Context Engine`. |
| **Workstation GPU Media (16–32 GB RAM + 8 GB VRAM)** | 8 GB VRAM + RAM host | Modelos **7B – 8B (`Q5_K_M`/`Q6_K` 100 % en VRAM)** o **14B (`Q4_K_M` híbrido GPU+CPU)** | `8192` – `16384` | Ajusta `n_gpu_layers` al 100 % para 7B–8B (máxima velocidad > 40 tok/s) o reparto parcial para 14B. |
| **Workstation Alta / Apple Silicon (32–64+ GB RAM Unificada o >= 16–24 GB VRAM)** | >= 16–48 GB para IA | Modelos **14B – 32B+** (`Q4_K_M` / `Q5_K_M`, ej. Qwen2.5-Coder-32B) + Modelo Embeddings local activo | `16384` – `32768` | Habilita perfiles multiagente locales completos y caché KV extendida. |
