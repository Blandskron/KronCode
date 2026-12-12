# Design Tokens

> Los valores viven en el CSS; este documento explica cuándo usar cada uno. `kds.py contrast` imprime el contraste medido y [`tokens.json`](../../static/kds/tokens/tokens.json) los valores resueltos.

## Regla de consumo
Un componente lee tokens de **componente** o **semánticos**. Los primitivos sólo alimentan a los semánticos, salvo espacio, radio, tipografía y movimiento, que son escalas de uso directo.

## Superficies y bordes

| Token | Claro | Oscuro | Uso |
|---|---|---|---|
| `--kron-bg` | `#ffffff` | `#0d0d0d` | Página |
| `--kron-bg-subtle` | `#fafafa` | `#141414` | Barra lateral, código |
| `--kron-bg-muted` | `#f5f5f5` | `#1c1c1c` | Mensaje propio, etiqueta, cabecera de código |
| `--kron-bg-emphasis` | `#efefef` | `#262626` | Pista de medidor, avatar |
| `--kron-surface`, `--kron-surface-raised` | `#ffffff` | `#141414`, `#1c1c1c` | Panel; diálogo y aviso |
| `--kron-border`, `--kron-border-strong` | `#e5e5e5`, `#d4d4d4` | `#303030`, `#3d3d3d` | Separación decorativa |
| `--kron-border-input` | `#8a8a8a` | `#737373` | Límite de un control, 3:1 o más |

## Texto y acción

| Token | Uso |
|---|---|
| `--kron-text` | Títulos y cuerpo |
| `--kron-text-secondary` | Apoyo; válido sobre cualquier superficie neutra |
| `--kron-text-tertiary` | Metadatos. Sólo sobre `bg`, `bg-subtle` y `surface` |
| `--kron-text-disabled` | Sólo controles deshabilitados |
| `--kron-action`, `--kron-on-action` | Acción principal y su texto |

## Identidad

| Token | Claro | Oscuro | Uso |
|---|---|---|---|
| `--kron-accent` | `#a9532c` | `#e08f68` | Enlaces |
| `--kron-accent-strong` | `#8a4120` | `#efcfbd` | Texto sobre `accent-subtle` |
| `--kron-accent-solid` | `#c66b40` | `#c66b40` | Indicadores y gráficos, nunca texto |
| `--kron-focus-ring` | `#a9532c` | `#d98259` | Foco visible |

## Estados
`success`, `warning`, `danger` e `info`, cada uno con su variante `-subtle` de fondo. Siempre con icono o texto.

## Escalas

| Grupo | Valores |
|---|---|
| Espacio `--kron-space-*` | 0, 1 (4 px), 2, 3, 4 (16 px), 5, 6, 8 (32 px), 10, 12, 16, 20, 24, 32 |
| Texto `--kron-font-size-*` | 11, 12, 13, 14 (base), 16, 18, 20, 24, 32, 40, 56 |
| Radio `--kron-radius-*` | 2, 4, 6, 8, 12, 16, `full` |
| Duración `--kron-duration-*` | 100, 150, 200, 300 ms |

`prefers-reduced-motion` anula las animaciones.

## Densidad

| Token | `comfortable` | `compact` | Táctil |
|---|---:|---:|---:|
| `--kron-button-height-sm` | 32 | 28 | 36 |
| `--kron-button-height-md` | 36 | 32 | 44 |
| `--kron-input-height` | 40 | 36 | 44 |
| `--kron-nav-item-height` | 36 | 32 | 44 |
| `--kron-topbar-height` | 56 | 48 | igual |

## Excepciones
- **Resaltado de sintaxis:** `css/code-theme.css` declara colores propios porque son funcionales. Alcanzan 4.5:1 sobre el fondo de código.
- **Pantallas de arranque y recuperación:** `desktop/recovery.py` copia los valores porque se muestra sin servidor. Una prueba comprueba que no se separen.

## Añadir o cambiar un token
1. Decláralo en su nivel y en ambos temas.
2. Si es color de texto o control, añade el par a `kds.py` para medir su contraste.
3. Ejecuta `kds.py tokens` y `kds.py check`.
