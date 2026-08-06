---
name: "Analizar Proyecto"
description: "Analiza el estado actual de un proyecto o workspace para entender su arquitectura, lenguaje y configuración base."
---

# Analizar Proyecto

## Propósito
Comprender rápidamente un repositorio antes de planear cambios complejos. Ayuda a evitar alucinaciones.

## Cuándo usarla
- Al iniciar una sesión en un proyecto nuevo.
- Antes de proponer cambios arquitectónicos.

## Entradas
- `workspace_path`: Ruta absoluta o relativa al directorio raíz del proyecto.

## Precondiciones
- El agente tiene permisos de lectura sobre la ruta del workspace.
- Existen herramientas de lectura (ej. `list_files`).

## Pasos
1. Validar la ruta ingresada.
2. Listar archivos principales en la raíz.
3. Buscar archivos de dependencias (`requirements.txt`, `pyproject.toml`, `package.json`).
4. Leer `AGENTS.md` o `README.md` si existen.
5. Retornar un resumen estructurado.

## Riesgos
- Intentar leer archivos binarios pesados.
- Leer rutas fuera del workspace autorizado.

## Recuperación / Fallbacks
Si el análisis falla por denegación de permisos, abortar y notificar al usuario. No iterar infinitamente intentando leer.
