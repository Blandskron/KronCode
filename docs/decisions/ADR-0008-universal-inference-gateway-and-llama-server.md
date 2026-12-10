# ADR 0008: Universal Inference Gateway con Adaptadores Ligeros `httpx` y Subproceso Supervisado `llama-server`

## Estado
Aceptado (Etapa 0 — Evolución a KronCode, 2026-12-10)

## Contexto
KronCode debe evolucionar desde un motor acoplado a un único archivo GGUF local (`LlamaCppBackend` cargado en el mismo proceso web) hacia un motor universal **BYOM / BYOK / BYOE** compatible con inferencia local (`GGUF`, `llama-cpp-python`, `llama-server`, `Ollama`, `LM Studio`) y remota (`OpenAI`, `Anthropic`, `Google Gemini`, `Groq`, `DeepSeek`, `OpenRouter`, `Azure OpenAI`, `Custom`), manteniendo instaladores ligeros, máxima seguridad y cero fallback silencioso a la nube.

Se evaluaron dos alternativas principales:
1. Incorporar `LiteLLM` y cargar modelos GGUF exclusivamente vía `llama-cpp-python` dentro del proceso Python congelado.
2. Construir un **`InferenceGateway` propio sobre `httpx` + `pydantic`** y utilizar **`llama-server` (de `llama.cpp`) como subproceso supervisado principal para GGUF en Desktop** (conservando `llama-cpp-python` como adaptador compatible para desarrollo Python).

El análisis técnico demostró que `LiteLLM` añade 150–300 MB de bloat e imports dinámicos problemáticos en `PyInstaller`, mientras que empaquetar un único wheel `llama-cpp-python` con soporte simultáneo CPU/CUDA/ROCm/Vulkan en PyInstaller rompe el arranque en máquinas sin las DLLs de GPU específicas, además de exponer al proceso Django a crashes nativos C++ (OOM/segfault).

## Decisión
1. Implementar el **`Universal Inference Gateway`** en `apps/inference` utilizando **adaptadores propios tipados sobre `httpx`** (`OpenAICompatibleAdapter`, `AnthropicMessagesAdapter`, `GeminiAdapter`, `LlamaServerAdapter`, `LlamaCppPythonAdapter`, `DeterministicMockAdapter`), sin depender de `LiteLLM`.
2. Adoptar **`llama-server` supervisado en loopback** como motor GGUF primario para la versión Desktop, permitiendo packs de aceleración modulares por hardware (`CPU`, `Vulkan`, `CUDA`, `ROCm`, `Metal`) con fallback automático a CPU y cancelación instantánea de streams.
3. Prohibir por contrato en el `InferenceGateway` cualquier fallback automático desde un proveedor local hacia un proveedor remoto.

## Consecuencias
- **Positivas:** Reducción de >150 MB en el tamaño distribuido; aislamiento total frente a fallos C++/OOM del motor de inferencia; compatibilidad limpia con múltiples GPUs sin recompilar Python; auditoría exacta byte a byte de todo payload enviado a proveedores externos.
- **Negativas:** El equipo mantiene directamente los 3 adaptadores de protocolo HTTP (`OpenAI-compatible`, `Anthropic`, `Gemini`), responsabilidad acotada y cubierta por pruebas de contrato automatizadas.
