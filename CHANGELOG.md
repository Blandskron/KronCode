# Changelog

Todos los cambios notables en Blandskron AI serán documentados en este archivo.

El formato está basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.0.0/).

## [1.0.0] - 2026-08-06

### Added
- **Core (Ciclos 1-3):** Inicialización del repositorio y monolito Django. Creación de documentos fundacionales, Roadmap y ADRs. Configuración de cuentas, autenticación y workspaces (`apps/projects`).
- **Chat & AI (Ciclos 4-5):** Motor de inferencia agnóstico (`apps/inference`) y modelo GGUF local. Interfaz de chat funcional y guardado de hilos conversacionales.
- **Agentes (Ciclo 6):** Arquitectura y bucle asíncrono ReAct (Thought, Action, Observation) en `apps/agents`. AI Task Worker en segundo plano.
- **Tools y Sandbox (Ciclos 7-8):** Registro dinámico de herramientas (`list_dir`, `view_file`, `replace_file_content`, `run_command`, herramientas de Git). Limitación restrictiva a un `workspace_id`.
- **Seguridad (Ciclo 9):** Defensas anti-path-traversal. Censura de secretos (`[REDACTED]`) antes de persistir logs. Registro de acciones mutantes en el módulo de auditoría (`apps/audit`).
- **Distribución (Ciclo 10-11):** Scripts de inicialización `setup` y `start` con verificación de dependencias y despliegue del AI Worker en simultáneo. Suite de pruebas con +14 casos cubiertos. Documentación pública compilada en `docs/index.md`.
