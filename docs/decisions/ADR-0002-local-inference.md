# ADR 0002: Inferencia Local (Local-First)

## Estado
Aceptado

## Contexto
Los desarrolladores son reacios a enviar el código fuente propietario de sus empresas a APIs cloud como OpenAI o Anthropic por temas de privacidad, NDA o políticas corporativas. Adicionalmente, desean poder ejecutar Blandskron AI sin conexión a internet obligatoria.

## Decisión
El núcleo de la propuesta de valor será la **Inferencia Local-First**. La plataforma debe ser capaz de operar a plena capacidad (chat y código) de forma desconectada utilizando hardware del consumidor. No se integrarán proveedores Cloud de forma obligatoria en la arquitectura core.

## Consecuencias
- **Positivas:** Máxima privacidad y control, costo cero de inferencia para el usuario.
- **Negativas:** La capacidad del agente estará severamente limitada por el hardware del cliente y el tamaño del modelo que puedan cargar. Debemos diseñar agentes resilientes ante respuestas de menor calidad de modelos pequeños.
