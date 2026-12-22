# Modelo de Permisos, Sandboxing y Privacidad — KronCode

> **Documento:** Especificación del Permission Engine, Límites Reales de Sandboxing por Plataforma y Control de Privacidad de Datos
> **Versión:** 1.0 (Etapa 0 — Discovery & Architecture)
> **Fecha:** 2026-12-10
> **Alcance:** Diseño objetivo del Permission Engine. Los controles ya disponibles se describen en [Seguridad](../../SECURITY.md) y en la [arquitectura actual](../architecture/current_architecture.md).

---

## Controles operativos de KC-07-T01

`POST /agents/new/` admite `mode` con los valores `ask`, `plan` y `agent` (predeterminado). El selector visual pertenece a una tarea posterior. El servidor rechaza `autonomous` hasta que exista la revisión de los cambios de un worktree (`KC-08-T04`). El registro deniega toda herramienta a una sesión autónoma sin worktree. La sección 3.1 describe la política según el aislamiento verificado.

Cada paso usa el modo y el workspace de la sesión persistida. La aprobación vuelve a comprobar ambos y la política actual. El registro exige clasificación explícita y valida argumentos, rutas originales y resueltas. Deniega operaciones de red declaradas. La auditoría `permission` guarda `ALLOWED`, `APPROVAL_REQUESTED` o `DENIED` junto al modo, riesgo, nombre registrado e identificadores de sesión y workspace. No incluye rutas ni argumentos.

- R0 comprende `list_dir`, `read_file`, `grep_search`, `glob_files`, `search_symbols`, `get_file_outline`, `get_diagnostics`, `git_status`, `git_diff`, `git_log` y `git_branches`. Las consultas Git conservan supervisión de procesos, límites de salida, censura y los vetos del workspace.
- R1 permite guardar `AgentPlan` mediante `write_plan` en Plan y Agent. El artefacto se limita al objetivo y los pasos de la sesión.
- R2 exige aprobación y comprobación del archivo contra la vista previa para `create_file`, `replace_file_content` y `apply_patch`. Antes de escribir, cada cambio aprobado guarda un checkpoint de la versión anterior y la nueva. La reversión sólo restaura los archivos que el agente cambió y se detiene si una persona los editó después.
- R3 corresponde a `run_tests` y `run_linter_or_build` (Ruff en modo de comprobación o compilación Python con `py_compile`). La preautorización de pruebas permite ejecutar código del proyecto con los permisos locales del usuario.
- R4 requiere aprobación por paso en Agent para `delete_file`, `install_dependencies`, `git_create_branch`, `git_stage`, `git_commit` y `run_command`. Las tres escrituras Git se deniegan en Ask, Plan y Autonomous. El borrado requiere el diff vigente. La instalación se limita a archivos wheel locales del workspace y se ejecuta sin índices ni resolución de dependencias. La herramienta `run_command` sólo acepta consultar la versión de Python o Git. R5 se deniega incluso con aprobación.

`Workspace.permission_policy` es un objeto JSON interno. `denied_tools` bloquea nombres, `require_approval` exige revisión y `approved_test_runners` sólo puede autorizar `run_tests`. Las denegaciones prevalecen. `autonomous_commands` contiene listas de argumentos exactas que una sesión `Autonomous` puede ejecutar sin aprobación si el nivel de aislamiento lo permite. El JSON no puede acreditar aislamiento. Las listas están vacías por defecto y los campos adicionales invalidan la política.

## 1. Arquitectura del `Permission Engine` (`apps/tools/permissions.py`)

Ninguna herramienta interna ni externa (MCP) puede ejecutarse directamente. Toda invocación atraviesa un pipeline determinista de **5 compuertas en Python**:

```mermaid
flowchart LR
    Call["ToolCall del Agente\n(name, raw_args)"] --> G1["1. Schema Gate\nValidación Pydantic v2 estricta"]
    G1 --> G2["2. Mode Gate\n¿Permitido en Ask / Plan / Agent / Auto?"]
    G2 --> G3["3. Scope & Path Gate\nCanonicalPathGuard + Symlink Check\n+ Privacy File Filter"]
    G3 --> G4["4. Command & Network Policy Gate\nshell=False + Allowlist/Blocklist\n+ Env Sanitization"]
    G4 --> G5{"5. Decision & Approval Gate"}
    G5 -->|"ALLOW"| Exec["Ejecuta Tool + AuditEvent"]
    G5 -->|"REQUIRE_APPROVAL"| Pause["Pausa Sesión -> UI Diff/Command Prompt"]
    G5 -->|"DENY"| Block["Bloquea + AuditEvent(DENIED)"]
```

### 1.1 Clasificación de Riesgo de Herramientas

| Nivel de Riesgo | Herramientas Incluidas | `Ask Mode` | `Plan Mode` | `Agent Mode` (Default) | `Autonomous Mode` (Aislado) |
|---|---|---|---|---|---|
| **R0 — Lectura Segura** | `list_dir`, `read_file` (no sensible), `grep_search`, `glob_files`, `search_symbols`, `git_status`, `git_diff`, `git_log`, `git_branches`, `get_diagnostics` | `ALLOW` | `ALLOW` | `ALLOW` | `ALLOW` |
| **R1 — Artefacto de Plan** | `write_plan`, `update_plan_steps` | `DENY` | `ALLOW` | `ALLOW` | `ALLOW` |
| **R2 — Mutación de Código Reversible** | `create_file`, `edit_file`, `apply_patch` (con Checkpoint previo automático) | `DENY` | `DENY` | `REQUIRE_APPROVAL` *(configurable a `ALLOW` por workspace con auto-checkpoint)* | `ALLOW` *(en Git Worktree aislado)* |
| **R3 — Verificación Acotada** | `run_tests`, `run_linter` (ejecutables conocidos `shell=False` sin red) | `DENY` | `DENY` | `REQUIRE_APPROVAL` *(o `ALLOW` si usuario autorizó test runner del repo)* | `ALLOW` *(dentro de sandbox OS)* |
| **R4 — Mutación Sensible / Comandos / MCP** | `delete_file`, `run_command` (`shell=False`), `install_dependencies`, `git_commit`, `git_create_branch`, `git_stage`, `mcp__*` | `DENY` | `DENY` | **`REQUIRE_APPROVAL` (Obligatorio)** | Restringido a comandos preaprobados en sandbox; `DENY` fuera de él |
| **R5 — Prohibidas para Agentes** | Escritura en `.git/hooks/*`, `.git/config`, lectura automática de `.env`/llaves privadas, `git push --force`, `git reset --hard`, rutas fuera del workspace | **`DENY` Siempre** | **`DENY` Siempre** | **`DENY` Siempre** | **`DENY` Siempre** |

---

## 2. Política de Ejecución de Comandos (`shell=False` y Sanitización)

1. **Eliminación total de `shell=True`:**
   - Toda herramienta interna (`git`, `pytest`, `python -m unittest`, `rg`) construye explícitamente listas `list[str]` pasadas a `apps.runtime.tool_process.run(argv, shell=False, cwd=resolved_workspace, env=clean_env, timeout=...)`, que exige un ejecutable con ruta absoluta y termina el árbol completo de procesos (Job Object en Windows, grupo de procesos en POSIX) al vencer el timeout o al cancelar la sesión.
   - Para `run_command`, el agente debe proveer `executable: str` y `args: list[str]` separados (no una cadena shell concatenada con `&&`, `;`, `|`, `` ` `` o `$()`). Cualquier intento de invocar un intérprete de shell envolvente (`cmd.exe /c`, `powershell -Command`, `bash -c`, `sh -c`) eleva automáticamente la clasificación a alerta crítica de seguridad y se bloquea en modo autónomo.
2. **Aislamiento de Variables de Entorno (`clean_env`):**
   - Los subprocesos lanzados por herramientas del agente o servidores MCP **NO heredan `os.environ` crudo**. Reciben exclusivamente una lista blanca mínima necesaria para compilar/ejecutar (`PATH`, `SYSTEMROOT`/`WINDIR` en Windows, `HOME`/`USERPROFILE`, `LANG`/`LC_ALL`, `TMP`/`TEMP`, `PYTHONPATH`/`VIRTUAL_ENV` del workspace), eliminando cualquier variable `*_KEY`, `*_TOKEN`, `*_SECRET`, `*_PASSWORD`, `DJANGO_SECRET_KEY` o `KRONCODE_*`.

---

## 3. Sandboxing Real de Procesos vs Restricción de Directorio (Honestidad Multiplataforma)

Un parámetro `cwd=workspace_root` **NO es un sandbox**: un script Python o test ejecutado dentro del workspace tiene por defecto los mismos permisos del usuario para leer otros directorios o abrir sockets a Internet. KronCode establece una arquitectura de aislamiento honesta por sistema operativo:

| Plataforma | Mecanismo de Sandboxing Real para `Autonomous Mode` | Capacidades Reales de Aislamiento | Limitación Documentada y Comportamiento Fallback |
|---|---|---|---|
| **Linux (`x64`/`arm64`)** | **`bubblewrap` (`bwrap`)** o **Landlock LSM + `unshare --net`** (sin requerir root/Docker) | Monta `/` y `/usr` como solo lectura (`--ro-bind`), monta únicamente el `git worktree` del workspace como lectura/escritura (`--bind`), oculta `$HOME` real (`--tmpfs`) y desactiva la interfaz de red (`--unshare-net`). | Si el kernel/distro bloquea namespaces sin privilegios y `bwrap`/Landlock no pasan el *self-test* al iniciar, KronCode **deshabilita la ejecución desatendida de comandos en `Autonomous Mode`** y degrada a `Agent Mode` con aprobación humana explícita. |
| **macOS (`arm64`/`x86_64`)** | **Perfil Seatbelt (`sandbox-exec` / Apple Sandbox Profiles)** + `git worktree` | Niega escritura fuera del `worktree` y de `TMPDIR` efímero, niega lectura de `~/Library/Keychains`, `~/.ssh`, `~/.aws` y bloquea `network-outbound` salvo aprobación explícita. | `sandbox-exec` está marcado como *deprecated* en manpages pero sigue siendo utilizado por herramientas modernas (ej. Codex CLI / Chromium); si una futura versión de macOS lo retira, el *self-test* degrada automáticamente a `Agent Mode`. |
| **Windows (`x64`/`ARM64`)** | **Windows Job Objects** (límites de memoria, CPU, bloqueo de procesos huérfanos y UI externa) + **Restricted Token / AppContainer** + `git worktree` | Job Object limita RAM máxima y mata todo árbol hijo; Token restringido/ACL limita acceso, pero en Windows sin privilegios elevados crear un aislamiento de filesystem arbitrario equivalente a `bwrap` tiene limitaciones conocidas con toolchains de desarrollo (`venv`, compiladores). | **Limitación declarada con transparencia:** Mientras no exista contenedor/WSL aislado verificado en el host Windows, en Windows el `Autonomous Mode` permite edición autónoma sobre `git worktree` aislado, pero **mantiene `REQUIRE_APPROVAL` para comandos arbitrarios no incluidos en la lista blanca verificada del usuario**. |

### 3.1 Controles operativos de KC-07-T06

`apps/runtime/sandbox.py` implementa `bubblewrap`, Seatbelt y Job Objects. No usa Landlock, Restricted Token ni AppContainer. `run_sandbox_selftest()` se ejecuta una vez por arranque: lanza un proceso real que intenta salir del aislamiento y comprueba los efectos desde el host.

| Nivel verificado | Cuándo | R2 (editar) | R3 (pruebas, linter) | R4 en `autonomous_commands` | Resto de R4 |
|---|---|---|---|---|---|
| `FULL_FS_NET_SANDBOX` | Linux con `bubblewrap` o macOS con Seatbelt, si bloquean todo | `ALLOW` | `ALLOW` | `ALLOW` | `DENY` |
| `WORKTREE_PROCESS_GUARD` | Windows: limita memoria y procesos, **no** archivos ni red | `ALLOW` | `REQUIRE_APPROVAL` | `ALLOW` | `REQUIRE_APPROVAL` |
| `UNAVAILABLE` | Falta el mecanismo o el autotest no pasó | `REQUIRE_APPROVAL` | `REQUIRE_APPROVAL` | `REQUIRE_APPROVAL` | `REQUIRE_APPROVAL` |

Sin worktree, todo se deniega. El sandbox de Linux deja legible el resto del sistema de archivos, como `/usr`, `/etc` o `/opt`. Un comando aprobado por una persona en el nivel `UNAVAILABLE` se ejecuta con sus permisos.

---

## 4. Privacidad y Control Soberano de Datos (`Privacy-First`)

El usuario dispone en todo momento de visibilidad y control técnico sobre **7 dimensiones de privacidad**:

1. **Indicador Permanente de Soberanía en la Barra Superior:**
   - Badge verde **`LOCAL · Offline-Safe`** cuando todos los roles activos apuntan a modelos GGUF locales / `127.0.0.1`.
   - Badge ámbar **`REMOTO · <Proveedor>`** cuando el rol activo enviará tokens fuera del equipo.
2. **Inspector de Contexto y Privacidad (*Context & Privacy Inspector*):**
   - Panel desplegable en el chat y en cada sesión de agente que lista **exactamente**: qué archivos y rangos de líneas están incluidos en el contexto, qué instrucciones (`AGENTS.md`/`SKILL.md`) están activas, cuántos tokens consume cada bloque, qué archivos fueron excluidos por `.gitignore`/`.kronignore`/`Privacy Guard` y cuántas cadenas sensibles fueron censuradas.
3. **Consentimiento Explícito para Proveedores Externos:**
   - Al cambiar por primera vez un workspace de un modelo local a un proveedor remoto, KronCode solicita confirmación explícita por workspace (*"Permitir envío de fragmentos de contexto de este workspace a `<Proveedor>`"*). Un workspace confidencial puede marcarse como **`STRICT_LOCAL_ONLY`**, lo que bloquea en el `InferenceGateway` cualquier uso de adaptadores remotos sobre ese proyecto.
4. **Exclusión Automática de Secretos (*Zero-Leak Context Filter*):**
   - Bloqueo por nombre/extensión (`.env*`, `*.pem`, `*.key`, `id_rsa*`, `credentials*`, `.netrc`, `*.sqlite3`) **más** escaneo rápido por expresiones regulares de alta entropía/prefijos conocidos (`sk-`, `ghp_`, `AKIA`, `AIza`, `hf_`, `-----BEGIN`) antes de indexar en `Context Engine` o inyectar en un prompt.
5. **Control de Acceso a Internet por Herramienta:**
   - Ninguna herramienta nativa del agente realiza peticiones a Internet; las únicas conexiones salientes posibles del sistema son las iniciadas explícitamente por el usuario en el `Model Manager` (Hugging Face), `Update Manager` (opt-in) o un adaptador de inferencia/MCP remoto autorizado.
6. **Trazabilidad Completa de Modificaciones:**
   - Cada edición del agente queda vinculada a un `AuditEvent`, un `AgentStep` y un `SessionCheckpoint` con su diff exacto consultable y reversible.
7. **Control de Retención y Borrado Local:**
   - Opción en Ajustes para purgar historial de conversaciones, limpiar índices `FTS5`/`Vec`, eliminar logs de auditoría exportados o borrar por completo los datos de un workspace del disco local.
