# Criterios Globales de Aceptación y Definition of Done — KronCode

> **Documento:** Estándar de Aceptación para Desarrolladores Humanos y Agentes Autónomos
> **Versión:** 1.0 (Etapa 0 — Discovery & Architecture)
> **Fecha:** 2026-12-10
> **Flujo Oficial BLANDSKRON:** `Por hacer → En progreso → Presentar → Terminado`

---

## 1. Reglas del Flujo de Trabajo BLANDSKRON

Cada tarea del backlog de KronCode transita obligatoriamente por cuatro estados:

1. **Por hacer:** Tarea completamente especificada, con dependencias resueltas o identificadas, talla Fibonacci asignada (si era `XXL / 13 SP`, ya descompuesta en subtareas `<= 8 SP`) y criterios de aceptación verificables.
2. **En progreso:** Un agente o desarrollador humano ha tomado la tarea, leído los documentos arquitectónicos y skills aplicables, e iniciado la implementación dentro del alcance exacto de archivos afectados.
3. **Presentar:** El código, las pruebas automatizadas, la actualización documental y el catálogo `docs/generated/asset-catalog.json` están completos, y se adjuntan las **evidencias verificables** (salida real de tests, capturas/logs reales, verificación de seguridad) para revisión.
4. **Terminado:** Todos los criterios de aceptación específicos de la tarea y la **Definition of Done (DoD) Global** han sido verificados con evidencia real. *Ningún agente puede marcar una tarea como Terminada basándose en suposiciones o pruebas no ejecutadas.*

---

## 2. Definition of Done (DoD) Global de KronCode

Toda tarea técnica del proyecto debe cumplir simultáneamente los siguientes **10 criterios universales** además de sus criterios específicos:

- [ ] **DoD-01 (Arquitectura):** Respeta el monolito modular Django, el sistema de diseño BLANDSKRON y los ADRs vigentes; si introduce una nueva dependencia externa o cambio estructural, incluye su ADR aprobado en `docs/decisions/`.
- [ ] **DoD-02 (Seguridad):** Cero secretos hardcodeados, cero `shell=True`, rutas validadas con `CanonicalPathGuard` (incluyendo protección frente a symlinks/junctions) y salidas HTML saneadas con `DOMPurify`.
- [ ] **DoD-03 (Offline & Local-First):** Ninguna funcionalidad base introduce dependencias de CDNs externos ni fallback silencioso hacia servicios en la nube.
- [ ] **DoD-04 (Multiplataforma):** El código utiliza `pathlib.Path`, `platformdirs`, codificación explícita `encoding='utf-8'` y abstracciones compatibles con Windows, Linux y macOS.
- [ ] **DoD-05 (Pruebas Automatizadas):** Incluye pruebas nuevas (unitarias, de integración o seguridad según corresponda) que fallarían si la funcionalidad se rompe, y el 100 % de la suite existente pasa sin regresiones.
- [ ] **DoD-06 (Honestidad de Interfaz):** La UI muestra exclusivamente datos y estados reales del backend (manteniendo la regla de oro de `SPRINTS.md`: cero métricas decorativas ni botones muertos).
- [ ] **DoD-07 (Accesibilidad e i18n):** Controles accesibles por teclado, atributos ARIA correctos, soporte de temas `light`/`dark`/`system` mediante variables CSS y textos coherentes en español (`gettext_lazy` en modelos/formularios).
- [ ] **DoD-08 (Documentación y Catálogo):** Actualiza la documentación técnica afectada, `CHANGELOG.md` y sincroniza `docs/generated/asset-catalog.json`.
- [ ] **DoD-09 (Reversibilidad):** Migraciones de base de datos reversibles o compatibles con respaldo previo, cambios atómicos en Git (incluyendo el tráiler `Co-authored-by` obligatorio de las reglas del workspace cuando un agente realice commits) y capacidad de revertir sin dejar estado corrupto.
- [ ] **DoD-10 (Evidencia Reproducible):** Se entrega el comando exacto de verificación ejecutado y su resultado real verificable.

---

## 3. Criterios de Aceptación Transversales por Subsistema Crítico

| Subsistema | Criterio Mínimo Innegociable de Aceptación Funcional |
|---|---|
| **Desktop Launcher** | Inicia desde ejecutable congelado en un sistema sin Python en `PATH`, migra SQLite en `platformdirs`, abre ventana nativa en < 3.5 s y al cerrar deja `0` procesos hijos activos. |
| **Universal Inference Gateway** | Conmuta entre un modelo GGUF local y un proveedor remoto configurado en `keyring` sin reiniciar la app; soporta streaming de texto/métricas, tool-calling adaptativo y cancelación real en < 500 ms. |
| **Model & Hardware Manager** | Descarga un GGUF real desde Hugging Face con pausa/reanudación y verificación SHA-256, lee su cabecera binaria, detecta RAM/VRAM real y evita bloqueos OOM con fallback funcional a CPU. |
| **IDE (Monaco + Terminal)** | Abre, edita, compara diffs y guarda archivos del workspace 100 % offline; abre terminal interactiva PTY/ConPTY capaz de ejecutar comandos interactivos y enviar señales de interrupción (`Ctrl+C`). |
| **Context Engine** | Indexa símbolos AST y texto `FTS5` respetando `.gitignore` y excluyendo `.env`/llaves; reindexa incrementalmente solo los archivos modificados y respeta el presupuesto real de tokens `n_ctx`. |
| **Secure Agentic Core** | Completa el ciclo de 7 fases de forma asíncrona; bloquea técnicamente mutaciones en `Ask` y `Plan`; exige aprobación según política en `Agent`; crea checkpoints previos y revierte cambios del agente sin destruir cambios previos no confirmados del usuario. |
