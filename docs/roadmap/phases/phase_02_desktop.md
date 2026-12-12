# Etapa 2 — Desktop Foundation

> **Estado de la Etapa:** `En progreso` (`3 SP` pendientes · 1 tarea · Hito objetivo: `v0.3.0-alpha.1`)
> **Tareas terminadas:** `KC-02-T01` a `KC-02-T05` y `KC-02-T07` (launcher, servidor loopback, supervisor de procesos, ventana nativa, bundle PyInstaller y prueba del ejecutable). Su resumen está en [`CHANGELOG.md`](../../../CHANGELOG.md) y su detalle en el historial de Git.
> **Objetivo de la Etapa:** Transformar KronCode en una aplicación de escritorio nativa autónoma mediante el `Desktop Launcher`, `pywebview`, `Uvicorn` ASGI en puerto loopback dinámico, almacenamiento seguro en `keyring`, supervisión de procesos sin huérfanos y empaquetado reproducible con `PyInstaller --onedir` e instaladores iniciales.

---

## Épica E2.2 — Ventana Nativa `pywebview` y Empaquetado Base
### Historia Técnica H2.2 — Shell Nativo, Recuperación de Errores y Congelado `PyInstaller --onedir`

#### `KC-02-T06` — Constructores iniciales de instaladores Tier 1 (Inno Setup Windows y AppImage/DEB Linux)
- **Identificador único:** `KC-02-T06`
- **Título:** Constructores iniciales de instaladores Tier 1 (Inno Setup Windows y AppImage/DEB Linux)
- **Descripción:** Crear las definiciones versionadas de empaquetado para plataformas Tier 1: `packaging/windows/kroncode.iss` (Inno Setup 6: instalación por usuario sin UAC obligatorio, detección WebView2, accesos directos y desinstalación que preserva modelos/datos salvo confirmación explícita) y `packaging/linux/` (generadores de `.AppImage` y paquete `.deb` con entrada `.desktop`, icono SVG y dependencia `gir1.2-webkit2-4.1`), más esqueleto `.app`/`.dmg` en `packaging/macos/`.
- **Objetivo:** Entregar los primeros instaladores funcionales de doble clic desde la etapa Alpha.
- **Justificación técnica:** Validar tempranamente las restricciones reales de permisos de carpetas de instalación y librerías gráficas del SO en lugar de posponerlo todo al final del proyecto.
- **Estado actual:** `En progreso`
- **Dependencias:** `KC-02-T05`.
- **Archivos o componentes afectados:** `packaging/windows/kroncode.iss`, `packaging/linux/build_deb.sh`, `packaging/linux/build_appimage.sh`, `packaging/macos/build_dmg.sh`, `docs/distribution/packaging_strategy.md`.
- **Cambios requeridos:** Scripts parametrizados por versión semántica leída desde `apps/core/__version__.py`.
- **Punto de partida:** El workflow `Desktop smoke` compila y arranca el bundle en Windows y Ubuntu 22.04. Faltan el icono `.ico` del ejecutable, la ventana congelada con WebKitGTK en Linux, que hoy sólo se prueba con `--headless-check`, y cualquier build en macOS.
- **Riesgos:** Borrado accidental de modelos GGUF al desinstalar/actualizar (mitigado: los modelos viven en `platformdirs.user_data_dir`, fuera de `{app}` de Inno Setup y `/opt/kroncode`).
- **Consideraciones de seguridad:** Permisos de solo lectura para binarios instalados y generación de archivo `.sha256` junto a cada instalador construido.
- **Criterios de aceptación:** Compilación limpia del instalador en el entorno objetivo generando artefacto instalable y desinstalable sin tocar `user_data_dir/models`.
- **Pruebas requeridas:** Validación de sintaxis/ejecución del constructor de instalador en CI Tier 1.
- **Evidencias esperadas:** Artefacto instalador Alpha + checksum SHA-256 verificado.
- **Implementación:** `packaging/build_installer.py` verifica el bundle, lee la versión de `apps/core/__version__.py`, construye los formatos del sistema y escribe sus `.sha256`. `kroncode.iss` instala por usuario, retira los módulos de la versión anterior al actualizar, avisa si falta WebView2 y sólo borra datos tras una confirmación cuya respuesta predeterminada es no. El `.deb` instala en `/opt/kroncode` con propietario `root` y sin scripts de mantenimiento. El `.deb` y la AppImage usan el WebKitGTK del sistema, y el bundle de Linux incluye `PyGObject`. `tests/packaging/test_installers.py` instala, actualiza, arranca y desinstala en el runner, y comprueba que un modelo de prueba sobreviva.
- **Pendiente para `Presentar`:** La ejecución del workflow con los instaladores reales. El `.dmg` es un esqueleto sin compilar.
- **Definition of Done:** Cumple `DoD-01` a `DoD-10`.
- **Prioridad:** `P1`
- **Story Points:** `3` (`M`)
- **Skills requeridas:** `Desktop Application Engineer`, `DevOps Engineer`.
