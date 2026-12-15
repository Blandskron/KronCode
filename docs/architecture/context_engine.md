# Arquitectura del Entorno IDE, Workspace y Context Engine — KronCode

> **Documento:** Diseño del Entorno de Desarrollo Integrado (Monaco + xterm.js + Django Templates) y del Motor de Comprensión Incremental de Repositorios
> **Versión:** 1.0 (Etapa 0 — Discovery & Architecture)
> **Fecha:** 2026-12-10
> **Estado:** El IDE completo (`KC-05-T01` a `KC-05-T07`), el escáner multicapa con `PrivacyGuard` y `WorkspaceProfile` (`KC-06-T01`), la base SQLite dedicada en `user_cache_dir` con índice diferencial `FTS5` y vigilancia `watchdog` (`KC-06-T02`), el indexador sintáctico AST **Tree-sitter** con símbolos, endpoints, chunks sintácticos y grafo de dependencias frontend↔backend (`KC-06-T03`), el generador de *Repo-Map* estructural compacto y compresión incremental de historial (`KC-06-T04`), y la indexación vectorial local **`sqlite-vec`** con fusión híbrida **RRF** (`KC-06-T05`) ya están implementados y se describen en la [arquitectura actual](current_architecture.md). El ensamblador por presupuesto de tokens y el *Context & Privacy Inspector* (`KC-06-T06`) cierran la Etapa 6.

---

## 1. Arquitectura Frontend del IDE (Django Templates + JS Modular Offline)

KronCode evoluciona el shell actual (`templates/base/base.html` y `static/kds/`) hacia una superficie de trabajo completa sin introducir React/Electron ni requerir Node.js en la máquina del usuario:

```mermaid
flowchart TD
    subgraph IDEShell["Ventana KronCode — Layout Multipanel Redimensionable (CSS Grid + Splitters JS)"]
        TopBar["Barra Superior Contextual\nSelector Workspace | Selector Modelo & Estado Local/Remoto | Modo (Ask/Plan/Agent/Auto) | Búsqueda Rápida (Ctrl+P)"]
        ActBar["Activity Bar (Izquierda)\nExplorador | Búsqueda Global | Git | Agentes & Planes | Modelos & Hardware | Skills & MCP | Auditoría"]
        LeftSide["Panel Primario (Colapsable)\nÁrbol de Archivos Virtualizado / Búsqueda / Staging Git / Lista Sesiones"]
        CenterEditor["Área Central de Edición (Monaco Editor Local)\nPestañas Múltiples | Breadcrumbs | Code Editor | Side-by-Side Diff Viewer | Plan Artifact Viewer"]
        BottomPanel["Panel Inferior (Colapsable / Tabs)\nTerminal Interactiva (xterm.js PTY) | Consola de Ejecución | Panel de Problemas (LSP/Tests)"]
        RightAgent["Panel Agéntico & Conversacional (Derecha, Colapsable)\nChat / Cadena de Pasos en Vivo | Inspector de Contexto & Privacidad | Aprobaciones & Checkpoints"]
        StatusBar["Barra de Estado Inferior\nRama Git | Estado Índice AST | Modelo Activo + VRAM/RAM | Tokens/Costo Sesión | Salud Workers"]
    end

    TopBar --- CenterEditor
    ActBar --- LeftSide
    LeftSide --- CenterEditor
    CenterEditor --- BottomPanel
    CenterEditor --- RightAgent
    BottomPanel --- StatusBar
```

### 1.1 Decisiones de Reutilización vs Implementación Propia en el IDE

| Funcionalidad del IDE | Estrategia | Biblioteca / Tecnología | Justificación Técnica |
|---|---|---|---|
| **Sistema de temas, tokens, diálogos, toasts e iconos** | **Reutilizar 100 % (`KEEP`)** | `static/kds/`, `brand.css`, `theme.js`, `app.js` y el sprite de Lucide | Kron Design System (ADR-0012). Los patrones para estos paneles están en `static/kds/patterns/workbench.css`. |
| **Editor de código, multipestaña, búsqueda local y Diffs** | **Biblioteca vendorizada offline** | **Monaco Editor** (`static/vendor/monaco/`) | Provee resaltado para >70 lenguajes, Diff Editor profesional, cursores múltiples, plegado, autocompletado base y decoración de diagnósticos sin reinventar un editor. |
| **Terminal interactiva** | **Biblioteca vendorizada + Backend propio** | **xterm.js** + WebSocket ASGI + `pywinpty` (Windows) / `ptyprocess` (POSIX) | Soporte completo de secuencias ANSI, TUI, colores 24-bit, redimensionamiento (`fit` addon) y shells reales del SO. |
| **Explorador de archivos, layout redimensionable, paleta de comandos (`Ctrl+P` / `Ctrl+Shift+P`) y paneles Git/Agentes/Modelos** | **Implementación propia ligera** | Django Templates + Módulos ES6 vanilla (`static/js/ide/*.js`) | Cero peso de frameworks virtuales; renderizado parcial HTML/JSON rápido, accesible por teclado (`role="tree"`, `role="tablist"`) e integrado con los tokens CSS existentes. |
| **Inteligencia de lenguaje avanzada (Diagnósticos, Ir a definición, Autocompletado semántico)** | **Puente progresivo opcional** | **LSP Bridge** (Django ASGI WebSocket ↔ proceso STDIO del Language Server del usuario, ej. `pyright`, `ruff`, `tsserver`) | Si el proyecto tiene un servidor LSP en su entorno, Monaco consume diagnósticos y definiciones reales; si no, Monaco + Tree-sitter proveen símbolos y autocompletado léxico offline sin fallar. |
| **Debugging (DAP)** | **Fase avanzada (Etapa 11)** | **Debug Adapter Protocol** (`debugpy` en Python como primer target) | Diseñado como módulo desacoplado sobre WebSocket JSON-RPC para inspección de breakpoints y variables en etapas avanzadas sin complejizar el MVP. |

---

## 2. Workspace Manager y Comprensión Estructural de Proyectos

Al abrir o registrar una carpeta local, el `Workspace Manager` ejecuta un perfilado rápido no bloqueante:

1. **Detección de Lenguajes, Frameworks y Gestores de Paquetes:** Inspección determinista de manifiestos (`pyproject.toml`, `requirements.txt`, `manage.py`, `package.json`, `tsconfig.json`, `Cargo.toml`, `go.mod`, `pom.xml`, `composer.json`, `Dockerfile`).
2. **Detección de Arquitectura y Relaciones Backend ↔ Frontend:**
   - Identifica puntos de entrada (ej. `config/urls.py`, routers FastAPI/Flask/Express, comandos CLI).
   - Vincula rutas/endpoints con vistas, modelos ORM y plantillas o clientes JS que los invocan.
3. **Detección de Convenciones de Código:** Infiere estilo de indentación (`.editorconfig`), linters/formatters configurados (`ruff`, `black`, `flake8`, `eslint`, `prettier`), runner de pruebas (`pytest`, `manage.py test`, `vitest`, `jest`) y presencia de archivos de instrucciones (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`).
4. **Política Estricta de Exclusión Multicapa:**
   - **Capa 1 (Ignorados de proyecto):** `.gitignore` raíz y subdirectorios + `.kronignore` evaluados con `pathspec`.
   - **Capa 2 (Ruido binario y artefactos pesados):** Binarios detectados por byte nulo (`\x00` en primeros 8 KB), archivos > 2 MB (configurables) y carpetas de dependencias/builds (`node_modules`, `venv`, `.venv`, `dist`, `build`, `__pycache__`).
   - **Capa 3 (Protección obligatoria de secretos — *Privacy Guard*):** `.env`, `.env.*` (excepto `.env.example`), `*.pem`, `*.key`, `*.pfx`, `*.p12`, `id_rsa*`, `id_ed25519*`, `.npmrc`, `.pypirc`, `credentials.json`, `secrets.*`. **Excluidos siempre del indexador y del contexto automático del LLM.**

---

## 3. Diseño del `Context Engine` Híbrido e Incremental

Enviar un repositorio completo en el prompt es inviable (desborda la ventana de modelos locales GGUF y dispara latencia y costos en APIs remotas). El `Context Engine` de KronCode opera en **4 capas complementarias** actualizadas incrementalmente:

```mermaid
flowchart LR
    FS["Archivos del Workspace"] --> Watcher["File Watcher (watchdog)\n+ Escáner Hash SHA-256 + mtime"]
    Watcher --> Filter["Filtro Multicapa\n(.gitignore + Binarios + Privacy Guard)"]

    Filter --> AST["1. Indexador Sintáctico\n(Tree-sitter AST)\nClases, Funciones, Firmas, Imports"]
    Filter --> FTS["2. Índice Léxico Rápido\n(SQLite FTS5 BM25 + ripgrep)"]
    AST --> Graph["3. Grafo de Dependencias\n& Resúmenes Incrementales"]
    AST --> Chunker["Chunks Sintácticos Completos\n(Sin cortar funciones a la mitad)"]
    Chunker --> Vec["4. Índice Semántico Opcional\n(sqlite-vec Embeddings Locales)"]

    AST & FTS & Graph & Vec --> Assembler["Intelligent Context Assembler\n(RRF Ranking + Token Budget Packing)"]
    Assembler --> Prompt["Prompt Ajustado a n_ctx Real\n+ Registro en Context Inspector"]
```

### 3.1 Funcionamiento de las 4 Capas
1. **Capa 1 — Indexación Sintáctica (`Tree-sitter` + *Repo-Map*):**
   - Extrae definiciones (`class`, `function`, `method`, `interface`, `endpoint`), sus números de línea exactos, *docstrings* y sentencias `import`/`from`.
   - Permite generar un **Mapa Estructural Compacto del Repositorio** (firmas sin cuerpos de implementación) que cabe en **1.000–2.500 tokens** incluso para proyectos de cientos de archivos, otorgando al agente visión arquitectónica inmediata sin alucinar rutas.
2. **Capa 2 — Búsqueda Textual y Léxica Exacta (`SQLite FTS5` + `ripgrep`):**
   - Ideal para identificadores exactos, códigos de error, nombres de columnas o rutas URL donde los embeddings vectoriales suelen fallar.
3. **Capa 3 — Grafo de Dependencias entre Módulos:**
   - Resuelve relaciones `Archivo A importa símbolo de Archivo B` y `Template X consume Vista Y`. Cuando el usuario edita o menciona `views.py`, el ensamblador prioriza automáticamente los contratos directos de `models.py`, `forms.py` y `tests.py` asociados.
4. **Capa 4 — Búsqueda Semántica Vectorial (`sqlite-vec` — Progresiva):**
   - Divide el código respetando fronteras de nodos AST de Tree-sitter (nunca parte una función por la mitad) y almacena embeddings en la tabla virtual `vec0` dentro de `user_cache_dir/indexes/<ws_hash>.sqlite3`.
   - Si el usuario opera en una máquina ultramodesta sin modelo de embeddings activo, las Capas 1, 2 y 3 funcionan al **100 % con cero consumo de VRAM adicional**; al activar un modelo ligero de embeddings local (ej. `nomic-embed-text-v1.5.Q8_0.gguf`, ~140 MB), se habilita automáticamente la fusión híbrida **Reciprocal Rank Fusion (RRF = BM25 FTS5 + Cosine KNN)**.

### 3.2 Actualización Incremental Sin Reprocesar el Proyecto
- La tabla `indexed_files` guarda `(rel_path, size_bytes, mtime_ns, sha256_hash, last_indexed_at)`.
- **Al abrir un workspace ya conocido:** Compara `mtime_ns` y `size_bytes` en milisegundos; solo calcula `sha256` y re-parsea con Tree-sitter / re-embebe los archivos que realmente cambiaron, y purga los eliminados.
- **Durante la edición en vivo:** `watchdog` (con *debounce* de 400 ms e ignorando `.git/` y temporales) encola en el `Runtime Manager` únicamente los archivos modificados externamente o guardados desde Monaco.

### 3.3 Empaquetador por Presupuesto Real de Tokens (*Token-Budget Context Packer*)
Dado el `effective_n_ctx` reportado por el `Inference Gateway` (ej. `8192` en un GGUF local o `128000` en un modelo mayor):
1. Reserva margen fijo obligatorio para `max_output_tokens` + `system_prompt` + esquemas de herramientas relevantes + instrucciones `AGENTS.md`/`SKILL.md`.
2. Prioriza con pesos explícitos:
   - **P0:** Archivos/selecciones adjuntados explícitamente por el usuario (`@archivo`, archivo activo y selección en Monaco, errores recientes de terminal/tests).
   - **P1:** Vecinos inmediatos en el grafo de dependencias + resultados híbridos RRF (`FTS5` + `sqlite-vec`).
   - **P2:** Mapa estructural compacto (*Repo-Map* de firmas AST) y resumen comprimido de turnos antiguos de la conversación.
3. Expone la lista exacta de elementos incluidos, truncados y excluidos en el **Context & Privacy Inspector** de la interfaz.
