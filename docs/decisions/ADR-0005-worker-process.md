# ADR 0005: Proceso Worker de Inferencia Independiente

## Estado
Aceptado

## Contexto
El modelo GGUF requiere cargarse en la memoria RAM, un proceso lento y pesado. Si el servidor Django HTTP carga el modelo, cada hilo web podría instanciar una copia (OOM) y las peticiones largas bloquearían el servidor (Event Loop Block). 

## Decisión
Se creará un proceso Worker persistente y exclusivo para la IA: `python manage.py run_ai_worker`. Este worker se iniciará en paralelo al servidor HTTP. Carga el modelo una sola vez y se comunica con Django (base de datos o cache) para procesar colas de tareas (generaciones de texto y ejecución de agentes asíncronos).

## Consecuencias
- **Positivas:** El servidor web se mantiene ágil. El modelo vive en un solo proceso persistente y evita reinicializaciones costosas.
- **Negativas:** El usuario final (o instalador) debe gestionar dos procesos del mismo proyecto en lugar de uno solo, elevando ligeramente la barrera técnica inicial.
