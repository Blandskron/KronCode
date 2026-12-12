---
name: "Django Frontend"
description: "Cómo construir interfaz en KronCode con Django Templates, CSS y JavaScript propios: componentes, formularios, CSP, accesibilidad y pruebas. Obligatoria al modificar templates/ o static/js/."
---

# Django Frontend

## Propósito
Añadir o cambiar pantallas sin frameworks, sin compilación y sin romper CSP, autenticación ni el bundle de escritorio.

## Cuándo usarla
- Al modificar `templates/`, `static/js/` o un formulario que se muestra al usuario.

Lee antes `kron-design-system`; si cambias textos o marca, también `kron-branding`.

## Piezas

| Necesitas | Usa |
|---|---|
| Página con navegación | `base/base.html`: bloques `topbar_parent`, `topbar_title`, `topbar_actions`, `content`, `dialogs`, `scripts` |
| Acceso o registro | `base/auth.html` |
| Campo | `{% include 'components/field.html' with field=form.x only %}` |
| Errores generales | `components/form_errors.html` |
| Vacío | `components/empty.html` |
| Cabecera de diálogo | `components/dialog_head.html`, con `aria-labelledby="<id>-title"` |
| Fecha relativa | `components/relative_time.html` |
| Icono | `{% load kron %}{% icon "folder" "sm" %}`; en JavaScript, `KronCode.icon('folder', 'sm')` |

## Atributos de comportamiento
`static/js/app.js` los atiende por delegación; no hace falta JavaScript nuevo.

| Atributo | Efecto |
|---|---|
| `data-dialog-open="id"`, `data-dialog-close` | Abre y cierra un `<dialog>` |
| `data-confirm`, `data-confirm-title`, `data-confirm-ok` | Confirma antes de enviar; `data-confirm-tone="primary"` si no es destructivo |
| `data-busy="Texto…"` | Envío en curso; todo POST ya evita duplicados |
| `data-filter-target`, `data-filter-key`, `data-filter-empty` | Filtro local de una lista |
| `data-copy`, `data-diff`, `data-page-focus` | Copiar, colorear un diff, destino de `Ctrl+L` |

## Reglas
1. **CSP.** Sin `style=`, `<style>`, `onclick` ni recursos externos. `'unsafe-inline'` de estilos existe por las bibliotecas, no para las plantillas.
2. **HTML dinámico.** Texto con `textContent` y nodos del DOM. El Markdown pasa siempre por DOMPurify (ADR-0006).
3. **Progresivo.** Navegar y enviar formularios funciona sin JavaScript. La acción crítica se valida en el servidor.
4. **Formularios.** Etiqueta visible, ayuda y error junto al campo. Django enlaza `aria-describedby` con los id `<campo>_helptext` y `<campo>_error` de `field_notes.html`; no los cambies.
5. **Semántica.** Un `h1` por página, en la barra superior. Después `h2`, sin saltos. Un botón actúa; un enlace navega.
6. **Offline.** Un recurso nuevo va en `static/vendor/` con licencia y SHA-256 en `manifest.json`, previo ADR.
7. **Contratos.** No cambies claves de `localStorage`, rutas ni `window.KronCode` sin actualizar sus pruebas.

## Validación
```bash
python .agents/skills/kron-design-system/scripts/kds.py check
python manage.py test
```

Después, `tests/smoke/ui_quality.py` según `docs/quality/quality_gates.md`.

## Criterio de calidad
La pantalla se completa sólo con teclado, en ambos temas, a 320 px y sin conexión.
