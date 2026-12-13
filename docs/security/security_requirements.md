# Requisitos de Seguridad Verificables — KronCode

> **Documento:** Controles Técnicos Obligatorios y Lista de Verificación de Seguridad por Capa
> **Versión:** 1.1 (estado actualizado al 2026-12-11)
> **Fecha:** 2026-12-10

---

## 1. Matriz de Requisitos Obligatorios de Seguridad (`SEC-REQ`)

Todo Pull Request o entrega de agente debe satisfacer estos controles antes de superar los Quality Gates:

### 1.1 Servidor Local, Red y Autenticación
- **`SEC-NET-01` (Loopback Binding):** `Uvicorn` y cualquier subproceso `llama-server` deben enlazar exclusivamente a `127.0.0.1` (IPv4 loopback). Prohibido enlazar a `0.0.0.0` o `::` por defecto.
- **`SEC-NET-02` (Anti-DNS Rebinding & Origin Guard):** Middleware ASGI obligatorio que valida `Host == f"127.0.0.1:{assigned_port}"` en todas las peticiones HTTP y WebSocket, y exige `Origin == f"http://127.0.0.1:{assigned_port}"` en peticiones mutantes (`POST`, `PUT`, `PATCH`, `DELETE`) y handshakes WebSocket.
- **`SEC-AUTH-01` (Eliminación de Credenciales por Defecto):** Eliminar de todos los scripts la creación de `admin/admin` y eliminar el fallback `'django-insecure-fallback-key...'` de `config/settings.py`.
- **`SEC-AUTH-02` (Handshake de Sesión Desktop):** Todas las vistas, APIs, streams SSE, WebSockets PTY/LSP y métricas de salud detalladas (`/api/core/health/`) deben exigir sesión autenticada establecida mediante nonce de un solo uso entre `Desktop Launcher` y `pywebview` (o login explícito con contraseña en modo desarrollo web).

### 1.2 Seguridad Frontend y WebView
- **`SEC-WEB-01` (Sanitización HTML/Markdown):** Prohibido asignar salida de `marked.parse()` o cualquier contenido proveniente de base de datos/LLM/archivos a `innerHTML`, `outerHTML` o `insertAdjacentHTML` sin pasar por `DOMPurify.sanitize(html, STRICT_CONFIG)`.
- **`SEC-WEB-02` (Content Security Policy Offline):** Cabecera HTTP obligatoria en todas las respuestas HTML:
  `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self' ws://127.0.0.1:*; worker-src 'self' blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'self'`
  *(Nota: `'unsafe-inline'` en `style-src` y `worker-src 'self' blob:` permiten el funcionamiento nativo de Monaco Editor y medidores dinámicos CSS bloqueando al 100 % scripts inline, scripts remotos y exfiltración a dominios externos. El arranque del tema es un archivo externo, por lo que `script-src 'self'` no necesita `'unsafe-inline'`).*
- **`SEC-WEB-03` (Superficie Mínima de `pywebview.js_api`):** El objeto Python expuesto al WebView solo puede abrir selectores nativos del sistema operativo (devolviendo rutas al usuario o registrándolas tras confirmación), nunca exponer `eval`, `exec`, lectura arbitraria de rutas ni ejecución de procesos. `set_unsaved(bool)` sólo indica si hay archivos sin guardar, para que la ventana pregunte antes de cerrarse.

### 1.3 Sistema de Archivos, Subprocesos y Secretos
- **`SEC-FS-01` (Canonical Path & Symlink Guard):** Toda operación sobre archivos del workspace debe usar `CanonicalPathGuard.resolve_in_workspace(workspace, rel_path)` con resolución real de enlaces simbólicos (`Path.resolve()`), bloqueo de *reparse points/junctions* externos y escritura atómica mediante archivo temporal en el mismo directorio (`os.replace`). Los archivos con credenciales (`.env`, `*.pem`, `*.key`, `id_rsa*`) están vedados para el agente, la búsqueda y el contexto de la IA. Sólo la API del editor los admite (`allow_secrets`), porque actúa por orden directa de una persona, y exige que ésta confirme el aviso en cada operación. `.git` no es accesible desde el editor.
- **`SEC-PROC-01` (Cero `shell=True`):** Una prueba automatizada de análisis estático AST (`tests/security/test_no_shell_true.py`) recorrerá todo `apps/` y `desktop/` fallando el build si detecta `shell=True`, `os.system`, `os.popen`, `eval(` o `exec(`.
- **`SEC-SEC-01` (Bóveda de Secretos en `keyring`):** Ninguna API key de proveedor remoto ni token de Hugging Face se almacenará en texto plano en `kroncode.sqlite3` ni en `.env`. En SQLite solo se guarda el identificador de referencia `keyring_ref` y una máscara visual (`sk-...4f9a`).

### 1.4 Cadena de Suministro, Modelos e Instaladores
- **`SEC-SUP-01` (Verificación de Integridad GGUF):** Ningún archivo descargado por el `Download Manager` puede cargarse si su digest `SHA-256` no coincide con el manifiesto esperado o si `gguf_inspector` detecta directivas de ejecución en `tokenizer.chat_template`.
- **`SEC-SUP-02` (Builds Reproducibles, Checksums y Firmas):** Todo artefacto publicado debe incluir archivo `SHA256SUMS.txt`, SBOM en formato CycloneDX JSON, firma criptográfica de release y telemetría estrictamente desactivada por defecto (`TELEMETRY_ENABLED = False`).

---

## 2. Estado de Implementación (2026-12-12)

| Requisito | Estado | Tareas |
|---|---|---|
| `SEC-NET-01`, `SEC-NET-02` | Implementado | `KC-01-T05`, `KC-02-T02` |
| `SEC-AUTH-01` | Implementado | `KC-01-T05` |
| `SEC-AUTH-02` | Implementado | `KC-02-T02` |
| `SEC-WEB-01`, `SEC-WEB-02` | Implementado | `KC-01-T03`, `KC-01-T05` |
| `SEC-WEB-03` | Implementado | `KC-02-T04`, `KC-05-T03` |
| `SEC-FS-01` | Implementado | `KC-01-T01`, `KC-05-T02` |
| `SEC-PROC-01` | Implementado | `KC-01-T01`, `KC-01-T08` |
| `SEC-SEC-01` | Cumplido: la clave de Django y las API keys (`apps/accounts/vault.py`) usan el llavero. La pantalla de proveedores sólo muestra una versión enmascarada y exige escribir la clave de nuevo si cambia el servidor | `KC-02-T01`, `KC-03-T04`, `KC-04-T06` |
| `SEC-SUP-01` | Cumplido: las descargas verifican el SHA-256 antes de activarse y ningún motor local carga un GGUF incompleto o con una plantilla peligrosa | `KC-04-T01`, `KC-04-T02`, `KC-04-T04` |
| `SEC-SUP-02` | Parcial: el bundle se verifica sin secretos ni datos; faltan checksums publicados y firma | `KC-02-T05`, Etapa 12 |

