# Kron Design System (KDS)

> **By BLANDSKRON.** Base visual común del ecosistema Kron.
> **Decisión:** [ADR-0012](../decisions/ADR-0012-kron-design-system.md) · **Código:** [`static/kds/`](../../static/kds/index.css)

KDS reúne tokens, componentes y reglas para que los productos Kron compartan una misma interfaz. Es CSS sin compilación ni framework. KronCode es el primer producto que lo usa; los neutros provienen del sistema de [KronFlow](https://github.com/Blandskron/KronFlow).

## Principios
1. **El contenido manda.** Código, mensajes y cambios ocupan la pantalla; el marco se retira.
2. **85 / 10 / 5.** Aproximadamente 85 % neutros, 10 % identidad y 5 % estados.
3. **Una acción principal por vista,** negra en claro y blanca en oscuro.
4. **Líneas antes que cajas.** Sin degradados, desenfoques ni sombras decorativas.
5. **Nada depende sólo del color.** Cada estado suma icono o texto.
6. **Todo es local.** Fuentes, iconos y hojas se sirven desde el equipo.

## Capas

| Nivel | Contenido | Archivo | ¿Cambia por producto? |
|---|---|---|---|
| 1. Primitivo | Escalas de color, tipografía, espacio, radio, movimiento | `kds/tokens/primitives.css` | No |
| 2. Semántico | Decisiones: fondo, texto, acción, estado | `kds/tokens/semantic.css` | No |
| 3. Componente | Botón, campo, navegación, código; densidad | `kds/tokens/components.css` | No |
| 4. Identidad | `--kron-product-*` | `css/brand.css` | **Sí** |

Los semánticos leen la identidad con un respaldo neutro: `var(--kron-product-accent, var(--kron-gray-900))`. Sin `brand.css`, el sistema sigue siendo utilizable.

Sobre los tokens van `base`, `atoms`, `molecules` y `organisms`. Cada grupo es una capa CSS (`@layer kds.*`), de modo que una hoja del producto, fuera de capas, siempre puede ajustar un componente sin pelear con la especificidad. `patterns/` guarda maquetas para el futuro IDE y `index.css` no las carga.

## Atomic Design

| Nivel | Definición | CSS | Plantillas de Django |
|---|---|---|---|
| **Átomo** | Un elemento con una función | `kds/atoms/` | `{% icon %}` |
| **Molécula** | Varios átomos con un propósito | `kds/molecules/` | `components/field.html`, `empty.html`, `dialog_head.html`, `toast.html` |
| **Organismo** | Una región autónoma | `kds/organisms/` | `components/toasts.html`, `<dialog>` |
| **Plantilla** | Distribución de una página | `organisms/app-shell.css`, `auth.css` | `base/base.html`, `auth.html`, `error.html` |
| **Página** | Plantilla con datos reales | `css/kroncode.css`, `css/chat.css` | `chat/`, `projects/`, `agents/`, `audit/`, `accounts/` |

### Cómo decidir
- ¿Sólo tiene sentido en KronCode, como un paso del agente? Va en `static/css/`, no en KDS.
- ¿Lo usaría otro producto Kron sin cambios? Va en KDS, en el nivel más bajo posible.
- ¿Todavía no existe la función? Va en `kds/patterns/` y en el catálogo como planificado.

### Dependencias
Un nivel sólo depende de los inferiores. El orden de `index.css` y sus capas lo refleja: `tokens → base → atoms → molecules → organisms → utilities`.

Las clases siguen `bloque__elemento--variante` y no llevan prefijo. Los tokens sí: `--kron-*`. Un componente declara sus variables internas con guion bajo (`--_tone`) y las variantes sólo cambian esas variables.

## Uso

```html
<html data-theme="dark" data-density="compact">
<link rel="stylesheet" href="kds/index.css">
<link rel="stylesheet" href="css/brand.css">
```

- **Tema:** `data-theme="light"` o `"dark"` (también `.dark`) en `<html>` o en un contenedor.
- **Densidad:** `comfortable` es la predeterminada; `compact` es la de KronCode. Con puntero táctil los objetivos crecen en ambas.

Enlaza las hojas por separado. Chromium resuelve mal las rutas de los `@import` anidados al precargarlas y genera peticiones 404.

### Desde otro stack
`static/kds/` no contiene plantillas, JavaScript ni referencias a KronCode. Angular, React y otros pueden usar los mismos archivos y clases. `kds/tokens/tokens.json` publica los tokens ya resueltos por tema, para herramientas que no leen CSS. `fonts.css` espera las fuentes en `../../vendor/`; al extraer la biblioteca hay que moverlas con ella.

KDS todavía no es un paquete independiente: se extraerá cuando un segundo producto lo consuma.

## Extender
1. Busca en el [catálogo](COMPONENT_CATALOG.md).
2. Si falta una variante, añádela al componente con tokens existentes.
3. Si falta un componente, créalo en el nivel que indica [Atomic Design](#atomic-design) e impórtalo en `index.css`.
4. Lo que sólo entiende KronCode va en `static/css/`.
5. Ejecuta `kds.py check` y actualiza el catálogo.

## Documentos
- [Design Tokens](DESIGN_TOKENS.md)
- [Component Catalog](COMPONENT_CATALOG.md)
- [Marca, logo, acento y voz](../../.agents/skills/kron-branding/SKILL.md)
- [UX/UI Guidelines](UX_UI_GUIDELINES.md)

