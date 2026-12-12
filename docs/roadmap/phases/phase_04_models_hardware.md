# Etapa 4 — Model & Hardware Manager

> **Estado de la Etapa:** `En progreso` (`11 SP` · 2 tareas · Hito objetivo: `v0.4.0-alpha.3`)
> **Objetivo de la Etapa:** Dotar a KronCode de un **Hardware Manager** capaz de perfilar CPU/RAM/GPU/VRAM/aceleradores reales y auto-optimizar parámetros anti-OOM con fallback a CPU, junto con el **KronCode Model Manager** gráfico para buscar y descargar modelos GGUF desde Hugging Face (con pausa/reanudación y verificación SHA-256), importar directorios externos/multi-shard, inspeccionar cabeceras GGUF de forma segura, hacer hot-swap de modelos y gestionar conexiones BYOK.

---

## Épica E4.2 — Optimización Automática, Administración de Modelos e Interfaz Gráfica
### Historia Técnica H4.2 — Auto-Tuning Anti-OOM, Hot-Swap, Benchmarks y UI del Model Manager

#### `KC-04-T05` — Servicios de `ModelManager`: exploración Hugging Face, importación externa, hot-swap sin reinicio, roles y micro-benchmark local
- **Identificador único:** `KC-04-T05`
- **Título:** Servicios de `ModelManager`: exploración Hugging Face, importación externa, hot-swap sin reinicio, roles y micro-benchmark local
- **Descripción:** Expandir `apps/models_registry` (`models.py`, `manager.py`, `hf_client.py`, `benchmark.py`) para: buscar repositorios GGUF en Hugging Face API, listar archivos/cuantizaciones/licencias, importar archivos GGUF descargados manualmente o registrar directorios externos (ej. reutilizando carpetas de LM Studio sin duplicar gigabytes), eliminar modelos de forma segura, cargar/liberar modelos de RAM/VRAM bajo demanda, cambiar de modelo en caliente (*hot-swap*), asignar modelos distintos por tarea (`Chat`, `Coding Agent`, `Fast`, `Embeddings`), ejecutar micro-benchmarks locales reproducibles y comprobar conectividad con proveedores externos BYOK.
- **Objetivo:** Completar el 100 % de la lógica de negocio del **KronCode Model Manager** (Sprint 13.1 completo + Sección 8).
- **Justificación técnica:** Permite administrar todo el ciclo de vida de modelos locales y remotos dentro de KronCode manteniendo los archivos `.gguf` fuera de Git y del directorio de instalación.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-04-T02`, `KC-04-T04`.
- **Archivos o componentes afectados:** `apps/models_registry/models.py`, `apps/models_registry/migrations/0002_*.py`, `apps/models_registry/manager.py`, `apps/models_registry/hf_client.py`, `apps/models_registry/benchmark.py`, `apps/models_registry/tests/test_model_manager.py`.
- **Cambios requeridos:** Valorar cada modelo con `plan_load` (`apps/inference/optimizer.py`). Guardar los ajustes de carga manuales, que `load()` ya admite. Modelos `LocalModel` extendido (hash, shards, capabilities JSON, license, is_external_ref, last_benchmark), `ProviderConnection` y `RoleModelBinding`; servicio de escaneo e importación sin copia para rutas externas; runner de benchmark (`seed=42`).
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
