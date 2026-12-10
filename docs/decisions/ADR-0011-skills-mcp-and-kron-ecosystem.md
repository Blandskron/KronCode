# ADR 0011: Integración Desacoplada con Skills Estándar, MCP y Ecosistema Kron (`KronForge` y `Agnara`)

## Estado
Aceptado (Etapa 0 — Evolución a KronCode, 2026-12-10)

## Contexto
KronCode necesita soportar estándares abiertos de instrucciones y herramientas (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `SKILL.md` y **Model Context Protocol — MCP**) así como habilitar sinergias con el ecosistema open source de BLANDSKRON (**`KronForge`**, **`Agnara`**, `KronShield`, `KronDocs`, `KronPlan`, `KronLearn`), respetando la regla estricta de **funcionar de forma 100 % independiente** y no introducir dependencias obligatorias cuya madurez o versión de Python comprometa el empaquetado multiplataforma.

La investigación verificó que:
- **`KronForge`** provee protocolos *agents-first*, catálogos validados por JSON Schema y skills en Markdown/metadatos que encajan directamente y sin dependencias binarias con el sistema de skills y `docs/generated/asset-catalog.json` de KronCode.
- **`Agnara`** define una arquitectura Python *capability-first* orientada a Python 3.14+, mientras que la matriz de binarios congelados de KronCode (`PyInstaller`, `pywebview`, `pywinpty`, `llama-cpp-python`, `tree-sitter`) requiere Python 3.12 para garantizar wheels estables en Windows, Linux y macOS.

## Decisión
1. Crear `apps/skills_mcp` como módulo dedicado para gestionar el descubrimiento jerárquico de instrucciones (`AGENTS.md`, `SKILL.md`, `CLAUDE.md`, `GEMINI.md`) y actuar como **Cliente MCP** (`stdio` con entorno aislado y `HTTP/SSE`), sometiendo toda instrucción o herramienta externa a la autoridad superior del `PermissionEngine`.
2. Adoptar compatibilidad nativa de formato documental y esquemas de skills/catálogos con **`KronForge`**, permitiendo importar y exportar skills sin acoplamiento de runtime obligatorio.
3. Evolucionar el orquestador interno de KronCode aplicando el patrón arquitectónico *capability-first* (desacoplando capacidades de dominio respecto a transportes HTTP/WS/MCP) y definir **contratos de adaptador opcionales (Plugin Ports)** para conectar `Agnara`, `KronShield`, `KronDocs`, `KronPlan` y `KronLearn` en la Etapa 13 sin convertirlos en dependencias requeridas para instalar o ejecutar KronCode.

## Consecuencias
- **Positivas:** Interoperabilidad inmediata con repositorios preparados para Antigravity, Claude Code, Codex y KronForge; estabilidad garantizada del build multiplataforma en Python 3.12; arquitectura limpia preparada para converger con `Agnara` cuando el ecosistema binario adopte Python 3.14+.
- **Negativas:** Requiere mantener claramente documentada la precedencia entre archivos de instrucciones cuando un repositorio externo contiene simultáneamente `AGENTS.md` y `CLAUDE.md`.
