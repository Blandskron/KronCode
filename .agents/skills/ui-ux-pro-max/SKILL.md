---
name: "UI UX Pro Max"
description: "Base local y consultable de guías UX, accesibilidad, interacción, formularios, gráficos y estilos. Úsala para contrastar una decisión de interfaz; en KronCode nunca sustituye al Kron Design System."
---

# UI UX Pro Max

## Propósito
Consultar reglas de UX verificables antes de diseñar o revisar una interfaz. Funciona sin conexión y sólo usa la biblioteca estándar de Python.

## Cuándo usarla
- Al diseñar un flujo, un formulario, un diálogo, una navegación o un gráfico.
- Al revisar accesibilidad, foco, estados de carga, vacío y error, o respuesta táctil.

No hace falta para backend, datos o infraestructura.

## Precedencia en KronCode
El proyecto ya tiene sistema visual. Si la base recomienda otra cosa, **gana el Kron Design System**:
1. `kron-design-system`: tokens, componentes y reglas visuales.
2. `kron-branding`: identidad de KronCode.
3. Esta skill: criterios de UX y accesibilidad.

No generes otra paleta, tipografía ni estilo. No uses `--design-system`, `--persist`, `--tokens` ni `--preview`: crearían un segundo sistema. Los bloques GSAP, Tailwind, Phosphor y Google Fonts son referencia; incorporarlos exigiría un ADR.

## Uso
Desde la raíz del repositorio:

```bash
python .agents/skills/ui-ux-pro-max/scripts/search.py "error summary validation" --domain ux
python .agents/skills/ui-ux-pro-max/scripts/search.py "keyboard focus modal" --domain ux -n 5
python .agents/skills/ui-ux-pro-max/scripts/search.py "decorative icon aria hidden" --domain icons
python .agents/skills/ui-ux-pro-max/scripts/search.py "real-time dashboard" --domain chart
```

- Escribe la consulta en inglés, con una sola intención y de 2 a 5 términos.
- Indica siempre `--domain`: `ux`, `web`, `icons`, `chart`, `style`, `typography`, `color` o `product`.
- KronCode es Django Templates con CSS y JavaScript propios. No hay stack equivalente: `html-tailwind` sirve para HTML semántico, sin sus clases.
- Si no hay resultados, reformula una vez. Si tampoco aparece, dilo; no inventes una regla.
- No incluyas datos privados del proyecto en la consulta.

## Referencias
- `references/quick-reference.md`: todas las reglas por categoría.
- `references/pro-rules.md`: lista previa a la entrega, pensada para apps móviles nativas.

## Criterio de calidad
Una recomendación se aplica sólo si cumple WCAG 2.2 AA, usa tokens `--kron-*` y pasa `kds.py check`.

## Procedencia
Adaptada de [ui-ux-pro-max-skill](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) (MIT, ver `LICENSE`) a través de [KronFlow](https://github.com/Blandskron/KronFlow), commit `658c8394`. Datos, referencias y scripts sin cambios; sólo se reescribió este archivo.
