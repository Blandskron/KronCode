# Evaluación Tecnológica y Justificación de Stack — KronCode

> **Documento:** Análisis Técnico Comparativo de Bibliotecas, Motores y Herramientas de Empaquetado
> **Fecha de verificación:** 2026-12-10
> **Alcance temporal:** Evaluación de la Etapa 0. La [arquitectura actual](../architecture/current_architecture.md) registra las tecnologías adoptadas.
> **Criterio rector:** Toda elección debe respetar las restricciones obligatorias (Django como núcleo, Python como lenguaje principal, SQLite predeterminado, sin exigir Node.js/Docker/Redis/Python al usuario final, funcionamiento 100 % offline y licencias compatibles con distribución Open Source).

---

## 1. Stack de Aplicación de Escritorio y Servidor Local

### 1.1 Contenedor de Ventana Nativa: `pywebview` vs Alternativas
- **Candidato seleccionado:** **`pywebview` (>= 5.3, Licencia BSD-3-Clause)**.
- **Cómo opera por plataforma:** Utiliza el motor web nativo del sistema operativo sin empaquetar Chromium (reduce ~150 MB respecto a Electron/CEF):
  - **Windows 10/11:** Microsoft Edge **WebView2** (basado en Chromium moderno, preinstalado en Windows 11 y Windows 10 actualizado; el instalador Inno Setup puede verificar/invocar el Evergreen Bootstrapper si faltase).
  - **macOS:** **WKWebView** nativo (Cocoa / `pyobjc`, incluido en macOS).
  - **Linux:** **WebKitGTK** (`PyGObject` / `webkit2gtk-4.1` o QtWebEngine como alternativa).
- **Alternativas evaluadas y descartadas:**
  - *Electron / Tauri:* Exigen toolchain Node.js o Rust como contenedor principal, desplazando el Desktop Launcher fuera de Python o añadiendo 150+ MB de binarios duplicados.
  - *PySide6 / QtWebEngine directo:* Añade ~180–250 MB al instalador y licencia LGPLv3 más compleja de auditar en bundles congelados; se reserva únicamente como fallback opcional en distribuciones Linux sin WebKitGTK.

### 1.2 Servidor ASGI Embebido: `Uvicorn` vs `Daphne`
- **Candidato seleccionado:** **`uvicorn` (>= 0.30, Licencia BSD-3-Clause)** en modo programático (`uvicorn.Server(uvicorn.Config(...))`), usando `wsproto` o `websockets` puro en Python cuando convenga maximizar compatibilidad con PyInstaller.
- **Justificación frente a `daphne` (actualmente en `requirements.txt` sin uso):**
  - `daphne` depende de `Twisted`, `autobahn` y `pyOpenSSL`, añadiendo decenas de módulos dinámicos problemáticos en `PyInstaller` y mayor tiempo de arranque.
  - `uvicorn` puede arrancarse, monitorearse y detenerse limpiamente (`server.should_exit = True`) desde el `Desktop Launcher` en Python, soporta HTTP/1.1, streaming SSE asíncrono (`StreamingHttpResponse` con iterador `async def`) y WebSockets ASGI nativos sin requerir Redis ni procesos `channels` externos.

### 1.3 Empaquetador Python e Instaladores por SO
- **Congelador Python seleccionado:** **`PyInstaller` (>= 6.x, Licencia GPLv2 con excepción explícita de distribución de binarios de cualquier licencia)** en modo **`--onedir`** (directorio autocontenido).
  - *¿Por qué `--onedir` y NO `--onefile`?* `--onefile` descomprime cientos de megabytes en `%TEMP%` en **cada arranque**, penalizando el tiempo de inicio en 3–8 segundos, activando falsos positivos en antivirus y complicando rutas estáticas de Django y subprocesos workers. `--onedir` empaquetado dentro de un instalador nativo arranca en milisegundos.
- **Formatos de instalación por plataforma:**
  - **Windows (Prioridad 1 — x64, seguida de ARM64):** **Inno Setup 6** (`.exe` instalador por usuario en `%LOCALAPPDATA%\Programs\KronCode` sin exigir privilegios de Administrador por defecto, o por máquina opcional).
  - **Linux (Prioridad 2 — x64, seguida de ARM64):** **AppImage** (portable universal) y paquete **`.deb`** (Ubuntu/Debian, declarando dependencia ligera del sistema `gir1.2-webkit2-4.1` / `libwebkit2gtk-4.1-0`).
  - **macOS (Prioridad 3 — Apple Silicon `arm64`, seguida de Intel `x86_64`):** Bundle **`.app`** distribuido en imagen **`.dmg`** firmada y notarizada.
- **Directorios y Secretos del Sistema:**
  - **`platformdirs` (MIT):** Estandariza rutas de datos (`AppData\Local\KronCode`, `~/.local/share/kroncode`, `~/Library/Application Support/KronCode`) garantizando que la base de datos SQLite, los logs y los modelos GGUF jamás se escriban dentro de la carpeta del ejecutable.
  - **`keyring` (MIT):** Almacena API keys remotas y tokens de Hugging Face en Windows Credential Manager, macOS Keychain y Linux Secret Service (Freedesktop/KWallet), con fallback cifrado local solo en entornos headless sin bus de secretos.

---

## 2. Motor de Inferencia Local y Abstracción Multi-Proveedor

### 2.1 Ejecución Local GGUF: `llama-server` (Binario Supervisado) + `llama-cpp-python`
- **Hallazgo crítico de ingeniería para Desktop:**
  - Compilar y empaquetar `llama-cpp-python` dentro de un único binario PyInstaller con soporte simultáneo para CPU (AVX2/AVX512), NVIDIA CUDA, AMD ROCm y Vulkan es **inviable en un solo wheel Python**, porque una DLL compilada contra `cudart` falla al cargar (`ImportError: DLL load failed`) en una máquina sin drivers NVIDIA instalados.
- **Decisión arquitectónica híbrida óptima (ver `ADR-0008`):**
  1. **Modo Primario en Desktop (`LlamaServerBackend`):** KronCode gestiona el binario oficial precompilado **`llama-server`** de `ggml-org/llama.cpp` (Licencia MIT) como un **subproceso aislado supervisado** en `127.0.0.1:<puerto_interno>`.
     - *Ventajas decisivas:*
       - Permite descargar o activar en caliente el *runtime pack* exacto del hardware del usuario (`cpu`, `vulkan` universal multi-GPU, `cuda-12`, `rocm`, `metal` en macOS) sin recompilar Python ni engordar el instalador base.
       - Si un modelo corrupto o un pico de memoria provoca un crash en C++, solo muere el subproceso `llama-server`; Django y el editor Monaco con los archivos abiertos del usuario **permanecen intactos**.
       - Expone nativamente endpoints `/v1/chat/completions`, `/v1/embeddings`, `/tokenize`, `/health`, `/props`, gramáticas GBNF, JSON Schema, tool-calling y slots de caché KV con cancelación inmediata al cerrar la conexión HTTP.
  2. **Modo Embebido Compatible (`LlamaCppPythonBackend`):** Se conserva y mejora el `LlamaCppBackend` existente basado en `llama-cpp-python` para desarrolladores que ejecutan KronCode desde código fuente Python o entornos donde ya tienen `llama-cpp-python` compilado a medida.

### 2.2 Abstracción Universal de Proveedores: Adaptadores Propios sobre `httpx` vs `LiteLLM`
- **Evaluación cuantitativa:**

| Criterio | `LiteLLM` SDK | SDKs Oficiales (`openai` + `anthropic` + `google-genai`) | **Adaptadores Propios Tipados sobre `httpx` + `pydantic`** |
|---|---|---|---|
| **Impacto en tamaño PyInstaller** | +150 MB a +300 MB (imports dinámicos, `tokenizers`, `boto3`/cloud transitivo, mapas JSON enormes) | +90 MB a +140 MB (3 árboles de clientes HTTP y protobuf/gRPC) | **+15 MB** (`httpx` + `httpcore` + `certifi`; `pydantic` ya está instalado) |
| **Superficie de Supply Chain / CVEs** | Muy amplia (>30 dependencias transitivas frecuentes actualizaciones) | Media | **Mínima y 100 % auditable** |
| **Control de Privacidad / Cero Telemetría** | Requiere desactivar callbacks/telemetría y descargas remotas de mapas de precios | Sin telemetría, pero opaco en reintentos | **Control absoluto byte a byte e inspección exacta para el Privacy Inspector** |
| **Esfuerzo de implementación** | Bajo al inicio, alto al depurar PyInstaller | Medio | **Bajo-Medio** (solo existen **3 protocolos reales** en toda la industria) |

- **Decisión técnica:** **Adaptadores propios tipados sobre `httpx.AsyncClient` / `httpx.Client` (Licencia BSD-3-Clause)**.
  - *Demostración:* El 90 % de los proveedores requeridos (**OpenAI, Groq, DeepSeek, OpenRouter, Azure OpenAI, Ollama `/v1`, LM Studio `/v1`, `llama-server` `/v1` y Custom Endpoints**) hablan el protocolo estándar **OpenAI Chat Completions / Embeddings**. Solo se requieren **3 adaptadores HTTP base**:
    1. `OpenAICompatibleAdapter` (cubre 9+ proveedores locales y remotos mediante perfiles de URL/headers/capacidades).
    2. `AnthropicMessagesAdapter` (API `/v1/messages` con streaming SSE nativo y bloques `tool_use`).
    3. `GeminiGenerateContentAdapter` (API REST `generateContent` / `streamGenerateContent` — o su endpoint compatible con OpenAI).
  - *Complemento para Model Manager:* Para búsqueda y descarga de modelos GGUF desde Hugging Face, se utiliza la API REST oficial de Hugging Face + un motor propio de descarga HTTP con cabeceras `Range`, reanudación `.part`, progreso en tiempo real y verificación `hashlib.sha256` sobre `httpx` (evitando arrastrar `huggingface_hub` completo con `filelock`/`fsspec`/`tqdm` si no es necesario, o usándolo de forma acotada sin `torch`).

---

## 3. Entorno de Desarrollo Integrado (Frontend Local, Terminal, Contexto y Git)

### 3.1 Componentes Frontend (100 % Offline, Sin Node.js para el usuario)
- **Editor de Código y Diffs:** **`Monaco Editor` (MIT)** empaquetado localmente en `static/vendor/monaco/` (núcleo + workers `editor.worker.js`, `ts.worker.js`, `json.worker.js`, `css.worker.js`, `html.worker.js`, optimizado a ~12–18 MB sin idiomas innecesarios). Provee multipestaña, resaltado para >70 lenguajes, Diff Editor nativo lado a lado/inline, widgets de problemas y autocompletado.
- **Terminal Interactiva:** **`xterm.js` (`@xterm/xterm` + `@xterm/addon-fit` + `@xterm/addon-search` + `@xterm/addon-web-links`, Licencia MIT, < 1.5 MB)** conectado por WebSocket ASGI local.
- **Backend PTY Multiplataforma:**
  - **Windows:** **`pywinpty` (MIT)** sobre la API nativa **ConPTY** de Windows 10/11.
  - **Linux / macOS:** Módulo estándar `pty` de Python + **`ptyprocess` (ISC)**.
- **Renderizado Seguro de Markdown:** **`marked` (MIT)** + **`DOMPurify` (Apache-2.0 / MPL-2.0)** + **`highlight.js` (BSD-3-Clause)** vendorizados en `static/vendor/`.

### 3.2 Motor de Comprensión de Código e Indexación (`Context Engine`)
- **Filtrado de Archivos:** **`pathspec` (MPL-2.0, ya presente en `requirements.txt`)** para compatibilidad exacta con `.gitignore` anidados y `.kronignore`.
- **Observación de Cambios en Tiempo Real:** **`watchdog` (Apache-2.0)** para detectar ediciones externas (ej. cuando el usuario ejecuta `git checkout` en una terminal externa) y disparar reindexación incremental con *debounce*.
- **Análisis Sintáctico Multi-lenguaje (AST):** **`tree-sitter` (MIT)** + **`tree-sitter-language-pack` (MIT)** (wheels precompilados multiplataforma sin exigir compilador C al usuario). Permite extraer clases, funciones, métodos, firmas e imports para construir un mapa estructural estilo *Repo-Map* sin cortar funciones por la mitad.
- **Búsqueda Textual Rápida:** Detección oportunista de **`ripgrep` (`rg`, MIT/Unlicense)** si está disponible o empaquetado, con fallback garantizado a índice léxico **SQLite `FTS5`** (integrado de serie en la librería estándar `sqlite3` de Python) + escáner Python multihilo seguro.
- **Búsqueda Vectorial Local (RAG):** **`sqlite-vec` (MIT / Apache-2.0)** cargado como extensión ligera sobre SQLite en un archivo `index.sqlite3` por workspace (en `user_cache_dir`). Cero servidores externos (ni Qdrant, ni Milvus, ni Chroma con sus decenas de dependencias pesadas).

### 3.3 Integración con Git
- **Evaluación:** `Git CLI` (vía `subprocess.run([...], shell=False)`) vs `GitPython` vs `pygit2`/`dulwich`.
- **Decisión:** **Wrapper tipado propio sobre `Git CLI` (`shell=False`) como motor primario**, con detección limpia del binario `git` del sistema (estándar universal en máquinas de desarrolladores y respetuoso de `gitconfig`, llaves SSH, GPG signing y hooks del usuario), evitando los problemas de fugas de descriptores de archivo en Windows que históricamente afectan a `GitPython` (`git.Repo` mantiene procesos `git cat-file --batch` abiertos que bloquean el borrado de carpetas en Windows) y evitando el peso binario de `libgit2` en `pygit2`.

### 3.4 Integración con el Ecosistema Kron (`Agnara` y `KronForge`)
- **`KronForge` (`github.com/Blandskron/KronForge`):** Framework de ingeniería y documentación *agents-first* basado en catálogos estructurados JSON Schema, skills distribuibles y protocolos de calidad.
  - *Evaluación:* **Altísima sinergia y cero peso binario.** KronCode adoptará nativamente el esquema de validación de catálogos (`docs/generated/asset-catalog.json`) y el formato de skills/auditoría compatible con `KronForge`, permitiendo importar paquetes de skills de `KronForge` directamente desde el `Skills Manager`.
- **`Agnara` (`github.com/Blandskron/agnara`):** Framework Python *capability-first* agnóstico del transporte (desacopla capacidades de negocio de HTTP, CLI o MCP, enfocado en Python 3.14+).
  - *Evaluación comparativa vs evolución del orquestador existente:*
    - `Agnara` apunta a Python 3.14+, mientras que el ecosistema de wheels binarios multiplataforma para inferencia y escritorio (`PyInstaller`, `pywebview`, `pywinpty`, `llama-cpp-python`, `tree-sitter`) tiene su punto óptimo de estabilidad y soporte de binarios precompilados hoy en **Python 3.12** (y transición progresiva a 3.13).
    - Introducir `Agnara` como dependencia obligatoria hoy bloquearía la matriz de compilación multiplataforma en Python 3.12.
    - *Decisión arquitectónica:* **Evolucionar el orquestador propio de KronCode adoptando el patrón arquitectónico *capability-first* inspirado en `Agnara`** (separando claramente las capacidades del `ToolRegistry`/`AgenticCore` de sus adaptadores de transporte HTTP/WebSocket/MCP), y diseñar un `AgnaraBridgeAdapter` **opcional** en la Etapa 13 para cuando el entorno objetivo converja en Python 3.14+.
