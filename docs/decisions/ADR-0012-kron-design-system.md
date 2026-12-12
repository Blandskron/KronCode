# ADR 0012: Kron Design System, Recursos Visuales Locales y Herramientas de Validación de Interfaz

## Estado
Aceptado (2026-12-12)

## Contexto
La interfaz tenía tokens propios en una hoja de 1.481 líneas que mezclaba base, componentes e identidad. El índigo de las acciones no guardaba relación con KronFlow, 102 de 174 combinaciones incumplían el contraste AA y no había fuentes locales ni pruebas automáticas de accesibilidad. El ecosistema Kron necesita una base común que no dependa de Django.

## Decisión
1. Crear **Kron Design System** en `static/kds/`: CSS sin compilación, tokens `--kron-*` en cuatro niveles, capas `@layer` y Atomic Design. Hereda los neutros de KronFlow y no menciona productos.
2. Separar la identidad en `static/css/brand.css`. KronCode usa terracota `#C66B40` con variantes accesibles. El logo no cambia.
3. Vendorizar en `static/vendor/`, según ADR-0006, **Inter** 5.3.2 y **JetBrains Mono** 5.3.1 (OFL-1.1, subconjuntos latinos) y un sprite de **Lucide** 1.91.0 (ISC) sólo con los iconos en uso.
4. Usar **Playwright**, **axe-core** y **Lighthouse** como herramientas de desarrollo. No se añaden a los requisitos, al repositorio ni al bundle; el arnés recibe la ruta donde están instaladas.
5. Incorporar la skill **ui-ux-pro-max** (MIT) como base de consulta. El KDS prevalece sobre sus recomendaciones.
6. Mantener las clases sin prefijo. Los tokens, que sí cruzan productos y contenedores, llevan `--kron-`.

## Alternativas descartadas
- **Tailwind o una biblioteca de componentes:** exigen compilación o Node.js, en contra de ADR-0006.
- **Web Components:** aportarían aislamiento, pero obligan a JavaScript para mostrar controles básicos.
- **Publicar KDS como paquete ahora:** con un solo consumidor, el contrato cambiaría sin beneficio.

## Consecuencias
- **Positivas:** una sola fuente visual, identidad intercambiable, contraste verificado en cada prueba y reutilización desde otros stacks.
- **Negativas:** `static/kds/` y las fuentes se mantienen a mano hasta extraer la biblioteca. La página carga unas 25 hojas pequeñas; en loopback no tiene efecto medible, pero un producto remoto debería unirlas.
