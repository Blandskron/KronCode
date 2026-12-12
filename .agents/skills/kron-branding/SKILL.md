---
name: "Kron Branding"
description: "Identidad visual y verbal de KronCode dentro del ecosistema Kron: logo, acento terracota, tono de los textos y alta de un producto nuevo. Úsala al tocar marca, textos visibles o brand.css."
---

# Kron Branding

## Propósito
Que cada producto se reconozca como parte de Kron y, a la vez, como él mismo. Sólo cambian el logo, el nombre y un acento.

## Cuándo usarla
- Al modificar `static/css/brand.css`, el logo, el manifiesto web o los títulos.
- Al redactar textos visibles.
- Al preparar otro producto Kron sobre la misma base.

## Identidad de KronCode
- **Nombre:** KronCode, en una palabra. Lema: *Your Code. Your Models. Your Agents.*
- **Firma del sistema:** Kron Design System, *By BLANDSKRON*. No aparece en la interfaz del producto.
- **Logo:** `static/img/kroncode-icon.svg`, entre 24 y 32 px junto al nombre. No se recolorea, deforma, gira, recompone ni se coloca sobre un fondo teñido. Es índigo y convive con el acento terracota porque aparece una sola vez por pantalla; cambiarlo es una decisión de marca.
- **Acento:** terracota `#C66B40`.
- **Compartido con todo Kron, no se toca:** neutros, estados, tipografía (Inter y JetBrains Mono), iconos (Lucide, trazo 1.75), forma, densidad y voz.

| Muestra | Contraste | Permitido |
|---|---|---|
| `#C66B40` sobre blanco | 3.76:1 | Indicadores, gráficos |
| `#A9532C` sobre blanco | 5.30:1 | Texto, enlaces, foco en claro |
| `#E08F68` sobre `#0D0D0D` | 7.28:1 | Texto y enlaces en oscuro |
| `#D98259` sobre `#0D0D0D` | Más de 3:1 | Foco en oscuro |

| Uso | Token |
|---|---|
| Enlace o texto con identidad | `--kron-accent` |
| Texto sobre fondo teñido | `--kron-accent-strong` |
| Indicador de selección, cursor de respuesta | `--kron-accent-solid` |
| Foco | `--kron-focus-ring` |

## Límites
- El acento no supera un 10 % de la vista y no se usa en botones principales, estados ni fondos amplios.
- Terracota y advertencia son cálidos: una advertencia lleva siempre su icono y su texto.
- Linear, Vercel, GitHub y otras marcas son referencias de calidad. No se copian su interfaz ni su identidad.

## Voz
- Español claro, en segunda persona y con verbos concretos: «Registrar workspace», no «Aceptar».
- Un error dice qué pasó y qué hacer. Sin disculpas, signos de exclamación ni culpas.
- No prometas privacidad absoluta: KronCode admite modelos remotos si el usuario los configura.
- Lo planificado no aparece en la interfaz.

## Un producto nuevo
1. Copia `static/css/brand.css` y define sus siete `--kron-product-*` por tema.
2. Comprueba 4.5:1 para texto y 3:1 para indicadores con `kds.py contrast`.
3. Sustituye logo, nombre, manifiesto y `theme-color`. No modifiques `static/kds/`.

## Criterio de calidad
Al quitar `brand.css` la aplicación queda neutra y sigue siendo usable.
