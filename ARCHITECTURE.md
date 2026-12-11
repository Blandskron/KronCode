# Arquitectura (ARCHITECTURE.md)

Este documento ofrece una vista general de la arquitectura de **Blandskron AI**.

## Visión General
Blandskron AI utiliza un enfoque de **Monolito Modular con Procesos Desacoplados**.
La base del proyecto está construida sobre **Django**. 

El sistema ejecuta dos procesos principales simultáneamente:
1. **Servidor Django ASGI en Uvicorn:** Sirve en loopback la interfaz web, la API, los eventos SSE y los archivos estáticos locales recopilados.
2. **AI Task Worker:** Los scripts conservan el proceso que atiende los trabajos de `InferenceJob`. El chat carga su backend en el proceso web y se conecta directamente a este.

## Mapa de Dominios (Apps)

- `apps/accounts`: Manejo de Usuarios, Sesiones y Preferencias.
- `apps/audit`: Registro de sesiones y ejecuciones de herramientas, con redacción de secretos y consulta en `/audit/`.
- `apps/chat`: Lógica de hilos de conversación, envío de mensajes y parsing de Markdown/Archivos.
- `apps/projects`: Manejo de los Workspaces locales, control de exclusiones `.gitignore`, escaneo de archivos.
- `apps/agents`: Sesiones de ejecución de tareas, planner, control de presupuesto y guardado de resultados.
- `apps/tools`: Implementación de las funciones (herramientas) que puede invocar el agente, con validadores robustos en Pydantic.
- `apps/inference`: Contratos y adaptadores de inferencia local que usa el chat.
- `apps/models_registry`: Inventario de los archivos GGUF instalados localmente por el usuario.

## Flujo de Inferencia
1. Usuario envía un mensaje en el Chat (Frontend Web).
2. Django guarda el mensaje en SQLite y construye una solicitud con el historial.
3. El backend de inferencia del proceso web genera la respuesta.
4. La vista de chat envía los tokens mediante SSE y guarda la respuesta final en SQLite.
