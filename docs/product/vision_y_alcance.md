# Visión y Alcance

## Visión del Producto
Blandskron AI será una plataforma local de inteligencia artificial que cualquier persona podrá descargar desde GitHub, instalar en su computador y utilizar desde una interfaz web privada. 
Blandskron AI permitirá iniciar sesión y utilizar un modelo local tanto como asistente conversacional como agente de programación capaz de analizar repositorios, crear y editar archivos, ejecutar validaciones y administrar cambios mediante Git.

El enfoque central de Blandskron AI es ser **Local-first**, **Django-first**, **AI-first**, **Human-friendly**, **Secure-by-design** y con **Replaceable inference**.

## Alcance del MVP
El Producto Mínimo Viable (MVP) permitirá:
1. Instalar Blandskron AI localmente de forma sencilla.
2. Crear un usuario e iniciar sesión de forma segura.
3. Registrar un modelo GGUF local.
4. Conversar con el modelo mediante streaming en una interfaz de Chat.
5. Crear, recuperar, renombrar y archivar conversaciones.
6. Registrar un repositorio local (Workspace).
7. Explorar y buscar archivos dentro del repositorio.
8. Solicitar a un agente local que analice una tarea y genere un plan.
9. Proponer cambios (como un visor de diff), solicitar aprobación y aplicar los cambios controladamente.
10. Ejecutar pruebas autorizadas y mostrar resultados.
11. Integración básica con Git (crear commit opcional, restaurar cambios).
12. Registrar cada acción del agente en auditoría.

## Restricciones del MVP (Lo que NO es Blandskron AI en su primera versión)
- NO ejecutará comandos arbitrarios.
- NO modificará archivos fuera del workspace autorizado.
- NO accederá a secretos ni expondrá llaves.
- NO descargará modelos automáticamente sin consentimiento.
- NO requerirá de internet obligatoriamente.
- NO prometerá compatibilidad universal con cualquier modelo sin pruebas previas.
- NO ejecutará múltiples agentes simultáneos que agoten el hardware básico.
- NO aplicará cambios destructivos sin aprobación.
- NO copiará interfaces, marcas o activos propietarios.

## Criterios de Éxito del Sprint 0.1
- Una persona y un agente pueden explicar el producto de la misma manera basándose en estos documentos.
