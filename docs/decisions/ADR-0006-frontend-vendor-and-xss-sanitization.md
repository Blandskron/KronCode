# ADR 0006: Sanitización HTML Obligatoria con DOMPurify y Vendorizado Offline de Activos Frontend

## Estado
Aceptado (Etapa 0 — Evolución a KronCode, 2026-12-10)

## Contexto
Durante la auditoría del repositorio (`SPRINTS.md` Sprint 17.3/17.4 y la auditoría de la Etapa 0, conservada en el historial de Git) se detectaron dos defectos críticos en la capa de presentación:
1. **Vulnerabilidad XSS:** `static/js/chat.js` transforma el texto generado por el modelo con `marked.parse()` y lo inyecta directamente en `innerHTML` sin sanitización. Un modelo local o remoto (por alucinación o *indirect prompt injection* al leer código de terceros) puede emitir etiquetas `<img onerror=...>` o `<svg onload=...>` y ejecutar JavaScript arbitrario en la sesión autenticada del usuario.
2. **Ruptura de la promesa Offline-First:** `templates/chat/room.html` carga `marked.min.js` y `highlight.min.js` desde CDNs externos (`jsdelivr` y `cdnjs`). Además, la evolución hacia el IDE KronCode requiere incorporar `Monaco Editor` y `xterm.js` funcionando al 100 % sin conexión a Internet y sin obligar al usuario a instalar Node.js.

## Decisión
1. Incorporar **`DOMPurify`** (Licencia Apache-2.0 / MPL-2.0) como sanitizador obligatorio previo a toda escritura de HTML dinámico en el DOM, acompañado de una cabecera `Content-Security-Policy` estricta (`script-src 'self'`).
2. **Vendorizar localmente en `static/vendor/`** todas las bibliotecas frontend necesarias para la operación offline (`dompurify`, `marked`, `highlight.js`, `monaco-editor`, `xterm` y sus addons esenciales), acompañadas de su versión exacta, hash SHA-256 de verificación y archivo `LICENSE`.
3. Servir los archivos estáticos en modo `DEBUG=False` localmente desde el proceso ASGI (`STATIC_ROOT` precompilado) eliminando toda referencia a CDNs externos.

## Consecuencias
- **Positivas:** Mitigación efectiva de XSS almacenado y en streaming; funcionamiento 100 % offline garantizado; cero requerimiento de Node.js/npm para ejecutar o empaquetar la aplicación Python.
- **Negativas:** Añade ~15–20 MB de archivos estáticos al bundle de distribución (principalmente `Monaco Editor`) y exige revisar actualizaciones de seguridad de `static/vendor/` dentro del ciclo de mantenimiento.
