# KronCode

*Your Code. Your Models. Your Agents.*

KronCode evoluciona Blandskron AI hacia un entorno de desarrollo asistido por IA que se ejecuta en el equipo del usuario. El repositorio cuenta con una aplicación web local sobre Django 5.2, Uvicorn y SQLite. Incluye un gestor de modelos locales y proveedores, chat, un IDE que explora, busca, reemplaza con vista previa y edita los archivos de cada workspace con Monaco, compara versiones, reúne diagnósticos en el Panel de Problemas y ofrece terminales del sistema en la carpeta del workspace, además de un agente con aprobación por paso y auditoría.

El [roadmap](docs/roadmap/ROADMAP.md) indica la etapa actual, la siguiente tarea y los hitos del editor, el launcher y los instaladores de escritorio.

## Arquitectura

KronCode es un monolito modular Django. Uvicorn sirve la interfaz, los archivos estáticos y los eventos SSE en loopback, y los datos persistentes residen en SQLite. El paquete `desktop/` prepara la instalación local, arranca el servidor embebido y abre la ventana nativa.

- [Arquitectura actual](docs/architecture/current_architecture.md): módulos, rutas y flujos en funcionamiento.
- [Arquitectura objetivo](docs/architecture/target_architecture.md): diseño de escritorio, IDE, inferencia y agentes.

## Empezar

Para preparar el entorno y abrir la aplicación local, sigue la [guía de desarrollo](DEVELOPMENT.md). Los datos, modelos y registros del usuario se mantienen en sus directorios locales.

## Documentación

- [Índice completo](docs/index.md)
- [Visión de producto](docs/product/vision.md)
- [Arquitectura actual](docs/architecture/current_architecture.md)
- [Tareas pendientes](docs/roadmap/backlog.md)
- [Contribución](CONTRIBUTING.md) y [guía para agentes](AGENTS.md)
- [Seguridad](SECURITY.md) y [cambios](CHANGELOG.md)
