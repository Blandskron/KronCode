# Etapa 4 — Model & Hardware Manager

> **Estado de la Etapa:** `En progreso` (`31 SP` · 6 tareas · Hito objetivo: `v0.4.0-alpha.3`)
> **Objetivo de la Etapa:** Dotar a KronCode de un **Hardware Manager** capaz de perfilar CPU/RAM/GPU/VRAM/aceleradores reales y auto-optimizar parámetros anti-OOM con fallback a CPU, junto con el **KronCode Model Manager** gráfico para buscar y descargar modelos GGUF desde Hugging Face (con pausa/reanudación y verificación SHA-256), importar directorios externos/multi-shard, inspeccionar cabeceras GGUF de forma segura, hacer hot-swap de modelos y gestionar conexiones BYOK.

---

## Épica E4.1 — Inspección Segura de GGUF, Descargas Resilientes y Perfilado de Hardware
### Historia Técnica H4.1 — Inspector Binario, Download Manager HTTP Range y Hardware Manager Anti-OOM

#### `KC-04-T01` — Implementar `gguf_inspector.py`: lector binario de cabeceras GGUF, multi-shard y escáner anti-SSTI Jinja
- **Identificador único:** `KC-04-T01`
- **Título:** Implementar `gguf_inspector.py`: lector binario de cabeceras GGUF, multi-shard y escáner anti-SSTI Jinja
- **Descripción:** Construir en `apps/models_registry/gguf_inspector.py` un parser binario ligero en Python puro (`struct`, sin cargar tensores en memoria) para formato GGUF v2/v3 que extraiga en milisegundos arquitectura, parámetros, cuantización, `context_length`, `block_count`, licencia, `tokenizer.chat_template`, soporte de herramientas/visión declarado y agrupación automática de archivos *multi-shard* (`*-00001-of-0000N.gguf`), incorporando un analizador de seguridad sobre `chat_template` contra payloads SSTI (`CVE-2024-34359`).
- **Objetivo:** Conocer las capacidades, requerimientos de memoria y seguridad real de cualquier archivo `.gguf` antes de intentar cargarlo.
- **Justificación técnica:** Evita depender de nombres de archivo ambiguos y mitiga la amenaza `TM-08` (Modelos GGUF maliciosos).
- **Estado:** `Presentar` (2026-12-12)
- **Dependencias:** `KC-01-T01` (paralelizable con `KC-04-T02` y `KC-04-T03`).
- **Archivos o componentes afectados:** `apps/models_registry/gguf_inspector.py`, `apps/models_registry/tests/test_gguf_inspector.py`.
- **Cambios requeridos:** Lector de *magic bytes* `GGUF`, tabla KV tipada GGUF (strings, arrays, enteros, floats con límites estrictos de longitud anti-DoS), detector de conjuntos multi-shard completos/incompletos y validador de plantillas Jinja.
- **Riesgos:** Archivos corruptos o truncados con contadores KV gigantescos que intenten agotar RAM al leer la cabecera (mitigado imponiendo límites duros de lectura de cabecera < 16 MB y contadores máximos).
- **Consideraciones de seguridad:** Marcar como `quarantined / unsafe_template` cualquier GGUF cuyo `chat_template` contenga accesos a atributos internos Python (`__class__`, `__subclasses__`, `__globals__`, `__builtins__`, `popen`).
- **Criterios de aceptación:** Extrae metadatos exactos de cabeceras GGUF v2/v3 sintéticas y reales en < 30 ms, detecta si falta la parte `00002-of-00003` de un modelo dividido y bloquea cabeceras truncadas o con SSTI Jinja.
- **Pruebas requeridas:** Fuzzing/unit tests con cabeceras binarias GGUF válidas, multi-shard, truncadas y con payload `CVE-2024-34359`.
- **Evidencias esperadas:** `pytest apps/models_registry/tests/test_gguf_inspector.py` en verde.
- **Definition of Done:** Cumple `SEC-SUP-01` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `LLM Local Specialist`, `Cybersecurity Engineer`, `Python/Django Engineer`.
- **Evidencias obtenidas:** `python manage.py test apps.models_registry` en verde (22 pruebas, Windows 11). Con un GGUF real (Qwen2.5 1.5B Instruct Q4_K_M, 151.936 tokens de vocabulario) los metadatos son correctos.
- **Pendiente para `Terminado`:** la lectura de ese archivo tarda unos 30 ms en el mejor caso y entre 40 y 50 ms de mediana en un i7-1165G7, por encima del criterio de < 30 ms. Recorrer el vocabulario cadena a cadena en Python puro cuesta ya unos 25 ms. Hay que aceptar ese tiempo o cambiar el método.

#### `KC-04-T02` — Construir `DownloadManager` asíncrono con pausa/reanudación HTTP `Range`, chequeo de disco y verificación `SHA-256`
- **Identificador único:** `KC-04-T02`
- **Título:** Construir `DownloadManager` asíncrono con pausa/reanudación HTTP `Range`, chequeo de disco y verificación `SHA-256`
- **Descripción:** Implementar `apps/runtime/downloader.py` y modelo `DownloadTask`: descargas asíncronas por streaming en bloques de 1 MB con `httpx`, soporte de token Hugging Face desde `keyring` para repositorios privados/restringidos (*gated*), pre-validación de espacio libre en disco, archivos parciales `.part` con estado persistido para **pausar, reanudar** (incluso tras reiniciar KronCode) y **cancelar**, emisión de progreso/velocidad/ETA por SSE y cálculo/verificación obligatoria de `SHA-256` antes de activar el archivo en `user_data_dir/models/`.
- **Objetivo:** Permitir descargar modelos de 2 GB a 40+ GB con fiabilidad industrial directamente desde KronCode sin herramientas externas.
- **Justificación técnica:** Una caída de red al 92 % de una descarga de 15 GB no puede obligar al usuario a empezar desde cero, y un binario sin verificar hash no puede ejecutarse.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-02-T03`, `KC-03-T01`.
- **Archivos o componentes afectados:** `apps/runtime/downloader.py`, `apps/runtime/models.py`, `apps/runtime/migrations/0002_*.py`, `apps/runtime/tests/test_downloader.py`.
- **Cambios requeridos:** Máquina de estados `queued → downloading → paused → verifying → completed / failed / cancelled`, manejo de respuestas `206 Partial Content` y re-hash incremental al reanudar.
- **Riesgos:** Servidores o proxies que ignoren `Range` y devuelvan `200 OK` completo (detectar código `200` vs `206` para reiniciar offset desde 0 sin corromper el archivo).
- **Consideraciones de seguridad:** Validar nombre de archivo destino con `CanonicalPathGuard` dentro del directorio de modelos autorizado y eliminar archivo si el `SHA-256` final difiere del esperado.
- **Criterios de aceptación:** Una descarga cortada a la mitad se pausa, persiste bytes en `.part`, se reanuda con cabecera `Range` completando exactamente el `SHA-256` original; si falta espacio en disco o el hash no coincide, aborta con mensaje claro.
- **Pruebas requeridas:** Tests con servidor HTTP local de pruebas soportando `Range: bytes=`, corte simulado de conexión, hash corrupto y disco insuficiente simulado.
- **Evidencias esperadas:** `pytest apps/runtime/tests/test_downloader.py` en verde.
- **Definition of Done:** Cumple `RF-MOD-01`, `SEC-SUP-01` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Python/Django Engineer`, `Desktop Application Engineer`, `Cybersecurity Engineer`.

#### `KC-04-T03` — Construir `HardwareManager`: detección real CPU/RAM/GPU/VRAM/Unificada (CUDA, Vulkan, ROCm, Metal) sin PyTorch
- **Identificador único:** `KC-04-T03`
- **Título:** Construir `HardwareManager`: detección real CPU/RAM/GPU/VRAM/Unificada (CUDA, Vulkan, ROCm, Metal) sin PyTorch
- **Descripción:** Implementar `apps/core/hardware.py` (`HardwareManager`) capaz de inventariar SO, arquitectura (`x86_64`, `arm64`), núcleos físicos vs lógicos, flags SIMD (`AVX2`, `AVX512`, `NEON`), RAM total/disponible, espacio libre en disco, GPUs dedicadas/integradas, VRAM total/libre (vía `nvml`/`nvidia-smi`, `vulkaninfo`/`llama-server --list-devices`, `rocm-smi`/`amd-smi` con `shell=False`) y memoria unificada en Apple Silicon (`Metal`), marcando únicamente como disponibles los backends realmente validados en el host.
- **Objetivo:** Proveer telemetría exacta del hardware local en < 300 ms sin empaquetar PyTorch.
- **Justificación técnica:** Base indispensable para recomendar modelos compatibles y calcular parámetros seguros de inferencia (`RF-HW-01`).
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-01-T04`.
- **Archivos o componentes afectados:** `apps/core/hardware.py`, `apps/core/views.py`, `apps/core/tests/test_hardware.py`.
- **Cambios requeridos:** Detectores modulares con caché TTL corto (para memoria libre dinámica) y degradación segura a perfil `CPU-Only` si ninguna herramienta de GPU está presente.
- **Riesgos:** Comandos `nvidia-smi` o `vulkaninfo` colgados en drivers defectuosos (aplicar timeout estricto de `2.0 s` y `shell=False`).
- **Consideraciones de seguridad:** No declarar jamás compatibilidad con hardware o aceleradores (ej. SYCL o ROCm) cuyo runtime no haya respondido positivamente a la sonda real en el equipo.
- **Criterios de aceptación:** Devuelve `HardwareProfile` tipado con datos reales verificados en el host actual y maneja limpiamente la ausencia de GPU o drivers en entornos CI virtuales.
- **Pruebas requeridas:** Tests unitarios con salidas reales mockeadas de Windows/CUDA, Linux/ROCm, Windows/Vulkan, macOS/Apple Silicon y Laptop CPU-only, más ejecución real sobre el host actual.
- **Evidencias esperadas:** `pytest apps/core/tests/test_hardware.py` en verde.
- **Definition of Done:** Cumple `RF-HW-01` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `LLM Local Specialist`, `Desktop Application Engineer`, `Python/Django Engineer`.

---

## Épica E4.2 — Optimización Automática, Administración de Modelos e Interfaz Gráfica
### Historia Técnica H4.2 — Auto-Tuning Anti-OOM, Hot-Swap, Benchmarks y UI del Model Manager

#### `KC-04-T04` — Motor de auto-configuración anti-OOM (`n_ctx`, `n_gpu_layers`, `n_threads`, KV cache), recomendaciones y fallback automático a CPU
- **Identificador único:** `KC-04-T04`
- **Título:** Motor de auto-configuración anti-OOM (`n_ctx`, `n_gpu_layers`, `n_threads`, KV cache), recomendaciones y fallback automático a CPU
- **Descripción:** Implementar `apps/inference/optimizer.py` que cruza los metadatos de `gguf_inspector` con `HardwareProfile` para calcular automáticamente `n_threads` (núcleos físicos óptimos), `n_gpu_layers` (offload total o parcial proporcional a VRAM), `n_ctx`, `n_batch`, `mmap`, cuantización de caché KV y límites de memoria; clasifica cada modelo en catálogo/Hugging Face (*Óptimo*, *Híbrido*, *Riesgo OOM*), bloquea preventivamente cargas que superarían la memoria física e implementa en `LlamaServerAdapter` la estrategia de **fallback automático a CPU** si falla la inicialización del backend GPU.
- **Objetivo:** Evitar congelamientos por falta de memoria y maximizar los tokens/segundo sin exigir al usuario ser experto en parámetros de `llama.cpp`.
- **Justificación técnica:** Mitiga directamente el riesgo `RSK-03` y cumple la Sección 9 de la misión.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-03-T02`, `KC-04-T01`, `KC-04-T03`.
- **Archivos o componentes afectados:** `apps/inference/optimizer.py`, `apps/inference/backends/llama_server.py`, `apps/inference/backends/llamacpp.py`, `apps/inference/tests/test_optimizer_fallback.py`.
- **Cambios requeridos:** Calculadora exacta de bytes de KV Cache por capa/arquitectura, perfiles automáticos con posibilidad de override experto con advertencia visual, y reintento controlado GPU → CPU.
- **Riesgos:** Sobreestimar VRAM libre cuando otras aplicaciones gráficas la consumen en paralelo (aplicar margen de reserva de seguridad del 12 % en VRAM y 25 % en RAM del sistema).
- **Consideraciones de seguridad:** Impedir DoS local sobre el equipo del desarrollador al intentar abrir modelos desproporcionados (ej. un 70B Q8 en una laptop de 16 GB).
- **Criterios de aceptación:** Calcula `n_gpu_layers` completo para un modelo de 4.7 GB en 8 GB VRAM, offload parcial en 4 GB VRAM, bloquea un modelo de 24 GB en 8 GB RAM sin GPU y, ante fallo simulado de CUDA/Vulkan, reintenta y levanta exitosamente en CPU notificando el evento.
- **Pruebas requeridas:** Matriz parametrizada de tests sobre los 4 perfiles de hardware de `compatibility_matrix.md` + test de inyección de fallo GPU → fallback CPU.
- **Evidencias esperadas:** Suite `test_optimizer_fallback.py` pasando al 100 %.
- **Definition of Done:** Cumple `RF-HW-02` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `LLM Local Specialist`, `AI Engineer`.

#### `KC-04-T05` — Servicios de `ModelManager`: exploración Hugging Face, importación externa, hot-swap sin reinicio, roles y micro-benchmark local
- **Identificador único:** `KC-04-T05`
- **Título:** Servicios de `ModelManager`: exploración Hugging Face, importación externa, hot-swap sin reinicio, roles y micro-benchmark local
- **Descripción:** Expandir `apps/models_registry` (`models.py`, `manager.py`, `hf_client.py`, `benchmark.py`) para: buscar repositorios GGUF en Hugging Face API, listar archivos/cuantizaciones/licencias, importar archivos GGUF descargados manualmente o registrar directorios externos (ej. reutilizando carpetas de LM Studio sin duplicar gigabytes), eliminar modelos de forma segura, cargar/liberar modelos de RAM/VRAM bajo demanda, cambiar de modelo en caliente (*hot-swap*), asignar modelos distintos por tarea (`Chat`, `Coding Agent`, `Fast`, `Embeddings`), ejecutar micro-benchmarks locales reproducibles y comprobar conectividad con proveedores externos BYOK.
- **Objetivo:** Completar el 100 % de la lógica de negocio del **KronCode Model Manager** (Sprint 13.1 completo + Sección 8).
- **Justificación técnica:** Permite administrar todo el ciclo de vida de modelos locales y remotos dentro de KronCode manteniendo los archivos `.gguf` fuera de Git y del directorio de instalación.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-04-T02`, `KC-04-T04`.
- **Archivos o componentes afectados:** `apps/models_registry/models.py`, `apps/models_registry/migrations/0002_*.py`, `apps/models_registry/manager.py`, `apps/models_registry/hf_client.py`, `apps/models_registry/benchmark.py`, `apps/models_registry/tests/test_model_manager.py`.
- **Cambios requeridos:** Modelos `LocalModel` extendido (hash, shards, capabilities JSON, license, is_external_ref, last_benchmark), `ProviderConnection` y `RoleModelBinding`; servicio de escaneo e importación sin copia para rutas externas; runner de benchmark (`seed=42`).
- **Riesgos:** Al eliminar un modelo registrado como referencia externa (`is_external_ref=True`), por defecto solo debe desvincularse del registro salvo que el usuario marque explícitamente *"Borrar también el archivo físico del disco"*.
- **Consideraciones de seguridad:** Prohibir eliminación física de archivos fuera de carpetas gestionadas sin doble confirmación explícita; asegurar que `.gitignore` mantenga excluidos `*.gguf` y `models/`.
- **Criterios de aceptación:** Escanea y registra GGUF existentes en disco con sus metadatos reales, importa rutas externas, cambia el modelo cargado en memoria sin reiniciar Django, mide TTFT/tok/s en benchmark y valida conectividad de proveedores remotos.
- **Pruebas requeridas:** Tests completos de búsqueda HF mockeada, importación local/externa/multi-shard, desvinculación vs borrado físico, hot-swap y test de conexión de proveedores.
- **Evidencias esperadas:** `pytest apps/models_registry/tests/test_model_manager.py` en verde.
- **Definition of Done:** Cumple `RF-MOD-01` a `RF-MOD-03` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `3` (`M`)
- **Skills requeridas:** `AI Engineer`, `Python/Django Engineer`, `LLM Local Specialist`.

#### `KC-04-T06` — Interfaz gráfica completa de KronCode Model Manager, Provider Settings y panel de Hardware en vivo
- **Identificador único:** `KC-04-T06`
- **Título:** Interfaz gráfica completa de KronCode Model Manager, Provider Settings y panel de Hardware en vivo
- **Descripción:** Construir las vistas, endpoints JSON/SSE, plantillas Django y módulo JS `static/js/ide/model-manager.js` respetando el sistema de diseño BLANDSKRON para las 4 pestañas del administrador: **1) Mis Modelos Locales** (estado en memoria Cargar/Liberar, ficha de cuantización/contexto/licencia, ajustes de `n_ctx`/`n_gpu_layers` con indicador anti-OOM, botón Benchmark y eliminación segura), **2) Explorar y Descargar (Hugging Face)** (buscador GGUF, selector de cuantización con semáforo de compatibilidad de hardware, cola de descargas en vivo con Pausa/Reanudar/Cancelar, velocidad y barra de progreso), **3) Asignación por Tareas** (`Chat`, `Agente`, `Rápido`, `Embeddings`) y **4) Proveedores & API Keys** (gestión BYOK/BYOE en `keyring` con botón *"Comprobar conexión"* e indicador claro Local vs Remoto).
- **Objetivo:** Brindar una experiencia visual al nivel de LM Studio integrada nativamente dentro de KronCode.
- **Justificación técnica:** Conecta toda la potencia de las Etapas 3 y 4 con el usuario final sin requerir editar archivos `.env` ni usar la terminal.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-04-T05`, `KC-03-T05`.
- **Archivos o componentes afectados:** `apps/models_registry/views.py`, `apps/models_registry/urls.py`, `config/urls.py`, `templates/models_registry/*.html`, `static/js/ide/model-manager.js`, `static/kds/` (componentes específicos si se requieren), `apps/models_registry/tests/test_views.py`.
- **Cambios requeridos:** Rutas y vistas autenticadas, stream SSE de progreso de descargas, formularios accesibles con diálogos nativos `<dialog>` y enmascaramiento total de API keys (nunca devolver la clave guardada en el HTML).
- **Riesgos:** En modo completamente offline, la pestaña Hugging Face debe detectar limpiamente la falta de red y mostrar un estado vacío amigable invitando a usar *"Importar archivo o carpeta GGUF local"* sin errores JS ni bloqueos.
- **Consideraciones de seguridad:** Las API keys enviadas por POST viajan solo a `127.0.0.1` con CSRF y nunca se re-renderizan en el DOM (solo estado *"Configurada en Keyring · `sk-...xxxx`"* y botón *"Eliminar clave"*).
- **Criterios de aceptación:** El usuario puede gestionar todo el ciclo (explorar HF, pausar/reanudar descarga, importar GGUF con diálogo nativo, cargar/liberar de memoria, ver RAM/VRAM ocupada, asignar roles, correr benchmark y probar API keys) desde la interfaz accesible en temas claro y oscuro.
- **Pruebas requeridas:** Pruebas de vistas Django, permisos CSRF, enmascaramiento de secretos y degradación elegante de la pestaña HF cuando no hay conexión a Internet.
- **Evidencias esperadas:** Suite `apps/models_registry/tests/` completa en verde.
- **Definition of Done:** Cumple `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `8` (`XL`)
- **Skills requeridas:** `UX/UI Engineer`, `Python/Django Engineer`, `AI Engineer`.
