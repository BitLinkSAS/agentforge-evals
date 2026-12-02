# Contratos entre AgentForge y evals

Este directorio es la frontera entre `agentforge-api` (donde viven y se
ejecutan los agentes de cada empresa) y `agentforge-evals` (donde se archivan
y puntúan sus ejecuciones). Cualquier cambio aquí es un cambio de contrato:
ticket pareja en la API y, si toca el OpenAPI, en `agentforge-types`.

| Documento | Qué fija |
|---|---|
| [01 · Carpeta del agente](01-carpeta-del-agente.md) | Dónde vive cada agente y equipo exportado, qué archivo contiene qué, y cómo se calcula su versión (`config_hash`) |
| [02 · Captura de trazas](02-captura-de-trazas.md) | Cómo una conversación real llega a evals (`mode=production`) y cómo se redirige la telemetría |
| [03 · Ejecución de regresión](03-ejecucion-de-regresion.md) | Cómo evals pide a la API ejecutar un caso con efectos simulados |
| [04 · Acceso y credenciales](04-acceso-y-credenciales.md) | Quién ve qué: cliente sólo lo suyo, plataforma todo, nadie escribe sin ser servicio |
| [05 · Rutas y variables](05-rutas-y-variables.md) | Endpoints, puertos y variables de entorno de cada lado |

## Artefactos ejecutables

| Ruta | Contenido |
|---|---|
| `schemas/*.schema.json` | JSON Schema 2020-12 de cada archivo y mensaje. `$id` bajo `https://contracts.agentforge.bitlink.com.co/evals/` |
| `schemas/evidence.schema.json` | **Generado** desde `eval_ma.contracts.Evidence` con `scripts/export_contract.py`. No editar |
| `openapi.json` | **Generado** desde la API de evals con el mismo script |
| `vectores/config_hash.json` | Material → JSON canónico → huella. Django y evals los comprueban por separado |
| `vectores/service_token.json` | Semilla + propósito + organización → token de servicio (HKDF calculado con `cryptography`) |
| `../examples/bundles/` | Una organización sintética con tres agentes y un equipo, válidos contra todo lo anterior |

`tests/test_contracts.py` valida los esquemas, los ejemplos y un caso negativo
por regla. Un esquema que acepta lo que el documento prohíbe no protege nada.

## Invariantes de AgentForge que estos contratos sostienen

- **I-1 · Un artefacto emitido no cambia.** La evidencia se guarda byte a byte
  con su SHA-256; una reevaluación crea otro trabajo, nunca reescribe el
  original.
- **I-2 · Ningún inquilino ve datos de otro.** La organización sale de la
  credencial (token de servicio o JWT), nunca del cuerpo ni de un parámetro
  que el cliente elija.
- **I-4 · Exactamente una vez.** `run_id` = `trace_id` en producción; mismo
  `run_id` y mismos bytes devuelven el recibo original.
- **I-5 · Sin efectos sin aprobación.** En regresión `simulate_effects` es
  obligatorio y las herramientas `write`/`destructive` no se ejecutan.

## Pendiente por decisión

El frontal desde el que el cliente y el administrador **ven** las
evaluaciones (pestaña en el dashboard, consola propia con SSO, o ambos) se
decide después de integrar. El contrato de acceso está hecho para servir a
cualquiera de los tres sin cambios: ver [04](04-acceso-y-credenciales.md).
