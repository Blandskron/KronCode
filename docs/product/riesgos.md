# Riesgos y Mitigaciones Iniciales

## 1. Agotamiento de Recursos Locales (OOM)
- **Riesgo:** Cargar modelos GGUF demasiado grandes para la memoria RAM/VRAM del usuario, causando que el sistema operativo mate el proceso o se congele.
- **Mitigación:** 
  - Validar los requisitos mínimos de memoria antes de cargar el modelo usando `psutil`.
  - Configurar límites estrictos de contexto.
  - Proveer diagnósticos claros y una guía de modelos recomendados según el hardware detectado.

## 2. Ejecución Insegura de Código (RCE)
- **Riesgo:** El agente, en modo autónomo, genera y ejecuta código malicioso o destructivo en la máquina del usuario (ej. `rm -rf /` o filtración de variables de entorno).
- **Mitigación:** 
  - Nunca usar `shell=True` en subprocesos.
  - Implementar un catálogo cerrado de herramientas permitidas.
  - Obligar el uso del Modo Asistido por defecto.
  - Limitar estrictamente el directorio de trabajo (Workspace) y verificar rutas canónicas para evitar *path traversal*.
  - Limpiar el entorno (`env`) y omitir llaves o credenciales.

## 3. Bloqueo del Servidor Web (Event Loop Block)
- **Riesgo:** La inferencia del LLM en la CPU bloquea el hilo principal del servidor Django, haciendo que la interfaz web sea inoperable durante la generación.
- **Mitigación:** 
  - Desacoplar la inferencia en un proceso dedicado (AI Task Worker) comunicado asíncronamente con Django.
  - Transmitir la generación mediante WebSockets/SSE sin retener el loop HTTP HTTP sincrónico.

## 4. Alucinación de Arquitectura por el Agente
- **Riesgo:** El agente inventa archivos, estructuras o dependencias que no existen en el proyecto porque no tiene contexto suficiente.
- **Mitigación:**
  - Mantener un repositorio estricto **AI-first**, con un catálogo actualizado de activos.
  - Indexación semántica del repositorio.
  - Obligar al agente a leer `AGENTS.md` y `SKILLS.md` antes de asumir estructuras.
