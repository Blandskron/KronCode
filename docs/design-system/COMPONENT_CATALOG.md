# Component Catalog

> **Catálogo vivo:** arranca con `DJANGO_DEBUG=True` e inicia sesión en `/api/core/design-system/`. No existe fuera de desarrollo ni en el bundle.

## Átomos

| Componente | Clases | Notas |
|---|---|---|
| Botón | `btn` + `--primary`, `--ghost`, `--danger`; `--sm`, `--lg`, `--block` | Una `--primary` por vista. `aria-busy="true"` muestra el indicador |
| Botón de icono | `icon-btn` + `--sm`, `--danger` | Exige `aria-label` y `title` |
| Campo nativo | `input`, `select`, `textarea` | Sin clase. `aria-invalid="true"` marca el error |
| Icono | `icon` + `--sm`, `--lg`, `--spin` | 14, 16 y 20 px. Lucide, trazo 1.75 |
| Etiqueta | `badge` + `--accent`, `--success`, `--warning`, `--danger`, `--info`, `--mono` | Con `dot` o icono si comunica estado |
| Medidor | `<progress class="meter">` + `--warning`, `--danger` | Exige nombre accesible |
| Otros | `avatar`, `dot`, `skeleton`, `kbd`, `path`, `eyebrow` | |

## Moléculas

| Componente | Clases o plantilla | Notas |
|---|---|---|
| Campo con etiqueta | `components/field.html` (`field`, `class`, `optional`) | Enlaza ayuda y error |
| Errores generales | `components/form_errors.html` (`form`) | |
| Buscador | `search` + `--limit` | |
| Barra de filtros | `toolbar` | Se parte cuando falta ancho |
| Selector segmentado | `segmented` | `aria-pressed` en cada botón |
| Panel | `panel` + `__head`, `__actions`, `__body`, `__foot` | Sólo si el contenido necesita límite |
| Métricas | `metrics` > `metric` | Una franja, no tarjetas |
| Ajuste | `setting` | Explicación y control |
| Lista | `list` > `list__item` | Con enlace en `list__title`, toda la fila responde |
| Tabla | `table-wrap` > `table` + `--stack` | `--stack` apila las filas en móvil |
| Árbol | `tree` > `tree__row` | |
| Navegación | `nav-group`, `nav-item`, `nav-row` | `aria-current="page"` |
| Secciones de una página | `subnav` | Enlaces con `aria-current="page"` |
| Migas, paginación | `crumbs`, `pager` | |
| Aviso en línea | `callout` + `--info`, `--success`, `--warning`, `--danger` | |
| Estado vacío | `components/empty.html` (`icon`, `title`, `text`, `action`, `action_url` o `action_dialog`, `compact`) | |
| Código y diferencias | `code-block`, `output`, `diff__*` | `data-diff` colorea un diff unificado |

## Organismos

| Componente | Uso |
|---|---|
| Marco de aplicación | `app`, `sidebar`, `topbar`, `content`. Cajón por debajo de 960 px |
| Acceso | `auth` |
| Diálogo | `<dialog>` + `components/dialog_head.html` |
| Avisos | `components/toasts.html`; en JavaScript, `KronCode.toast(texto, tono)` |

## Propios de KronCode

| Componente | Hoja |
|---|---|
| Pasos del agente (`timeline`, `step`) | `css/kroncode.css` |
| Conversación (`turn`, `prose`, `composer`, `model-option`) | `css/chat.css` |
| IDE: barra de actividad, paneles, divisor (`splitter`) y barra de estado | `css/ide.css` con `kds/patterns/workbench.css` (`tabs`, `tab`, `statusbar`) |
| Panel Agéntico (`agent-modes`, `agent-mode`, `agent-phases`, `agent-budget`, `agent-step`, `agent-approval`) | `css/ide.css` |
| Resaltado de sintaxis | `css/code-theme.css` |

## Patrones reservados
Maquetas en `kds/patterns/workbench.css`. **Las de esta tabla no corresponden a una función disponible.**

| Patrón | Etapa del roadmap |
|---|---|
| Permisos | 7 |
| Cambios Git (`change--added`, `--modified`, `--deleted`) | 8 |

Cuando una tarea implemente uno, la página lo carga, se quita la marca de planificado y la ficha pasa a la sección que corresponda.
