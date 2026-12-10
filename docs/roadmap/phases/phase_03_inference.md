# Etapa 3 — Universal Inference Engine

> **Estado de la Etapa:** `Por hacer` (`34 SP` · 6 tareas · Hito objetivo: `v0.3.0-alpha.2`)
> **Objetivo de la Etapa:** Evolucionar `apps/inference` hacia una arquitectura universal **BYOM / BYOK / BYOE** completamente desacoplada del proveedor, eliminando la recarga de modelos por request HTTP, incorporando `llama-server` supervisado, adaptadores ligeros `httpx` para servidores locales y remotos, streaming tipado con métricas, tool-calling adaptativo y cancelación real en el servidor.

---

## Épica E3.1 — Contratos Universales y Adaptadores Locales / Remotos
### Historia Técnica H3.1 — Contratos Tipados, Subproceso GGUF Supervisado y Clientes HTTP Sin Bloat

#### `KC-03-T01` — Rediseñar contratos Pydantic universales (`StreamEvent`, `ToolCall`, `Embeddings`, `ModelCapabilities`, `CancellationToken`)
- **Identificador único:** `KC-03-T01`
- **Título:** Rediseñar contratos Pydantic universales (`StreamEvent`, `ToolCall`, `Embeddings`, `ModelCapabilities`, `CancellationToken`)
- **Descripción:** Expandir `apps/inference/contracts.py` y `apps/inference/backends/base.py` manteniendo compatibilidad retroactiva donde aplique, definiendo contratos formales para los 13 dominios requeridos: `ChatRequest` (con `tools`, `tool_choice`, `response_schema`, multimodal `ContentPart`), unión discriminada `StreamEvent` (`TextDelta`, `ReasoningDelta`, `ToolCallEvent`, `UsageMetrics`, `StreamEnd`, `StreamError`), `EmbeddingRequest`/`EmbeddingResult`, `ModelCapabilities` (`supports_native_tools`, `supports_grammar`, `supports_vision`, `supports_reasoning`, `supports_embeddings`, `context_window`), `CancellationToken`, jerarquía de errores normalizados y estimador de costos/rate-limits.
- **Objetivo:** Establecer un lenguaje común inmutable entre el IDE/Agentes y cualquier motor local o remoto (`ADR-0008`).
- **Justificación técnica:** Hoy `chat_stream()` solo emite `str`, impidiendo transmitir tool-calls, bloques de razonamiento, métricas de tokens o errores tipados a mitad de stream.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-01-T04` (paralelizable con Etapa 2 y Etapa 5).
- **Archivos o componentes afectados:** `apps/inference/contracts.py`, `apps/inference/exceptions.py`, `apps/inference/cancellation.py`, `apps/inference/backends/base.py`, `apps/inference/backends/mock.py`, `apps/inference/tests/test_contracts.py`.
- **Cambios requeridos:** Definición completa en Pydantic v2, `CancellationRegistry` thread/async-safe y actualización de `DeterministicMockAdapter` para simular texto, razonamiento, tool-calls, embeddings, errores `429` y cancelación.
- **Riesgos:** Romper tests existentes en `apps/chat/tests.py` (mantener helper o migrar simultáneamente con cobertura 100 %).
- **Consideraciones de seguridad:** Validar tamaños máximos de `ImagePart` y sanitizar mensajes de error de proveedores externos para que nunca reflejen cabeceras `Authorization` / `api-key` en excepciones.
- **Criterios de aceptación:** Los 13 contratos requeridos existen con tipado estricto Pydantic v2 y suite parametrizada de contrato pasa sobre `DeterministicMockAdapter`.
- **Pruebas requeridas:** `apps/inference/tests/test_contracts.py` cubriendo serialización, eventos de stream, cancelación y errores.
- **Evidencias esperadas:** Ejecución limpia de tests de contratos.
- **Definition of Done:** Cumple `ADR-0008` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `AI Engineer`, `Software Architect`, `Python/Django Engineer`.

#### `KC-03-T02` — Implementar `LlamaServerAdapter` supervisado (subproceso GGUF aislado) y refactorizar `LlamaCppPythonAdapter`
- **Identificador único:** `KC-03-T02`
- **Título:** Implementar `LlamaServerAdapter` supervisado (subproceso GGUF aislado) y refactorizar `LlamaCppPythonAdapter`
- **Descripción:** Crear `apps/inference/backends/llama_server.py` que lanza y supervisa el binario local `llama-server` en `127.0.0.1:<free_port>` con API key efímera interna, consumiendo `/v1/chat/completions` (SSE), `/v1/embeddings`, `/tokenize`, `/health` y `/props` mediante `httpx`, con cancelación inmediata al abortar el stream; y refactorizar `apps/inference/backends/llamacpp.py` como singleton persistente con *lock* de concurrencia y *abort callback* para que jamás vuelva a recargar el GGUF desde disco en cada petición HTTP.
- **Objetivo:** Lograr inferencia GGUF persistente, rápida, cancelable y aislada de crashes C++ (`ADR-0008`).
- **Justificación técnica:** Hoy `apps/chat/views.py:59-64` recarga el modelo GGUF entero en cada mensaje y un OOM en C++ derriba el servidor Django.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-03-T01`.
- **Archivos o componentes afectados:** `apps/inference/backends/llama_server.py`, `apps/inference/backends/llamacpp.py`, `apps/inference/tests/test_local_gguf_adapters.py`.
- **Cambios requeridos:** Gestor de ciclo de vida singleton/worker, cliente `httpx` para `llama-server` con soporte de `json_schema`/gramáticas GBNF, conteo real `/tokenize` y métricas `timings` (`prompt_per_second`, `predicted_per_second`).
- **Riesgos:** Si el binario `llama-server` aún no ha sido descargado en un entorno dev Python puro, el sistema selecciona limpiamente `LlamaCppPythonAdapter` si `llama_cpp` está instalado o informa en el `Model Manager`.
- **Consideraciones de seguridad:** `llama-server` se ejecuta con `--host 127.0.0.1 --api-key <random_token>` (`shell=False`), sin acceso desde red local externa y registrado en el `ProcessSupervisor`.
- **Criterios de aceptación:** El modelo se carga una sola vez y atiende múltiples turnos consecutivos con 0 ms de recarga; abortar con `CancellationToken` detiene la generación inmediatamente; si el proceso `llama-server` muere, Django sigue vivo y reporta `ProviderUnreachableError` recuperable.
- **Pruebas requeridas:** Tests de contrato con servidor HTTP simulado `respx` para `LlamaServerAdapter` + tests de singleton y abort callback en `LlamaCppPythonAdapter`.
- **Evidencias esperadas:** Suite de pruebas de adaptadores GGUF locales en verde.
- **Definition of Done:** Cumple `ADR-0008` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `8` (`XL`)
- **Skills requeridas:** `LLM Local Specialist`, `AI Engineer`, `Python/Django Engineer`.

#### `KC-03-T03` — Implementar `OpenAICompatibleAdapter` sobre `httpx` (Ollama, LM Studio, OpenAI, Groq, DeepSeek, OpenRouter, Azure, Custom)
- **Identificador único:** `KC-03-T03`
- **Título:** Implementar `OpenAICompatibleAdapter` sobre `httpx` (Ollama, LM Studio, OpenAI, Groq, DeepSeek, OpenRouter, Azure, Custom)
- **Descripción:** Construir `apps/inference/backends/openai_compatible.py` usando `httpx` puro con perfiles preconfigurados y personalizables para: **Ollama** (`127.0.0.1:11434`, enriquecido con `/api/tags` y `/api/show` para detectar contexto/tools reales), **LM Studio** (`127.0.0.1:1234/v1`), **OpenAI**, **Groq**, **DeepSeek** (incluyendo captura de `reasoning_content`), **OpenRouter**, **Azure OpenAI** (`api-version` + header `api-key`) y **Custom Endpoints** (BYOE).
- **Objetivo:** Cubrir 8+ proveedores locales y remotos con un único adaptador ligero (~0 MB extra sobre `httpx`) y 100 % auditable.
- **Justificación técnica:** Evita los +200 MB de bloat de `LiteLLM` en PyInstaller (`ADR-0008`).
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-03-T01` (paralelizable con `KC-03-T02` y `KC-03-T04`).
- **Archivos o componentes afectados:** `apps/inference/backends/openai_compatible.py`, `apps/inference/backends/ollama_discovery.py`, `apps/inference/tests/test_openai_compatible.py`.
- **Cambios requeridos:** Parser SSE robusto (`data: [DONE]`, chunks fragmentados TCP, ensamblado incremental de `tool_calls` por `index`, captura de `stream_options={"include_usage": True}`), soporte de `/v1/embeddings`, backoff en `429` con `Retry-After` y validación anti-SSRF de URLs personalizadas.
- **Riesgos:** Variaciones sutiles entre proveedores (ej. servidores locales que no soportan `stream_options` o devuelven `reasoning_content`); manejar degradación limpia si un parámetro opcional es rechazado con `400`.
- **Consideraciones de seguridad:** Recuperar API keys exclusivamente desde `KeyringVaultService` en el momento de abrir la petición; bloquear IPs link-local de metadatos cloud (`169.254.169.254`).
- **Criterios de aceptación:** Streaming de texto, razonamiento, tool-calls múltiples, embeddings, manejo de `401`/`429` y cancelación verificados para los perfiles Ollama, LM Studio, OpenAI, DeepSeek, Groq, OpenRouter, Azure y Custom.
- **Pruebas requeridas:** Suite exhaustiva de contratos con fixtures SSE reales grabados por proveedor.
- **Evidencias esperadas:** `pytest apps/inference/tests/test_openai_compatible.py` pasando al 100 %.
- **Definition of Done:** Cumple `ADR-0008` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `AI Engineer`, `Python/Django Engineer`, `Cybersecurity Engineer`.

#### `KC-03-T04` — Implementar `AnthropicMessagesAdapter` y `GeminiAdapter` sobre `httpx` con bóveda `keyring`
- **Identificador único:** `KC-03-T04`
- **Título:** Implementar `AnthropicMessagesAdapter` y `GeminiAdapter` sobre `httpx` con bóveda `keyring`
- **Descripción:** Implementar `apps/inference/backends/anthropic.py` (protocolo `/v1/messages`, separación de `system`, eventos SSE `content_block_delta` para `text_delta`, `thinking_delta` y `input_json_delta` de `tool_use`, conteo de tokens y cabeceras de caché) y `apps/inference/backends/gemini.py` (API Google Gemini `streamGenerateContent` / `embedContent` / descubrimiento de límites reales en `/v1beta/models`), junto con `apps/accounts/vault.py` (`KeyringVaultService`) para almacenar, rotar, probar y eliminar API keys de todos los proveedores remotos sin tocar SQLite en texto plano.
- **Objetivo:** Completar la compatibilidad nativa con los principales modelos de frontera bajo principio BYOK seguro.
- **Justificación técnica:** Anthropic y Gemini poseen capacidades nativas avanzadas (bloques de pensamiento, caché de contexto, conteo exacto de tokens) que se aprovechan mejor con adaptadores REST directos sobre `httpx` sin arrastrar SDKs pesados (`grpcio`/`protobuf`).
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-03-T01` (paralelizable con `KC-03-T02` y `KC-03-T03`).
- **Archivos o componentes afectados:** `apps/accounts/vault.py`, `apps/inference/backends/anthropic.py`, `apps/inference/backends/gemini.py`, `apps/inference/tests/test_anthropic_gemini.py`.
- **Cambios requeridos:** Traducción bidireccional entre `ChatTurn`/`ToolDefinition`/`ToolResult` de KronCode y los esquemas nativos de Anthropic y Gemini; servicio `KeyringVaultService`.
- **Riesgos:** En Gemini la API key no debe viajar en query string si puede registrarse en logs de error HTTP; usar cabecera `x-goog-api-key` siempre.
- **Consideraciones de seguridad:** `SEC-SEC-01`: Usar cabecera `x-goog-api-key` y `x-api-key`, jamás loguear headers y almacenar secretos solo en `keyring`.
- **Criterios de aceptación:** Ambos adaptadores superan la misma suite de contratos (`StreamEvent`, `ToolCallEvent`, `UsageMetrics`, `401`/`429`, cancelación) que `OpenAICompatibleAdapter`.
- **Pruebas requeridas:** Pruebas de contrato con streams SSE simulados de Anthropic y Gemini + tests unitarios de `KeyringVaultService`.
- **Evidencias esperadas:** Suite `test_anthropic_gemini.py` en verde.
- **Definition of Done:** Cumple `ADR-0008`, `SEC-SEC-01` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P1`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `AI Engineer`, `Cybersecurity Engineer`.

---

## Épica E3.2 — Orquestación del Gateway, Tool Calling Adaptativo y Cancelación Real
### Historia Técnica H3.2 — Enrutamiento Agnóstico, Adaptación a Capacidades Reales y Streaming en Chat

#### `KC-03-T05` — Construir `InferenceGateway`: enrutador por rol, adaptador de capacidades Tool Calling y cero fallback a nube
- **Identificador único:** `KC-03-T05`
- **Título:** Construir `InferenceGateway`: enrutador por rol, adaptador de capacidades Tool Calling (Nativo/GBNF/Fallback) y cero fallback a nube
- **Descripción:** Implementar `apps/inference/gateway.py` y `apps/inference/tool_adapter.py`: punto único que resuelve el modelo/proveedor activo para el rol solicitado (`chat`, `agent`, `fast`, `embeddings`) desde la base de datos (eliminando el acoplamiento a `settings.LLM_MODEL_PATH`, Sprint 13.1 base), verifica la política de privacidad del workspace (`STRICT_LOCAL_ONLY`), adapta automáticamente el mecanismo de `Tool Calling` según `ModelCapabilities` (Nivel A nativo, Nivel B gramática JSON/GBNF, Nivel C prompt estructurado `<tool_call>` con parser tolerante y autorreparación Pydantic) y registra el evento de privacidad en `AuditEngine`.
- **Objetivo:** Desacoplar al 100 % el chat y el agente respecto a las diferencias entre un GGUF local de 7B y una API remota.
- **Justificación técnica:** No todos los GGUF soportan tool-calling nativo ni visión; asumirlo rompe el agente en modelos locales abiertos.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-03-T02`, `KC-03-T03`, `KC-03-T04`.
- **Archivos o componentes afectados:** `apps/inference/gateway.py`, `apps/inference/tool_adapter.py`, `apps/models_registry/models.py` (modelos iniciales de `ProviderConfig` y `ModelRoleAssignment`), `apps/inference/tests/test_gateway.py`.
- **Cambios requeridos:** Enrutador central, parser multi-formato de llamadas a herramientas, guardia `ZeroSilentCloudFallback` y bloqueo de imágenes si `supports_vision=False`.
- **Riesgos:** Bucles de autorreparación infinitos ante modelos muy pequeños (acotar estrictamente a máximo `2` reintentos cortos de corrección JSON).
- **Consideraciones de seguridad:** Si un workspace tiene `local_only=True` y el usuario selecciona globalmente un proveedor remoto, el `InferenceGateway` bloquea la llamada antes de abrir cualquier socket y retorna `PrivacyPolicyViolationError`.
- **Criterios de aceptación:**
  - Un fallo en modelo local jamás dispara llamadas a adaptadores remotos (`0` sockets externos verificados por test).
  - El extractor de Nivel C parsea con éxito tool-calls envueltos en bloques Markdown ```` ```json ```` o etiquetas `<tool_call>` con texto explicativo alrededor.
- **Pruebas requeridas:** Tests de enrutamiento por rol, bloqueo `STRICT_LOCAL_ONLY`, no-fallback y corpus de 30 salidas imperfectas de LLMs locales para `tool_adapter`.
- **Evidencias esperadas:** `pytest apps/inference/tests/test_gateway.py` al 100 %.
- **Definition of Done:** Cumple `RF-INF-04`, `RF-INF-06` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `8` (`XL`)
- **Skills requeridas:** `Agentic AI Architect`, `AI Engineer`, `Python/Django Engineer`.

#### `KC-03-T06` — Conectar cancelación real en backend, métricas SSE (`TTFT`, `tok/s`, costo) y persistencia en `ChatMessage`
- **Identificador único:** `KC-03-T06`
- **Título:** Conectar cancelación real en backend, métricas SSE (`TTFT`, `tok/s`, costo) y persistencia en `ChatMessage`
- **Descripción:** Migrar `apps/chat/models.py`, `apps/chat/views.py` y `static/js/chat.js` para consumir `InferenceGateway.chat_stream()` de forma asíncrona en ASGI: añadir endpoint `POST /chat/<id>/cancel/<request_id>/`, persistir respuestas parciales al cancelar con `finish_reason='cancelled'` (Sprint 14.3), almacenar en `ChatMessage` el modelo usado, `prompt_tokens`, `completion_tokens`, `ttft_ms`, `tokens_per_sec`, `estimated_cost_usd` y `finish_reason` (Sprint 14.2), recortar historial por presupuesto real de `count_tokens()` informando si hubo mensajes fuera de ventana (Sprint 14.5) y publicar el estado real de `InferenceGateway.health()` en `/api/core/health/` (Sprint 13.2).
- **Objetivo:** Cerrar por completo los Sprints 13.2, 14.2, 14.3 y 14.5 conectando el nuevo motor universal a la experiencia conversacional.
- **Justificación técnica:** El usuario debe poder cortar de verdad el uso de GPU/CPU o el gasto de tokens remotos al pulsar "Detener" y ver con transparencia con qué modelo habla y cuánto consume.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-03-T05`.
- **Archivos o componentes afectados:** `apps/chat/models.py`, `apps/chat/migrations/0003_*.py`, `apps/chat/views.py`, `apps/chat/urls.py`, `apps/core/views.py`, `static/js/chat.js`, `templates/chat/room.html`, `templates/accounts/profile.html`, `apps/chat/tests.py`.
- **Cambios requeridos:** Generador SSE asíncrono `async def` bajo ASGI con `try/except/finally` que emite frames `error`, `metrics` y `done`, y guarda el mensaje parcial si `cancelled=True`; pie de métricas discreto en cada turno del asistente; selector rápido de modelo activo en la barra superior del chat.
- **Riesgos:** Acceso a Django ORM desde función `async` en ASGI (usar `sync_to_async` / métodos asíncronos nativos ORM de Django 5.2 `acreate`, `asave`, `aget`).
- **Consideraciones de seguridad:** Validar que solo el propietario del `ChatThread` pueda invocar `cancel(request_id)`.
- **Criterios de aceptación:** Pulsar "Detener" detiene la generación en el servidor en < 500 ms y conserva el texto parcial en el historial; errores a mitad de stream se muestran limpiamente en UI; cada respuesta muestra modelo real, tokens y tok/s; la tarjeta de salud del panel muestra el modelo cargado y memoria real.
- **Pruebas requeridas:** Tests asíncronos de streaming SSE, cancelación a mitad de respuesta, error a mitad de stream y recorte exacto por presupuesto de tokens.
- **Evidencias esperadas:** Suite `apps/chat/tests.py` completa en verde.
- **Definition of Done:** Cumple `RF-INF-05` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `3` (`M`)
- **Skills requeridas:** `Python/Django Engineer`, `AI Engineer`, `UX/UI Engineer`.
