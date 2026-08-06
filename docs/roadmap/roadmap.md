# Roadmap del Proyecto

- **Ciclo 0 — Fundación y definición**
  - Sprint 0.1: Visión y alcance, documentos fundacionales, riesgos, ADRs.
  - Sprint 0.2: Repositorio AI-first (reglas, catálogos, formato de skills).

- **Ciclo 1 — Núcleo Django**
  - Sprint 1.1: Bootstrap reproducible (Django setup, SQLite, Instaladores OS).
  - Sprint 1.2: Autenticación, configuración local y auditoría básica.

- **Ciclo 2 — Sistema de inferencia local**
  - Sprint 2.1: Contrato del motor de inferencia independiente.
  - Sprint 2.2: Backend GGUF (integración con llama-cpp-python).
  - Sprint 2.3: Worker de IA asíncrono para procesar tareas y generaciones.

- **Ciclo 3 — Experiencia Chat**
  - Sprint 3.1: Interfaz conversacional y gestión de historiales.
  - Sprint 3.2: Streaming por WebSocket/SSE y gestión de ventana de contexto.
  - Sprint 3.3: Adjuntos e indexación simple de documentos.

- **Ciclo 4 — Gestión de proyectos**
  - Sprint 4.1: Registro de workspaces seguros.
  - Sprint 4.2: Explorador de archivos visual y búsquedas.
  - Sprint 4.3: Índice inteligente del repositorio (RAG básico).

- **Ciclo 5 — Agente de código**
  - Sprint 5.1: Orquestador del agente (estados, budget).
  - Sprint 5.2: Herramientas de solo lectura (listado, lectura, grep).
  - Sprint 5.3: Modo asistido (plan y aprobación).

- **Ciclo 6 — Edición de archivos**
  - Sprint 6.1: Herramientas de parche atómico.
  - Sprint 6.2: Experiencia visual de diff.
  - Sprint 6.3: Implementación end-to-end de una funcionalidad guiada.

- **Ciclo 7 — Ejecución y verificación (COMPLETADO)**
  - Sprint 7.1: Ejecutor de comandos controlado (sandbox local).
  - Sprint 7.2: Herramientas de testeo (pytest, check).
  - Sprint 7.3: Aislamiento (sandbox / docker opcional).

- **Ciclo 8 — Git y recuperación (COMPLETADO)**
  - Sprint 8.1: Integración con Git (status, stage, commit).
  - Sprint 8.2: Sesiones recuperables (restaurar archivos tras error).

- **Ciclo 9 — Seguridad y gobernanza (COMPLETADO)**
  - Sprint 9.1: Seguridad de archivos (path traversal preventions, secret redaction).
  - Sprint 9.2: Seguridad web (CSRF, CSP, Auth).
  - Sprint 9.3: Auditoría integral (tracking de agente).

- **Ciclo 10 — Instalación y distribución (COMPLETADO)**
  - Sprint 10.1: Instaladores automatizados para Windows.
  - Sprint 10.2: Scripts Bash multiplataforma.
  - Sprint 10.3: Flujo de primeros pasos (First Time User Experience).

- **Ciclo 11 — Calidad y lanzamiento (COMPLETADO)**
  - Sprint 11.1: Pruebas automatizadas (Unit, E2E, Seguridad).
  - Sprint 11.2: Documentación pública estática.
  - Sprint 11.3: Lanzamiento oficial v1.0.
