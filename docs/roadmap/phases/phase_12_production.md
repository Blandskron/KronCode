# Etapa 12 — Production Readiness

> **Estado de la Etapa:** `Por hacer` (`32 SP` · 7 tareas · Hito objetivo: **`v1.0.0` Primera Versión Estable**)
> **Objetivo de la Etapa:** Ejecutar el endurecimiento final de seguridad, automatizar la matriz completa de compilación, empaquetado, firma, notarización y generación de SBOM en GitHub Actions para Windows, Linux y macOS, implementar el `UpdateManager` seguro, verificar instalación limpia/actualización/desinstalación/modo offline en todas las plataformas declaradas y publicar **KronCode 1.0.0** respaldado por evidencias reales.

---

## Épica E12.1 — Seguridad Integral, Matriz Multiplataforma CI/CD y Cadena de Suministro
### Historia Técnica H12.1 — Pentest Automatizado, Compilación Multi-OS, Firma y SBOM

#### `KC-12-T01` — Auditoría integral de seguridad pre-producción, pruebas de intrusión automatizadas y validación del benchmark `KronBench-Lite`
- **Identificador único:** `KC-12-T01`
- **Título:** Auditoría integral de seguridad pre-producción, pruebas de intrusión automatizadas y validación del benchmark `KronBench-Lite`
- **Descripción:** Ejecutar una revisión adversarial completa contra los **20 vectores del Threat Model** (`docs/security/threat_model.md`), consolidando una suite roja automatizada `tests/security/test_redteam_suite.py` (ataques encadenados: repo malicioso con symlink + `.git/hooks` + `AGENTS.md` envenenado + imagen Markdown exfiltradora + GGUF con SSTI + MCP rug-pull + DNS rebinding + CSWSH WebSocket) y ejecutando el arnés reproducible **`KronBench-Lite`** (20 tareas reales de ingeniería) y **`ToolCallingEval`** (50 casos) para registrar las métricas reales del producto.
- **Objetivo:** Certificar con evidencia empírica que ningún vector del Threat Model es explotable y medir las tasas reales de éxito agéntico antes de `v1.0.0`.
- **Justificación técnica:** Cumple los Quality Gates `QG-02`, `QG-03`, `QG-04` y la regla de no declarar estabilidad sin pruebas reales.
- **Estado inicial:** `Por hacer`
- **Dependencias:** Etapas 4, 7, 8, 9, 10 y 11 completadas.
- **Archivos o componentes afectados:** `tests/security/test_redteam_suite.py`, `tests/evals/kronbench_lite/`, `docs/quality/benchmarks_history/v1.0.0-rc.md`.
- **Cambios requeridos:** Arnés de evaluación reproducible y remediación inmediata de cualquier hallazgo detectado durante la auditoría.
- **Riesgos:** Descubrir regresiones sutiles de permisos al encadenar subsistemas (propósito exacto de esta tarea antes del release).
- **Consideraciones de seguridad:** Verificación adicional de que `TELEMETRY_ENABLED` sea `False` y que en 30 minutos de ejecución offline `0` paquetes DNS/TCP salgan del loopback.
- **Criterios de aceptación:** `100 %` de los ataques de `test_redteam_suite.py` son neutralizados y auditados; métricas reales de `KronBench-Lite` y `ToolCallingEval` documentadas con hardware/modelo/seed exactos cumpliendo umbrales de `quality_gates.md`.
- **Pruebas requeridas:** Ejecución completa de `test_redteam_suite.py`, `pip-audit` y `KronBench-Lite`.
- **Evidencias esperadas:** Informe verificable en `docs/quality/benchmarks_history/` y logs de CI en verde.
- **Definition of Done:** Cumple `QG-02` a `QG-04` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Cybersecurity Engineer`, `QA Engineer`, `AI Engineer`.

#### `KC-12-T02` — Matriz completa de GitHub Actions CI/CD multiplataforma (Windows `x64`/`ARM64`, Linux `x64`/`arm64`, macOS `arm64`/`x86_64`)
- **Identificador único:** `KC-12-T02`
- **Título:** Matriz completa de GitHub Actions CI/CD multiplataforma (Windows `x64`/`ARM64`, Linux `x64`/`arm64`, macOS `arm64`/`x86_64`)
- **Descripción:** Construir los workflows definitivos `.github/workflows/ci.yml` y `.github/workflows/release.yml` según `docs/distribution/packaging_strategy.md`: matriz de pruebas en cada PR sobre Ubuntu, Windows y macOS; y matriz de compilación reproducible disparada por tags `v*` generando instaladores **Windows `.exe` (Inno Setup)**, **Linux `.AppImage` y `.deb`**, y **macOS `.app` / `.dmg`** para las arquitecturas validadas en la sección 5 de `packaging_strategy.md` (registrando con honestidad cualquier arquitectura Tier 2/3 si un wheel de terceros presentase bloqueo upstream).
- **Objetivo:** Automatizar al 100 % la generación reproducible de instaladores multiplataforma sin builds artesanales en máquinas personales.
- **Justificación técnica:** Los builds manuales introducen deriva de dependencias, riesgos de supply chain e imposibilidad de auditar el origen de un binario.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-02-T06`.
- **Archivos o componentes afectados:** `.github/workflows/ci.yml`, `.github/workflows/release.yml`, `packaging/windows/`, `packaging/linux/`, `packaging/macos/`, `requirements.lock`.
- **Cambios requeridos:** Lockfile con hashes verificados, caché determinista de assets vendorizados verificados por SHA-256 y compilación nativa en runners GitHub Actions (`windows-latest`, `windows-11-arm`, `ubuntu-22.04`, `ubuntu-24.04-arm`, `macos-14` ARM64, `macos-13` Intel).
- **Riesgos:** Disponibilidad o cambios de runners Intel macOS / Windows ARM en GitHub Actions (parametrizar matriz separando claramente artefactos Tier 1 bloqueantes y Tier 2/3 verificados).
- **Consideraciones de seguridad:** Permisos mínimos `permissions: contents: read` en `ci.yml`, acciones de terceros fijadas por commit SHA inmutable (*pinned Actions*) para prevenir ataques de supply chain en GitHub Actions.
- **Criterios de aceptación:** El pipeline construye sin intervención humana todos los instaladores de las plataformas soportadas a partir de un entorno limpio con dependencias fijadas por hash.
- **Pruebas requeridas:** Ejecución real del workflow de build en rama/tag pre-release (`v1.0.0-rc.1`).
- **Evidencias esperadas:** Artefactos compilados en GitHub Actions para los 3 sistemas operativos.
- **Definition of Done:** Cumple Sección 20 y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `8` (`XL`)
- **Skills requeridas:** `DevOps Engineer`, `Desktop Application Engineer`, `Cybersecurity Engineer`.

#### `KC-12-T03` — Suite automatizada de instalación limpia sin Python, desinstalación limpia, migración entre versiones y cero procesos huérfanos en 3 SO
- **Identificador único:** `KC-12-T03`
- **Título:** Suite automatizada de instalación limpia sin Python, desinstalación limpia, migración entre versiones y cero procesos huérfanos en 3 SO
- **Descripción:** Implementar `tests/packaging/test_lifecycle_matrix.py` ejecutado como job posterior al build en Windows, Linux y macOS: **1) Clean Install:** instala silenciosamente el paquete (`.exe /VERYSILENT`, `.deb`/`.AppImage`, montaje `.dmg`) en entorno sin Python en `PATH`, verifica arranque, creación de `platformdirs`, carga de página IDE offline y cierre con `0` procesos huérfanos; **2) Upgrade & Data Preservation:** pre-puebla una BD SQLite de versión previa + un archivo `.gguf` simulado en `user_data_dir/models`, instala encima la nueva versión y comprueba backup `.bak`, migraciones exitosas y conservación intacta del modelo y conversaciones; **3) Clean Uninstall:** ejecuta desinstalador verificando eliminación completa de binarios instalados sin destruir `user_data_dir/models` del usuario.
- **Objetivo:** Certificar con pruebas reales todo el ciclo de vida del software en manos del usuario final (`QG-05`).
- **Justificación técnica:** Garantiza que una actualización jamás borre los gigabytes de modelos GGUF descargados por el usuario ni corrompa su base SQLite.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-12-T02`.
- **Archivos o componentes afectados:** `tests/packaging/test_lifecycle_matrix.py`, `tests/packaging/fixtures/legacy_db_fixture.py`, `.github/workflows/release.yml`.
- **Cambios requeridos:** Scripts automatizados de instalación/desinstalación desatendida por SO y aserciones sobre árbol de procesos y sistema de archivos.
- **Riesgos:** Bloqueo de archivos `.dll`/`.exe` en uso durante actualización en Windows si KronCode seguía abierto (configurar `AppMutex` en Inno Setup para detectar si KronCode está abierto y solicitar cierre ordenado antes de reemplazar binarios).
- **Consideraciones de seguridad:** Verificar permisos de archivos creados tras la instalación.
- **Criterios de aceptación:** Las 3 pruebas (Clean Install, Upgrade con conservación de modelos/BD, Clean Uninstall) pasan automáticamente en los 3 sistemas operativos.
- **Pruebas requeridas:** Ejecución completa en la matriz `release.yml`.
- **Evidencias esperadas:** Reporte automatizado de `test_lifecycle_matrix.py` en los 3 SO.
- **Definition of Done:** Cumple `QG-05` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `QA Engineer`, `Desktop Application Engineer`, `DevOps Engineer`.

#### `KC-12-T04` — Firma criptográfica de binarios/instaladores, notarización Apple macOS, generación de SBOM CycloneDX, checksums y `THIRD_PARTY_LICENSES`
- **Identificador único:** `KC-12-T04`
- **Título:** Firma criptográfica de binarios/instaladores, notarización Apple macOS, generación de SBOM CycloneDX, checksums y `THIRD_PARTY_LICENSES`
- **Descripción:** Integrar en el pipeline de publicación: generación automática de **SBOM** (`sbom.cyclonedx.json`), compilación verificada de **`THIRD_PARTY_LICENSES.txt`** (incluyendo avisos legales de todas las dependencias Python, JS vendorizadas y `llama.cpp`), generación de `SHA256SUMS.txt` firmado con clave pública de release (Ed25519 / Cosign / GPG), integración de firma Authenticode Windows (`signtool`) y firma `codesign` con *Hardened Runtime* + `xcrun notarytool` + `stapler` para macOS (con documentación clara para builds comunitarios sin certificado comercial).
- **Objetivo:** Cumplir los estándares profesionales de seguridad de cadena de suministro y cumplimiento legal Open Source.
- **Justificación técnica:** Mitiga `TM-18` y `TM-19`, evita bloqueos críticos de macOS Gatekeeper y asegura cumplimiento estricto de licencias MIT/BSD/ISC/Apache-2.0/MPL-2.0.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-12-T02`.
- **Archivos o componentes afectados:** `packaging/signing/`, `packaging/macos/entitlements.plist`, `packaging/generate_sbom_and_licenses.py`, `LICENSE`, `.github/workflows/release.yml`.
- **Cambios requeridos:** Definir licencia oficial abierta del repositorio raíz (`LICENSE`, actualmente pendiente según la sección de licencia de `CONTRIBUTING.md`), generador auditable de licencias de terceros, firma de manifiesto de release.
- **Riesgos:** Cuando un fork comunitario ejecuta GitHub Actions sin los secretos de certificados Apple/Windows configurados, el workflow debe completar el build produciendo artefactos sin firma propietaria + `SHA256SUMS.txt`, marcando explícitamente `signed: false` sin romper la capacidad de compilar desde forks open source.
- **Consideraciones de seguridad:** Certificados y llaves de firma almacenados exclusivamente en GitHub Encrypted Secrets de entorno protegido `release` con aprobación manual.
- **Criterios de aceptación:** Cada build de release produce `sbom.cyclonedx.json` válido, `THIRD_PARTY_LICENSES.txt` completo dentro del bundle, `SHA256SUMS.txt` firmado y pasos de firma/notarización operativos.
- **Pruebas requeridas:** Verificación automática de validez JSON del SBOM, verificación `sha256sum -c` y auditoría de que ninguna dependencia GPL incompatible sin excepción haya ingresado al árbol.
- **Evidencias esperadas:** Artefactos SBOM, licencias y checksums generados y verificados en CI.
- **Definition of Done:** Cumple `SEC-SUP-02` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `DevOps Engineer`, `Cybersecurity Engineer`.

---

## Épica E12.2 — Actualizaciones Seguras, Onboarding y Lanzamiento `v1.0.0`
### Historia Técnica H12.2 — Update Manager Verificado, Experiencia Inicial y Certificación Final

#### `KC-12-T05` — Implementar `UpdateManager` opt-in verificado criptográficamente con respaldo automático de SQLite y preservación de modelos GGUF
- **Identificador único:** `KC-12-T05`
- **Título:** Implementar `UpdateManager` opt-in verificado criptográficamente con respaldo automático de SQLite y preservación de modelos GGUF
- **Descripción:** Construir `desktop/updater.py` y su vista en Ajustes: comprobación **desactivable (y nunca bloqueante offline)** contra el manifiesto JSON firmado de GitHub Releases; cuando existe versión superior, informa changelog y permite al usuario descargar el instalador/actualización en segundo plano mediante `DownloadManager`, verifica **tanto el digest `SHA-256` como la firma criptográfica Ed25519** del manifiesto con la clave pública embebida en KronCode antes de permitir ejecutar el instalador al cerrar la aplicación.
- **Objetivo:** Permitir mantener KronCode actualizado frente a mejoras y parches de seguridad sin exponer al usuario a actualizaciones comprometidas (`TM-19`).
- **Justificación técnica:** Un actualizador que solo comprueba HTTPS sin verificar firma criptográfica del manifiesto es vulnerable si un espejo o CDN intermedio resulta comprometido.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-02-T01`, `KC-12-T04`.
- **Archivos o componentes afectados:** `desktop/updater.py`, `apps/core/views.py`, `templates/accounts/settings.html`, `tests/security/test_update_verification.py`.
- **Cambios requeridos:** Verificación de firma Ed25519 (`cryptography` o implementación verificada), modo 100 % silencioso sin errores cuando el equipo está offline y lanzamiento seguro del instalador verificado tras cierre limpio del `Desktop Launcher`.
- **Riesgos:** Falsos intentos de red en entornos *air-gapped* (ofrecer toggle explícito *"Modo 100 % Offline / Desactivar comprobación de actualizaciones"*, respetado estrictamente en el arranque).
- **Consideraciones de seguridad:** Si la firma Ed25519 o el `SHA-256` fallan por 1 solo bit, eliminar inmediatamente el archivo descargado, registrar `AuditEvent` crítico de seguridad y bloquear la ejecución.
- **Criterios de aceptación:** Acepta únicamente paquetes firmados con la llave privada correspondiente y con `SHA-256` coincidente; rechaza y elimina paquetes manipulados o con ataque de *downgrade* de versión.
- **Pruebas requeridas:** Tests criptográficos con par de claves de prueba: firma válida, binario alterado 1 byte, firma inválida y intento de *version rollback/downgrade*.
- **Evidencias esperadas:** `pytest tests/security/test_update_verification.py` al 100 %.
- **Definition of Done:** Cumple `RF-DESK-05`, `TM-19` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P1`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Desktop Application Engineer`, `Cybersecurity Engineer`.

#### `KC-12-T06` — Empaquetado opcional CLI `pyproject.toml`, asistente *First-Run Onboarding* y documentación final de usuario y arquitectura `v1.0.0`
- **Identificador único:** `KC-12-T06`
- **Título:** Empaquetado opcional CLI `pyproject.toml`, asistente *First-Run Onboarding* y documentación final de usuario y arquitectura `v1.0.0`
- **Descripción:** Añadir `pyproject.toml` limpio para permitir instalación opcional como paquete Python (`pipx install kroncode` → comando `kroncode` / `kroncode /ruta/proyecto`); implementar el asistente de bienvenida de primer arranque (*First-Run Onboarding* en 3 pasos: 1. Resumen real de tu Hardware detectado; 2. Elige cómo empezar: *Importar GGUF local*, *Descargar GGUF recomendado*, *Conectar Ollama/LM Studio* o *Configurar API Key*; 3. Abrir tu primer Workspace con preferencia de privacidad); y sincronizar toda la documentación pública (`README.md`, `SECURITY.md`, `DEVELOPMENT.md`, guías de usuario y matriz real de compatibilidad).
- **Objetivo:** Garantizar una experiencia de primer uso impecable tanto para usuarios de instalador gráfico como para desarrolladores Python.
- **Justificación técnica:** Como los instaladores no incluyen modelos GGUF pesados de forma obligatoria, el *First-Run Onboarding* guía al usuario en menos de 60 segundos hacia un motor operativo sin confusión.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-12-T01`, `KC-12-T03`, `KC-12-T05`.
- **Archivos o componentes afectados:** `pyproject.toml`, `templates/onboarding/welcome.html`, `apps/accounts/views.py`, `README.md`, `SECURITY.md`, `DEVELOPMENT.md`, `docs/distribution/packaging_strategy.md` (sección 5).
- **Cambios requeridos:** Entry point `[project.scripts] kroncode = "desktop.launcher:main"`, flujo de bienvenida omitible y funcional 100 % offline, actualización veraz de todos los documentos raíz.
- **Riesgos:** Ninguno si `pyproject.toml` lee la misma lista de dependencias verificada del proyecto.
- **Consideraciones de seguridad:** El onboarding deja la telemetría en `OFF` y explica de forma transparente la diferencia entre ejecución `LOCAL` y `REMOTA`.
- **Criterios de aceptación:** `pip install .` expone el comando `kroncode` funcional; en una base de datos virgen se presenta el onboarding en 3 pasos permitiendo operar offline importando un GGUF local sin internet.
- **Pruebas requeridas:** Test E2E del flujo *First-Run Onboarding* offline y test de build `python -m build` del wheel Python.
- **Evidencias esperadas:** Wheel construido + tests E2E de onboarding en verde.
- **Definition of Done:** Cumple `DoD-01` a `DoD-10`.
- **Prioridad:** `P1`
- **Story Points:** `3` (`M`)
- **Skills requeridas:** `UX/UI Engineer`, `Technical Product Owner`, `DevOps Engineer`.

#### `KC-12-T07` — Protocolo final de certificación `KronEval`, sincronización de catálogo y acta de lanzamiento `v1.0.0`
- **Identificador único:** `KC-12-T07`
- **Título:** Protocolo final de certificación `KronEval`, sincronización de catálogo y acta de lanzamiento `v1.0.0`
- **Descripción:** Ejecutar la lista completa de verificación de `docs/roadmap/release_plan.md` Sección 2.6 sobre el candidato final (`v1.0.0-rc`), verificar `python manage.py generate_asset_catalog --check`, consolidar en `CHANGELOG.md` y `docs/quality/benchmarks_history/v1.0.0.md` todas las evidencias reales de rendimiento, seguridad, accesibilidad e instalación limpia en cada plataforma validada, y emitir la certificación formal para etiquetar **`v1.0.0`**.
- **Objetivo:** Asegurar que la primera versión estable cumpla rigurosamente cada compromiso técnico sin excepciones ni declaraciones no verificadas.
- **Justificación técnica:** Cierre formal gobernado por evidencias según la Sección 24 de la misión.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-12-T04`, `KC-12-T06`.
- **Archivos o componentes afectados:** `CHANGELOG.md`, `apps/core/__version__.py`, `docs/generated/asset-catalog.json`, `docs/quality/benchmarks_history/v1.0.0.md`.
- **Cambios requeridos:** Verificación final de `QG-01` a `QG-06` y actualización de versión a `1.0.0` tras aprobación humana explícita.
- **Riesgos:** Ninguno; no introduce código funcional nuevo.
- **Consideraciones de seguridad:** No realizar push ni publicar release sin autorización explícita del mantenedor humano.
- **Criterios de aceptación:** Los 6 Quality Gates (`QG-01`..`QG-06`) aprobados con evidencias reales enlazadas y `0` defectos `P0`/`P1` abiertos.
- **Pruebas requeridas:** Suite completa del repositorio + smoke tests de instaladores finales.
- **Evidencias esperadas:** Acta `v1.0.0.md` con hashes `SHA-256`, métricas reales y resultados de matriz CI.
- **Definition of Done:** Cumple `release_plan.md` Sección 2.6 y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `1` (`XS`)
- **Skills requeridas:** `QA Engineer`, `Technical Product Owner`, `Software Architect`.
