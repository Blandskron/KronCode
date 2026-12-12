# Visión del Producto — KronCode

> **Eslogan:** *Your Code. Your Models. Your Agents.*
> **Evolución desde:** Blandskron AI v1.0.0 (Ciclo 12)
> **Estado documental:** Visión y objetivos de producto. La [arquitectura actual](../architecture/current_architecture.md) registra las capacidades disponibles.
> **Fecha de actualización:** 2026-12-10

---

## 1. Declaración de Visión

**KronCode** se desarrolla como un entorno de desarrollo de software agéntico (*Agentic IDE*), *local-first* y multiplataforma, construido sobre un núcleo modular en **Python y Django**.

KronCode evoluciona la base funcional de **Blandskron AI** para dejar atrás el paradigma de simple interfaz de chat con generación de fragmentos de código y convertirse en una estación de ingeniería de software completa. Permite a desarrolladores individuales y equipos comprender repositorios complejos, editar código en un editor integrado con pestañas y diffs, operar una terminal interactiva real, gestionar modelos locales GGUF o proveedores remotos bajo control explícito, y coordinar agentes autónomos supervisados que planifican, modifican, prueban y auditan software sin ceder la soberanía de los datos.

---

## 2. Propuesta de Valor y Diferenciador Estratégico

El diseño de KronCode prioriza que el usuario controle la ejecución, los modelos y los datos.

1. **Soberanía de Modelos (*Bring Your Own Model / Key / Endpoint*):** Ejecución nativa de modelos locales GGUF optimizados según el hardware del equipo (`llama.cpp` / `llama-server`), conexión fluida con motores locales existentes (`Ollama`, `LM Studio`), o conexión explícita y auditada con APIs remotas (`OpenAI`, `Anthropic`, `Google Gemini`, `Groq`, `DeepSeek`, `OpenRouter`, `Azure OpenAI`). Jamás existe *fallback* silencioso desde un modelo local hacia la nube.
2. **Soberanía de Agentes y Gobernanza:** El desarrollador controla el modo de operación (`Ask`, `Plan`, `Agent`, `Autonomous`), los presupuestos de tokens/iteraciones/costo, las políticas de herramientas y los puntos de restauración (*checkpoints*) verificados por código, nunca dependientes únicamente de instrucciones en el *prompt*.
3. **Soberanía Arquitectónica (Python + Django Desktop Monolith):** Un monolito modular comprensible por humanos y agentes (*agents-first & human-friendly*), empaquetado como aplicación de escritorio nativa (`pywebview` + `Uvicorn` ASGI + `SQLite` + `PyInstaller`) sin exigir al usuario final instalar Python, Node.js, Docker ni Redis.
4. **Funcionamiento 100 % Offline:** Una vez instalado KronCode y descargado o importado un modelo GGUF local, el editor, la terminal, el indexador de contexto, el motor agéntico, los iconos y las bibliotecas frontend funcionan sin acceso a Internet.

---

## 3. Principios Rectores Innegociables

| Principio | Definición operativa en KronCode |
|---|---|
| **Django-First & Modular Monolith** | Django gestiona ORM (`SQLite` con modo WAL), autenticación local, sesiones, plantillas HTML, API interna HTTP/SSE/WebSocket y catálogo de dominio dentro de `apps/`. Cero microservicios distribuidos. |
| **Local-First & Offline-Capable** | Base de datos, índices semánticos, historial, checkpoints y pesos GGUF residen en directorios estándar del usuario (`platformdirs`), separados de los binarios de instalación y fuera de Git. Todo recurso UI está vendorizado localmente. |
| **Privacy-First** | Telemetría desactivada por defecto (`0` conexiones salientes no solicitadas). Exclusión automática de `.env`, llaves privadas y secretos antes de construir el contexto del modelo. Credenciales almacenadas en el llavero del SO (`keyring`). |
| **Secure-by-Design** | Servidor local atado exclusivamente a `127.0.0.1`, validación estricta de `Host`/`Origin`/CSRF, prohibición total de `shell=True` en herramientas de agente, resolución canónica contra *symlinks*/*junctions* y sanitización XSS obligatoria. |
| **Agents-First & Human-Friendly** | Repositorio autoexplicativo gobernado por `AGENTS.md`, ADRs numerados, catálogo estructurado (`docs/generated/asset-catalog.json`) y compatibilidad nativa con `AGENTS.md`, `CLAUDE.md`, `GEMINI.md` y `SKILL.md`. |
| **Sistema de Diseño BLANDSKRON** | Evolución directa de los tokens CSS (`static/kds/`), modos `light` / `dark` / `system` sin parpadeo, iconografía SVG local y accesibilidad WCAG AA introducidos en el Ciclo 12. |

---

## 4. Perfiles de Usuario Objetivo (Personas)

1. **Desarrollador Privacidad-Estrica / Corporativo (*Air-Gapped & NDA Dev*):** Trabaja sobre propiedad intelectual crítica donde enviar código a terceros infringe contratos o normativas. Requiere un entorno instalable offline con modelos GGUF locales auditables.
2. **Ingeniero Full-Stack Políglota (*Pragmatic Builder*):** Alterna modelos locales rápidos para autocompletado/exploración con modelos remotos de frontera (vía BYOK) para refactorizaciones arquitectónicas complejas, manteniendo control exacto del contexto enviado y del gasto en dólares/tokens.
3. **Creador del Ecosistema Python / AI Engineer:** Prefiere extender, auditar y personalizar su propio entorno agéntico en Python y Django antes que mantener forks complejos de VS Code/Electron en TypeScript.
4. **Entusiasta de Modelos Abiertos:** Prueba con frecuencia modelos GGUF descargados de Hugging Face. Necesita cargarlos, conversar con ellos y usarlos como agentes sin configurar herramientas por terminal ni depender de LM Studio u Ollama.
5. **Agente Autónomo Colaborador (*System Persona*):** Consume la estructura documental, el grafo de símbolos y las herramientas tipadas de KronCode para ejecutar ciclos completos (`COMPRENDER → EXPLORAR → PLANIFICAR → EJECUTAR → VALIDAR → CORREGIR → PRESENTAR`) con trazabilidad total.

### Casos de uso principales

**Chat**
- **CU-Chat-01 — Conversación general:** El usuario resuelve dudas de programación o tareas de texto con un modelo local y respuesta en streaming.
- **CU-Chat-02 — Consulta de documentos adjuntos:** El usuario adjunta un PDF, texto o código y pregunta sobre él. La respuesta se limita a la información del documento.
- **CU-Chat-03 — Gestión de historial:** El usuario mantiene varios hilos y puede buscarlos, archivarlos o eliminarlos.

**Agente de código**
- **CU-Code-01 — Análisis de repositorio:** El usuario registra una carpeta local. El agente indexa los archivos respetando `.gitignore` y responde preguntas sobre la arquitectura del proyecto.
- **CU-Code-02 — Funcionalidad asistida:** El agente investiga, propone un plan y un diff, y espera la aprobación antes de aplicar los cambios.
- **CU-Code-03 — Pruebas y autocorrección:** Tras aplicar cambios, el agente ejecuta las pruebas. Si fallan, lee el error, propone un parche y repite hasta un límite de iteraciones.
- **CU-Code-04 — Auditoría y reversión:** El usuario revisa qué comandos ejecutó el agente y qué archivos modificó, y puede deshacer una iteración completa.

---

## 5. Alcance Evolutivo: De Blandskron AI a KronCode

| Dimensión | Línea base auditada en Blandskron AI | Estado objetivo en KronCode |
|---|---|---|
| **Entrega al usuario** | Scripts `setup.ps1`/`start.ps1` que exigen Python 3.12+ y terminal abierta | Aplicación de escritorio nativa instalable (`.exe`, `.AppImage`, `.deb`, `.dmg`) con `Desktop Launcher` autónomo |
| **Interfaz principal** | Chat web, listado simple de archivos sin visor y línea de tiempo manual | IDE completo: explorador interactivo, editor **Monaco** multipestaña, visor Diff, terminal **xterm.js** (ConPTY/PTY), paneles Git, Problemas, Agentes y Modelos |
| **Inferencia** | Solo `LlamaCppBackend` síncrono atado a `.env` (`LLM_MODEL_PATH`) y `MockBackend` | **Universal Inference Gateway** (GGUF/`llama-server`, `llama-cpp-python`, Ollama, LM Studio, OpenAI, Anthropic, Gemini, Groq, DeepSeek, OpenRouter, Azure, Custom) |
| **Gestión de Modelos y Hardware** | Modelo `LocalModel` huérfano sin vistas; descarga por script PowerShell fijo | **KronCode Model Manager** (búsqueda/descarga Hugging Face pausable, verificación SHA-256, multi-shard) + **Hardware Manager** (CPU/CUDA/ROCm/Vulkan/Metal, cálculo automático de `n_gpu_layers` y `n_ctx`) |
| **Comprensión de Código** | `os.walk` lineal truncado a 50 líneas con exclusiones hardcodeadas | **Context Engine** incremental: `pathspec` (`.gitignore`), **Tree-sitter** AST, SQLite **FTS5**, `sqlite-vec` embeddings, grafo de dependencias y *file watchers* |
| **Motor Agéntico** | Bucle `run_step()` síncrono en request HTTP con parseo `json.loads` frágil | **Secure Agentic Core** asíncrono en worker: 4 modos (`Ask`, `Plan`, `Agent`, `Autonomous`), presupuestos reales, checkpoints Git/sombra, rollback atómico y multiagente opcional |
| **Extensibilidad** | Carpeta `skills/` con Markdown decorativo no leído por el orquestador | **Skills Manager** jerárquico (`AGENTS.md`, `SKILL.md`, `CLAUDE.md`, `GEMINI.md`), cliente **MCP** (Model Context Protocol) e integraciones opcionales con el ecosistema Kron (`KronForge`, `Agnara`, `KronShield`, etc.) |

---

## 6. No-Objetivos (Fronteras Explícitas)

Para proteger la estabilidad, ligereza y mantenibilidad del producto:
- KronCode **NO** será un fork de Chromium/Electron ni de VS Code; su frontend se construye con Django Templates, CSS del sistema BLANDSKRON y módulos JS locales bien delimitados (`Monaco`, `xterm.js`, `DOMPurify`, `marked`).
- KronCode **NO** impondrá cuentas en la nube de BLANDSKRON, suscripciones obligatorias ni servidores intermediarios para operar.
- KronCode **NO** empaquetará modelos GGUF pesados dentro del instalador base (manteniendo el instalador ligero y descargando o vinculando modelos bajo demanda del usuario).
- KronCode **NO** sacrificará la seguridad del host por comodidad: ninguna instrucción externa (`AGENTS.md`, `SKILL.md`, servidor MCP o respuesta de LLM) podrá elevar permisos sobre el `Permission Engine`.

---

## 7. Referencias de producto

Los [requisitos](product_requirements.md) desarrollan los objetivos funcionales y de calidad. Los casos de uso principales están en la sección 4 y la sección 8 recoge la terminología. Los riesgos de ingeniería se siguen en el [roadmap](../roadmap/ROADMAP.md#4-matriz-integral-de-riesgos-de-ingeniería-y-mitigaciones) y en el [modelo de amenazas](../security/threat_model.md).

---

## 8. Glosario

- **AI-first**: Principio de diseño donde la estructura, documentación y estado del repositorio están optimizados para ser leídos e interpretados de manera eficiente por agentes de inteligencia artificial, evitando la ambigüedad.
- **Chat**: Interfaz conversacional con streaming e historial persistente. La integración de adjuntos forma parte del roadmap.
- **Agente de código**: Experiencia de KronCode orientada al desarrollo donde un agente de IA analiza repositorios, sugiere parches y ejecuta comandos controlados en un workspace local.
- **GGUF (GPT-Generated Unified Format)**: Formato de archivo binario optimizado para almacenar modelos de lenguaje grandes (LLMs) cuantizados, utilizado ampliamente por llama.cpp para inferencia local rápida en CPU y GPU.
- **Human-friendly**: Principio que dictamina que a pesar de que el código y documentación se diseñen para IA, deben seguir siendo legibles, mantenibles y claros para los desarrolladores humanos.
- **Inference Backend (Motor de Inferencia)**: Capa abstracta responsable de cargar el modelo en memoria y procesar tokens. Su abstracción permite intercambiar el motor subyacente (ej. `llama-cpp-python` a un servidor compatible con OpenAI) sin afectar el resto del sistema.
- **Local-first**: Enfoque de arquitectura donde todos los datos, incluyendo el procesamiento de IA (inferencia), bases de datos y archivos, residen localmente en el equipo del usuario sin depender obligatoriamente de servicios en la nube.
- **Modo Asistido**: Nivel de autonomía donde el agente de código propone cambios o planes pero no modifica archivos ni ejecuta comandos sin la aprobación explícita del usuario.
- **Skill**: Instrucciones en Markdown (`SKILL.md`) que describen cómo abordar un tipo de tarea con las herramientas disponibles. Hoy las leen los agentes de desarrollo desde `.agents/skills/`; el agente de KronCode las cargará con el `SkillsManager` de la Etapa 9.
- **Workspace**: Directorio local registrado en la aplicación. Las operaciones de archivo validan sus rutas canónicas respecto de su raíz.
- **Worker de IA (AI Task Worker)**: Proceso supervisado que consume trabajos de `InferenceJob`. El chat y el agente aún usan sus propios flujos.
- **Desktop Launcher**: Paquete `desktop/` que prepara la instalación, inicia el servidor local y abre la ventana nativa.
