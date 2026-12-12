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
- **Ubicación segura:** Todos los modelos descargados se almacenan en `platformdirs.user_data_dir("KronCode") / "models" / <publisher> / <repo>/` (o en carpetas personalizadas por el usuario), **jamás dentro de la carpeta del repositorio Git ni del directorio de instalación**.
- **Parser nativo de cabeceras binarias GGUF (`gguf_inspector.py`):** Implementado en `KC-04-T01`; falta que los motores lo usen antes de cargar. Lector en Python puro (`struct`) que recorre la cabecera con una ventana de 1 MB y un límite de 16 MB, sin cargar tensores. Con un vocabulario de 151.936 tokens tarda entre 25 y 50 ms según la carga del equipo (límite: 100 ms):
  - Verifica *magic bytes* `GGUF` y versión (v2/v3).
  - Extrae `general.architecture`, `general.name`, `general.license`, `<arch>.context_length`, `<arch>.embedding_length`, `<arch>.block_count`, tipo de cuantización, `tokenizer.chat_template` y metadatos de *splits* (`split.no`, `split.count`) para modelos divididos en múltiples partes (`*-00001-of-00003.gguf`).
  - **Inspección de seguridad pre-carga:** Escanea `tokenizer.chat_template` en busca de patrones sospechosos de SSTI Jinja (`__subclasses__`, `__builtins__`, `popen`, `import`), también escritos con escapes o en trozos. Es un filtro estático: no sustituye al entorno aislado de Jinja del motor.

### 4.2 Exploración, Descarga e Integridad
- **Buscador Hugging Face integrado:** Consulta la API REST de Hugging Face (`https://huggingface.co/api/models?filter=gguf&search=...`), soporta token opcional de usuario (guardado en `keyring`) para modelos *gated* o privados (ej. repositorios con aceptación de licencia Llama/Gemma), muestra árbol de archivos `.gguf`, cuantizaciones (`Q4_K_M`, `Q5_K_M`, `Q6_K`, `Q8_0`, `IQ4_XS`), tamaño exacto, licencia y **semáforo de compatibilidad con el hardware real del equipo** (*"Óptimo en tu GPU"*, *"Híbrido GPU+RAM"*, *"Excede tu memoria disponible"*).
- **Gestor de descargas resiliente (`Download Manager`):** implementado en `apps/runtime/downloader.py` (`KC-04-T02`). Quien inicia la descarga aporta el SHA-256; obtenerlo de Hugging Face corresponde a `KC-04-T05`. La clave del repositorio se lee del llavero y no se envía al servidor al que redirige.
  - Verifica espacio libre en disco (`shutil.disk_usage`) antes de iniciar (exigiendo margen de seguridad de +500 MB).
  - Descarga a archivo temporal `.gguf.part` con peticiones HTTP `Range: bytes=<offset>-`, permitiendo **pausar, reanudar** (incluso tras cerrar y volver a abrir KronCode) y **cancelar** limpiando el temporal.
  - Calcula `SHA-256` incremental durante la escritura en disco y lo compara contra el hash LFS oficial publicado por Hugging Face (`x-linked-etag` / `oid sha256`) antes de renombrar a `.gguf`. También inspecciona la cabecera y no activa un modelo con una plantilla peligrosa.
- **Hot-Swap y Roles de Modelos:**
  - Cambio de modelo activo en caliente (ordena `unload` limpio del proceso `llama-server` anterior y levanta el nuevo sin reiniciar KronCode).
  - Asignación independiente por tarea: **Modelo Principal (Chat/Plan)**, **Modelo Agente de Código**, **Modelo Rápido (Resúmenes/Edición corta)** y **Modelo de Embeddings**.
  - **Micro-Benchmark Local integrado:** Ejecuta una prueba reproducible controlada (prompt de código fijo de 256 tokens + generación de 128 tokens con `seed=42`) midiendo tiempo de carga, `TTFT (ms)`, `Prompt Processing (tok/s)`, `Token Generation (tok/s)` y pico de RAM/VRAM.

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

### 5.2 Algoritmo de Autoconfiguración Anti-OOM y Fallback a CPU

Antes de cargar cualquier GGUF, el `HardwareManager` estima la huella real de memoria:

$$\text{Memoria Requerida} \approx \text{Tamaño}_{\text{GGUF}} + \text{Memoria}_{\text{KV Cache}}(n_{\text{ctx}}, n_{\text{layers}}, d_{\text{head}}) + \text{Overhead}_{\text{Compute Buffer}} (\approx 350\text{–}600\text{ MB})$$

1. **`n_threads`:** $\max(1, \text{núcleos\_físicos} - 1)$ para generación interactiva fluida sin congelar la UI del escritorio.
2. **`n_gpu_layers`:**
   - Si $\text{Memoria Requerida} \le 0.88 \times \text{VRAM Libre}$: `n_gpu_layers = all` (100 % GPU offload).
   - Si excede la VRAM pero cabe en $\text{VRAM Libre} + 0.75 \times \text{RAM Disponible}$: calcula proporcionalmente las capas que caben en VRAM (`partial offloading` híbrido GPU+CPU).
   - Si no hay GPU compatible: `n_gpu_layers = 0` (CPU pura con `mmap=True`).
3. **`n_ctx` y Caché KV:** Ajusta `n_ctx` entre `4096` y `32768` según el entrenamiento del modelo y la memoria sobrante (permitiendo cuantización de caché KV `q8_0` en `llama-server` cuando el usuario necesita contextos largos en poca VRAM), nunca ocultando el valor real al `Context Engine`.
4. **Bloqueo preventivo y Fallback automático a CPU:**
   - Si el modelo supera la suma segura de memoria disponible, muestra advertencia explícita antes de cargar para evitar que el SO congele la máquina (*swap thrashing*).
   - Si el arranque de `llama-server` con aceleración GPU (`CUDA`/`Vulkan`/`ROCm`) devuelve código de fallo de driver o asignación VRAM, el supervisor registra el evento, notifica con un toast claro en la interfaz y **reintenta automáticamente en modo seguro CPU (`n_gpu_layers=0`, `n_ctx=4096`)** garantizando continuidad operativa.
