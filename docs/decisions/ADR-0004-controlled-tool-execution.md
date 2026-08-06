# ADR 0004: Ejecución Controlada de Herramientas (Sandboxing)

## Estado
Aceptado

## Contexto
Otorgar a un modelo de IA local la capacidad de ejecutar comandos y modificar código conlleva riesgos masivos de seguridad y pérdida de datos, tales como borrar todo el disco accidentalmente o exponer secretos del sistema.

## Decisión
Blandskron AI **NO** expondrá un subproceso de terminal libre (`shell=True`) al modelo bajo ninguna circunstancia. Toda acción debe pasar por "Herramientas" (Tools) predefinidas y fuertemente tipadas en Pydantic. 
1. Los directorios estarán limitados al Workspace activo (`path traversal prevention`).
2. Existirán 3 modos de operación: Solo lectura, Asistido (aprobación humana obligatoria, por defecto) y Automático Controlado.
3. Se proveerán operaciones atómicas reversibles (ej. Git Restore automático en caso de fallo).

## Consecuencias
- **Positivas:** Seguridad por diseño, minimiza ataques y errores destructivos accidentales.
- **Negativas:** La IA será menos flexible que un usuario directo en terminal. Agrega complejidad al backend que debe implementar adaptadores específicos para cada herramienta en vez de un solo "run_bash".
