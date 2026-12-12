# Auditoría y roadmap del frontend

> **Fecha:** 2026-12-12 · **Línea base:** commit `e08c1b7` · **Arnés:** `tests/smoke/ui_quality.py`

## 1. Línea base y resultado

| Medida | Antes | Después |
|---|---:|---:|
| Combinaciones revisadas (pantalla × tamaño × tema) | 174 | 248 |
| Incumplimientos de axe | 402 | 0 |
| Combinaciones con contraste insuficiente | 102 | 0 |
| Combinaciones sin región principal | 126 | 0 |
| Controles sin nombre | 20 | 0 |
| Flujos de teclado y formularios | No había | 10 de 10 |
| Lighthouse: accesibilidad (acceso, panel, chat) | No medido | 100, 100, 100 |
| Lighthouse: rendimiento (acceso, panel, chat) | No medido | 100, 100, 95 |
| Peticiones externas | 0 | 0 |

axe detecta sólo una parte de los problemas de accesibilidad. Falta una revisión con lector de pantalla y con personas usuarias.

## 2. Hallazgos

| # | Hallazgo | Referencia | Gravedad | Ciclo |
|---:|---|---|---|---|
| 1 | Texto tenue entre 2.95:1 y 4.0:1 | WCAG 1.4.3 | Alta | 1 |
| 2 | Borde de campo a 1.45:1 y foco sin contorno | WCAG 1.4.11, 2.4.7 | Alta | 1 |
| 3 | Índigo en la acción principal; degradados y desenfoques | Coherencia Kron | Media | 1 |
| 4 | Sin Inter ni JetBrains Mono locales | Identidad | Media | 1 |
| 5 | Páginas con diálogos sin región principal, títulos duplicados y saltos de nivel | WCAG 1.3.1 | Alta | 2 |
| 6 | Marcado repetido: campos, avisos, vacíos, diálogos | Mantenibilidad | Media | 2 |
| 7 | Barra lateral oculta que seguía recibiendo el foco; sin enlace de salto ni `Esc` | WCAG 2.1.1, 2.4.1, 2.4.3 | Alta | 3 |
| 8 | Errores que desaparecían solos a los 5 segundos | WCAG 2.2.1 | Alta | 3 |
| 9 | Aprobar o iniciar una tarea no mostraba actividad y admitía doble envío | Nielsen 1 y 5 | Alta | 3 |
| 10 | El acceso afirmaba «Nada sale de aquí» con proveedores remotos disponibles | Honestidad | Alta | 3 |
| 11 | Confirmación roja para acciones no destructivas | Nielsen 4 | Media | 3 |
| 12 | Estado del sistema con valores viejos tras un fallo | Nielsen 1 | Media | 3 |
| 13 | Argumentos de herramienta como `repr` de Python | Nielsen 2 | Media | 3 |
| 14 | Envíos a modelos sin traducir ni filtrar en auditoría | Nielsen 2 | Media | 3 |
| 15 | Error de campo sin asociar | WCAG 1.3.1, 3.3.1 | Alta | 3 |

## 3. Ciclos

### Ciclo 1 — Fundamentos (`KDS-01`)
- **Entregables:** tokens en cuatro niveles, fuentes e iconos locales, `brand.css`, `kds.py`.
- **Aceptación:** ningún color fuera de los tokens; contraste AA en ambos temas; la base no menciona productos.
- **Pruebas:** `kds.py check`, `tests.design_system`, `VendorIntegrityTests`.

### Ciclo 2 — Componentes (`KDS-02`)
- **Entregables:** átomos, moléculas y organismos, `templates/components/`, etiquetas `kron` y catálogo vivo.
- **Aceptación:** sin estilos en línea ni marcado duplicado; `index.css` carga todos los componentes; los patrones futuros figuran como planificados.
- **Pruebas:** `ComponentTests`, `CatalogTests`, `DesignSystemTests`.

### Ciclo 3 — Pantallas y flujos (`KDS-03`)
- **Entregables:** todas las pantallas migradas, atajos, foco, estados ocupados, avisos y ventana de recuperación.
- **Aceptación:** flujos completos sólo con teclado; contratos del backend, preferencias y CSP intactos.
- **Pruebas:** flujos de `ui-quality.mjs`, `local-security.mjs`, `chat-rendering.mjs`, suite Django.

### Ciclo 4 — Validación y gobierno (`KDS-04`)
- **Entregables:** arnés Playwright con axe y Lighthouse, skills, `AGENTS.md`, ADR-0012 y esta documentación.
- **Aceptación:** 0 fallos en las 248 combinaciones; Lighthouse de 90 o más; ventana nativa comprobada.
- **Pruebas:** `ui_quality.py --lighthouse`, `desktop_window.py`, `build_bundle.py --verify`.

## 4. Evidencias
Se reproducen con los comandos de [Quality Gates](../quality/quality_gates.md#7-interfaz-y-kron-design-system).

| Comprobación | Plataforma | Resultado |
|---|---|---|
| `python manage.py test` | Windows 11 | 251 pruebas, 8 omitidas |
| `kds.py check` | Windows 11 | Sin problemas |
| `ui_quality.py --lighthouse` | Chrome, Windows 11 | 248 combinaciones, 10 flujos, 0 fallos |
| `local_asgi.py --chrome`, `chat-rendering.mjs` | Chrome, Windows 11 | Aprobadas |
| `desktop_window.py` | WebView2, Windows 11 | Aprobada: sesión, puente, tokens, fuentes y recuperación |
| Contenido del bundle | Windows 11 | Verificado |

## 5. Pendiente de verificar
- **Ejecutable en Windows local:** Smart App Control bloquea el archivo sin firma. Debe confirmarlo el workflow `Desktop smoke`.
- **Linux y macOS:** la interfaz no se ha abierto en WebKitGTK ni en WKWebView.
- **Lector de pantalla:** falta un recorrido con NVDA, Narrador o VoiceOver.

## 6. Siguientes mejoras
Dependen de funciones del roadmap y se abordan con ellas: gestión de modelos (Etapa 4), editor y terminal (5), permisos (7) y cambios Git (8). La extracción de KDS como paquete espera a su segundo consumidor.
