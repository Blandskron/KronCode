# Sistema de Quality Gates y Métricas — KronCode

> **Documento:** Compuertas Verificables de Calidad, Protocolos de Medición y Objetivos de Rendimiento
> **Versión:** 1.0 (Etapa 0 — Discovery & Architecture)
> **Fecha:** 2026-12-10
> **Regla de Honestidad:** Este documento separa estrictamente la **Línea Base Real Auditada hoy** (medida sobre el repositorio en commit `c3018d1`) de los **Objetivos Medibles Futuros** exigidos para aprobar cada etapa y versión.

---

## 1. Niveles de Quality Gates Obligatorios

Ninguna tarea puede transicionar de **Presentar → Terminado** ni ninguna rama puede fusionarse sin superar las compuertas aplicables:

| Gate | Momento de Ejecución | Verificaciones Automatizadas Bloqueantes | Criterio de Paso |
|---|---|---|---|
| **QG-01: Static & Hygiene Gate** | En cada commit / PR | Formato y linting (`ruff check`), chequeo de tipos en contratos críticos, sincronización de `docs/generated/asset-catalog.json` y ausencia de archivos prohibidos (`.gguf`, `.env`, `db.sqlite3`). | `0` errores de lint, catálogo 100 % sincronizado con código vivo. |
| **QG-02: Security Static & Secret Gate** | En cada PR | Escáner AST anti-`shell=True`/`eval`/`os.system`, auditoría de vulnerabilidades en dependencias (`pip-audit`), detección de secretos en git diff y verificación de CSP/DOMPurify. | `0` usos de `shell=True`, `0` CVEs altas/críticas sin mitigar, `0` secretos en código. |
| **QG-03: Unit, Contract & Security Suite** | En cada PR | Suite unitaria de las apps Django, tests de contratos de todos los adaptadores del `InferenceGateway`, tests de ataque contra `PermissionEngine`, `CanonicalPathGuard` (symlinks/junctions) y payloads XSS. | `100 %` tests pasando; cobertura >= `85 %` en `permissions`, `workspace`, `inference`, `tools` y `checkpoints`. |
| **QG-04: Integration & Agentic Loop Gate** | Por PR de dominio / Nightly | Pruebas asíncronas de servidor ASGI + `Runtime Manager`, ciclo agéntico determinista con `DeterministicMockAdapter` (aprobación, rechazo, cancelación, timeout, presupuesto, rollback de checkpoint) y funcionamiento 100 % offline (`network disabled`). | `0` procesos huérfanos tras cierre, rollback exacto bit a bit, `0` conexiones externas en modo offline. |
| **QG-05: Packaging & Clean Install Gate** | Pre-Release (Alpha / Beta / RC / Stable) | Build `PyInstaller --onedir` e instalador nativo en matriz CI (Windows, Linux, macOS); prueba de humo en entorno limpio **sin Python instalado**; prueba de migración de BD desde versión anterior y desinstalación limpia. | La app arranca, pasa `/api/core/ping/`, abre UI, responde con mock/modelo de prueba y cierra en < 5 s con `0` procesos residuales. |
| **QG-06: UX, Accessibility & Performance Gate** | Pre-Release (Beta / RC / Stable) | Auditoría automatizada de accesibilidad (contraste WCAG AA en claro/oscuro, navegación por teclado, roles ARIA), presupuestos de arranque, memoria y fluidez del editor/terminal. | Cumplimiento de umbrales de la Sección 2 sin regresiones > 10 % respecto a la release previa. |

---

## 2. Métricas Clave, Línea Base Actual vs Objetivos Medibles

> [!NOTE]
> Los valores de la columna **Línea Base Real (Hoy)** reflejan el estado auditado real del repositorio Blandskron AI en `c3018d1` (sin inventar benchmarks inexistentes). Los **Objetivos KronCode** constituyen metas técnicas verificables bajo el protocolo reproducible de la Sección 3.

| Métrica | Línea Base Real (Hoy — Auditada) | Objetivo Medible KronCode (v1.0) | Protocolo de Medición Reproducible |
|---|---|---|---|
| **1. Tiempo de arranque frío (Desktop Window Ready)** | N/A (No existe Desktop Launcher; se arranca manualmente `start.ps1`) | **< 3.5 s** (SSD NVMe estándar, sin precarga síncrona de GGUF pesado) | Cronómetro automatizado desde `Popen(KronCode)` hasta evento `window.loaded` + `/api/core/ping == 200` (mediana de 5 arranques fríos). |
| **2. Tiempo de carga de modelo local GGUF (7B–8B Q4_K_M ~4.7 GB)** | Se recarga en **cada request HTTP** dentro de `views.py` (sin medición registrada) | **< 4.0 s** (con `mmap=True` en caché caliente SSD / VRAM) y **0 ms** en turnos subsiguientes (proceso persistente) | Medido por `ModelManager` desde inicio de `llama-server` hasta `/health == ok` en perfil de referencia. |
| **3. Time To First Token (TTFT — Overhead interno del Gateway)** | No instrumentado (`chat_stream` descarta métricas) | **Overhead KronCode < 35 ms** sobre el TTFT nativo del motor; TTFT total local (prompt 1k tokens en GPU 8 GB) **< 800 ms** / CPU AVX2 **< 3.5 s** | Timestamp `t_first_delta - t_request_received` registrado en `UsageMetricsEvent` sobre prompt fijo de 1.024 tokens. |
| **4. Velocidad de generación (Tokens/segundo)** | No instrumentado en streaming | **>= 95 %** del rendimiento nativo directo de `llama.cpp` CLI en el mismo hardware (cero cuello de botella en proxy ASGI/SSE) | Micro-benchmark integrado en `ModelManager` (`seed=42`, 128 tokens salida) comparado contra `llama-bench` directo. |
| **5. Consumo de RAM base (IDE sin modelo local en memoria)** | No medido en producción (`runserver` dev) | **< 320 MB RSS total** (`Launcher` + `Uvicorn/Django` + `WebView` con 5 archivos abiertos en Monaco) | Medición `psutil.Process().memory_info().rss` + suma de árbol de procesos hijos tras 5 min de uso IDE con proveedor remoto/idle. |
| **6. Control de RAM y VRAM con modelo local** | `n_ctx=2048`, `n_gpu_layers=0` fijos, sin protección anti-OOM | **0 crashes OOM del SO**; uso máximo de VRAM acotado a **<= 90 %** de VRAM libre detectada al cargar | Prueba de estrés solicitando carga de modelos que exceden VRAM por 20 % y 150 % (verifica partial offload y bloqueo preventivo). |
| **7. Rendimiento del Editor Monaco y Explorador** | Sin editor (archivos estáticos no clicables) | Apertura de archivo (< 5.000 líneas) **< 80 ms**; árbol de 10.000 archivos renderizado virtualizado **< 150 ms** | Performance marks (`performance.now()`) en pruebas E2E Playwright sobre workspace sintético de 10.000 archivos. |
| **8. Tiempo de indexación (`Context Engine`)** | Búsqueda lineal sin índice (trunca a 50 hits) | Indexación inicial AST+FTS5 de 1.000 archivos (~100k LOC): **< 8 s**; actualización incremental de 1 archivo editado: **< 300 ms** | Benchmark CLI `manage.py bench_context_engine` sobre repositorio fixture reproducible. |
| **9. Tasa de éxito de parseo/ejecución de Tool Calling** | Frágil (`json.loads` estricto falla si el modelo incluye Markdown o texto previo) | **>= 98 %** con modelos compatibles con tools nativos/GBNF; **>= 90 %** en modelos locales 7B–8B vía extractor + autorreparación Pydantic | Suite `ToolCallingEval` de 50 prompts estructurados (lectura, parche, búsqueda, git, argumentos malformados). |
| **10. Tasa de éxito en tareas agénticas de referencia** | No evaluada (0 tests en `apps/agents/tests.py`) | **>= 80 %** con modelo de referencia >= 14B/Remoto y **>= 60 %** con modelo local 7B–8B Q4_K_M sobre benchmark interno `KronBench-Lite` (20 tareas reales Python/JS) | Arnés reproducible `tests/evals/kronbench_lite` (crear endpoint, corregir bug con test fallido, refactorizar función, revertir). |
| **11. Regresiones funcionales y Estabilidad de procesos** | 22 tests totales (4 duplicados en `tools/tests.py`) | **0 regresiones** en CI; **0 procesos huérfanos** en 100 ciclos de apertura/cierre normal y forzado (`SIGKILL`/`TerminateProcess`) | Test automatizado de supervisión de árbol de procesos por plataforma en GitHub Actions. |

---

## 3. Protocolo Reproducible de Evaluación (`KronEval`)

Para garantizar objetividad científica y evitar métricas anecdóticas:
1. **Perfiles de Hardware de Referencia Documentados:**
   - *Perfil A (Entry Laptop Offline — Solo CPU):* x86_64 4–6 núcleos físicos AVX2, 16 GB RAM, SSD, modelo referencia `Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf`.
   - *Perfil B (Mainstream Dev GPU):* x86_64 8 núcleos, 16–32 GB RAM, GPU 8 GB VRAM (CUDA/Vulkan), modelo 7B–14B Q4_K_M.
   - *Perfil C (Apple Silicon Unified):* M1/M2/M3 16+ GB memoria unificada (Metal).
2. **Separación Estricta en CI:**
   - Los runners estándar de GitHub Actions ejecutan pruebas funcionales, de contrato y un modelo GGUF ultra-ligero determinista (*fixture Tiny-GGUF* < 50 MB descargado/cacheado en job específico de integración) para validar extremo a extremo `llama-server` + `gguf_inspector` sin requerir GPUs en cada PR.
   - Los resultados de rendimiento reales obtenidos en cada versión se publicarán en `docs/quality/benchmarks_history/` indicando hardware exacto, SO, versión de `llama.cpp`, cuantización y semilla (`seed`).
