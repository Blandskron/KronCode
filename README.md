# Blandskron AI

Blandskron AI es una plataforma de inteligencia artificial local, descargable y autoalojada, construida principalmente con Django. Permite iniciar sesión y utilizar un modelo local tanto como asistente conversacional como agente de programación capaz de analizar repositorios, crear y editar archivos, ejecutar validaciones y administrar cambios mediante Git.

## Principios Fundamentales
- **Local-first:** Tus modelos, repositorios, y chats viven en tu máquina.
- **Django-first:** Monolito modular basado en Django.
- **AI-first:** Todo el repositorio está documentado de tal manera que agentes autónomos de IA puedan comprenderlo sin alucinar (ver `AGENTS.md`).
- **Human-friendly:** A pesar de ser AI-first, la arquitectura y documentación sigue siendo amigable para desarrolladores humanos.
- **Secure-by-design:** Ejecución de código y acceso a archivos fuertemente restringido mediante workspaces y catálogos cerrados.
- **Replaceable Inference:** Agnóstico del motor. GGUF por defecto, intercambiable en el futuro.

## Documentación Principal
- [AGENTS.md](./AGENTS.md): El punto de entrada para agentes autónomos que trabajan en este repositorio.
- [ARCHITECTURE.md](./ARCHITECTURE.md): Diseño arquitectónico y mapa de dominios del sistema.
- [docs/product/vision_y_alcance.md](./docs/product/vision_y_alcance.md): Visión del producto y alcance.
- [CONTRIBUTING.md](./CONTRIBUTING.md): Guía para contribuir en el proyecto.
- [DEVELOPMENT.md](./DEVELOPMENT.md): Instrucciones para configuración del entorno local.
- [SECURITY.md](./SECURITY.md): Políticas y restricciones de seguridad.
