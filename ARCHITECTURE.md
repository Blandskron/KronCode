# Arquitectura de KronCode

KronCode funciona como un monolito modular Django. Uvicorn sirve la interfaz, los archivos estáticos y los eventos SSE en loopback. El chat usa el backend de inferencia dentro del proceso web. Los datos persistentes residen en SQLite.

- [Arquitectura actual](docs/architecture/current_architecture.md) para consultar módulos, rutas y flujos en funcionamiento.
- [Arquitectura objetivo](docs/architecture/target_architecture.md) para el diseño de escritorio, IDE, inferencia y agentes.
- [Índice de documentación](docs/index.md) para las decisiones, requisitos y etapas de implementación.
