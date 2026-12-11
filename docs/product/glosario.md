# Glosario del Proyecto

- **AI-first**: Principio de diseño donde la estructura, documentación y estado del repositorio están optimizados para ser leídos e interpretados de manera eficiente por agentes de inteligencia artificial, evitando la ambigüedad.
- **Chat**: Interfaz conversacional con streaming e historial persistente. La integración de adjuntos forma parte del roadmap.
- **Blandskron Code**: Experiencia orientada al desarrollo donde un agente de IA analiza repositorios, sugiere parches y ejecuta comandos controlados en un entorno local (workspace).
- **GGUF (GPT-Generated Unified Format)**: Formato de archivo binario optimizado para almacenar modelos de lenguaje grandes (LLMs) cuantizados, utilizado ampliamente por llama.cpp para inferencia local rápida en CPU y GPU.
- **Human-friendly**: Principio que dictamina que a pesar de que el código y documentación se diseñen para IA, deben seguir siendo legibles, mantenibles y claros para los desarrolladores humanos.
- **Inference Backend (Motor de Inferencia)**: Capa abstracta responsable de cargar el modelo en memoria y procesar tokens. Su abstracción permite intercambiar el motor subyacente (ej. `llama-cpp-python` a un servidor compatible con OpenAI) sin afectar el resto del sistema.
- **Local-first**: Enfoque de arquitectura donde todos los datos, incluyendo el procesamiento de IA (inferencia), bases de datos y archivos, residen localmente en el equipo del usuario sin depender obligatoriamente de servicios en la nube.
- **Modo Asistido**: Nivel de autonomía donde el agente de código propone cambios o planes pero no modifica archivos ni ejecuta comandos sin la aprobación explícita del usuario.
- **Skill**: Unidad modular y documentada de capacidad del agente. Describe en Markdown y JSON los pre-requisitos, permisos, herramientas, y pasos necesarios para que el agente cumpla una tarea específica (ej. crear una aplicación Django).
- **Workspace**: Directorio local registrado en la aplicación. Las operaciones de archivo validan sus rutas canónicas respecto de su raíz.
- **Worker de IA (AI Task Worker)**: Proceso que consume trabajos de `InferenceJob`. Su integración con el chat y el agente es parte del roadmap.
