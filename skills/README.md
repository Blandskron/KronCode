# Skills de Blandskron AI

Esta carpeta está destinada a almacenar las **Skills** (habilidades y flujos de trabajo) personalizadas para tus agentes autónomos.

## ¿Qué es una Skill?
Mientras que las "Herramientas" (`apps/tools`) son funciones de código (Python) que el agente puede ejecutar (ej. `run_command`, `read_file`), las **Skills** son plantillas en Markdown (texto) que enseñan al agente cómo comportarse ante tareas específicas y complejas.

## ¿Cómo agregar una Skill?
1. Crea un archivo Markdown (`.md`) en esta carpeta.
2. Nómbralo según la tarea, por ejemplo: `frontend_developer.md` o `db_architect.md`.
3. Escribe instrucciones claras, reglas y ejemplos de cómo el agente debe usar sus herramientas para cumplir esa misión particular.

El orquestador de Blandskron AI leerá estas skills para mejorar su contexto cuando le asignes una tarea relacionada.
