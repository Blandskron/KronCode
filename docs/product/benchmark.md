# Benchmark Tecnológico, Posicionamiento y Evaluación de Stack — KronCode

> **Documento:** Investigación Comparativa de Entornos de Desarrollo Agénticos y Motores Locales
> **Fecha de consulta y verificación:** 2026-12-10
> **Nota ética y legal:** Investigación basada exclusivamente en documentación pública oficial y repositorios open source verificados. KronCode no copia código propietario ni clona interfaces protegidas; adopta patrones de ingeniería abierta adaptados a su arquitectura Python/Django y al sistema de diseño BLANDSKRON.

---

## 1. Matriz General de Plataformas Analizadas

| Plataforma | Categoría | Licencia Verificada | Stack Principal | Fuente Oficial / Repositorio |
|---|---|---|---|---|
| **Google Antigravity** | Agentic IDE & Multi-Agent Command Center | Propietaria | IDE Webview/Native + Cloud/Local Agent Runtime | `https://antigravity.google` / Docs oficiales |
| **OpenAI Codex (CLI / Agent)** | Agente de terminal y sandbox cloud/local | **Apache-2.0** (CLI) / Propietaria (Cloud) | Rust / TypeScript (`openai/codex`) | `https://github.com/openai/codex` |
| **Claude Code** | Agente agéntico en terminal e IDE | Propietaria | TypeScript / Node.js CLI + Anthropic API | `https://docs.anthropic.com/en/docs/claude-code` |
| **Cursor** | AI-First IDE (fork de VS Code) | Propietaria | TypeScript / Electron (VS Code fork) + Cloud Backend | `https://cursor.com` / `https://docs.cursor.com` |
| **Windsurf** | AI-Native IDE (fork de VS Code) | Propietaria | TypeScript / Electron + Motor Cascade | `https://windsurf.com` |
| **Cline** | Extensión autónoma de agente para IDE | **Apache-2.0** | TypeScript (VS Code Extension + Webview) | `https://github.com/cline/cline` |
| **Roo Code** | Extensión agéntica multi-modo (fork de Cline) | **Apache-2.0** | TypeScript (VS Code Extension) | `https://github.com/RooCodeInc/Roo-Code` |
| **Aider** | Pair-programming agéntico en terminal | **Apache-2.0** | **Python** (Tree-sitter, Git, LiteLLM) | `https://github.com/Aider-AI/aider` |
| **Continue** | Asistente y agente modular para IDEs | **Apache-2.0** | TypeScript / Python core histórico | `https://github.com/continuedev/continue` |
| **OpenHands** | Plataforma de agentes autónomos de ingeniería | **MIT** (Core) | **Python** backend + React frontend + Docker sandbox | `https://github.com/OpenHands/OpenHands` |
| **OpenCode** | Agente de código open source (TUI / Desktop) | **MIT** | Go / TypeScript (`anomalyco/opencode`) | `https://github.com/anomalyco/opencode` |
| **Visual Studio Code** | Editor de código extensible estándar | **MIT** (`Code - OSS`) | TypeScript / Electron / **Monaco Editor** / **xterm.js** | `https://github.com/microsoft/vscode` |
| **LM Studio** | Desktop GUI y servidor local de modelos GGUF | Propietaria (Free-to-use) | Desktop nativo/Electron + `llama.cpp` | `https://lmstudio.ai` |
| **Ollama** | Daemon/CLI y servidor de modelos locales | **MIT** | Go + `llama.cpp` / motor propio GGML | `https://github.com/ollama/ollama` |
| **Jan** | Aplicación desktop open source para IA local | **AGPL-3.0** | TypeScript + Rust (**Tauri**) + `llama.cpp` (`cortex`) | `https://github.com/janhq/jan` |

---

## 2. Análisis Técnico por Categoría Competitiva

### 2.1 IDEs Agénticos Integrados (Google Antigravity, Cursor, Windsurf)

- **Patrones clave identificados:**
  - **Superficie dual Editor + Centro de Mando Agéntico:** Google Antigravity destaca por tratar al agente como un actor de primer nivel con artefactos estructurados (planes de implementación, listas de pasos verificables, revisiones) junto al editor y la terminal, no encerrado en una simple barra de chat estrecha.
  - **Indexación híbrida del workspace:** Cursor y Windsurf (Cascade) combinan árbol sintáctico, grafo de archivos recientes, diagnósticos del LSP y búsqueda vectorial para inyectar contexto preciso sin saturar la ventana de tokens.
  - **Edición mediante Diffs interactivos y Checkpoints:** Capacidad de aceptar/rechazar cambios por archivo o bloque y restaurar el estado del workspace a cualquier turno anterior de la conversación.
- **Limitaciones para el usuario objetivo de KronCode:**
  - Dependencia estructural de backends propietarios en la nube (incluso al usar API keys propias, muchas funciones de indexación o *apply model* pasan por servidores del proveedor).
  - Código cerrado, imposibilidad de auditar el *prompt* exacto o operar 100 % *air-gapped* con modelos GGUF locales administrados dentro de la misma herramienta.

### 2.2 Agentes de Terminal y Extensiones Open Source (OpenAI Codex CLI, Claude Code, Cline, Roo Code, Aider, Continue, OpenHands, OpenCode)

- **Patrones clave identificados:**
  - **Sandboxing de comandos a nivel de SO (OpenAI Codex CLI):** Codex CLI demostró el valor de aplicar políticas reales del sistema operativo (Seatbelt en macOS, Landlock/Bubblewrap en Linux, restricciones de proceso en Windows) diferenciando modos de solo lectura, escritura en workspace y acceso completo.
  - **Jerarquía de archivos de instrucciones (Claude Code / Codex / Antigravity):** Uso estandarizado de `CLAUDE.md`, `AGENTS.md` y `SKILL.md` por directorio y nivel global para gobernar convenciones sin repetir contexto.
  - **Modos explícitos con permisos técnicos (Roo Code / Cline):** Separación clara entre `Ask`, `Architect/Plan` y `Code/Agent`, con cliente **MCP** integrado y aprobación granular por herramienta.
  - **Repo-Map sintáctico en Python (Aider):** Aider demuestra que **Python + Tree-sitter** permite construir un mapa estructural del repositorio (clases, firmas de funciones y grafo de referencias con PageRank) extraordinariamente efectivo incluso con presupuestos pequeños de tokens, además de una integración limpia con Git.
  - **Arquitectura Agéntica Python (OpenHands):** Valida a Python como lenguaje idóneo para orquestación de eventos agénticos, aunque su requisito obligatorio de contenedores Docker pesados para el usuario final lo aleja de una experiencia desktop inmediata.
- **Limitaciones:**
  - Las herramientas CLI (Claude Code, Codex CLI, Aider, OpenCode) carecen de un entorno gráfico propio con visor visual de arquitectura, administrador visual de modelos GGUF y editor multipestaña integrado para quienes desean una estación todo-en-uno.
  - Las extensiones (Cline, Roo Code, Continue) dependen de VS Code y no incluyen gestión nativa de hardware ni descarga/ejecución integrada de motores GGUF.

### 2.3 Gestores y Servidores de Inferencia Local (Ollama, LM Studio, Jan)

- **Patrones clave identificados:**
  - **LM Studio:** Referente UX en exploración directa de Hugging Face, visualización clara de compatibilidad entre cuantización GGUF (`Q4_K_M`, `Q5_K_M`, `Q8_0`) y VRAM/RAM disponible, y controles accesibles de *GPU Offloading* y *Context Length*. Sin embargo, es **propietario** y no es un IDE de ingeniería de software.
  - **Ollama:** Excelente ergonomía de API local (`localhost:11434`, compatible con `/v1/chat/completions`), gestión automática de ciclo de vida en memoria (TTL de descarga), pero abstrae los archivos GGUF en blobs propios que dificultan reutilizar archivos `.gguf` existentes sin duplicar espacio.
  - **Jan:** Demuestra la viabilidad de una app desktop open source local-first con gestor de modelos GGUF integrado, aunque está enfocada en chat generalista (AGPL-3.0, stack TS/Tauri) y no en desarrollo agéntico sobre repositorios con editor, terminal y Git.

### 2.4 Componentes Base de Edición (Visual Studio Code / Monaco / xterm.js)

- **Hallazgo clave:** No es necesario clonar Electron ni todo VS Code para ofrecer una experiencia de edición profesional. **Monaco Editor** (MIT) y **xterm.js** (MIT) son bibliotecas independientes, maduras y empaquetables como activos estáticos locales que pueden montarse limpiamente dentro de vistas Django Templates comunicadas con endpoints locales y WebSockets ASGI.

---

## 3. Matriz Comparativa de Capacidades Clave vs KronCode

| Capacidad | Cursor / Windsurf | Antigravity | Claude Code / Codex CLI | Cline / Roo Code | Aider | LM Studio / Jan | **KronCode (Objetivo)** |
|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| **100 % Open Source** | No | No | Parcial (Codex CLI) | Sí | Sí | Parcial (Jan sí, LMS no) | **Sí** |
| **Núcleo Python / Django extensible** | No | No | No | No | Python CLI | No | **Sí (Django Core)** |
| **Funciona 100 % Offline** | No | No | No (Codex local exp.) | Con backend ext. | Con backend ext. | Sí | **Sí (Nativo)** |
| **Editor visual + Terminal integrados** | Sí | Sí | No (CLI) | Vía VS Code | No (CLI) | No | **Sí (Monaco + xterm.js)** |
| **Gestor visual GGUF + Hugging Face integrado** | No | No | No | No | No | Sí | **Sí (Model Manager)** |
| **Detección Hardware / Auto-tuning VRAM** | No | No | No | No | No | Sí | **Sí (Hardware Manager)** |
| **BYOM + BYOK + BYOE sin lock-in** | Parcial | Parcial | Parcial | Sí | Sí | Sí | **Sí (Universal Gateway)** |
| **Ciclo Agéntico + Planes + Checkpoints** | Sí | Sí | Sí | Sí | Parcial | No | **Sí (Agentic Core)** |
| **Compatibilidad `AGENTS.md` / `SKILL.md` / MCP** | Sí | Sí | Sí | Sí | Parcial | MCP básico | **Sí (Nativo)** |
| **Instalador Desktop sin dependencias previas** | Sí | Sí | Binario CLI | Requiere IDE | Requiere Python | Sí | **Sí (PyInstaller + pywebview)** |

---

## 4. Oportunidades Estratégicas para KronCode

1. **El vacío del "LM Studio + Agentic IDE Open Source en Python":** Hoy un desarrollador que quiere privacidad total debe instalar y coordinar al menos tres piezas distintas (LM Studio u Ollama para bajar/correr el GGUF + VS Code/VSCodium + Cline o Aider) y lidiar con desajustes de ventana de contexto (`n_ctx` truncado a 2048 por defecto en motores locales que rompe los prompts de 15k tokens de agentes pensados para Claude/GPT). **KronCode resuelve esta fricción verticalmente:** conoce exactamente cuánta VRAM tiene el equipo, cuál es el `n_ctx` real cargado en el motor GGUF y adapta automáticamente el presupuesto del `Context Engine` y el formato de `Tool Calling` del `Agentic Core` a las capacidades reales de ese modelo.
2. **Transparencia radical de contexto y privacidad:** A diferencia de las herramientas comerciales, KronCode puede ofrecer un **Context & Privacy Inspector** auditable que muestre cada archivo, fragmento, token y redacción de secretos antes de salir hacia un proveedor remoto o entrar al motor local.
3. **Ecosistema Python nativo:** La comunidad de IA y ciencia de datos trabaja mayoritariamente en Python. Un IDE agéntico cuyo núcleo es un monolito modular Django permite a cualquier ingeniero de IA auditar, crear herramientas en Pydantic o conectar pipelines locales en minutos sin compilar extensiones complejas de VS Code.

---

## 5. Clasificación de Funcionalidades: Imprescindibles vs Mejoras Futuras

### 5.1 Funcionalidades Imprescindibles (Core / MVP → v1.0)
- **Desktop Launcher autónomo** (`pywebview` + `Uvicorn` + `SQLite WAL` + `platformdirs` + `keyring`) sin requerir Python instalado.
- **Universal Inference Engine** con soporte GGUF local (`llama-server` / `llama-cpp-python`), motores locales (`Ollama`, `LM Studio`) y APIs remotas principales (`httpx` adapters), con cancelación real en servidor y detección de capacidades.
- **Model Manager & Hardware Manager:** Búsqueda/descarga GGUF desde Hugging Face con reanudación y SHA-256, importación local, detección CPU/RAM/GPU/VRAM y cálculo seguro de `n_ctx` y `n_gpu_layers` con fallback a CPU.
- **IDE Integrado:** Explorador de archivos completo, **Monaco Editor** offline multipestaña con visor de Diffs, **xterm.js** con PTY/ConPTY real, búsqueda global rápida y Panel de Git seguro.
- **Context Engine Incremental:** Respeto a `.gitignore` (`pathspec`), exclusión estricta de secretos, mapa estructural AST con **Tree-sitter** e índice léxico SQLite `FTS5` actualizado por *file watchers*.
- **Secure Agentic Core:** Modos `Ask`, `Plan` y `Agent` con enforcement técnico en `PermissionEngine`, presupuestos de tokens/iteraciones/costo, checkpoints reversibles sin perder cambios del usuario y auditoría completa.
- **Skills Estándar:** Lectura jerárquica y gestión visual de `AGENTS.md` y `SKILL.md`.

### 5.2 Mejoras Avanzadas y Evolución Posterior (Post-MVP / Beta → v1.x+)
- **Búsqueda vectorial semántica local (`sqlite-vec`)** con fusión híbrida RRF (activable cuando el usuario descargue un modelo ligero de embeddings GGUF o configure uno).
- **Cliente MCP completo y exposición opcional como Servidor MCP.**
- **Autonomous Mode con sandboxing de nivel SO** (habilitado únicamente en plataformas donde el aislamiento de procesos/red esté técnicamente verificado).
- **Integración LSP y DAP (Debug Adapter Protocol)** para diagnósticos avanzados, autocompletado semántico profundo y depuración visual paso a paso.
- **Orquestación Multiagente especializada** con asignación heterogénea de modelos por rol.
- **Adaptadores opcionales del Ecosistema Kron** (`KronForge`, `Agnara`, `KronShield`, `KronDocs`, `KronPlan`, `KronLearn`).

---

## 6. Evaluación Tecnológica y Justificación de Stack

> **Alcance temporal:** Evaluación de la Etapa 0 (verificada el 2026-12-10). Las decisiones vinculantes están en los [ADR](../decisions/) y las tecnologías adoptadas en la [arquitectura actual](../architecture/current_architecture.md).
> **Criterio rector:** Toda elección respeta las restricciones del proyecto: Django como núcleo, Python como lenguaje principal, SQLite predeterminado, sin exigir Node.js, Docker, Redis ni Python al usuario final, funcionamiento offline y licencias compatibles con distribución open source.

### 6.1 Stack de Aplicación de Escritorio y Servidor Local

#### 6.1.1 Contenedor de Ventana Nativa: `pywebview` vs Alternativas
- **Candidato seleccionado:** **`pywebview` (>= 5.3, Licencia BSD-3-Clause)**.
- **Cómo opera por plataforma:** Utiliza el motor web nativo del sistema operativo sin empaquetar Chromium (reduce ~150 MB respecto a Electron/CEF):
  - **Windows 10/11:** Microsoft Edge **WebView2** (basado en Chromium moderno, preinstalado en Windows 11 y Windows 10 actualizado; el instalador Inno Setup puede verificar/invocar el Evergreen Bootstrapper si faltase).
  - **macOS:** **WKWebView** nativo (Cocoa / `pyobjc`, incluido en macOS).
  - **Linux:** **WebKitGTK** (`PyGObject` / `webkit2gtk-4.1` o QtWebEngine como alternativa).
- **Alternativas evaluadas y descartadas:**
  - *Electron / Tauri:* Exigen toolchain Node.js o Rust como contenedor principal, desplazando el Desktop Launcher fuera de Python o añadiendo 150+ MB de binarios duplicados.
  - *PySide6 / QtWebEngine directo:* Añade ~180–250 MB al instalador y licencia LGPLv3 más compleja de auditar en bundles congelados; se reserva únicamente como fallback opcional en distribuciones Linux sin WebKitGTK.

#### 6.1.2 Servidor ASGI Embebido: `Uvicorn` vs `Daphne`
- **Candidato seleccionado:** **`uvicorn` (>= 0.30, Licencia BSD-3-Clause)** en modo programático (`uvicorn.Server(uvicorn.Config(...))`), usando `wsproto` o `websockets` puro en Python cuando convenga maximizar compatibilidad con PyInstaller.
- **Justificación frente a `daphne` (actualmente en `requirements.txt` sin uso):**
  - `daphne` depende de `Twisted`, `autobahn` y `pyOpenSSL`, añadiendo decenas de módulos dinámicos problemáticos en `PyInstaller` y mayor tiempo de arranque.
  - `uvicorn` puede arrancarse, monitorearse y detenerse limpiamente (`server.should_exit = True`) desde el `Desktop Launcher` en Python, soporta HTTP/1.1, streaming SSE asíncrono (`StreamingHttpResponse` con iterador `async def`) y WebSockets ASGI nativos sin requerir Redis ni procesos `channels` externos.

#### 6.1.3 Empaquetador Python e Instaladores por SO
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

### 6.2 Motor de Inferencia Local y Abstracción Multi-Proveedor

#### 6.2.1 Ejecución Local GGUF: `llama-server` (Binario Supervisado) + `llama-cpp-python`
- **Hallazgo crítico de ingeniería para Desktop:**
  - Compilar y empaquetar `llama-cpp-python` dentro de un único binario PyInstaller con soporte simultáneo para CPU (AVX2/AVX512), NVIDIA CUDA, AMD ROCm y Vulkan es **inviable en un solo wheel Python**, porque una DLL compilada contra `cudart` falla al cargar (`ImportError: DLL load failed`) en una máquina sin drivers NVIDIA instalados.
- **Decisión arquitectónica híbrida óptima (ver `ADR-0008`):**
  1. **Modo Primario en Desktop (`LlamaServerBackend`):** KronCode gestiona el binario oficial precompilado **`llama-server`** de `ggml-org/llama.cpp` (Licencia MIT) como un **subproceso aislado supervisado** en `127.0.0.1:<puerto_interno>`.
     - *Ventajas decisivas:*
       - Permite descargar o activar en caliente el *runtime pack* exacto del hardware del usuario (`cpu`, `vulkan` universal multi-GPU, `cuda-12`, `rocm`, `metal` en macOS) sin recompilar Python ni engordar el instalador base.
       - Si un modelo corrupto o un pico de memoria provoca un crash en C++, solo muere el subproceso `llama-server`; Django y el editor Monaco con los archivos abiertos del usuario **permanecen intactos**.
       - Expone nativamente endpoints `/v1/chat/completions`, `/v1/embeddings`, `/tokenize`, `/health`, `/props`, gramáticas GBNF, JSON Schema, tool-calling y slots de caché KV con cancelación inmediata al cerrar la conexión HTTP.
  2. **Modo Embebido Compatible (`LlamaCppPythonBackend`):** Se conserva y mejora el `LlamaCppBackend` existente basado en `llama-cpp-python` para desarrolladores que ejecutan KronCode desde código fuente Python o entornos donde ya tienen `llama-cpp-python` compilado a medida.

#### 6.2.2 Abstracción Universal de Proveedores: Adaptadores Propios sobre `httpx` vs `LiteLLM`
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

### 6.3 Entorno de Desarrollo Integrado (Frontend Local, Terminal, Contexto y Git)

#### 6.3.1 Componentes Frontend (100 % Offline, Sin Node.js para el usuario)
- **Editor de Código y Diffs:** **`Monaco Editor` (MIT)** empaquetado localmente en `static/vendor/monaco/` (núcleo + workers `editor.worker.js`, `ts.worker.js`, `json.worker.js`, `css.worker.js`, `html.worker.js`, optimizado a ~12–18 MB sin idiomas innecesarios). Provee multipestaña, resaltado para >70 lenguajes, Diff Editor nativo lado a lado/inline, widgets de problemas y autocompletado.
- **Terminal Interactiva:** **`xterm.js` (`@xterm/xterm` + `@xterm/addon-fit` + `@xterm/addon-search` + `@xterm/addon-web-links`, Licencia MIT, < 1.5 MB)** conectado por WebSocket ASGI local.
- **Backend PTY Multiplataforma:**
  - **Windows:** **`pywinpty` (MIT)** sobre la API nativa **ConPTY** de Windows 10/11.
  - **Linux / macOS:** Módulo estándar `pty` de Python + **`ptyprocess` (ISC)**.
- **Renderizado Seguro de Markdown:** **`marked` (MIT)** + **`DOMPurify` (Apache-2.0 / MPL-2.0)** + **`highlight.js` (BSD-3-Clause)** vendorizados en `static/vendor/`.

#### 6.3.2 Motor de Comprensión de Código e Indexación (`Context Engine`)
- **Filtrado de Archivos:** **`pathspec` (MPL-2.0, ya presente en `requirements.txt`)** para compatibilidad exacta con `.gitignore` anidados y `.kronignore`.
- **Observación de Cambios en Tiempo Real:** **`watchdog` (Apache-2.0)** para detectar ediciones externas (ej. cuando el usuario ejecuta `git checkout` en una terminal externa) y disparar reindexación incremental con *debounce*.
- **Análisis Sintáctico Multi-lenguaje (AST):** **`tree-sitter` (MIT)** + **`tree-sitter-language-pack` (MIT)** (wheels precompilados multiplataforma sin exigir compilador C al usuario). Permite extraer clases, funciones, métodos, firmas e imports para construir un mapa estructural estilo *Repo-Map* sin cortar funciones por la mitad.
- **Búsqueda Textual Rápida:** Detección oportunista de **`ripgrep` (`rg`, MIT/Unlicense)** si está disponible o empaquetado, con fallback garantizado a índice léxico **SQLite `FTS5`** (integrado de serie en la librería estándar `sqlite3` de Python) + escáner Python multihilo seguro.
- **Búsqueda Vectorial Local (RAG):** **`sqlite-vec` (MIT / Apache-2.0)** cargado como extensión ligera sobre SQLite en un archivo `index.sqlite3` por workspace (en `user_cache_dir`). Cero servidores externos (ni Qdrant, ni Milvus, ni Chroma con sus decenas de dependencias pesadas).

#### 6.3.3 Integración con Git
- **Evaluación:** `Git CLI` (vía `subprocess.run([...], shell=False)`) vs `GitPython` vs `pygit2`/`dulwich`.
- **Decisión:** **Wrapper tipado propio sobre `Git CLI` (`shell=False`) como motor primario**, con detección limpia del binario `git` del sistema (estándar universal en máquinas de desarrolladores y respetuoso de `gitconfig`, llaves SSH, GPG signing y hooks del usuario), evitando los problemas de fugas de descriptores de archivo en Windows que históricamente afectan a `GitPython` (`git.Repo` mantiene procesos `git cat-file --batch` abiertos que bloquean el borrado de carpetas en Windows) y evitando el peso binario de `libgit2` en `pygit2`.

#### 6.3.4 Integración con el Ecosistema Kron (`Agnara` y `KronForge`)
- **`KronForge` (`github.com/Blandskron/KronForge`):** Framework de ingeniería y documentación *agents-first* basado en catálogos estructurados JSON Schema, skills distribuibles y protocolos de calidad.
  - *Evaluación:* **Altísima sinergia y cero peso binario.** KronCode adoptará nativamente el esquema de validación de catálogos (`docs/generated/asset-catalog.json`) y el formato de skills/auditoría compatible con `KronForge`, permitiendo importar paquetes de skills de `KronForge` directamente desde el `Skills Manager`.
- **`Agnara` (`github.com/Blandskron/agnara`):** Framework Python *capability-first* agnóstico del transporte (desacopla capacidades de negocio de HTTP, CLI o MCP, enfocado en Python 3.14+).
  - *Evaluación comparativa vs evolución del orquestador existente:*
    - `Agnara` apunta a Python 3.14+, mientras que el ecosistema de wheels binarios multiplataforma para inferencia y escritorio (`PyInstaller`, `pywebview`, `pywinpty`, `llama-cpp-python`, `tree-sitter`) tiene su punto óptimo de estabilidad y soporte de binarios precompilados hoy en **Python 3.12** (y transición progresiva a 3.13).
    - Introducir `Agnara` como dependencia obligatoria hoy bloquearía la matriz de compilación multiplataforma en Python 3.12.
    - *Decisión arquitectónica:* **Evolucionar el orquestador propio de KronCode adoptando el patrón arquitectónico *capability-first* inspirado en `Agnara`** (separando claramente las capacidades del `ToolRegistry`/`AgenticCore` de sus adaptadores de transporte HTTP/WebSocket/MCP), y diseñar un `AgnaraBridgeAdapter` **opcional** en la Etapa 13 para cuando el entorno objetivo converja en Python 3.14+.
