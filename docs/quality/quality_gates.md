# Quality Gates, Métricas y Estrategia de Pruebas — KronCode

> **Documento:** Compuertas verificables de calidad, protocolos de medición, objetivos de rendimiento y taxonomía de pruebas automatizadas
> **Versión:** 1.1 (incorpora la estrategia de pruebas)
> **Fecha:** 2026-12-12
> **Línea base:** Las mediciones históricas corresponden al commit `c3018d1`. Las evidencias de tareas implementadas se registran en los [archivos de fase](../roadmap/phases/).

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
> La línea base corresponde a la auditoría del commit `c3018d1`. Los objetivos de KronCode se verifican según el protocolo de la sección 3.

| Métrica | Línea base auditada en Discovery | Objetivo medible de KronCode (v1.0) | Protocolo de medición reproducible |
|---|---|---|---|
| **1. Tiempo de arranque frío (Desktop Window Ready)** | N/A (No existe Desktop Launcher; se arranca manualmente `start.ps1`) | **< 3.5 s** (SSD NVMe estándar, sin precarga síncrona de GGUF pesado) | Cronómetro automatizado desde `Popen(KronCode)` hasta evento `window.loaded` + `/api/core/ping == 200` (mediana de 5 arranques fríos). |
| **2. Tiempo de carga de modelo local GGUF (7B–8B Q4_K_M ~4.7 GB)** | Se carga una vez por proceso (sin medición registrada) | **< 4.0 s** (con `mmap=True` en caché caliente SSD / VRAM) y **0 ms** en turnos subsiguientes (proceso persistente) | Medido por `ModelManager` desde inicio de `llama-server` hasta `/health == ok` en perfil de referencia. |
| **3. Time To First Token (TTFT — Overhead interno del Gateway)** | Se guarda por respuesta en `ChatMessage.ttft_ms` (sin medición de referencia) | **Overhead KronCode < 35 ms** sobre el TTFT nativo del motor; TTFT total local (prompt 1k tokens en GPU 8 GB) **< 800 ms** / CPU AVX2 **< 3.5 s** | Timestamp `t_first_delta - t_request_received` registrado en `UsageMetricsEvent` sobre prompt fijo de 1.024 tokens. |
| **4. Velocidad de generación (Tokens/segundo)** | Se guarda por respuesta en `ChatMessage.tokens_per_sec` (sin medición de referencia) | **>= 95 %** del rendimiento nativo directo de `llama.cpp` CLI en el mismo hardware (cero cuello de botella en proxy ASGI/SSE) | Micro-benchmark integrado en `ModelManager` (`seed=42`, 128 tokens salida) comparado contra `llama-bench` directo. |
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

---

## 4. Pirámide y Taxonomía de Pruebas de KronCode

La suite usa el ejecutor de Django (`python manage.py test`); no depende de `pytest`. **`Playwright`** cubre la interfaz y la accesibilidad desde fuera del repositorio (ADR-0012). Ninguna dependencia de pruebas entra en el binario distribuido. Las categorías de la sección 5 marcan el objetivo: sus rutas son planificadas y varias todavía no existen.

```mermaid
flowchart TB
    E2E["Nivel 4: E2E Desktop, Clean Install, Upgrade, Offline & Accessibility\n(Playwright + Subprocess Launcher Harness en Matriz Windows/Linux/macOS)"]
    AGT["Nivel 3: Pruebas Agénticas, Cancelación, Recuperación, Memoria y Rendimiento\n(DeterministicMockAdapter + Tiny-GGUF Fixture + Fault Injection)"]
    INT["Nivel 2: Integración ASGI, Contratos de Inferencia, Tool Calling, PTY y SQLite WAL\n(HTTP/SSE/WebSocket reales sobre loopback)"]
    UNIT["Nivel 1: Unitarias + Seguridad Estática AST + Fuzzing de Rutas/Secretos/GGUF\n(< 10 segundos en cada guardado/commit)"]

    UNIT --> INT --> AGT --> E2E
```

---

## 5. Especificación de las 17 Categorías de Pruebas Requeridas

| # | Categoría de Prueba | Ubicación Planificada | Qué Valida Exactamente | Frecuencia CI |
|---:|---|---|---|---|
| **1** | **Pruebas Unitarias** | `apps/*/tests/test_unit_*.py` | Lógica pura: cálculo de VRAM/capas en `HardwareManager`, parser binario `gguf_inspector`, filtrado `pathspec`, `redact_secrets`, recorte de presupuesto de tokens y serialización de modelos. | Cada PR |
| **2** | **Pruebas de Integración** | `tests/integration/` | Interacción real entre Django ASGI (`Uvicorn`), SQLite en modo `WAL` bajo concurrencia simultánea de lecturas/escrituras, `RuntimeManager`, `ContextEngine` (`Tree-sitter` + `FTS5` + `sqlite-vec`) y `GitManager`. | Cada PR |
| **3** | **Pruebas End-to-End (E2E)** | `tests/e2e/` | Flujos completos de usuario en interfaz real: abrir workspace, explorar árbol, editar y guardar en Monaco, revisar diff, abrir terminal `xterm.js`, chatear con streaming y aprobar paso de agente. | Cada PR (Linux/Win) + Pre-release (3 OS) |
| **4** | **Pruebas de Contratos** | `apps/inference/tests/test_contracts.py` | Verifica que **todos** los adaptadores (`LlamaServer`, `LlamaCppPython`, `OpenAICompatible`, `Anthropic`, `Gemini`, `Mock`) cumplan idéntico esquema de entrada/salida (`StreamEvent`, errores tipados, `UsageMetricsEvent`) usando fixtures HTTP deterministas (`respx` / cassettes). | Cada PR |
| **5** | **Pruebas de Seguridad** | `tests/security/` | Escaneo AST anti-`shell=True`; intentos de escape con `..`, rutas UNC Windows (`\\server\share`), unidades alternas, **symlinks y NTFS junctions reales**; inyección de metacaracteres (`& calc.exe`, `$(id)`, `; rm`); payloads XSS OWASP contra Markdown/Diffs; CSRF/DNS Rebinding (`Host: evil.com`); plantillas Jinja SSTI en cabeceras GGUF falsas. | Cada PR (Bloqueante) |
| **6** | **Pruebas de Rendimiento** | `tests/performance/` | Benchmarks automatizados con umbrales máximos para: indexación AST/FTS5 de 1.000 archivos, búsqueda textual, latencia de overhead SSE del `InferenceGateway` y apertura de archivos grandes. | Nightly & Pre-release |
| **7** | **Pruebas de Inferencia** | `apps/inference/tests/test_engine.py` | Carga/descarga limpia de modelo fixture Tiny-GGUF en `llama-server`, aplicación de plantillas de chat sin fuga de tokens EOS/EOT, manejo de `ContextOverflowError`, rate-limits `429` con `Retry-After` y verificación de **cero fallback silencioso a red**. | Cada PR (Mock) + Nightly (Tiny-GGUF) |
| **8** | **Pruebas de Tool Calling** | `apps/tools/tests/test_tool_calling.py` | Validación Pydantic v2 de argumentos válidos/inválidos, estrategia nativa JSON, estrategia con gramática GBNF y extractor tolerante con autorreparación cuando un modelo envuelve el JSON en prosa o bloques de código. | Cada PR |
| **9** | **Pruebas de Agentes** | `apps/agents/tests/test_agentic_loop.py` | Máquina de estados de 7 fases, enforcement estricto de los 4 modos (`Ask`, `Plan`, `Agent`, `Autonomous`), detector de bucles repetitivos, tope de presupuesto (`iterations`, `tokens`, `cost_usd`) y delegación multiagente. | Cada PR |
| **10** | **Pruebas de Cancelación** | `tests/integration/test_cancellation.py` | Disparo de `cancel(request_id)` a mitad de stream SSE de chat, a mitad de iteración agéntica, a mitad de comando de test y a mitad de descarga GGUF: valida cese en < 500 ms, liberación de worker y persistencia limpia (`finish_reason='cancelled'`). | Cada PR |
| **11** | **Pruebas de Recuperación** | `tests/integration/test_recovery.py` | *Fault injection*: muerte súbita (`SIGKILL`) del subproceso `llama-server` durante generación (valida supervivencia del IDE y reinicio/fallback a CPU); cierre de app a mitad de sesión agéntica (valida reanudación); rollback de `CheckpointManager` preservando ediciones previas del humano; reanudación de descarga `.gguf.part` tras corte de red. | Cada PR |
| **12** | **Pruebas de Consumo de Memoria** | `tests/performance/test_memory.py` | Monitoreo de RSS del árbol de procesos durante 50 ciclos consecutivos de apertura/cierre de pestañas Monaco, sesiones PTY, streams SSE y hot-swap de modelos para detectar fugas de memoria o descriptores de archivos abiertos. | Nightly & Pre-release |
| **13** | **Pruebas de Compatibilidad Multiplataforma** | Matriz GitHub Actions (`windows-latest`, `ubuntu-latest`, `macos-latest`) | Separadores de rutas (`\` vs `/`), codificaciones UTF-8 en Windows (evitando errores `cp1252`), ConPTY (`pywinpty`) vs POSIX PTY (`ptyprocess`), permisos de archivos y Job Objects vs Process Groups. | Cada PR en matriz OS |
| **14** | **Pruebas de Instalación Limpia** | `tests/packaging/test_clean_install.py` | Ejecuta el binario empaquetado / instalador silencioso en un runner limpio donde Python del sistema está fuera del `PATH`: verifica creación de `platformdirs`, `SECRET_KEY`, migración inicial `kroncode.sqlite3`, arranque ASGI y cierre con 0 procesos huérfanos. | En cambios de `desktop/` / packaging y Releases |
| **15** | **Pruebas de Actualización** | `tests/packaging/test_upgrade.py` | Parte de un directorio `user_data_dir` poblado con una BD de la versión anterior (con usuarios, hilos, sesiones, preferencias y un archivo `.gguf` simulado), ejecuta el nuevo binario, verifica creación de `.bak`, aplicación de nuevas migraciones y conservación del 100 % de datos y modelos. | Pre-release |
| **16** | **Pruebas de Funcionamiento Offline** | `tests/e2e/test_offline_airgapped.py` | Bloquea todo tráfico de red no-loopback (socket monkeypatch en pytest + modo `context.setOffline(true)` en Playwright): verifica que el IDE completo, temas, iconos, Markdown, Monaco Editor, terminal, explorador, indexador AST/FTS5 y motor local operen con **0 errores de carga y 0 intentos de conexión externa**. | Cada PR |
| **17** | **Pruebas de Accesibilidad** | `tests/e2e/test_accessibility.py` | Ejecución de `@axe-core/playwright` sobre todas las vistas principales en temas `light` y `dark`, validación de foco atrapado y retorno de foco en `<dialog>`, atajos de teclado sin trampas de tabulación y regiones `aria-live`. | Cada PR de UI |

---

## 6. Suite disponible

`python manage.py test` ejecuta la suite Django. La [guía de desarrollo](../../DEVELOPMENT.md#ejecución-de-pruebas) incluye la prueba de arranque ASGI y las comprobaciones en Chrome. Las cantidades se mantienen en el [catálogo](../generated/asset-catalog.json) y los resultados por plataforma de las tareas en curso en los [archivos de fase](../roadmap/phases/).

Añade cobertura a cada componente conforme se incorpore al producto. Consulta las tareas del [backlog](../roadmap/backlog.md) para saber qué suites se añadirán en las siguientes etapas.

---

## 7. Interfaz y Kron Design System

Obligatorio para todo cambio visible. La suite Django ya ejecuta `kds.py check`.

```bash
python .agents/skills/kron-design-system/scripts/kds.py check
python tests/smoke/ui_quality.py --modules "<ruta>/node_modules" --lighthouse
python tests/smoke/desktop_window.py
```

`ui_quality.py` crea una instalación temporal con datos de ejemplo y recorre 58 pantallas en cuatro tamaños y dos temas. Falla ante cualquier regla de axe (WCAG 2.2 AA y buenas prácticas), desborde horizontal, objetivo menor de 24 px, fuente no cargada, error de consola o petición externa. Después ejecuta los flujos de teclado y formularios, entre ellos los del editor: abre seis lenguajes sin conexión ni errores de consola, guarda en el disco, resuelve conflictos y conserva codificación y finales de línea; `Ctrl+P` filtra en menos de 100 ms y respeta `.gitignore`, la comparación funciona lado a lado y en línea, la búsqueda global filtra con regex y glob, previsualiza el diff y reemplaza en varios archivos, y el Panel de Problemas recoge diagnósticos del editor y de pruebas con salto a la línea. La terminal ejecuta comandos en una shell real, se ajusta al panel, mantiene varias sesiones separadas, copia, pega, busca, se reinicia y abre en Monaco las rutas `archivo:línea` y de un traceback. `--only flujos:TEXTO` ejecuta sólo los flujos cuyo nombre contiene ese texto. Lighthouse exige 90 o más en rendimiento, accesibilidad y buenas prácticas.

`--shots <carpeta>` guarda capturas, `--report <archivo>` el resultado y `--only <pantalla>` limita la revisión durante el desarrollo. `--only flujos` ejecuta sólo los flujos.

Playwright, axe y Lighthouse se instalan fuera del repositorio (ADR-0012) y usan el Chrome del equipo:

```bash
npm install --prefix "<ruta>" --ignore-scripts playwright@1.66.0 @axe-core/playwright@4.14.1 lighthouse@13.8.0
```
