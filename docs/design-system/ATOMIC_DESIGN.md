# Atomic Design en Kron

| Nivel | Definición | CSS | Plantillas de Django |
|---|---|---|---|
| **Átomo** | Un elemento con una función | `kds/atoms/` | `{% icon %}` |
| **Molécula** | Varios átomos con un propósito | `kds/molecules/` | `components/field.html`, `empty.html`, `dialog_head.html`, `toast.html` |
| **Organismo** | Una región autónoma | `kds/organisms/` | `components/toasts.html`, `<dialog>` |
| **Plantilla** | Distribución de una página | `organisms/app-shell.css`, `auth.css` | `base/base.html`, `auth.html`, `error.html` |
| **Página** | Plantilla con datos reales | `css/kroncode.css`, `css/chat.css` | `chat/`, `projects/`, `agents/`, `audit/`, `accounts/` |

## Cómo decidir
- ¿Sólo tiene sentido en KronCode, como un paso del agente? Va en `static/css/`, no en KDS.
- ¿Lo usaría otro producto Kron sin cambios? Va en KDS, en el nivel más bajo posible.
- ¿Todavía no existe la función? Va en `kds/patterns/` y en el catálogo como planificado.

## Dependencias
Un nivel sólo depende de los inferiores. El orden de `index.css` y sus capas lo refleja: `tokens → base → atoms → molecules → organisms → utilities`.

Las clases siguen `bloque__elemento--variante` y no llevan prefijo. Los tokens sí: `--kron-*`. Un componente declara sus variables internas con guion bajo (`--_tone`) y las variantes sólo cambian esas variables.
