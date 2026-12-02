# 02 · Captura de trazas de producción

Cada turno real de un agente o equipo de un cliente puede llegar a evals como
una `Evidence` con `mode=production`. evals la archiva byte a byte y la puntúa
con su perfil automático según el muestreo.

## Recorrido

```
widget / WhatsApp / Telegram / voz / API v1
        │
        ▼
ChannelRouter.process_incoming ─► _run_with_handoffs ─► AgentRunner (uno por salto, mismo trace_id)
        │
        ▼ al terminar _run_with_handoffs (todos los saltos del turno)
agents/evals/productor.py: construye Evidence, la serializa UNA vez y la guarda en EnvioAEvals (outbox)
        │
        ▼ tarea Celery enviar_a_evals (reintenta los mismos bytes)
POST {EVALS_BASE_URL}/v1/runs?mode=production     Authorization: Bearer afe1.ingest.<org>.<mac>
        │
        ▼
202 recibo {id, sha256, job_id, sampling}  → EnvioAEvals.estado = enviado
```

### Reglas del productor

- **Una Evidence por turno completo, no por salto.** `registrar_turno` corre
  una vez por salto con el mismo `trace_id`; capturar ahí daría varias
  ejecuciones con el mismo `run_id` y evals respondería `409`.
- **Se serializa una sola vez.** Los bytes se guardan en el outbox y cada
  reintento envía exactamente esos bytes. Si cambiaran, evals respondería
  `409` y el turno quedaría sin archivar.
- **`run_id` = `trace_id`.** El reintento de Meta, el reencolado de Celery y
  el reinicio del worker dan el mismo recibo. Es I-4 aplicado a la
  evaluación.
- **Respuestas de evals:**
  - `202`: enviado.
  - `409`: fallo permanente; indica un defecto del productor.
  - `413` o `422`: fallo permanente; se registra el código.
  - `5xx` o error de red: reintento con espera exponencial, hasta 10 veces.
- **No se capturan:** las conversaciones con `channel_type="eval"`,
  `environment` distinto de producción, la vista previa del panel ni las
  regresiones. Así se evita que evals se evalúe a sí mismo.
- **Sin `EVALS_BASE_URL` no se escribe outbox ni sale nada a la red.** Es el
  estado por defecto, y el que exigen las pruebas.
- **Despliegue gradual.** `EVALS_CAPTURE_ORGS` es la lista de organizaciones
  activas (`*` = todas) y `EVALS_CAPTURE_RATE` (0–1) la fracción de turnos
  enviados, decidida por la huella del `trace_id`. Aparte, evals decide con
  `EVAL_SAMPLE_RATE` qué fracción de lo recibido puntúa; recibido siempre
  queda archivado.

## Correspondencia Turn / Message → Evidence

| Evidence | Origen en `agentforge-api` |
|---|---|
| `schema_version` | `1` |
| `run_id`, `trace_id` | `Turn.trace_id` |
| `conversation_id` | `Conversation.id` |
| `agent_id` | `AgentTeam.id` si el agente de entrada supervisa un equipo; si no, `Agent.id` |
| `application_version` | `config_hash` de esa carpeta, calculado como en [01](01-carpeta-del-agente.md) |
| `prompt_version` | `"v<AgentVersion.numero>"` de la versión activa |
| `model` | `Message.model_used` de la respuesta final |
| `messages` | Turno de usuario y respuesta, con `tool_calls` en formato OpenAI (`function.name`, `function.arguments`) para la métrica `trajectory` |
| `response` | Texto final enviado al usuario |
| `contexts`, `retrieved_context_ids` | `Message.metadata["retrieval"]`: texto e `chunk_id` de los fragmentos que vio el modelo |
| `spans[]` con `kind="agent"` | Un span por salto. `agent_id` del agente que respondió en ese salto, `attributes["agentforge.hop"]` con el orden global, `attributes["agentforge.turn"]` con el turno de usuario y `duration_ms`. Es la entrada de la métrica `handoffs`, que sólo juzga saltos dentro de un mismo turno |
| `spans[]` con `kind="tool"` / `"llm"` | Uno por `record_tool` y por llamada al modelo, con `parent_span_id` del salto |
| `tool_calls[]`, `tool_calls_complete` | `Turn.tool_calls`: `name`, `success` (`ok`), `effect`. Los argumentos van ya redactados por `record_tool` |
| `usage[]`, `usage_complete` | Una fila por `ConsumoModelo` del `trace_id`: `call_id`, tokens y `cost_usd` según `TarifaModelo`, con `cost_basis` `measured` o `estimated` |
| `duration_ms` | `Turn.elapsed_ms` |
| `trace_complete` | `true` si el turno terminó sin `failed` |
| `task_verified`, `critical_incident` | `null`: en producción nadie lo verificó todavía. Las etiquetas humanas llegan después |
| `agentforge` (extensión) | `{channel, environment, abstained, is_grounded, error_code}`. evals la conserva en el archivo; `Evidence` admite campos extra |

**Privacidad:**

- **Instrucciones:** `instructions` no se envía; el prompt vive en la carpeta
  del agente, versionado por `config_hash`.
- **Mensajes y fragmentos:** viajan porque sin ellos no hay evaluación. Sólo
  los ve quien tenga `evals:evidence` en su organización, o la plataforma
  (ver [04](04-acceso-y-credenciales.md)).
- **Cuerpo de la `Evidence`:** nunca lleva correo, teléfono ni el
  identificador del visitante.

## Redirigir la telemetría

evals no sustituye la observabilidad existente. Las tres salidas conviven:

| Destino | Cómo se enruta | Para qué |
|---|---|---|
| **evals** | `EVALS_BASE_URL` y la semilla de tokens (este documento) | Archivo con veredicto, comparación entre versiones y puerta de regresión |
| **Langfuse / Opik / Phoenix** | `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_EXPORTER_OTLP_HEADERS` y `OTEL_SERVICE_NAME` (`agents/trace.py:init_otel`, sin cambios) | Explorar trazas y latencias en una herramienta de terceros |
| **Sentry** | `SENTRY_DSN` | Errores |

Para que una herramienta externa muestre la nota de evals junto a su traza,
`GET /v1/runs/{id}/evaluations/{jid}/annotations?platform=opik|phoenix`
prepara los cuerpos con los `span_id` originales.

Un productor que ya exporte OTLP puede enviar a evals
`{"otlp": {"resourceSpans": [...]}}` en lugar de `spans[]`. evals proyecta las
convenciones OpenInference y `gen_ai.*`; el lote debe traer una sola traza
completa.
