# Blandskron AI - Índice de Documentación

Bienvenido a la documentación oficial de **Blandskron AI v1.0.0**. Esta plataforma es un agente conversacional y asistente de código diseñado para ejecutarse localmente usando modelos LLM integrados.

A continuación, encontrarás un directorio con toda la documentación oficial disponible:

## Documentación General
* **[Arquitectura (ARCHITECTURE.md)](../ARCHITECTURE.md)**: Explicación de alto nivel del monolito modular de Django, el motor GGUF de inferencia y el modelo de seguridad en sandbox.
* **[Guía de Desarrollo (DEVELOPMENT.md)](../DEVELOPMENT.md)**: Instrucciones sobre cómo levantar el proyecto localmente, hacer contribuciones, y estructurar nuevas apps.
* **[Roadmap y Ciclos (roadmap/roadmap.md)](roadmap/roadmap.md)**: El registro completo de los 11 ciclos de desarrollo que nos llevaron hasta la v1.0.0.
* **[Sprints de mejora continua (SPRINTS.md)](../SPRINTS.md)**: Backlog vivo a partir del Ciclo 12. Recoge la lógica que la interfaz necesita y que todavía no existe en el backend, con evidencia por archivo y criterios de aceptación.

## Catálogo de Herramientas del Agente
El agente tiene un conjunto de habilidades (Tools) registradas para inspeccionar y modificar código base. El registro auto-generado de estas herramientas se encuentra en:
* **[Catálogo de Tools (generated/asset-catalog.json)](generated/asset-catalog.json)**: JSON con el esquema y descripción de las herramientas.

## Auditoría y Seguridad
Blandskron AI está diseñado para ser seguro (previene Path Traversal, censura secretos) y auditable. Todos los comandos críticos ejecutados por la IA quedan registrados de forma inmutable en el módulo de auditoría de Django (`apps.audit.models.AuditEvent`).
