# Políticas de Seguridad (SECURITY.md)

Esta guía recoge los controles operativos de KronCode y el canal para reportar vulnerabilidades.

## Reporte de Vulnerabilidades
Canaliza los reportes de vulnerabilidades de forma privada con el equipo mantenedor. Incluye la versión afectada y el impacto observado con los datos sensibles redactados.

## Restricciones del Sistema

### Servidor web local

El arranque enlaza Uvicorn a `127.0.0.1`. El control de entrada valida el host y el puerto de escucha. Las solicitudes mutantes requieren el origen exacto del servicio local y pasan por la protección CSRF de Django. La política de contenido permite cargar scripts de la aplicación desde el mismo origen. [Protección CSRF en Django](https://docs.djangoproject.com/en/5.2/ref/csrf/) · [Directiva script-src de CSP](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy/script-src)

`/api/core/ping/` indica disponibilidad. Las métricas de `/api/core/health/` requieren una sesión autenticada. Los administradores se crean de forma interactiva y Django genera una clave de firma local cuando el usuario no proporciona una. [Configuración de la clave en Django](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/#secret-key)

### Workspaces

`CanonicalPathGuard` valida que la ruta real permanezca en el workspace de la sesión y protege archivos sensibles, incluso si se alcanzan por un enlace simbólico o una junction.

### Ejecución de herramientas

El registro valida los argumentos y el propietario del workspace. Las herramientas de subprocesos usan listas de argumentos, un entorno filtrado y `shell=False`. En Agent, las ediciones y los subprocesos requieren aprobación por defecto. El workspace puede preautorizar `run_tests`. Las pruebas autorizadas pueden ejecutar código del workspace.

Las herramientas de compilación e instalación buscan `.venv` o `venv` dentro del workspace. Rechazan intérpretes que resuelven fuera del proyecto. Ruff debe estar instalado para analizar código. La instalación admite sólo ruedas locales (`.whl`) y usa pip con `--isolated --no-index --no-deps`. Comprueba la procedencia de los paquetes y del intérprete antes de aprobar. El entorno virtual puede ejecutar código local y no proporciona aislamiento de red ni del sistema de archivos.

### Secretos y auditoría

Los accesos a archivos como `.env`, `.pem` e `id_rsa` están restringidos. Los resultados de herramientas y las descripciones de auditoría se redactan antes de guardarse. La [arquitectura actual](docs/architecture/current_architecture.md) documenta el alcance de los controles operativos.

## Modo de Autonomía
El modo predeterminado es Agent. Ask y Plan bloquean ediciones y procesos. Plan permite guardar el plan en la base de datos. Autonomous no se puede iniciar todavía. KronCode comprueba al arrancar el aislamiento real del equipo y lo muestra en el panel del agente. En Windows no impide que un comando escriba fuera del proyecto ni use la red. Consulta la [política de herramientas](docs/security/permission_model.md) antes de preautorizar pruebas. El código del proyecto se ejecuta con los permisos del usuario y puede acceder a la red.
