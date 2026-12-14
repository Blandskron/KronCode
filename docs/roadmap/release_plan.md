# Estrategia y Plan de Versiones — KronCode

> **Documento:** Gobernanza de Versiones Semánticas y Requisitos Verificables de Promoción
> **Última actualización:** 2026-12-13
> **Regla Rectora:** Ninguna versión de KronCode puede declararse alcanzada ni mucho menos "Estable" por el mero hecho de cerrar tickets en un listado. Cada salto de madurez exige **evidencias objetivas de calidad, seguridad, empaquetado, instalación limpia y funcionamiento real**.

---

## 1. Cadena Evolutiva de Versiones (`SemVer 2.0.0`)

```mermaid
flowchart LR
    P["Prototipo Técnico\nv0.2.0-proto\n(Fin Etapa 1)"] --> A["Alpha\nv0.3.0-alpha – v0.4.0-alpha\n(Etapas 2, 3 y 4)"]
    A --> M["MVP\nv0.5.0-mvp\n(Fin Etapa 5)"]
    M --> B["Beta\nv0.6.0-beta – v0.9.0-beta\n(Etapas 6, 7, 8 y 9)"]
    B --> RC["Release Candidate\nv0.9.5-rc.1 – v1.0.0-rc.x\n(Etapas 10, 11 y 12)"]
    RC --> S["Primera Versión Estable\nv1.0.0\n(Cierre Etapa 12)"]
    S --> E["Evolución Posterior\nv1.1.0+\n(Etapa 13+)"]
```

---

## 2. Definición y Criterios Verificables de Paso entre Versiones

### 2.1 Prototipo Técnico (`v0.2.0-proto` — Cierre de Etapa 1)
- **Estado:** Criterios cumplidos al cerrar la Etapa 1 el 2026-12-11. El repositorio todavía no tiene la etiqueta `v0.2.0-proto`.
- **Qué es:** Monolito Django saneado, renombrado a **KronCode**, ejecutándose sobre Django 5.2 LTS + Uvicorn ASGI local con SQLite WAL en `platformdirs` y vulnerabilidades críticas heredadas cerradas.
- **Evidencias obligatorias para promover desde Baseline:**
  1. `0` ocurrencias de `shell=True` verificadas por test AST (`QG-02`).
  2. `CanonicalPathGuard` bloquea escapes por symlinks/junctions reales en pruebas automatizadas.
  3. `DOMPurify` y librerías base (`marked`, `highlight.js`) vendorizadas localmente; test offline confirma `0` peticiones a CDNs y bloqueo de payloads XSS.
  4. `ToolRegistry.execute_tool` conectado al 100 % con `AuditEvent` consultable desde la interfaz.

### 2.2 Alpha (`v0.3.0-alpha.1` a `v0.4.0-alpha.3` — Etapas 2, 3 y 4)
- **Estado:** El código de las etapas 2, 3 y 4 está terminado desde el 2026-12-12. Las evidencias 2 y 3 sólo se han reunido con motores, proveedores y descargas simulados: falta repetirlas con los reales antes de publicar la Alpha.
- **Qué es:** Primera aplicación de escritorio empaquetada (`Desktop Launcher` + `pywebview` + `PyInstaller --onedir`) con el **Universal Inference Engine**, **Model Manager** y **Hardware Manager** operativos.
- **Evidencias obligatorias para declarar Alpha:**
  1. Ejecutable empaquetado arranca con doble clic en una máquina/VM **sin Python instalado** (Tier 1: Windows x64 y Linux x64), crea BD en `platformdirs`, guarda `SECRET_KEY` y API keys en `keyring`, y al cerrar deja `0` procesos huérfanos.
  2. `InferenceGateway` completa conversaciones en streaming con cancelación real (< 500 ms) tanto contra un archivo GGUF local vía `llama-server` como contra al menos 2 adaptadores HTTP (ej. Ollama/OpenAI-compatible y Anthropic/Gemini).
  3. `ModelManager` descarga un archivo GGUF real desde Hugging Face, soporta pausa/reanudación, valida su `SHA-256`, inspecciona su cabecera binaria y `HardwareManager` previene cargas OOM con fallback comprobado a CPU.

### 2.3 Producto Mínimo Viable — MVP (`v0.5.0-mvp` — Cierre de Etapa 5)
- **Estado:** El código de la Etapa 5 está terminado desde el 2026-12-13: layout multipanel, API de archivos, editor Monaco offline, comparación de versiones, apertura rápida, terminal interactiva `xterm.js` (ConPTY/PTY), búsqueda global con reemplazo previsualizado y Panel de Problemas. Para publicar la etiqueta `v0.5.0-mvp` resta ejecutar el recorrido completo con un modelo GGUF local real en instalación limpia.
- **Qué es:** KronCode deja de ser una app de chat con modelos para convertirse en un **entorno de desarrollo funcional**: el usuario puede abrir un repositorio, navegar y buscar en su árbol, editar múltiples archivos en **Monaco Editor** offline, comparar diffs, usar una terminal real **xterm.js** (ConPTY/PTY) y colaborar con el asistente local o remoto.
- **Evidencias obligatorias para declarar MVP:**
  1. Prueba E2E completa **100 % desconectada de Internet (`air-gapped`)**: abrir workspace → abrir 3 archivos en pestañas Monaco → editar y guardar con detección de conflictos → visualizar diff → ejecutar pruebas reales del proyecto en la terminal integrada `xterm.js` → conversar con modelo GGUF local.
  2. Instalador inicial funcional en plataformas Tier 1 (< 180 MB sin modelos) probado en instalación limpia.
  3. Tiempo de arranque de ventana < 4.0 s y cero pérdida de datos al cerrar con pestañas abiertas (alerta de cambios sin guardar operativa).

### 2.4 Beta Pública (`v0.6.0-beta.1` a `v0.9.0-beta.4` — Etapas 6, 7, 8 y 9)
- **Qué es:** Incorporación de las capacidades agénticas diferenciales: **Context Engine** incremental (`Tree-sitter` + `FTS5` + `sqlite-vec`), **Secure Agentic Core** asíncrono con los 4 modos (`Ask`, `Plan`, `Agent`, `Autonomous`), `CheckpointManager` no destructivo, **Panel Git** completo y soporte de **Skills + Cliente MCP**.
- **Evidencias obligatorias para declarar Beta:**
  1. `PermissionEngine` demuestra mediante suite de ataque que `Ask Mode` y `Plan Mode` jamás pueden modificar archivos ni ejecutar subprocesos aunque el LLM sea manipulado por prompt injection.
  2. `CheckpointManager` revierte una sesión multi-archivo del agente dejando intactas las modificaciones locales previas no confirmadas del usuario humano.
  3. `Context Engine` indexa incrementalmente cambios en < 500 ms respetando `.gitignore` y excluyendo `.env`/secretos (`0` fugas en *Context & Privacy Inspector*).
  4. Compatibilidad verificada con archivos `AGENTS.md`/`SKILL.md` y conexión controlada a un servidor MCP de referencia.

### 2.5 Release Candidate (`v0.9.5-rc.1` a `v1.0.0-rc.x` — Etapas 10, 11 y Primera Mitad Etapa 12)
- **Qué es:** Funcionalidad `v1.0` congelada (*Feature Freeze*): incluye roles multiagente, puente LSP de diagnósticos/autocompletado y matriz multiplataforma completa en estabilización.
- **Evidencias obligatorias para promover a RC:**
  1. `100 %` de los Quality Gates (`QG-01` a `QG-06`) en verde en GitHub Actions sobre **Windows, Linux y macOS**.
  2. Prueba real de migración de actualización (`v0.5.0-mvp` / `beta` → `rc`) conservando base de datos SQLite, sesiones, configuraciones en `keyring` y modelos GGUF sin intervención manual.
  3. Auditoría de accesibilidad (`axe-core` WCAG AA en temas claro y oscuro) sin defectos críticos ni bloqueos de teclado.
  4. `0` bugs abiertos de severidad Crítica (`S0`) o Alta (`S1`) de seguridad, corrupción de datos o procesos huérfanos.

### 2.6 Primera Versión Estable (`v1.0.0` — Cierre de Etapa 12)
- **Qué es:** Lanzamiento oficial de **KronCode 1.0** listo para uso cotidiano profesional.
- **Requisitos innegociables para declarar `v1.0.0` Estable:**
  1. Superación de al menos un ciclo RC completo con pruebas de instalación limpia y desinstalación en las plataformas declaradas en `docs/distribution/packaging_strategy.md` (sección 5) (sin declarar soporte en hardware/arquitecturas no verificadas empíricamente).
  2. Instaladores firmados digitalmente, notarizados en macOS, publicados junto a `SHA256SUMS.txt`, `sbom.cyclonedx.json` y `THIRD_PARTY_LICENSES.txt`.
  3. Métricas reales del protocolo `KronEval` medidas, registradas y cumpliendo los umbrales de `docs/quality/quality_gates.md`.
  4. Documentación de usuario, arquitectura y catálogo `docs/generated/asset-catalog.json` 100 % sincronizados con el código publicado.

### 2.7 Evolución Posterior (`v1.1.0+` — Etapa 13 y Mantenimiento Continuo)
- **Qué es:** Expansión modular no disruptiva tras la estabilidad de `v1.0.0`: KronCode como Servidor MCP opt-in, depuración DAP multi-lenguaje extendida y conectores opcionales hacia el ecosistema Kron (`Agnara`, `KronForge`, `KronShield`, `KronDocs`, `KronPlan`, `KronLearn`) manteniendo retrocompatibilidad de datos SQLite y workspaces.
