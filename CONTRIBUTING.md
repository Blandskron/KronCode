# Contribuyendo a Blandskron AI

¡Gracias por tu interés en contribuir a Blandskron AI! Ya seas un desarrollador humano o un agente autónomo de IA, por favor sigue estas reglas:

## 1. Todo empieza con un Issue
Antes de escribir código o generar un plan, asegúrate de que existe un Issue documentando el problema o la mejora. Discute allí el enfoque antes de iniciar un Pull Request.

## 2. Para Agentes de IA
Si eres un LLM trabajando en este proyecto:
- Lee detenidamente `AGENTS.md`.
- No generes ni modifiques código si antes no creas un `implementation_plan.md` y esperas la aprobación (modo asistido).
- Revisa las `.agents/skills` antes de actuar sobre un dominio.

## 3. Pruebas Obligatorias
Blandskron AI es local y crítico para la máquina del usuario. Ninguna PR será aceptada si reduce la cobertura de código o si carece de pruebas unitarias o de integración, especialmente para la validación de rutas y herramientas (Tools).

## 4. Convención de Commits
Utilizamos Conventional Commits:
- `feat:` Nuevas características.
- `fix:` Corrección de bugs.
- `docs:` Cambios solo en documentación.
- `refactor:` Cambios en código que no corrigen bugs ni añaden características.
- `test:` Agregar o modificar pruebas.
- `chore:` Cambios en el proceso de build, dependencias, etc.
