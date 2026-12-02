# 03 · Ejecución de regresión

evals **nunca ejecuta un agente**. Para regresión, lee los casos de la carpeta
y pide a `agentforge-api` que ejecute cada uno por la ruta real, con los
efectos simulados.

```
eval-regress tenants/<org>/teams/mesa-de-ayuda --tag 2026-12-01-a [--gate]
        │  load_team / load_agent: valida carpeta, lock y secretos
        ▼  por cada caso
POST {AGENTFORGE_API_URL}/api/internal/evals/ejecutar-caso/   Authorization: Bearer afe1.run.<org>.<mac>
        │  ← 200 Evidence  |  409 version_mismatch  |  404 unknown_agent
        ▼  sólo si TODOS los casos se ejecutaron
POST /v1/runs?mode=regression           (run_id = regresion:<dataset>:<caso>:<hash16>:<tag>)
POST /v1/runs/{id}/evaluations          (perfil de evals/eval_config.yaml + referencias del equipo)
        ▼  --gate
espera al worker y compara con thresholds; código de salida 1 si algo queda por debajo o pendiente
```

## Petición

Esquema: `schemas/ejecutar-caso.schema.json`, en `request`.

```json
{
  "team_id": "2c2c2c2c-0000-4000-8000-000000000001",
  "case_id": "ruta-factura",
  "dataset_version": "enrutamiento-2026-12-01",
  "config_hash": "sha256:7bb1…",
  "turns": ["Quiero saber si ya pagué la factura FE-1001"],
  "simulate_effects": true
}
```

- **`agent_id` o `team_id`, nunca los dos.** Con equipo, la entrada es el
  supervisor y los saltos siguen `ChannelRouter._run_with_handoffs`, el mismo
  `trace_id` y el mismo límite `max_handoffs_per_conversation`. Un
  `AgentRunner` suelto no sigue traspasos y evaluaría otra cosa.
- **`turns` tiene uno o más turnos de usuario**, todos en la misma
  conversación.
- **`config_hash` es la versión que evals cree evaluar.** La API recalcula la
  de la configuración actual. Si difieren, responde `409` con este cuerpo y
  no ejecuta nada:

  ```json
  {"code": "version_mismatch", "current_config_hash": "…"}
  ```

  Puntuar un agente distinto del que dice la carpeta produce números que
  nadie puede interpretar.
- **`simulate_effects` es `true` siempre.** El esquema no admite otro valor.

## Lo que hace la API

1. **Autentica el token `run`:** HKDF de `EVALS_TOKEN_SEED`, la misma semilla
   que evals; ver [04](04-acceso-y-credenciales.md). La organización sale del
   token. Si el agente o el equipo no son de ella, responde `404`
   `unknown_agent`, igual que si no existieran.
2. **Crea una `Conversation`** con `channel_type="eval"` y
   `environment="eval"`. Queda fuera de la captura de producción, de la
   bandeja del cliente y del tope de conversaciones del plan: entra por
   `_run_with_handoffs`, un nivel por debajo de `process_incoming`, que es
   donde se consume el tope. El coste del modelo sí se registra en
   `ConsumoModelo` con `environment=eval`, porque es dinero real.
3. **Activa la simulación de efectos** durante toda la ejecución. Antes de
   ejecutar una herramienta, la puerta de aprobación (`_con_puerta_de_aprobacion`
   en `agents/tool_base.py`) consulta el efecto. Si es `write` o `destructive`,
   o si es una herramienta HTTP con método que no es de lectura, **no la
   ejecuta**: devuelve un resultado simulado y lo registra en la traza con
   `simulated: true`. Ningún correo, lead, pedido, nota crédito ni llamada a
   la API del cliente sale de una regresión (I-5). Lo que no se puede
   clasificar se trata como escritura. La excepción es `handoff_to_agent`:
   se ejecuta, porque sólo cambia el agente que atiende y sin él un equipo no
   enruta.
4. **Responde 200 con una `Evidence`**, construida como en
   [02](02-captura-de-trazas.md), con `run_id` provisional y
   `agentforge.simulated_tools` con las herramientas que se simularon. evals
   fija `run_id`, `dataset_version`, `case_id` y `application_version` antes
   de archivar.

**Errores de la API:**

| Código | Cuándo |
|---|---|
| `400 invalid_request` | La petición no cumple el esquema |
| `404 unknown_agent` | El agente o equipo no existe o no es de la organización del token |
| `409 version_mismatch` | La configuración actual tiene otro `config_hash` |
| `429 quota_exceeded` | **Reservado.** Todavía no hay presupuesto de regresión por organización; hoy la API no lo emite |
| `502 run_failed` | El agente falló; la traza se conserva en la API |

## Lo que hace evals

- **Todo o nada.** Ejecuta todos los casos antes de archivar ninguno: un
  `409` a mitad de corrida no deja una regresión con media versión vieja.
- **Identidad de la ejecución:**
  `regresion:<dataset_version>:<case_id>:<16 hex del hash>:<tag>`.
  - Con la **misma etiqueta**, reenvía los mismos bytes y obtiene el mismo
    recibo. Cada Evidence se guarda en el diario
    (`EVALS_JOURNAL_DIR/<hash16>/<tag>/<dataset>__<caso>.json`) antes de
    archivar nada; el reintento la reutiliza y **no vuelve a llamar a la API**.
    Sin eso el modelo respondería otra cosa, los bytes cambiarían y evals
    contestaría `409`. Si el archivo se corta a mitad, repetir la etiqueta lo
    completa.
  - Con **otra etiqueta**, crea otra muestra del caso. El modelo no es
    determinista, y medir esa variación también es evaluar.
- **Perfil:** el de `evals/eval_config.yaml`. En un equipo se añaden las
  referencias `expected_path`, `handoff_edges`, `agent_slugs` y
  `max_handoffs`, que alimentan las métricas `handoff_path_match` y
  `handoff_edges_valid`.
- **Puerta (`--gate`).** Falla por cualquiera de estas causas, cada una con
  su motivo:
  - un caso por debajo de su umbral en `thresholds`;
  - un umbral sobre una métrica que el perfil no calculó (`no medido`);
  - una evaluación en error (`error_de_evaluacion`);
  - un resultado que sigue pendiente.

  Lo que no se ha medido no aprueba.

## Corrida pedida por la API (regresión por agente)

La API no espera a que alguien corra `eval-regress` a mano. Cuando cambia la
versión publicada de un agente, exporta su carpeta a `EVALS_BUNDLES_DIR`
(volumen compartido) y pide la corrida:

```
POST /v1/regressions          Authorization: Bearer afe1.ingest.<org>.<mac>
{"kind": "agent", "slug": "soporte", "tag": "v7-1a2b3c4d5e6f7a8b", "baseline": 41}
→ 202 Regression {"id": 42, "status": "queued", …}

GET /v1/regressions/42        → Regression {"status": "done", "outcome": {"verdict": "worse", …}}
```

- **La organización sale del token** y la carpeta es
  `tenants/<org>/<kind>s/<slug>` bajo la raíz: una carpeta de otra
  organización, o que no existe, responde `404` (I-2). El `slug` no admite
  separadores (`^[a-z0-9][a-z0-9-]{0,99}$`).
- **Misma etiqueta, misma corrida.** Repetir el POST devuelve la fila original:
  la API puede reintentar sin duplicar conversaciones con el modelo.
- **`baseline`** es la corrida de la versión anterior del mismo agente, de la
  misma organización (si no, `404`).
- **El worker la ejecuta** con el mismo corredor que `eval-regress` (diario,
  todo o nada, `409 version_mismatch` incluidos) y la lleva por
  `queued → running → scoring → done | error`. Una corrida cortada se retoma
  sin volver a ejecutar lo que ya está en el diario. `error` trae el motivo,
  sin URLs ni valores.
- **Veredicto** (`outcome.verdict`):
  - `worse`: alguna métrica cae frente a `baseline` más que
    `EVAL_REGRESSION_TOLERANCE` (0,05 por defecto). `technical_error` empeora
    al subir; `abstention` no se compara, porque abstenerse puede ser lo
    correcto.
  - `failed`: algún caso no pasa su umbral de `thresholds`, con las mismas
    reglas que `--gate` (lo no medido no aprueba).
  - `passed`: ninguna de las dos.
- **Sólo se compara lo comparable** (`comparison.comparable`): el mismo agente
  o equipo, el mismo perfil (revisión y métricas) y únicamente los casos cuyo
  contenido no cambió (id más huella del caso). Si no hay nada en común,
  `comparable: false` con el motivo y el veredicto sale sólo de los umbrales.
- **La puerta no puede ejecutar un candidato.** La API sólo ejecuta la
  configuración que sirve tráfico (`409 version_mismatch`), así que la corrida
  evalúa la versión *ya publicada*: la API **marca** la versión que empeora
  frente a la anterior; no la bloquea. Bloquear antes de publicar exige que
  `ejecutar-caso` acepte una configuración candidata, y eso es otro cambio de
  contrato.

## Etiquetas humanas

```
POST /v1/labels               Authorization: Bearer afe1.ingest.<org>.<mac>
{"run_ids": ["<trace_id>", …], "task_verified": true}
→ 200 {"labeled": ["…"], "unknown": ["…"]}
```

La persona que atendió la conversación dice si se resolvió. La API envía el
`run_id` de cada turno de la conversación. evals **no reescribe la
evidencia** (I-1): cambia la proyección `task_verified` que usan el listado y
el resumen, y guarda la etiqueta con su fecha. Lo que todavía no llegó, o es de
otra organización, vuelve en `unknown` para que la API reintente.
