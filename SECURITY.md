# Políticas de Seguridad (SECURITY.md)

La seguridad es el pilar de Blandskron AI, dado que modelos de IA locales tienen el potencial de dañar el equipo si no se limitan.

## Reporte de Vulnerabilidades
Por favor, **NO** reportes vulnerabilidades de seguridad en los Issues públicos. Envía un correo electrónico al equipo mantenedor (detallado en el portal de la organización).

## Restricciones del Sistema
### 1. Workspaces (Sandboxing de Rutas)
El agente sólo tiene permiso de lectura y escritura dentro de las carpetas que el usuario haya registrado explícitamente como "Workspace".
- Las rutas relativas como `../../` deben resolverse de forma absoluta y validarse contra la raíz del Workspace. Si escapan la raíz, se deniega el acceso.
- Los Symlinks a zonas exteriores están prohibidos o bloqueados de fábrica.

### 2. Ejecución de Comandos
El agente no puede ejecutar código arbitrario como `subprocess.run(comando_inventado)`. Solo puede invocar subprocesos preaprobados (ej. `pytest`, `git status`) bajo argumentos fuertemente validados.
El uso de `shell=True` en Python está **estrictamente prohibido** en el backend.

### 3. Redacción de Secretos
El agente nunca tendrá acceso a archivos de llaves (`.env`, `.pem`, `id_rsa`) a menos que el usuario apague explícitamente esta protección.

## Modo de Autonomía
Por defecto, el agente opera en "Modo Asistido". El agente puede proponer cambios de código que el usuario ve visualmente (como Diff) y aprueba antes de ser guardados en el disco.
