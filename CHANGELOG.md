# Changelog

Todos los cambios notables en Blandskron AI serán documentados en este archivo.

El formato está basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.0.0/).

## [No publicado]

### Added
- **Interfaz (Ciclo 12):** Rediseño completo del front. Sistema de diseño con tokens en `static/css/`, modo claro y oscuro más seguimiento del sistema, iconografía SVG local (`templates/base/_icons.html`), shell de aplicación con barra lateral colapsable, y superficie conversacional con composer que crece, parada de generación y bloques de código con copiado. Sin CSS embebido en plantillas y sin emojis.
- **Inferencia:** Camino conversacional en el contrato del motor. `ChatRequest`/`ChatTurn` en `apps/inference/contracts.py` y los métodos `chat()`/`chat_stream()` en `InferenceBackend`. El backend es ahora quien aplica la plantilla de chat del modelo.
- **Backlog:** `SPRINTS.md` en la raíz, con la lógica pendiente de conectar detectada durante el rediseño (Ciclos 12-17).

### Fixed
- **Chat:** El modelo continuaba escribiendo después de responder, inventando turnos de `Usuario:`/`Asistente:` hasta agotar `max_tokens`. La vista formateaba el diálogo a mano en un formato ajeno al modelo instruct y ningún llamador definía secuencias de parada. Ahora el historial viaja como turnos con rol y `LlamaCppBackend` usa `create_chat_completion`, que aplica la plantilla embebida en el GGUF y respeta sus tokens de fin de turno. El mismo defecto estaba en `apps/agents/orchestrator.py`.
- **Inferencia:** El camino de *completion* cruda añade los tokens de fin de turno de Llama 3 al conjunto de parada, que llama.cpp no trata como EOS por sí solo. `finish_reason` se normaliza a los valores admitidos por el contrato.
- **Interfaz:** El cambio de tema en caliente dejaba colores obsoletos en los elementos con transición sobre valores resueltos vía `var()`. El coloreado de diffs se aplicaba a cualquier salida de herramienta y rompía el ajuste de línea.

## [1.0.0] - 2026-08-06

### Added
- **Core (Ciclos 1-3):** Inicialización del repositorio y monolito Django. Creación de documentos fundacionales, Roadmap y ADRs. Configuración de cuentas, autenticación y workspaces (`apps/projects`).
- **Chat & AI (Ciclos 4-5):** Motor de inferencia agnóstico (`apps/inference`) y modelo GGUF local. Interfaz de chat funcional y guardado de hilos conversacionales.
- **Agentes (Ciclo 6):** Arquitectura y bucle asíncrono ReAct (Thought, Action, Observation) en `apps/agents`. AI Task Worker en segundo plano.
- **Tools y Sandbox (Ciclos 7-8):** Registro dinámico de herramientas (`list_dir`, `view_file`, `replace_file_content`, `run_command`, herramientas de Git). Limitación restrictiva a un `workspace_id`.
- **Seguridad (Ciclo 9):** Defensas anti-path-traversal. Censura de secretos (`[REDACTED]`) antes de persistir logs. Registro de acciones mutantes en el módulo de auditoría (`apps/audit`).
- **Distribución (Ciclo 10-11):** Scripts de inicialización `setup` y `start` con verificación de dependencias y despliegue del AI Worker en simultáneo. Suite de pruebas con +14 casos cubiertos. Documentación pública compilada en `docs/index.md`.
