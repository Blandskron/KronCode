# UX/UI Guidelines

## Estructura de una pantalla
- La barra superior contiene el único `h1`, el enlace a la sección superior y las acciones de la página.
- El contenido empieza directamente. No repitas el título debajo.
- Una frase de introducción sólo si explica algo que la pantalla no muestra.

## Estados obligatorios

| Estado | Patrón |
|---|---|
| Carga breve | Texto con icono giratorio en el lugar del contenido |
| Carga con forma conocida | `skeleton` |
| Envío | `data-busy`: el botón queda ocupado y se anuncia |
| Vacío | Qué falta y una acción |
| Sin coincidencias | Distinto de vacío; ofrece limpiar el filtro |
| Error de campo | Junto al campo, con icono, enlazado por `aria-describedby` |
| Error de operación | Aviso que permanece hasta cerrarlo |
| Éxito | Aviso de 6 segundos que se detiene con puntero o foco |
| Dato no disponible | «—». Nunca el último valor conocido como si fuera actual |

## Confirmaciones
Sólo para lo irreversible o lo que cambia la privacidad. El texto nombra el objeto y la consecuencia, el botón repite la acción y el foco empieza en **Cancelar**. El rojo se reserva para acciones destructivas.

## Teclado y foco

| Atajo | Acción |
|---|---|
| `Ctrl+B` | Mostrar u ocultar la barra lateral; en el IDE, su panel lateral |
| `Ctrl+L` | Ir al mensaje o al buscador |
| `Ctrl+/` | Ver los atajos |
| `Ctrl+J` | IDE: mostrar u ocultar el panel inferior |
| `Ctrl+Shift+E`, `F`, `G` | IDE: explorador, búsqueda y Git |
| Flechas, `Inicio`, `Fin` | IDE: tamaño del panel, con el foco en su divisor |
| `Enter`, `Shift+Enter` | Enviar; salto de línea |
| `Esc` | Cerrar el diálogo o el cajón |

En macOS, `Cmd`. Todo atajo global usa modificador (WCAG 2.1.4). `Ctrl+P` abre un archivo por su nombre en el IDE.

- El foco siempre se ve, entra en el diálogo o cajón que se abre y vuelve a quien lo abrió.
- Lo oculto sale del orden de tabulación.

## Accesibilidad: WCAG 2.2 AA
- Texto 4.5:1; controles y foco 3:1.
- Objetivos de 24 px como mínimo; 44 px con puntero táctil.
- Sin desplazamiento horizontal a 320 px, equivalente a 400 % de ampliación.
- Las regiones con desplazamiento propio reciben foco y nombre.
- La respuesta del modelo no se lee palabra por palabra: se anuncia al terminar.

## Heurísticas de Nielsen aplicadas

| Heurística | Aplicación |
|---|---|
| Visibilidad del estado | Envíos ocupados, estado del motor, iteraciones consumidas |
| Lenguaje del usuario | Acciones de auditoría y errores en español |
| Control y libertad | Detener respuesta, `Esc`, cancelar con foco inicial |
| Consistencia | Un componente por patrón, plantillas compartidas |
| Prevención de errores | Confirmación, sin doble envío, vista previa del cambio |
| Reconocer antes que recordar | Atajos visibles, migas, sección activa |
| Eficiencia | Atajos, filtros, densidad compacta |
| Diseño minimalista | Sin títulos duplicados ni tarjetas superfluas |
| Recuperación | Errores persistentes con siguiente paso |
| Ayuda | Textos junto al campo y diálogo de atajos |

## Anchuras
Comprueba 320, 390, 1024 y 1440 px. Por debajo de 960 px la barra lateral pasa a ser un cajón; por debajo de 600 px las tablas se apilan. En el IDE, por debajo de 960 px cada panel lateral ocupa el sitio del editor y sólo se ve uno.

## Pendiente de verificar
- La interfaz no se ha abierto en WebKitGTK (Linux, salvo el arranque de la ventana) ni en WKWebView (macOS).
- Falta un recorrido con NVDA, Narrador o VoiceOver y con personas usuarias. axe detecta sólo una parte de los problemas.
