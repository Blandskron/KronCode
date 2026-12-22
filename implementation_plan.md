# KC-08-T02 · Herramientas Git del agente

1. Reutilizar GitManager desde apps/tools/catalog/git_tools.py. Retirar los ejecutores Git duplicados y git_restore. Exponer status, diff, log y branches como R0 con salidas acotadas y censura de secretos.
2. Aplicar PermissionEngine a create_branch, stage y commit como R4 con aprobación por operación en modos que admitan escritura. Prohibir restauraciones destructivas, reset, clean y push. Verificar también run_command.
3. Limitar las escrituras a rutas literales explícitas de la sesión. Comprobar cambios previos y preservar el índice ajeno incluso al confirmar varios archivos. Rechazar solicitudes sin evidencia suficiente.
4. Añadir preferencias validadas por workspace para GitFlow, Conventional Commits y coautoría, desactivadas por defecto. Mantener el panel para KC-08-T03.
5. Probar políticas por modo, aislamiento de cambios y perfiles opcionales en repositorios temporales. Ejecutar pytest dirigido y suite Django. Actualizar catálogo, arquitectura, changelog, fase, backlog y roadmap con resultados.

# KC-08-T01 · GitManager seguro

Estado inicial · Por hacer. Dependencias KC-01-T01 y KC-05-T02 terminadas.

1. Implementar en apps/projects/git_manager.py un servicio tipado con Git CLI, argumentos separados, shell=False, entorno controlado, timeout y prompts desactivados. Distinguir Git ausente, carpeta sin repositorio e inicialización explícita.
2. Leer estado porcelain v2 con registros NUL y renombrados, ramas, historial y diferencias. Crear y cambiar ramas, preparar o retirar archivos seleccionados y confirmar el índice. Reservar la selección visual por bloque para KC-08-T03.
3. Validar ramas, rutas canónicas, enlaces y destinos de clonación. Usar rutas literales tras -- y rechazar opciones, protocolos no admitidos y credenciales en URLs. Evitar exponer secretos en errores.
4. Añadir git_api.py y rutas Django restringidas al propietario del workspace con validación de entrada, protección CSRF y POST para escrituras. Mantener fuera de alcance el panel y las herramientas del agente.
5. Probar con repositorios temporales reales sin red, nombres Unicode, espacios, prefijos de opción, renombrados, clonación, aislamiento entre usuarios y ausencia de Git. Ejecutar pytest apps/projects/tests/test_git_manager.py, comprobaciones Django y suite del proyecto.
6. Registrar En progreso al iniciar la implementación y Presentar al reunir evidencias. Sincronizar arquitectura, changelog, catálogo, fase, backlog y roadmap. Marcar Terminado únicamente con los controles aprobados.
