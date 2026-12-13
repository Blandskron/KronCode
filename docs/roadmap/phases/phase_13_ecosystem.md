# Etapa 13 — Ecosystem Evolution

> **Estado de la Etapa:** `Por hacer` (`18 SP` · 4 tareas · Hito objetivo: `v1.1.0+`)
> **Objetivo de la Etapa:** Expandir KronCode tras su versión estable `v1.0.0` mediante capacidades opcionales y contratos desacoplados (*Plugin Ports*): exposición opt-in como **Servidor MCP local**, adaptadores para todo el **Ecosistema Kron** (**`Agnara`**, **`KronForge`**, **`KronShield`**, **`KronDocs`**, **`KronPlan`**, **`KronLearn`**) y validación experimental de backends adicionales de aceleración como **Intel SYCL**, garantizando siempre que KronCode continúe funcionando con total independencia.

---

## Épica E13.1 — Servidor MCP Opcional e Interoperabilidad del Ecosistema Kron
### Historia Técnica H13.1 — Exposición Controlada de Contexto y Puertos de Adaptador Desacoplados

#### `KC-13-T01` — Exposición opcional (opt-in local) de KronCode como Servidor MCP para compartir el `Context Engine` con herramientas autorizadas
- **Identificador único:** `KC-13-T01`
- **Título:** Exposición opcional (opt-in local) de KronCode como Servidor MCP para compartir el `Context Engine` con herramientas autorizadas
- **Descripción:** Implementar `apps/skills_mcp/mcp_server.py` (**desactivado por defecto**, activable explícitamente por el usuario por workspace): expone un endpoint MCP local (`stdio` vía comando CLI `kroncode mcp-serve --workspace <id>` o `Streamable HTTP` en loopback autenticado con token dedicado en `keyring`) que ofrece herramientas seguras de solo lectura del `Context Engine` (`search_symbols`, `repomap`, `hybrid_code_search`, `get_architecture_profile`) a otros clientes MCP locales del usuario, pasando estrictamente por `PrivacyGuard` y `AuditEngine`.
- **Objetivo:** Convertir a KronCode no solo en consumidor sino también en proveedor soberano de inteligencia de repositorios para el ecosistema local del desarrollador.
- **Justificación técnica:** Cumple la evaluación y planificación futura de KronCode como servidor MCP de la Sección 15 (`ADR-0011`).
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-09-T04`, `KC-12-T01`.
- **Archivos o componentes afectados:** `apps/skills_mcp/mcp_server.py`, `apps/skills_mcp/views.py`, `tests/security/test_mcp_server.py`.
- **Cambios requeridos:** Servidor JSON-RPC MCP de solo lectura, generación/revocación de token de cliente local y registro en `/audit/` de cada consulta externa recibida.
- **Riesgos:** Fuga de código si se expusiera sin token en HTTP loopback (exigir siempre `Authorization: Bearer <mcp_local_token>` o invocación directa `stdio` iniciada por el usuario).
- **Consideraciones de seguridad:** Solo expone primitivas `R0` filtradas por `PrivacyGuard` (jamás expone `run_command` ni escritura de archivos por defecto a clientes externos).
- **Criterios de aceptación:** Desactivado de fábrica (`0` puertos/rutas activas); al activarse, un cliente MCP con token válido consulta símbolos/búsqueda del workspace respetando `PrivacyGuard` y una petición sin token recibe `401`.
- **Pruebas requeridas:** Tests de cliente↔servidor MCP propio, autenticación por token, bloqueo de `.env` y auditoría.
- **Evidencias esperadas:** `pytest tests/security/test_mcp_server.py` en verde.
- **Definition of Done:** Cumple `ADR-0011` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P2`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Agentic AI Architect`, `Cybersecurity Engineer`, `Python/Django Engineer`.

#### `KC-13-T02` — Arquitectura formal de *Plugin Ports* y adaptadores opcionales para `KronForge` y `Agnara`
- **Identificador único:** `KC-13-T02`
- **Título:** Arquitectura formal de *Plugin Ports* y adaptadores opcionales para `KronForge` (sincronización bidireccional de catálogos/skills) y `Agnara`
- **Descripción:** Implementar `apps/core/ecosystem_ports.py` definiendo interfaces abstractas de extensión (*Hexagonal Ports*) sin dependencias externas obligatorias, junto con dos adaptadores opcionales activables cuando el usuario tenga instalados o conectados dichos proyectos: **1) `KronForgeAdapter`** (ejecuta protocolos de auditoría documental de `KronForge`, valida catálogos JSON Schema extendidos y genera `llms.txt`/activos *agents-first* en el workspace del usuario) y **2) `AgnaraBridgeAdapter`** (permite delegar u orquestar capacidades `Capability` definidas en un entorno Python 3.14+ con `Agnara` a través de contrato IPC/MCP/HTTP local sin acoplar el runtime Python del binario Desktop de KronCode).
- **Objetivo:** Materializar la sinergia natural entre KronCode, `KronForge` y `Agnara` preservando el 100 % de independencia y estabilidad del núcleo.
- **Justificación técnica:** Resuelve con elegancia la diferencia de versión de runtime Python (KronCode Desktop congelado estable vs proyectos del usuario en Python 3.14+ usando `Agnara`, ver `docs/product/benchmark.md` sección 6.3.4 y `ADR-0011`).
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-09-T02`, `KC-10-T01`.
- **Archivos o componentes afectados:** `apps/core/ecosystem_ports.py`, `apps/skills_mcp/adapters/kronforge_adapter.py`, `apps/agents/adapters/agnara_bridge.py`, `tests/integration/test_kron_adapters.py`.
- **Cambios requeridos:** Registro perezoso de adaptadores, detección no intrusiva y panel *"Ecosistema Kron"* en Ajustes mostrando qué integraciones opcionales están activas.
- **Riesgos:** Acoplamiento accidental a APIs internas cambiantes de proyectos hermanos (versionar explícitamente el contrato JSON/MCP entre KronCode y cada adaptador).
- **Consideraciones de seguridad:** Toda acción originada desde un flujo `Agnara` hacia archivos del workspace atraviesa igualmente el `PermissionEngine` y `CheckpointManager` de KronCode.
- **Criterios de aceptación:** KronCode opera al 100 % sin `KronForge` ni `Agnara` presentes; cuando se conectan los adaptadores, sincroniza catálogos/skills de `KronForge` e invoca capacidades de `Agnara` respetando permisos y auditoría.
- **Pruebas requeridas:** Tests en ausencia total de los paquetes externos y tests de contrato con mocks verificados de `KronForge` y `Agnara`.
- **Evidencias esperadas:** `pytest tests/integration/test_kron_adapters.py` en verde.
- **Definition of Done:** Cumple Sección 19, `ADR-0011` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P2`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Software Architect`, `Agentic AI Architect`, `Python/Django Engineer`.

#### `KC-13-T03` — Conectores contractuales opcionales para `KronShield`, `KronDocs`, `KronPlan` y `KronLearn` (sin acoplamiento obligatorio)
- **Identificador único:** `KC-13-T03`
- **Título:** Conectores contractuales opcionales para `KronShield`, `KronDocs`, `KronPlan` y `KronLearn` (sin acoplamiento obligatorio)
- **Descripción:** Definir e implementar en `apps/core/ecosystem_connectors/` los contratos de intercambio estándar (basados en artefactos JSON Schema / Markdown / MCP local) para las cuatro herramientas complementarias del ecosistema Kron:
  - **`KronShield` (Auditoría de Seguridad):** Puerto `SecurityScannerPort` que alimenta hallazgos externos directamente al Panel de Problemas y al rol `Security` del sistema multiagente.
  - **`KronDocs` (Gestión de Conocimiento):** Puerto `KnowledgeSourcePort` que indexa colecciones documentales locales dentro del `Context Engine` y sincroniza el rol `Documentation`.
  - **`KronPlan` (Planificación):** Puerto `PlanningSyncPort` que importa/exporta `AgentPlan` y tareas en formato Fibonacci/BLANDSKRON (`Por hacer → En progreso → Presentar → Terminado`).
  - **`KronLearn` (Aprendizaje Asistido):** Puerto `MentorPort` que habilita un perfil pedagógico opcional sobre `Ask Mode` (explicación guiada paso a paso del código sin resolver la tarea automáticamente cuando el usuario estudia).
- **Objetivo:** Preparar a KronCode como estación central interoperable de toda la suite BLANDSKRON sin convertirla en un monolito acoplado a proyectos externos.
- **Justificación técnica:** Cumple íntegramente la Sección 19 de la misión mediante arquitectura de puertos y adaptadores.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-13-T02`.
- **Archivos o componentes afectados:** `apps/core/ecosystem_connectors/*.py`, `docs/architecture/kron_ecosystem_contracts.md`, `tests/integration/test_ecosystem_ports.py`.
- **Cambios requeridos:** Esquemas Pydantic v2 versionados para los 4 contratos e implementación de adaptadores locales basados en archivos/MCP.
- **Riesgos:** Ninguno para la estabilidad de KronCode al ser puertos 100 % opcionales y desacoplados.
- **Consideraciones de seguridad:** Validación estricta Pydantic de cualquier archivo/payload importado desde conectores externos y sujeción a `Workspace Trust`.
- **Criterios de aceptación:** Los 4 puertos están documentados con JSON Schema, probados con adaptadores de referencia y KronCode mantiene `0` dependencias externas obligatorias hacia dichos repositorios.
- **Pruebas requeridas:** Pruebas de contrato de importación/exportación para los 4 puertos (`KronShield`, `KronDocs`, `KronPlan`, `KronLearn`).
- **Evidencias esperadas:** `pytest tests/integration/test_ecosystem_ports.py` en verde.
- **Definition of Done:** Cumple Sección 19 y `DoD-01` a `DoD-10`.
- **Prioridad:** `P3`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Software Architect`, `Technical Product Owner`, `Python/Django Engineer`.

#### `KC-13-T04` — Evaluación y soporte opcional validado de aceleración Intel SYCL (oneAPI) y arnés de regresión de largo plazo
- **Identificador único:** `KC-13-T04`
- **Título:** Evaluación y soporte opcional validado de aceleración Intel SYCL (oneAPI) y arnés de regresión de largo plazo
- **Descripción:** Incorporar en `HardwareManager` y `LlamaServerAdapter` detección verificable del entorno Intel oneAPI (`sycl-ls` / variables oneAPI válidas en el host) para habilitar opcionalmente el *runtime pack* `llama-server` compilado con **SYCL** en GPUs Intel Arc / Data Center Max (manteniendo **Vulkan** como backend predeterminado ligero para GPUs Intel donde oneAPI no esté instalado), junto con un panel histórico local de benchmarks en `ModelManager` para comparar regresiones de velocidad/memoria entre distintas versiones de `llama.cpp` y cuantizaciones a lo largo del tiempo.
- **Objetivo:** Maximizar el aprovechamiento de hardware Intel especializado sin inflar el instalador para el resto de usuarios ni declarar compatibilidad no validada.
- **Justificación técnica:** Cumple la directriz de la Sección 9 sobre Intel SYCL (*"cuando resulte viable"* y *"no declares compatibilidad con hardware que no haya sido validado"*).
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-04-T04`, `KC-12-T01`.
- **Archivos o componentes afectados:** `apps/core/hardware.py`, `apps/models_registry/benchmark.py`, `docs/distribution/packaging_strategy.md` (sección 5), `apps/core/tests/test_sycl_detection.py`.
- **Cambios requeridos:** Sonda `detect_intel_sycl()` con `shell=False`, fallback inmediato `SYCL → Vulkan → CPU` y comparador histórico de corridas de benchmark en SQLite local.
- **Riesgos:** Incompatibilidad de versiones del runtime oneAPI del usuario con el binario `llama-server-sycl` (si el test rápido de carga falla, cae en < 1 s a `Vulkan` o `CPU` informando la versión requerida de oneAPI).
- **Consideraciones de seguridad:** Mismos controles `SHA-256` en descarga de runtime pack y aislamiento de proceso.
- **Criterios de aceptación:** Solo ofrece el backend SYCL cuando `sycl-ls` confirma dispositivos compatibles funcionales, hace fallback limpio a Vulkan/CPU ante error y guarda comparativas históricas locales de rendimiento.
- **Pruebas requeridas:** Tests con sondas SYCL válidas/inválidas/ausentes y fallback automático a Vulkan/CPU.
- **Evidencias esperadas:** `pytest apps/core/tests/test_sycl_detection.py` en verde.
- **Definition of Done:** Cumple Sección 9 y `DoD-01` a `DoD-10`.
- **Prioridad:** `P3`
- **Story Points:** `3` (`M`)
- **Skills requeridas:** `LLM Local Specialist`, `QA Engineer`.
