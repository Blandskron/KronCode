# Casos de Uso y Personas Usuarias

> Referencia fundacional de Blandskron AI. Los casos describen expectativas de producto. El estado de cada capacidad está en el [roadmap de KronCode](../roadmap/ROADMAP.md).

## Personas Usuarias Objetivo

### 1. El Desarrollador Privacidad-First (Local Dev)
- **Perfil:** Desarrollador de software que trabaja con proyectos confidenciales, bajo NDAs, o simplemente prefiere no enviar su código a servidores de terceros (OpenAI, Anthropic).
- **Necesidad:** Un asistente inteligente capaz de comprender toda su base de código local, proponer mejoras, refactorizar y escribir pruebas, pero que se ejecute 100% en su máquina.

### 2. El Entusiasta de Modelos Abiertos
- **Perfil:** Investigador o aficionado a la IA que constantemente prueba nuevos modelos GGUF descargados de HuggingFace.
- **Necesidad:** Una interfaz pulida y unificada que le permita cargar sus propios modelos GGUF, chatear con ellos y usarlos como agentes sin tener que configurar herramientas complejas por terminal ni depender de LM Studio u Ollama de forma obligatoria.

### 3. El Agente de Inteligencia Artificial (System Persona)
- **Perfil:** El propio modelo cargado en Blandskron AI.
- **Necesidad:** Encontrar un repositorio organizado (AI-first) con reglas claras, límites definidos y descripciones precisas de las herramientas disponibles para poder planificar y ejecutar sin alucinar estructuras que no existen.

---

## Casos de Uso Principales

### Experiencia Blandskron Chat
- **CU-Chat-01: Conversación General:** El usuario interactúa con un modelo local para resolver dudas generales de programación o tareas textuales, con soporte de streaming fluido.
- **CU-Chat-02: Consulta de Documentos Adjuntos:** El usuario adjunta un archivo PDF, texto o código al chat y pregunta detalles específicos sobre él. El agente responde utilizando únicamente la información proporcionada en el documento.
- **CU-Chat-03: Gestión de Historial:** El usuario puede tener varios hilos de conversación, buscarlos, archivarlos o eliminarlos.

### Experiencia Blandskron Code (Agente de Programación)
- **CU-Code-01: Análisis de Repositorio:** El usuario registra una carpeta local. El agente escanea e indexa los archivos respetando el `.gitignore`, permitiendo realizar preguntas globales sobre la arquitectura del proyecto.
- **CU-Code-02: Implementación de Funcionalidad Asistida:** El usuario pide al agente crear una nueva funcionalidad (ej. un modelo de Django y su endpoint). El agente investiga, crea un plan, genera los archivos (diff), y se detiene a esperar aprobación. Una vez aprobado, aplica los cambios.
- **CU-Code-03: Ejecución de Pruebas y Autocorrección:** Después de aplicar cambios, el agente ejecuta el conjunto de pruebas predefinidas. Si fallan, el agente lee el log de error, propone un parche, y re-ejecuta la prueba hasta que pase, bajo un límite de iteraciones.
- **CU-Code-04: Auditoría y Rollback:** El usuario revisa en el panel de auditoría exactamente qué comandos ejecutó el agente, qué archivos modificó y solicita deshacer una iteración completa (Git restore).
