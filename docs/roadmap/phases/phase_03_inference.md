# Etapa 3 — Universal Inference Engine

> **Estado de la Etapa:** `En progreso` (`11 SP` · 2 tareas pendientes · Hito objetivo: `v0.3.0-alpha.2`)
> **Objetivo de la Etapa:** Evolucionar `apps/inference` hacia una arquitectura universal **BYOM / BYOK / BYOE** completamente desacoplada del proveedor, eliminando la recarga de modelos por request HTTP, incorporando `llama-server` supervisado, adaptadores ligeros `httpx` para servidores locales y remotos, streaming tipado con métricas, tool-calling adaptativo y cancelación real en el servidor.

---

## Épica E3.1 — Contratos Universales y Adaptadores Locales / Remotos
### Historia Técnica H3.1 — Contratos Tipados, Subproceso GGUF Supervisado y Clientes HTTP Sin Bloat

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
