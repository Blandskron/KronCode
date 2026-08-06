# Guía para Agentes (AGENTS.md)

Este documento es el **Punto de Entrada Universal** para cualquier Agente Autónomo (LLM) que vaya a inspeccionar, desarrollar o modificar el código base de **Blandskron AI**.

## 1. Misión del Producto
Blandskron AI es una plataforma local, segura, y autoalojada basada en Django. Su misión es proveer una interfaz de asistente (Chat) y un agente de código (Code) que corre en el equipo del usuario consumiendo modelos locales GGUF, sin conexión a APIs comerciales obligatorias.

## 2. Mapa de Dominios (Arquitectura Resumida)
El proyecto es un **Monolito Modular Django**. Todo reside en `apps/`.
- `apps/accounts`: Autenticación, usuarios y permisos.
- `apps/chat`: Hilos conversacionales y mensajería en tiempo real.
- `apps/projects`: Registro de repositorios/workspaces.
- `apps/agents`: Sesiones de agente de IA, estados y planificación.
- `apps/tools`: Catálogo de herramientas y validadores permitidos.
- `apps/inference`: Abstracción del motor (ej. GGUF backend).
- `apps/audit`: Registro inmutable de acciones.

## 3. Reglas Obligatorias para Agentes
1. **AI-first y Human-friendly:** Cualquier cambio en la arquitectura DEBE quedar reflejado en la documentación y en el catálogo (`docs/generated/asset-catalog.json`).
2. **Dependencias:** NO instales dependencias externas sin documentar en un ADR el por qué. NO introduzcas microservicios; respeta el ADR del monolito.
3. **No Hallucinations:** Si no sabes cómo se hace algo en este repositorio, lee `ARCHITECTURE.md` o busca en el código antes de inventar un patrón.
4. **Verificabilidad:** No des una tarea por terminada si no hay una prueba (`tests/`) que valide el comportamiento y no rompa regresiones.

## 4. Flujo para Modificar Código
1. Investiga el estado actual usando herramientas de lectura.
2. Planea los archivos a modificar usando un `implementation_plan.md`.
3. Solicita aprobación del usuario (modo asistido).
4. Aplica cambios creando o editando archivos.
5. Ejecuta las pruebas del dominio usando las herramientas provistas.
6. Actualiza documentación y catálogos.

## 5. Skills del Agente
Tus habilidades específicas para este proyecto están documentadas en `.agents/skills/`. Cuando debas hacer algo complejo (como "Crear una nueva app Django" o "Agregar herramienta al agente"), por favor **LEE** la skill correspondiente allí.

## 6. Definition of Done
Toda tarea de un agente se considera terminada cuando:
- El código está implementado, sin secretos hardcodeados.
- Las pruebas existen y pasan exitosamente.
- La documentación (Markdown, Catálogo) está sincronizada con el código.
- Se puede revertir fácilmente.
- Un humano puede comprender la lógica implementada.
