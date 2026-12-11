# Contribuir a KronCode

Consulta la [guía de desarrollo](DEVELOPMENT.md) para preparar el entorno y el [backlog](docs/roadmap/backlog.md) para ver las tareas del proyecto.

## 1. Todo empieza con un Issue
Antes de escribir código o generar un plan, asegúrate de que existe un Issue documentando el problema o la mejora. Discute allí el enfoque antes de iniciar un Pull Request.

Para vulnerabilidades, sigue el [canal de reporte de seguridad](SECURITY.md#reporte-de-vulnerabilidades).

## 2. Para Agentes de IA
Si eres un LLM trabajando en este proyecto:
- Lee detenidamente `AGENTS.md`.
- En modo asistido, crea un `implementation_plan.md` para la tarea y espera su aprobación antes de modificar código. Registra las evidencias de cierre en el archivo de fase del roadmap y retira el plan de trabajo cuando termine su función.
- Revisa las `.agents/skills` antes de actuar sobre un dominio.

## 3. Pruebas Obligatorias
Ejecuta las pruebas indicadas en la [guía de desarrollo](DEVELOPMENT.md#ejecución-de-pruebas) y adjunta las evidencias aplicables de los [Quality Gates](docs/quality/quality_gates.md). Los cambios en rutas y herramientas requieren pruebas de los controles afectados.

## 4. Decisiones y Dependencias
Los cambios estructurales, las dependencias nuevas y las desviaciones de los principios del proyecto requieren un **Architecture Decision Record (ADR)** en [`docs/decisions/`](docs/decisions/). El [roadmap](docs/roadmap/ROADMAP.md) orienta el trabajo.

## 5. Licencia
La licencia del código del proyecto está pendiente de definición. Las bibliotecas de terceros conservan las licencias registradas en el [manifiesto de recursos locales](static/vendor/manifest.json).

## 6. Convención de Commits
Utilizamos Conventional Commits:
- `feat:` Nuevas características.
- `fix:` Corrección de bugs.
- `docs:` Cambios solo en documentación.
- `refactor:` Cambios en código que no corrigen bugs ni añaden características.
- `test:` Agregar o modificar pruebas.
- `chore:` Cambios en el proceso de build, dependencias, etc.
