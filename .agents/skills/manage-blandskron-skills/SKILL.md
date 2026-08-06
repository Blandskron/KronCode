---
name: manage-blandskron-skills
description: Instrucciones para que los agentes puedan leer, listar y crear nuevas skills para Blandskron AI.
---

# Gestión de Skills para Blandskron AI

Este proyecto cuenta con un sistema de **Skills** que el agente local de Blandskron AI utiliza para especializarse en tareas. Estas skills se encuentran en la carpeta raíz `skills/` del repositorio.

## ¿Qué son estas Skills?
Son archivos Markdown (`.md`) que contienen un "system prompt" o un flujo de trabajo. El motor de orquestación de Blandskron AI (ubicado en `apps/agents/orchestrator.py`) puede usar estos archivos para dotar al modelo local de un contexto más rico antes de ejecutar una tarea.

## Instrucciones para el Agente (Tú)
Si un usuario te pide "crear una skill para Blandskron AI", "gestionar las skills" o "leer las skills actuales", debes seguir estas reglas:

### 1. Listar y Leer Skills Actuales
- Usa la herramienta de listado de directorios en `skills/` para ver qué skills existen.
- Siempre lee `skills/README.md` y cualquier skill de ejemplo (como `skills/code_reviewer.md`) para entender la estructura antes de crear una nueva.

### 2. Crear Nuevas Skills
Cuando crees una nueva skill, crea un archivo `.md` en la carpeta `skills/` respetando el siguiente formato:
```markdown
# Skill: [Nombre de la Skill]

**Descripción**: [Breve descripción de lo que hace el agente bajo este rol]

## Reglas
1. [Regla estricta 1]
2. [Regla estricta 2]
```
Asegúrate de que las reglas hagan uso de las "Herramientas" (Tools) que ya existen en `apps/tools/builtins.py` (como `read_file`, `replace_file_content`, `run_command`, etc.).

### 3. Diferencia entre "Tools" y "Skills"
- **Tools**: Son funciones en código de Python (dentro de `apps/tools/`) que otorgan capacidades mutantes o de lectura (ej. poder ejecutar Git).
- **Skills**: Son simples archivos de texto en `skills/` que dictan el comportamiento y la lógica del Agente local usando esas Tools. No confundas crear una Skill con programar un Tool en Python.
