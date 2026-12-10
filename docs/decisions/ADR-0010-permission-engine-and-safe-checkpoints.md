# ADR 0010: Permission Engine Determinista, Prohibición Estricta de `shell=True`, Sandboxing Honesto y Checkpoints No Destructivos

## Estado
Aceptado — Actualiza y refuerza `ADR-0004` (2026-12-10)

## Contexto
Aunque `ADR-0004` y `SECURITY.md` prohibían teóricamente `shell=True`, la auditoría del código verificó que `apps/tools/builtins.py` utiliza `subprocess.run(..., shell=True)` en 6 funciones, y que `AgentOrchestrator` invoca herramientas saltándose `ToolRegistry.execute_tool()`, ejecutando `run_command` sin aprobación humana y permitiendo escapes de directorio vía *symlinks* (`os.path.abspath`). Asimismo, usar `git restore .` para revertir errores del agente destruye ediciones previas no confirmadas del desarrollador humano.

## Decisión
1. **Enforcement en Código (`PermissionEngine`):** Ningún permiso ni modo de operación (`Ask`, `Plan`, `Agent`, `Autonomous`) dependerá jamás de instrucciones en el prompt. Toda herramienta interna o MCP deberá atravesar `PermissionEngine` + `ToolRegistry.execute_tool()`.
2. **Prohibición verificada por CI de `shell=True`:** Reemplazar todas las llamadas `subprocess` por listas `argv` con `shell=False` y variables de entorno sanitizadas por lista blanca, añadiendo un test estático AST en CI que rompa el build si aparece `shell=True`.
3. **Resolución Canónica de Rutas (`CanonicalPathGuard`):** Reemplazar `os.path.abspath` por `Path.resolve()` validando toda la cadena frente a escapes por *symlinks* y *NTFS junctions*, y bloqueando el acceso automático a secretos (`.env`, llaves privadas, `.git/hooks`).
4. **Checkpoints No Destructivos (`CheckpointManager`):** Capturar instantáneas previas archivo por archivo mediante un índice Git sombra dedicado (o almacén por hash SHA-256) y `git worktree` en `Autonomous Mode`, garantizando rollback atómico sin alterar cambios previos del usuario.
5. **Política Honesta de Sandboxing por SO:** No tratar `cwd` como sandbox. Habilitar ejecución desatendida de comandos en `Autonomous Mode` únicamente cuando el mecanismo de aislamiento del SO (`bubblewrap`/Landlock en Linux, `sandbox-exec` en macOS) supere un autotest verificable; en plataformas sin aislamiento completo de filesystem sin privilegios (como Windows estándar), restringir comandos libres en `Autonomous Mode` a lista blanca aprobada o exigir confirmación humana.

## Consecuencias
- **Positivas:** Elimina las vulnerabilidades RCE, Symlink Traversal y pérdida de trabajo local detectadas en la auditoría; alinea la implementación real con la promesa *secure-by-design*.
- **Negativas:** Los comandos que dependían de tuberías shell (`|`, `&&`, redirecciones `>`) ya no pueden pasarse como un string libre desde el agente, debiendo ejecutarse a través de herramientas estructuradas y auditables.
