# Branding Guidelines

## Arquitectura de marca
**BLANDSKRON** firma el sistema. **Kron** es la familia. Cada producto, como **KronCode**, aporta nombre, logo y un acento.

| Compartido, no se toca | Propio de cada producto |
|---|---|
| Neutros, estados, tipografía, iconos, forma, densidad, voz | Nombre, logo y siete `--kron-product-*` por tema |

## KronCode
- **Nombre:** KronCode, en una palabra.
- **Lema:** *Your Code. Your Models. Your Agents.*
- **Logo:** [`static/img/kroncode-icon.svg`](../../static/img/kroncode-icon.svg). Se muestra entre 24 y 32 px junto al nombre. No se recolorea, deforma, gira ni se coloca sobre un fondo teñido.
- **Acento:** terracota `#C66B40`.

El logo oficial es índigo y el acento es terracota. Conviven porque el logo aparece una sola vez por pantalla. Cambiar el logo es una decisión de marca que no forma parte de este sistema.

## Terracota

| Muestra | Contraste | Permitido |
|---|---|---|
| `#C66B40` sobre blanco | 3.76:1 | Indicadores, gráficos |
| `#A9532C` sobre blanco | 5.30:1 | Texto, enlaces, foco en claro |
| `#E08F68` sobre `#0D0D0D` | 7.28:1 | Texto y enlaces en oscuro |
| `#D98259` sobre `#0D0D0D` | Más de 3:1 | Foco en oscuro |

Se usa para la sección activa, los enlaces, el foco, la marca de las respuestas y el cursor de escritura. No se usa en botones principales, estados, fondos amplios ni texto corrido.

## Tipografía e iconos
- **Inter** para la interfaz y **JetBrains Mono** para código, rutas y nombres técnicos. Ambas variables, OFL-1.1.
- **Lucide**, ISC, trazo 1.75. Sin emojis ni iconos de otras familias.

## Voz
Español claro, en segunda persona. Los botones nombran la acción: «Registrar workspace». Los errores dicen qué pasó y qué hacer. Sin exclamaciones, disculpas ni promesas absolutas de privacidad.

## Producto nuevo
1. Copia `static/css/brand.css` y define los siete tokens en ambos temas.
2. Mide 4.5:1 para texto y 3:1 para indicadores.
3. Sustituye logo, nombre, manifiesto y `theme-color`.
4. No modifiques `static/kds/`.
