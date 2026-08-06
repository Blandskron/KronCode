# ADR 0001: Arquitectura de Monolito Django

## Estado
Aceptado

## Contexto
El sistema necesita manejar autenticación de usuarios locales, proveer una interfaz web robusta con actualización en tiempo real, persistir estado del agente/auditoría y comunicarse con un modelo de IA pesado en memoria.
Una aproximación clásica de microservicios separaría el frontend (ej. React SPA), el backend (ej. FastAPI) y el modelo de IA. Esto aumenta la carga cognitiva y de mantenimiento (3 servidores para arrancar localmente).

## Decisión
Se decide adoptar un enfoque de **Monolito Modular apoyado en Django**.
El proyecto servirá la interfaz web mediante Django Templates (y WebSockets vía Channels) y contendrá todos los dominios de la aplicación en el mismo repositorio y bajo el mismo ORM (SQLite / Postgres).

## Consecuencias
- **Positivas:** Fácil instalación para usuarios finales (un solo proyecto de Python), menor sobrecarga de mantenimiento, ORM unificado, seguridad out-of-the-box (CSRF, Auth).
- **Negativas:** Django no es nativamente asíncrono en todas sus capas, requiriendo adaptaciones como `asgi` y Workers persistentes separados (ver ADR-0005) para tareas de inferencia pesadas que no bloqueen los request HTTP.
