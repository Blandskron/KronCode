# Arquitectura (ARCHITECTURE.md)

Este documento ofrece una vista general de la arquitectura de **Blandskron AI**.

## Visión General
Blandskron AI utiliza un enfoque de **Monolito Modular con Procesos Desacoplados**.
La base del proyecto está construida sobre **Django**. 

El sistema ejecuta dos procesos principales simultáneamente:
1. **Django ASGI Web Server:** Sirve la interfaz web, API, WebSockets (vía Channels) y maneja la base de datos principal.
2. **AI Task Worker:** Un proceso en background (lanzado con `python manage.py run_ai_worker`) que inicializa y mantiene cargado el modelo GGUF en memoria. Procesa la cola de peticiones de inferencia enviadas desde el servidor web.

## Mapa de Dominios (Apps)

- `apps/accounts`: Manejo de Usuarios, Sesiones y Preferencias.
- `apps/audit`: Log inmutable de todas las acciones del usuario y del agente.
- `apps/chat`: Lógica de hilos de conversación, envío de mensajes y parsing de Markdown/Archivos.
- `apps/projects`: Manejo de los Workspaces locales, control de exclusiones `.gitignore`, escaneo de archivos.
- `apps/agents`: Sesiones de ejecución de tareas, planner, control de presupuesto y guardado de resultados.
- `apps/tools`: Implementación de las funciones (herramientas) que puede invocar el agente, con validadores robustos en Pydantic.
- `apps/inference`: Capa adaptadora que envía peticiones al AI Task Worker o directamente a un motor mock.
- `apps/models_registry`: Inventario de los archivos GGUF instalados localmente por el usuario.

## Flujo de Inferencia
1. Usuario envía un mensaje en el Chat (Frontend Web).
2. Django Web Server lo recibe, lo guarda en BD y emite un evento al sistema de colas (ej. Redis/DB Queue).
3. AI Task Worker toma el mensaje, prepara el prompt según el modelo cargado (llama-cpp-python), genera la respuesta e inicia el streaming.
4. Django Channels distribuye el token al Frontend Web en tiempo real vía Server-Sent Events o WebSocket.
