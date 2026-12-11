# Estrategia Integral de Pruebas — KronCode

> **Documento:** Arquitectura de Pruebas Automatizadas (17 Categorías de Verificación)
> **Versión:** 1.0 (Etapa 0 — Discovery & Architecture)
> **Fecha:** 2026-12-10

---

## 1. Pirámide y Taxonomía de Pruebas de KronCode

KronCode adopta **`pytest` + `pytest-django` + `pytest-asyncio`** (compatible hacia atrás con `python manage.py test` durante la transición de la Etapa 1) complementado con **`Playwright`** en CI para flujos E2E de interfaz IDE/accesibilidad/offline, sin exigir ninguna dependencia de test en el binario distribuido al usuario final.

```mermaid
flowchart TB
    E2E["Nivel 4: E2E Desktop, Clean Install, Upgrade, Offline & Accessibility\n(Playwright + Subprocess Launcher Harness en Matriz Windows/Linux/macOS)"]
    AGT["Nivel 3: Pruebas Agénticas, Cancelación, Recuperación, Memoria y Rendimiento\n(DeterministicMockAdapter + Tiny-GGUF Fixture + Fault Injection)"]
    INT["Nivel 2: Integración ASGI, Contratos de Inferencia, Tool Calling, PTY y SQLite WAL\n(HTTP/SSE/WebSocket reales sobre loopback)"]
    UNIT["Nivel 1: Unitarias + Seguridad Estática AST + Fuzzing de Rutas/Secretos/GGUF\n(< 10 segundos en cada guardado/commit)"]

    UNIT --> INT --> AGT --> E2E
```

---

## 2. Especificación de las 17 Categorías de Pruebas Requeridas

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

## 3. Suite disponible

`python manage.py test` ejecuta la suite Django. La [guía de desarrollo](../../DEVELOPMENT.md#ejecución-de-pruebas) incluye la prueba de arranque ASGI y las comprobaciones en Chrome. Las cantidades se mantienen en el [catálogo](../generated/asset-catalog.json) y los resultados por plataforma en las [evidencias de Foundation](../roadmap/phases/phase_01_foundation.md).

Añade cobertura a cada componente conforme se incorpore al producto. Consulta las tareas del [backlog](../roadmap/backlog.md) para saber qué suites se añadirán en las siguientes etapas.
