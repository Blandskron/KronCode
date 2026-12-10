# Requisitos del Producto (PRD) — KronCode

> **Documento:** Especificación de Requisitos Funcionales y No Funcionales
> **Versión:** 1.0 (Etapa 0 — Discovery & Architecture)
> **Fecha:** 2026-12-10
> **Trazabilidad:** Alimenta [`docs/discovery/gap_analysis.md`](../discovery/gap_analysis.md) y [`docs/roadmap/ROADMAP.md`](../roadmap/ROADMAP.md)

---

## 1. Convenciones de Priorización

- **MUST (Imprescindible — MVP / v1.0):** Requisito bloqueante para considerar KronCode un entorno de desarrollo agéntico funcional, seguro e instalable.
- **SHOULD (Alta prioridad — Beta / v1.0):** Requisito diferenciador importante para paridad competitiva y experiencia fluida.
- **COULD (Evolución — v1.1+ / Ecosistema):** Capacidad avanzada o integración opcional que no debe bloquear las primeras entregas estables.

---

## 2. Requisitos Funcionales (RF)

### 2.1 Aplicación de Escritorio y Ciclo de Vida (`RF-DESK`)

| ID | Prioridad | Requisito | Criterio de Verificación |
|---|---|---|---|
| `RF-DESK-01` | MUST | **Desktop Launcher autónomo:** Iniciar KronCode con doble clic sin requerir Python preinstalado ni comandos manuales. | Ejecución limpia en VM sin Python instalado en Windows, Linux y macOS. |
| `RF-DESK-02` | MUST | **Bootstrap de directorios y BD:** Crear directorios de usuario vía `platformdirs` (`user_data_dir`, `user_config_dir`, `user_cache_dir`, `user_log_dir`), generar `SECRET_KEY` criptográfica única por instalación y aplicar migraciones SQLite automáticamente al arrancar. | Base de datos y configuración creadas fuera del directorio de binarios; actualizaciones conservan datos. |
| `RF-DESK-03` | MUST | **Servidor local dinámico y ventana nativa:** Seleccionar un puerto libre en `127.0.0.1`, levantar `Uvicorn` sirviendo Django ASGI, verificar *health check* y abrir ventana nativa con `pywebview`. | Cero colisiones de puerto; ventana abre directamente la interfaz autenticada/onboarding local. |
| `RF-DESK-04` | MUST | **Supervisión y cierre limpio de procesos:** Administrar el ciclo de vida de los workers (inferencia, ejecución, indexación) y garantizar terminación ordenada sin procesos huérfanos al cerrar la ventana o ante fallos. | Al cerrar KronCode, `0` procesos hijos (`llama-server`, workers Python, shells PTY) quedan activos en el SO. |
| `RF-DESK-05` | SHOULD | **Gestor de actualizaciones seguras:** Comprobar nuevas versiones en GitHub Releases, verificar firma/SHA-256 y asistir en la actualización preservando base de datos, configuraciones y modelos GGUF. | Prueba de actualización `vX.Y.Z -> vX.Y.Z+1` sin pérdida de sesiones ni modelos. |

### 2.2 Motor Universal de Inferencia (`RF-INF`)

| ID | Prioridad | Requisito | Criterio de Verificación |
|---|---|---|---|
| `RF-INF-01` | MUST | **Arquitectura BYOM / BYOK / BYOE:** Soportar modelos locales y remotos bajo un contrato unificado (`InferenceGateway`) desacoplado del agente y del editor. | Cambio de proveedor activo sin modificar código del orquestador ni reiniciar la app. |
| `RF-INF-02` | MUST | **Adaptadores locales:** Soportar archivos GGUF vía `llama-server` (proceso supervisado) y `llama-cpp-python`, además de servidores locales `Ollama`, `LM Studio` y endpoints compatibles con OpenAI. | Streaming, conteo de tokens y parada limpia verificados con GGUF local y Ollama/LM Studio. |
| `RF-INF-03` | MUST | **Adaptadores remotos sin bloat:** Soportar `OpenAI`, `Anthropic`, `Google Gemini`, `Groq`, `DeepSeek`, `OpenRouter`, `Azure OpenAI` y endpoints personalizados mediante adaptadores ligeros sobre `httpx` (sin arrastrar dependencias masivas en PyInstaller). | Contrato de pruebas pasando contra mocks grabados y validación de conectividad real con API key. |
| `RF-INF-04` | MUST | **Detección dinámica de capacidades:** Registrar y detectar por modelo soporte real de `tool_calling` (nativo vs gramática/prompt estructurado), `structured_output`, `streaming`, `vision`, `reasoning`, `embeddings` y `context_window`. | Un modelo GGUF básico sin tool-calling nativo opera mediante fallback estructurado guiado sin crashear. |
| `RF-INF-05` | MUST | **Cancelación real y telemetría local de consumo:** Permitir abortar generaciones en curso en el servidor (liberando cómputo local o cerrando stream HTTP remoto), persistiendo respuesta parcial, tokens de entrada/salida, latencia (TTFT, tok/s) y costo estimado. | Al pulsar Detener, la inferencia cesa en < 500 ms en el backend y el mensaje queda con `finish_reason='cancelled'`. |
| `RF-INF-06` | MUST | **Prohibición de fallback silencioso:** Si un modelo local falla o no tiene memoria suficiente, nunca redirigir la petición a un proveedor remoto sin acción explícita del usuario. | Test automatizado de fallo de modelo local confirma `0` peticiones de red salientes. |

### 2.3 KronCode Model Manager y Hardware Manager (`RF-MOD` / `RF-HW`)

| ID | Prioridad | Requisito | Criterio de Verificación |
|---|---|---|---|
| `RF-MOD-01` | MUST | **Exploración y descarga desde Hugging Face:** Buscar repositorios GGUF, listar cuantizaciones disponibles, mostrar tamaño/licencia/espacio en disco y descargar con soporte de pausa, reanudación, cancelación y validación SHA-256. | Descarga pausada y reanudada conserva bytes parciales (`.part`) y verifica hash final antes de activar. |
| `RF-MOD-02` | MUST | **Importación y registro externo:** Importar archivos GGUF descargados manualmente, vincular directorios externos sin duplicar archivos en disco y soportar modelos divididos (*multi-shard* GGUF). | Registro exitoso de modelo externo y lectura de cabecera binaria GGUF (arquitectura, contexto, cuantización, plantilla). |
| `RF-MOD-03` | SHOULD | **Asignación de modelos por rol y benchmark local:** Permitir asignar distintos modelos a roles (`Chat`, `Coding Agent`, `Fast/Autocomplete`, `Embeddings`) y ejecutar un micro-benchmark local (TTFT y tokens/s). | Configuración por rol persistida y métricas reales almacenadas en ficha del modelo. |
| `RF-HW-01` | MUST | **Detección real de hardware:** Identificar SO, arquitectura (`x86_64`, `arm64`), hilos físicos/lógicos de CPU, instrucciones SIMD, RAM total/disponible, GPU(s), VRAM libre/total, memoria unificada (Apple Silicon) y disco libre. | Reporte JSON/UI exacto validado contra herramientas del sistema en cada plataforma soportada. |
| `RF-HW-02` | MUST | **Autoconfiguración y prevención de OOM:** Calcular automáticamente `n_ctx`, `n_threads`, `n_gpu_layers`, `n_batch`, `mmap` y tipo de caché KV según memoria real; advertir riesgo de OOM antes de cargar y proveer fallback automático a CPU si falla el backend GPU. | Intento de cargar modelo de 16 GB en equipo con 8 GB libres bloquea carga insegura o ajusta offloading con alerta clara. |

### 2.4 Entorno de Desarrollo Integrado — IDE (`RF-IDE`)

| ID | Prioridad | Requisito | Criterio de Verificación |
|---|---|---|---|
| `RF-IDE-01` | MUST | **Layout IDE redimensionable:** Interfaz construida con Django Templates + JS modular y tokens BLANDSKRON, con paneles redimensionables/colapsables (Barra de actividad, Explorador/Git/Búsqueda, Editor multipestaña, Panel inferior de Terminal/Problemas/Ejecución, Panel lateral de Agente/Chat). | Persistencia de disposición de paneles, soporte completo de temas claro/oscuro/sistema y atajos de teclado. |
| `RF-IDE-02` | MUST | **Editor Monaco offline:** Integrar Monaco Editor servido localmente (`static/vendor/monaco/`) con pestañas múltiples, indicador de cambios sin guardar, resaltado de sintaxis, búsqueda/reemplazo, ir a línea, minimapa opcional y editor de diferencias (*Diff Editor* lado a lado e inline). | Apertura, edición y guardado de archivos funciona sin conexión a Internet. |
| `RF-IDE-03` | MUST | **Terminal interactiva real:** Integrar `xterm.js` conectado por WebSocket ASGI a pseudo-terminales nativas (`pywinpty`/ConPTY en Windows, `ptyprocess`/POSIX PTY en Linux/macOS) con redimensionamiento, múltiples sesiones y directorio inicial en el workspace activo. | Ejecución interactiva de shells (`powershell`, `bash`, `zsh`), colores ANSI y `Ctrl+C` operativos. |
| `RF-IDE-04` | SHOULD | **Inteligencia de código progresiva (LSP / Diagnósticos):** Puente WebSocket/STDIO hacia servidores LSP instalados en el entorno del proyecto (ej. `pyright`/`pylsp`, `tsserver`) para Poblar el Panel de Problemas, autocompletado e *ir a definición*. | Diagnósticos reales mostrados en editor y en Panel de Problemas cuando existe servidor LSP disponible. |

### 2.5 Workspace y Comprensión de Repositorios (`RF-CTX`)

| ID | Prioridad | Requisito | Criterio de Verificación |
|---|---|---|---|
| `RF-CTX-01` | MUST | **Gestión avanzada de Workspaces:** Abrir carpetas locales mediante selector nativo de `pywebview`, crear proyectos nuevos, clonar repositorios Git y alternar entre múltiples workspaces recientes. | Validación de permisos, prevención de rutas prohibidas del sistema y cambio rápido de workspace. |
| `RF-CTX-02` | MUST | **Filtrado respetuoso y seguro:** Respetar `.gitignore`, `.kronignore` y una lista obligatoria de exclusión de secretos (`.env*`, `*.pem`, `id_rsa*`, credenciales) tanto en búsqueda como en indexación automática. | Ningún archivo ignorado o sensible ingresa automáticamente al índice ni al prompt del modelo. |
| `RF-CTX-03` | MUST | **Context Engine híbrido e incremental:** Combinar búsqueda textual rápida (`ripgrep` si está presente o motor Python optimizado + SQLite `FTS5`), extracción sintáctica de símbolos/clases/funciones con `tree-sitter`, grafo de importaciones e indexación incremental por hash SHA-256 + *file watcher* (`watchdog`). | Modificar 1 archivo en un repositorio de 2.000 archivos reindexa únicamente el archivo cambiado en < 1 s. |
| `RF-CTX-04` | SHOULD | **Búsqueda semántica local (RAG de código):** Indexar chunks sintácticos en `sqlite-vec` utilizando un modelo de embeddings local o configurado por el usuario, fusionando ranking léxico (BM25/FTS5) y vectorial (RRF) dentro de un presupuesto estricto de tokens. | El selector de contexto ensambla fragmentos relevantes sin exceder el presupuesto asignado de `n_ctx`. |

### 2.6 Motor Agéntico, Modos, Multiagente, Git, Skills y MCP (`RF-AGT` / `RF-GIT` / `RF-EXT`)

| ID | Prioridad | Requisito | Criterio de Verificación |
|---|---|---|---|
| `RF-AGT-01` | MUST | **Ciclo agéntico completo asíncrono:** Ejecutar fuera del hilo HTTP el ciclo `COMPRENDER → EXPLORAR → PLANIFICAR → EJECUTAR → VALIDAR → CORREGIR → PRESENTAR` con streaming de eventos en tiempo real hacia la UI. | Sesiones reanudables tras reinicio de la aplicación; interfaz nunca se congela durante ejecución. |
| `RF-AGT-02` | MUST | **Cuatro modos con enforcement técnico:** Implementar `Ask Mode` (solo lectura, sin mutaciones), `Plan Mode` (lectura + artefacto de plan estructurado, cero mutaciones en workspace), `Agent Mode` (mutaciones y comandos gobernados por políticas y aprobaciones) y `Autonomous Mode` (ejecución acotada por sandbox/aislamiento verificable y presupuestos preaprobados). | Intento de invocar herramienta de escritura en `Ask` o `Plan` es bloqueado por `PermissionEngine` con código de denegación auditado. |
| `RF-AGT-03` | MUST | **Checkpoints y Rollback seguro:** Crear un punto de control atómico antes de cada paso mutante del agente sin destruir cambios previos no confirmados (*unstaged*) del desarrollador humano, permitiendo revertir un paso o toda la sesión. | Revertir una sesión agéntica restaura exactamente los archivos tocados por el agente conservando ediciones previas del usuario. |
| `RF-AGT-04` | MUST | **Presupuestos y controles duros:** Limitar iteraciones máximas, tokens acumulados, costo económico máximo (en APIs remotas), timeout por herramienta y detección de bucles repetitivos. | Al alcanzar cualquier umbral, la sesión pausa en estado `budget_exceeded` solicitando decisión humana. |
| `RF-GIT-01` | MUST | **Panel y gestor Git seguro:** Visualizar estado (`staged`, `unstaged`, `untracked`), ramas, historial de commits, diffs por archivo, staging selectivo, creación de ramas/commits autorizados y revisión dedicada de cambios del agente, ejecutando Git CLI con `shell=False`. | Cero pérdida de trabajo local; soporte opcional de convenciones GitFlow/BLANDSKRON sin imponerlas a repos externos. |
| `RF-EXT-01` | SHOULD | **Sistema unificado de Skills e Instrucciones:** Descubrir, priorizar y gestionar en UI instrucciones `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `SKILL.md` (globales, de proyecto y por subdirectorio), asegurando que jamás invaliden políticas de seguridad. | Inspector de contexto muestra exactamente qué reglas e instrucciones están activas en cada turno. |
| `RF-EXT-02` | SHOULD | **Integración MCP (Model Context Protocol):** Operar como cliente MCP (transportes `stdio` local supervisado y `SSE`/`Streamable HTTP`) con permisos por herramienta MCP y aislamiento de variables de entorno; preparar contrato para exponer KronCode como servidor MCP opcional. | Conexión a servidor MCP local, descubrimiento de tools y solicitud de aprobación humana antes de invocarlas. |
| `RF-EXT-03` | COULD | **Sistema Multiagente y Ecosistema Kron:** Soportar delegación coordinada entre roles especializados (`Orchestrator`, `Architect`, `Planner`, `Developer`, `Reviewer`, `Security`, `QA`, `DevOps`, `UX/UI`, `Documentation`) con asignación de modelos distintos por rol —degradando limpiamente a 1 modelo/1 agente en hardware modesto— y adaptadores opcionales para `KronForge` y `Agnara`. | Ejecución completa de flujo multiagente con 1 solo modelo GGUF local y con modelos mixtos. |

---

## 3. Requisitos No Funcionales (RNF)

| Categoría | ID | Especificación Medible |
|---|---|---|
| **Seguridad** | `RNF-SEC-01` | Prohibición absoluta de `subprocess` con `shell=True` en herramientas y servicios; validación canónica `Path.resolve()` contra escape por symlinks/junctions; sanitización DOMPurify en todo HTML derivado de Markdown/LLM; CSP estricta sin CDN externos; secretos en `keyring`. |
| **Privacidad** | `RNF-PRI-01` | Inspector de contexto transparente antes y después de cada llamada a inferencia; indicador visual permanente de modo `LOCAL` vs `REMOTO (Proveedor)`; telemetría `OFF` por defecto. |
| **Rendimiento** | `RNF-PERF-01` | Arranque frío de la ventana desktop < 3.5 s en SSD moderno (sin contar carga de modelo GGUF pesado); apertura de archivos < 100 ms en editor; UI a 60 fps durante streaming de tokens e indexación en segundo plano. |
| **Huella y Empaquetado** | `RNF-PKG-01` | Instalador base de KronCode (sin modelos GGUF incluidos) < 180 MB comprimido; separación estricta entre binarios de solo lectura y datos de usuario en `platformdirs`. |
| **Confiabilidad** | `RNF-REL-01` | SQLite configurado con `PRAGMA journal_mode=WAL`, `synchronous=NORMAL` y `busy_timeout=5000` para soportar lecturas/escrituras concurrentes entre servidor ASGI y workers locales sin errores `database is locked`. |
| **Accesibilidad e i18n** | `RNF-UX-01` | Navegación completa por teclado, roles ARIA verificados, contraste mínimo WCAG 2.1 AA en temas claro y oscuro, respeto a `prefers-reduced-motion` y localización coherente (`es` predeterminado con arquitectura `gettext` lista para `en`). |
| **Mantenibilidad** | `RNF-MNT-01` | Cobertura de pruebas automatizadas >= 85 % en módulos críticos (`PermissionEngine`, `WorkspaceService`, `ToolRegistry`, `InferenceGateway`, `CheckpointManager`) y 100 % de sincronización con `docs/generated/asset-catalog.json`. |
