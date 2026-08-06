# ADR 0003: Formato GGUF por Defecto

## Estado
Aceptado

## Contexto
Existen múltiples formatos y librerías para ejecutar modelos en local (PyTorch, Transformers, ONNX, GGUF). La plataforma necesita un motor de inferencia rápido, eficiente en memoria, fácil de instalar y compatible con la mayoría de hardware de consumidores (CPU + RAM unificada, o GPUs modestas).

## Decisión
Se establece **GGUF** como el formato por defecto para los modelos locales e implementaremos el motor inicial con **llama-cpp-python**.

## Consecuencias
- **Positivas:** GGUF es el estándar actual para cuantización y ejecución en CPU/GPU híbrida. No requiere instalar PyTorch masivo ni CUDA drivers estrictos en modo CPU.
- **Negativas:** Obliga a los usuarios a conseguir versiones GGUF de los modelos (aunque abundan en HuggingFace). Restringe el ecosistema comparado con vLLM o TGI, pero estas alternativas son demasiado pesadas para hardware estándar.
