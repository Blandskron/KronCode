---
name: "Kron Design System"
description: "Reglas, tokens --kron-* y componentes comunes del ecosistema Kron. Obligatoria antes de crear o modificar CSS, plantillas, iconos o cualquier aspecto visual."
---

# Kron Design System

## Propósito
Mantener una interfaz única para el ecosistema Kron: sobria, densa, accesible y reconocible. La base es agnóstica al framework y vive en `static/kds/`.

## Cuándo usarla
- Antes de tocar `static/kds/`, `static/css/`, `templates/` o las pantallas de `desktop/recovery.py`.
- Al diseñar una pantalla, un componente o un estado nuevo.

## Documentos
Lee sólo el que necesites, en `docs/design-system/`:

| Necesitas | Documento |
|---|---|
| Principios, capas y cómo extender | `DESIGN_SYSTEM.md` |
| Elegir un token | `DESIGN_TOKENS.md` |
| Ubicar un componente | `DESIGN_SYSTEM.md`, sección Atomic Design |
| Marcado y variantes | `COMPONENT_CATALOG.md` |
| Estados, formularios, teclado, textos | `UX_UI_GUIDELINES.md` |
| Color de producto, logo y voz | La skill `kron-branding` |

## Reglas
1. **Tokens.** Un componente lee tokens de componente o semánticos, nunca primitivos ni colores sueltos. Los colores sólo se declaran en `kds/tokens/`, `css/brand.css` y `css/code-theme.css`.
2. **Proporción.** Cerca de 85 % neutros, 10 % identidad y 5 % estados. La acción principal es negra en claro y blanca en oscuro; nunca usa el color de marca.
3. **Una acción principal por vista.** El resto son secundarias o discretas.
4. **Superficies.** Agrupa con espacio y líneas. Sin degradados, desenfoques ni sombras decorativas; la sombra queda para diálogos, avisos y cajones.
5. **Estados.** Icono o texto además del color. Toda vista resuelve carga, vacío, error y éxito.
6. **Contraste.** `--kron-text-tertiary` sólo sobre `bg`, `bg-subtle` y `surface`. Sobre fondos más oscuros usa `--kron-text-secondary`.
7. **Independencia.** `static/kds/` no menciona productos. Lo propio de KronCode va en `static/css/`.
8. **Reutiliza.** Busca en el catálogo antes de crear una clase. Un componente sube a `static/kds/` cuando otro producto también lo usaría.

## Procedimiento
1. Localiza el componente en el catálogo o en `/api/core/design-system/` con `DJANGO_DEBUG=True`.
2. Cambia el nivel más bajo que resuelva el problema: token, átomo, molécula, organismo.
3. Comprueba ambos temas, teclado y 320, 390, 1024 y 1440 px.
4. Ejecuta las validaciones y actualiza el catálogo si cambió el contrato.

## Validación
```bash
python .agents/skills/kron-design-system/scripts/kds.py check
python .agents/skills/kron-design-system/scripts/kds.py contrast
python .agents/skills/kron-design-system/scripts/kds.py tokens
```

`check` detecta colores sueltos, variables e iconos inexistentes, degradados, dependencia de producto en la base, estilos en línea, contraste insuficiente y `tokens.json` atrasado. `tokens` lo regenera. `icons --lucide RUTA` reconstruye el sprite desde el paquete oficial. Las pruebas de navegador están en `docs/quality/quality_gates.md`.

## Criterio de calidad
`kds.py check` sin problemas y `tests/smoke/ui_quality.py` sin fallos de axe, desborde, foco ni peticiones externas.
