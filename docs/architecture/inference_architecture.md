# Arquitectura del Motor Universal de Inteligencia Artificial, Modelos y Hardware — KronCode

> **Documento:** Diseño del Inference Gateway, Adaptadores BYOM/BYOK/BYOE, KronCode Model Manager y Hardware Manager
> **Versión:** 1.0 (Etapa 0 — Discovery & Architecture)
> **Fecha:** 2026-12-10

---

## 1. Filosofía: BYOM · BYOK · BYOE sin Lock-in

KronCode desacopla por completo la lógica del IDE y de los agentes respecto al motor que genera los tokens:
- **Bring Your Own Model (BYOM):** Archivos `.gguf` locales descargados desde Hugging Face o importados desde cualquier carpeta del usuario.
- **Bring Your Own Key (BYOK):** Claves propias del usuario almacenadas en el llavero nativo del SO (`keyring`) para proveedores en la nube, sin intermediarios ni recargos.
- **Bring Your Own Endpoint (BYOE):** Conexión a servidores locales (`Ollama`, `LM Studio`, `vLLM`, `llama-server` externo) o gateways corporativos compatibles con OpenAI.

> [!IMPORTANT]
> **Regla de Oro de Privacidad:** Jamás existirá *fallback* automático ni silencioso desde un proveedor local hacia un proveedor remoto. Si un modelo local falla, se queda sin memoria o no está cargado, el `InferenceGateway` devuelve un error tipado local y ofrece soluciones locales (ajustar `n_ctx` / `n_gpu_layers` o cambiar de modelo explícitamente).

---

## 2. Arquitectura del `Inference Gateway` y Adaptadores

```mermaid
flowchart LR
    subgraph Consumers["Consumidores Internos (Desacoplados)"]
        Chat["Chat & Ask Mode"]
        Agent["Agentic Core\n(Plan / Agent / Autonomous)"]
        CtxEmb["Context Engine\n(Embeddings / Summaries)"]
        EditorAI["Editor Engine\n(Inline Assist)"]
    end

    subgraph GatewayLayer["apps/inference — Universal Inference Gateway"]
        Router["Task & Role Router\n(chat | coding | fast | embeddings)"]
        CapEngine["Capability Adapter\n(Native Tools vs GBNF/XML Fallback)"]
        CancelMgr["Cancellation & Budget Registry\n(request_id -> CancellationToken)"]
        CostMeter["Token, Latency & Cost Tracker\n(TTFT, tok/s, USD est.)"]
    end

    subgraph Adapters["Adaptadores Ligeros Tipados (Pydantic + httpx, Sin LiteLLM Bloat)"]
        A_LlamaSrv["LlamaServerAdapter\n(Subproceso supervisado GGUF)"]
        A_LlamaPy["LlamaCppPythonAdapter\n(In-process dev/fallback)"]
        A_OAI["OpenAICompatibleAdapter\n(Ollama, LM Studio, OpenAI, Groq,\nDeepSeek, OpenRouter, Azure, Custom)"]
        A_Anth["AnthropicMessagesAdapter\n(Claude /v1/messages)"]
        A_Gem["GeminiAdapter\n(Google Gemini API)"]
        A_Mock["DeterministicMockAdapter\n(Testing & CI)"]
    end

    Consumers --> Router
    Router --> CapEngine
    CapEngine --> CancelMgr
    CancelMgr --> CostMeter
    CostMeter --> A_LlamaSrv
    CostMeter --> A_LlamaPy
    CostMeter --> A_OAI
    CostMeter --> A_Anth
    CostMeter --> A_Gem
    CostMeter --> A_Mock
```

### 2.1 Matriz de Proveedores Soportados

| Proveedor | Categoría | Adaptador Técnico | Autenticación | Detección de Capacidades |
|---|---|---|---|---|
| **Archivos GGUF (`llama-server`)** | Local Nativo | `LlamaServerAdapter` (`127.0.0.1:<port>`) | Token efímero local | Lectura directa de cabecera binaria GGUF + `/props` |
| **`llama-cpp-python`** | Local Embebido | `LlamaCppPythonAdapter` | N/A (en memoria) | Lectura directa de cabecera GGUF + metadatos `Llama` |
| **Ollama** | Local Servidor | `OpenAICompatibleAdapter` + `/api/tags` & `/api/show` | Opcional | Consulta dinámica a `/api/show` (template, tools, vision, ctx) |
| **LM Studio** | Local Servidor | `OpenAICompatibleAdapter` (`:1234/v1`) | Opcional | `/v1/models` + perfil configurable por modelo |
| **Local OpenAI-Compatible** | Local / LAN | `OpenAICompatibleAdapter` (`vLLM`, `LocalAI`, etc.) | Opcional (`keyring`) | `/v1/models` + prueba de capacidades (*capability probe*) |
| **OpenAI** | Remoto Cloud | `OpenAICompatibleAdapter` | API Key (`keyring`) | Catálogo verificado de familias (`gpt-4.1`, `o3`, `o4-mini`, etc.) + override |
| **Anthropic** | Remoto Cloud | `AnthropicMessagesAdapter` | `x-api-key` (`keyring`) | Soporte nativo `tool_use`, `thinking`, `vision`, `cache_control` |
| **Google Gemini** | Remoto Cloud | `GeminiAdapter` | API Key (`keyring`) | `/v1beta/models` (devuelve `inputTokenLimit`, `supportedGenerationMethods`) |
| **Groq / DeepSeek / OpenRouter** | Remoto Cloud | `OpenAICompatibleAdapter` | Bearer (`keyring`) | `/v1/models` (OpenRouter expone `context_length`, `pricing` y `supported_parameters`) |
| **Azure OpenAI** | Remoto Enterprise | `OpenAICompatibleAdapter` (`api-version` + `api-key`) | `api-key` (`keyring`) | Perfil por deployment configurado |
| **Custom Endpoint** | BYOE Universal | `OpenAICompatibleAdapter` | Configurable (`keyring`) | Declarativo por usuario + botón *"Probar capacidades"* |

---

## 3. Contratos Unificados de Inferencia (`apps/inference/contracts.py`)

Los contratos, los errores (`exceptions.py`) y la cancelación (`cancellation.py`) están implementados desde `KC-03-T01`. Los adaptadores de la sección 2 están implementados en `backends/` sobre `http.py`. Las estrategias de *tool calling* (`tool_adapter.py`) y el enrutador por tarea (`gateway.py`) están implementados desde `KC-03-T05`, y el chat los usa desde `KC-03-T06`. Sin asignación, una tarea usa el modelo local de `.env`. Cubren los **13 requisitos de contrato**:

1. **Chat Completion & Multimodal (`ChatRequest`, `ChatTurn`, `ContentPart`):** Soporta roles `system`, `user`, `assistant`, `tool`; contenido textual o lista multimodal (`TextPart`, `ImagePart` base64/local validada solo si `capabilities.supports_vision == True`).
2. **Streaming Tipado (`StreamEvent`):** El generador emite eventos discriminados:
   - `TextDelta(delta: str)`
   - `ReasoningDelta(delta: str)` (para bloques `<think>` de modelos tipo DeepSeek-R1/QwQ o thinking nativo)
   - `ToolCallEvent(call: ToolCall)`, con la llamada completa
   - `UsageMetrics(prompt_tokens, completion_tokens, ttft_ms, tokens_per_second, estimated_cost_usd, rate_limit)`
   - `StreamEnd(finish_reason: Literal['stop', 'length', 'tool_calls', 'cancelled', 'error'])`
   - `StreamError(code, message, retryable, retry_after_seconds)`
3. **Tool Calling Adaptativo (`ToolDefinition`, `ToolCallingStrategy`):**
   - **Nivel A (`NATIVE_TOOLS`):** Modelos remotos u Ollama/`llama-server` con plantilla de tools verificada usan el campo `tools` nativo del protocolo.
   - **Nivel B (`GRAMMAR_CONSTRAINED`):** Modelos GGUF en `llama-server`/`llama-cpp-python` cuya plantilla Jinja no soporta `tools` nativos reciben un esquema compacto y restricción `json_schema` / gramática GBNF opcional cuando se fuerza acción estructurada.
   - **Nivel C (`STRUCTURED_XML_JSON_FALLBACK`):** Extractor tolerante multi-formato (bloques ```` ```json ```` o etiquetas `<tool_call>{...}</tool_call>`) con bucle de autorreparación de argumentos Pydantic (máx. 2 reintentos de formato) para modelos locales pequeños (3B–8B).
4. **Structured Output (`ResponseSchema`):** Permite solicitar salida validada contra un modelo `pydantic.BaseModel` (usado en `Plan Mode` para planes estructurados).
5. **Embeddings (`EmbeddingRequest`, `EmbeddingResult`):** Lotes de texto hacia vectores `list[float]` normalizados con dimensión declarada para `sqlite-vec`.
6. **Conteo de Tokens & Context Window (`count_tokens`, `ContextWindowSpec`):** Tokenizador exacto vía `/tokenize` en `llama-server` / `llama_cpp`, conteo nativo API cuando exista, o estimador BPE calibrado offline (`tiktoken` o heurística conservadora por byte/carácter sin requerir descargas en runtime), respetando siempre `effective_context_window` (menor o igual al `n_ctx` realmente cargado en RAM/VRAM).
7. **Cancelación Cooperativa (`CancellationToken`):** Cada petición recibe un `request_id` registrado en `CancellationRegistry`. Al invocar `cancel(request_id)`, se aborta el `httpx.AsyncClient` stream (deteniendo de inmediato la generación en `llama-server` o en la API remota) o se activa el *abort callback* en `llama-cpp-python`.
8. **Health Checks, Gestión de Errores, Rate Limits y Costos:**
   - Excepciones normalizadas: `ModelNotLoadedError`, `OutOfMemoryInferenceError`, `AuthenticationProviderError`, `RateLimitProviderError(retry_after_seconds)`, `ContextOverflowError`, `ProviderUnreachableError`.
   - Backoff exponencial con *jitter* respetando cabecera `Retry-After` únicamente en errores `429`/`503` transitorios.

---

## 4. Diseño de `KronCode Model Manager` (`apps/models_registry`)

### 4.1 Capacidades y Almacenamiento
- **Ubicación segura:** Todos los modelos descargados se almacenan en `platformdirs.user_data_dir("KronCode") / "models" / <publisher> / <repo>/`, **jamás dentro de la carpeta del repositorio Git ni del directorio de instalación**.
- **Catálogo (`manager.py`, `KC-04-T05`):** `scan` registra los GGUF de esa carpeta y `link` enlaza un archivo o una carpeta externa, como la de LM Studio, sin copiar nada. Un modelo dividido ocupa una sola ficha, que indica si le faltan partes. Se recorren cinco niveles de subcarpetas, sin seguir enlaces.
- **Eliminación:** un modelo externo sólo se desenlaza. Borrar sus archivos exige pedirlo y escribir el nombre del archivo. No se borra un modelo que esté respondiendo o asignado a una tarea de cualquier cuenta, ni se siguen enlaces simbólicos.
- **Parser nativo de cabeceras binarias GGUF (`gguf_inspector.py`):** Implementado en `KC-04-T01`; los motores locales lo usan antes de cargar. Lector en Python puro (`struct`) que recorre la cabecera con una ventana de 1 MB y un límite de 16 MB, sin cargar tensores. Con un vocabulario de 151.936 tokens tarda entre 25 y 50 ms según la carga del equipo (límite: 100 ms):
  - Verifica *magic bytes* `GGUF` y versión (v2/v3).
  - Extrae `general.architecture`, `general.name`, `general.license`, `<arch>.context_length`, `<arch>.embedding_length`, `<arch>.block_count`, tipo de cuantización, `tokenizer.chat_template` y metadatos de *splits* (`split.no`, `split.count`) para modelos divididos en múltiples partes (`*-00001-of-00003.gguf`).
  - **Inspección de seguridad pre-carga:** Escanea `tokenizer.chat_template` en busca de patrones sospechosos de SSTI Jinja (`__subclasses__`, `__builtins__`, `popen`, `import`), también escritos con escapes o en trozos. Es un filtro estático: no sustituye al entorno aislado de Jinja del motor.

### 4.2 Exploración, Descarga e Integridad
- **Buscador Hugging Face (`hf_client.py`, `KC-04-T05`):** Consulta la API REST de Hugging Face (`https://huggingface.co/api/models?filter=gguf&search=...`), soporta token opcional de usuario (guardado en `keyring`) para modelos *gated* o privados (ej. repositorios con aceptación de licencia Llama/Gemma), agrupa los archivos `.gguf` por cuantización (`Q4_K_M`, `Q5_K_M`, `Q6_K`, `Q8_0`, `IQ4_XS`), tamaño exacto, licencia y **semáforo de compatibilidad con el hardware real del equipo** (*Cabe en la gráfica*, *Gráfica y procesador*, *Sólo procesador*, *Memoria justa*, *Supera la memoria libre*). Antes de descargar, esa valoración es aproximada: sólo se conocen el tamaño y el contexto. La descarga queda fijada a una revisión del repositorio y omite las partes que ya se verificaron.
- **Gestor de descargas resiliente (`Download Manager`):** implementado en `apps/runtime/downloader.py` (`KC-04-T02`). El SHA-256 se obtiene de Hugging Face; un archivo sin hash publicado no se ofrece. La clave del repositorio se lee del llavero y no se envía al servidor al que redirige.
  - Verifica espacio libre en disco (`shutil.disk_usage`) antes de iniciar (exigiendo margen de seguridad de +500 MB).
  - Descarga a archivo temporal `.gguf.part` con peticiones HTTP `Range: bytes=<offset>-`, permitiendo **pausar, reanudar** (incluso tras cerrar y volver a abrir KronCode) y **cancelar** limpiando el temporal.
  - Calcula `SHA-256` incremental durante la escritura en disco y lo compara contra el hash LFS oficial publicado por Hugging Face (`x-linked-etag` / `oid sha256`) antes de renombrar a `.gguf`. También inspecciona la cabecera y no activa un modelo con una plantilla peligrosa.
- **Hot-Swap y Roles de Modelos:**
  - Cambio de modelo activo en caliente (ordena `unload` limpio del proceso `llama-server` anterior y levanta el nuevo sin reiniciar KronCode).
  - Los ajustes manuales de contexto y capas en la gráfica se guardan por modelo y se aplican en la siguiente petición.
  - Asignación independiente por tarea: **Modelo Principal (Chat/Plan)**, **Modelo Agente de Código**, **Modelo Rápido (Resúmenes/Edición corta)** y **Modelo de Embeddings**.
  - **Micro-Benchmark Local integrado:** `benchmark.py` envía siempre la misma petición (`seed=42`, temperatura 0, hasta 128 tokens), después de una respuesta previa que no se cuenta. Guarda en la ficha el tiempo hasta el primer token, los tokens por segundo y la configuración usada. No mide el tiempo de carga ni el pico de memoria.
- **Comprobación de proveedores:** `check_provider` pide la lista de modelos, sin enviar contenido. En OpenRouter consulta además la clave, porque su lista es pública. Azure no ofrece una comprobación sin costo y se informa como no comprobado.

### 4.3 Pantallas (`/models/`, `KC-04-T06`)
| Página | Contenido |
|---|---|
| **Mis modelos** (`/models/`) | Modelos de la carpeta y enlazados, con semáforo, carga y liberación. Memoria del equipo y de cada gráfica, en vivo |
| **Ficha** (`/models/<id>/`) | Datos del GGUF, contexto y capas manuales, medición y borrado |
| **Explorar** (`/models/explore/`) | Buscador, versiones por cuantización y descargas en vivo. No se conecta hasta que la persona busca. Sin conexión ofrece añadir archivos locales |
| **Tareas** (`/models/tasks/`) | Modelo del catálogo o de un proveedor para cada tarea, con precios opcionales |
| **Proveedores** (`/models/providers/`) | Alta, edición, comprobación y borrado. Distingue Local y Remoto |

- Todas las acciones son formularios POST con CSRF y funcionan sin JavaScript. Cada cuenta sólo ve lo suyo y los modelos de la carpeta común; si el motor tiene cargado un modelo de otra cuenta, no se muestra su nombre.
- Una clave guardada nunca vuelve a la página: sólo se muestra enmascarada. Si cambian el proveedor o su dirección, hay que escribirla de nuevo, para que no llegue a otro servidor.

---

## 5. Diseño de `Hardware Manager` (`apps/core/hardware.py`)

### 5.1 Detección multiplataforma, sin PyTorch (implementada en `KC-04-T03`)
`HardwareManager.profile()` devuelve un `HardwareProfile` con el sistema, el procesador, la RAM, el disco y las gráficas. La sesión autenticada lo consulta en `/api/core/hardware/`.

- **Procesador:** nombre, arquitectura, núcleos físicos, hilos y extensiones `AVX`, `AVX2`, `AVX512` o `NEON`. Los datos salen del registro y `kernel32` en Windows, de `/proc/cpuinfo` en Linux y de `sysctl` en macOS.
- **RAM y disco:** se leen en cada consulta. El espacio libre es el de la unidad donde se guardan los modelos.
- **Gráficas:** cada herramienta se ejecuta en un proceso aparte, con `shell=False` y un límite de 2 s.

| Acelerador | Sistemas | Consulta |
|---|---|---|
| CUDA | Windows, Linux | `nvidia-smi` |
| ROCm | Linux, si existe `/dev/kfd` | `rocm-smi` o, si falta, `amd-smi` |
| Metal | macOS con Apple Silicon | `system_profiler` |
| Vulkan 1.2 o posterior | Windows, Linux | `vulkaninfo` |

- **Disponible significa comprobado:** un acelerador figura sólo si su herramienta respondió y encontró una gráfica. `probes` indica el motivo de los que faltan. Esto confirma el controlador; que el motor de inferencia sepa usarlo se comprueba al cargar un modelo.
- **Una tarjeta, una entrada:** la que responde por CUDA y por Vulkan se reconoce por su posición PCI. Se descartan los dispositivos Vulkan emulados por el procesador.
- **Memoria compartida:** una gráfica integrada nunca declara más memoria libre que la RAM disponible. En Apple Silicon el total se estima en dos tercios de la RAM, o tres cuartos desde 36 GB.
- **Duración:** las gráficas se recuerdan 10 s, o 5 minutos si una herramienta se cuelga. En el equipo de desarrollo (Iris Xe), consultar Vulkan tarda entre 0,4 y 0,7 s, por encima del objetivo de 300 ms; las consultas siguientes tardan unos 2 ms.
- **Intel SYCL:** no se detecta. Para las gráficas Intel se usa Vulkan.

Comprobado con una gráfica real sólo en Windows con Vulkan. CUDA, ROCm y Metal se prueban con salidas simuladas.

### 5.2 Ajustes según la memoria (implementados en `KC-04-T04`)

`apps/inference/optimizer.py` calcula la memoria de un modelo como pesos, caché KV y 512 MB de trabajo del motor. La caché se obtiene de la cabecera GGUF: `capas × grupos × valores por cabeza`, para claves y para valores. Si falta un dato, se supone el caso que más ocupa.

Se usa como máximo el 88 % de la memoria libre de la gráfica y el 75 % de la RAM disponible. `plan_load` prueba las opciones en este orden y elige la primera que cabe:

| Resultado | Reparto | Contexto máximo |
|---|---|---|
| `optimal` | Todas las capas en la gráfica | 32.768 |
| `hybrid` | Las capas que caben en la gráfica; el resto, en el procesador | 8.192 |
| `cpu` | Sólo el procesador | 8.192, o 4.096 con 8 GB de RAM o menos |
| `risk` | No cabe con margen | 4.096 |

- **Contexto:** 32.768, 16.384, 8.192 o 4.096 tokens, sin superar el de entrenamiento. Si ni el menor cabe, las claves de la caché se comprimen a `q8_0`.
- **Procesador:** un hilo menos que los núcleos físicos. `n_batch` es 512, o 256 con 8 GB de RAM o menos. `mmap` queda activo, que es el valor del motor.
- **Gráfica:** se usa sólo si el motor la admite. `llama-server` lo informa con `--list-devices`. La integrada con Vulkan se reserva para quien la pida, porque no suele superar al procesador.
- **Bloqueo:** si el modelo supera la memoria libre, no se carga y el error indica cuánta necesita. Si cabe sin margen, se carga con un aviso.
- **Vuelta al procesador:** si falla la carga en la gráfica, se calcula de nuevo la memoria y se repite con `n_gpu_layers=0`. El chat muestra un aviso y `llama-server.log` conserva los dos intentos. Cancelar no provoca el segundo intento.
- **Ajuste manual:** `load()` admite `n_ctx` y `n_gpu_layers`. No anulan el bloqueo. Todavía no hay pantalla para cambiarlos.

Con `llama-cpp-python`, un fallo de la gráfica que cierre el proceso también cierra KronCode y no hay segundo intento. `llama-server` es un proceso aparte y sí lo permite.

Comprobado con un `llama-server` simulado. Falta probar una carga real con cada acelerador.
