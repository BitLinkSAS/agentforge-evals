# 01 · Carpeta del agente

**Una carpeta por agente y una por equipo**, exportadas desde Django. La base
de datos de `agentforge-api` sigue siendo la única fuente de verdad: la
carpeta es una proyección de solo lectura que evals consume y nunca edita. Si
alguien la toca a mano, el lock deja de casar y evals la rechaza.

La forma combina las convenciones con más tracción a 2026:

- `AGENTS.md` con frontmatter para el prompt (deepagents, AAIF).
- Manifiesto YAML al estilo de Google ADK, con `sub_agents` por referencia.
- Tarjeta A2A para el descubrimiento público.
- `SKILL.md` de Agent Skills para las habilidades.
- `*.evalset.json` junto al agente, como ADK y promptfoo.

Las fuentes están en la tabla del final.

## Ubicación

```
<raíz>/tenants/<organization_id>/
├── agents/<slug>/          una carpeta por agente
└── teams/<slug>/           una carpeta por equipo multiagente
```

- **La organización es parte de la ruta.** evals rechaza un manifiesto cuyo
  `organization_id` no coincida con su carpeta (I-2).
- **El `slug` es el nombre de la carpeta** y no cambia aunque el agente se
  renombre. El historial de evaluaciones se ata al `id` (UUID de Django), no
  al nombre.
- **La raíz no va a git.** Contiene datos de clientes y vive en el volumen de
  evals (`EVALS_BUNDLES_DIR`). En el repositorio sólo está el ejemplo
  sintético de `examples/bundles/`.

## Agente

```
agents/soporte/
├── agent.yaml              manifiesto (agentforge.agent/v1): modelo, comportamiento, herramientas, conocimiento, canales
├── AGENTS.md               prompt del sistema; frontmatter name (= slug), description, model
├── agent-card.json         tarjeta A2A pública: habilidades y capacidades, sin identificadores internos
├── tools/
│   ├── mcp.yaml            servidores MCP, herramientas permitidas y huella de su esquema
│   └── http/<tool>.yaml    herramienta HTTP: método, URL, parámetros, credencial como secret_ref
├── knowledge/<kb>.yaml     fuente de conocimiento: huella del corpus y parámetros del recuperador (nunca documentos)
├── skills/<n>/SKILL.md     habilidades (Agent Skills), cuando existan
├── evals/
│   ├── eval_config.yaml    perfil de métricas, herramientas prohibidas y umbrales de la puerta
│   ├── *.evalset.json      casos; superconjunto del conjunto dorado de la API
│   └── results/            reservado; evals guarda resultados en su base, no aquí
└── manifest.lock.json      config_hash, huella de cada archivo versionado, modelo fijado
```

### De dónde sale cada campo en Django

| Archivo / campo | Origen en `agentforge-api` |
|---|---|
| `agent.yaml` `id`, `organization_id`, `name`, `status`, `language`, `template_slug` | `Agent` (`agents/models.py`) |
| `model.name`, `temperature`, `max_tokens` | `Agent.llm_model`, `llm_temperature`, `llm_max_tokens` |
| `behavior.*` | El resto de `AgentVersion.CAMPOS_DE_COMPORTAMIENTO`, más `tool_grant_mode` |
| `generated_from.agent_version` | `AgentVersion.numero` de la versión `activa` |
| `AGENTS.md` (cuerpo) | `Agent.system_prompt` |
| `tools[]` con `kind=system` | `get_tools_for_agent` filtrado por `enabled_system_tools` |
| `tools[]` con `kind=http` y `tools/http/*.yaml` | `AgentTool`; `effect` = `tool_definitions.efecto_de` |
| `tools[]` con `kind=mcp` y `tools/mcp.yaml` | `McpServer` / `McpTool`; huella del `input_schema` |
| `tools[]` con `kind=handoff` | `HandoffToAgentTool`, presente si el agente está en un `AgentTeam`. Se exporta con `effect: read` aunque `tool_definitions` lo declare `write`: sólo cambia el agente que atiende (estado interno) y la regresión de un equipo no podría enrutar si se simulara |
| `knowledge/*.yaml` | Las fuentes que lee la recuperación del agente (`agents/knowledge.py`): las suyas y las de la organización en estado `ready`. `AgentKnowledgeSource` no enlaza con `KnowledgeSource`. `retrieval` sale de `agents/retrieval/config.py` |
| `channels[]` | `AgentChannel` → `Channel.channel_type` |
| `evals/*.evalset.json` | `export_golden_set` y `EvaluationQuestion` del panel |

## Equipo

```
teams/mesa-de-ayuda/
├── team.yaml               equipo (agentforge.team/v1): supervisor y miembros por referencia y versión fijada
├── handoffs.yaml           traspasos permitidos: from → to, con la condición
├── agent-card.json         tarjeta pública del equipo como un solo punto de contacto
├── evals/                  casos de enrutamiento (expected_path) y perfil con la métrica handoffs
└── manifest.lock.json      config_hash del equipo y versión de cada miembro
```

- **Los miembros se referencian, no se copian.** Cada uno se declara con
  `config_path: ../../agents/<slug>` y su `config_hash`. Así un agente puede
  estar en varios equipos y conserva un solo historial.
- **Fijar el `config_hash` del miembro** hace que un cambio en él aparezca
  como cambio del equipo. Si el miembro cambió y el equipo no se reexportó,
  evals rechaza el equipo nombrando al miembro.
- **Un miembro no puede salir de la organización.** Un `config_path` que
  resuelva fuera de `tenants/<org>/agents/` se rechaza.
- **Correspondencia con Django:**
  - `supervisor` es `AgentTeam.supervisor`.
  - `members[]` son las filas de `AgentTeamMember`, con `role`, `order` y
    `handoff_conditions`.
  - `max_handoffs_per_conversation` es el campo del mismo nombre.
  - `handoffs.yaml` lista los destinos que ofrece `build_handoff_tool`
    (`agents/tools.py`): cada agente del equipo puede traspasar al supervisor
    y a cualquier otro miembro. `when` lleva las `handoff_conditions` del
    destino. Una prueba de la API compara el archivo con la herramienta real.

## Versión: `config_hash`

```
config_hash = "sha256:" + hex(sha256(JSON canónico del material)))
```

**Material de un agente:**

```json
{
  "kind": "agent",
  "manifest": "<agent.yaml sin generated_from>",
  "files": {"<ruta>": "sha256:<huella>"}
}
```

**Material de un equipo:** el mismo objeto con `kind: "team"` y `team.yaml`
sin `generated_from`. Como `team.yaml` ya fija el `config_hash` de cada
miembro, la versión del equipo cambia cuando cambia cualquier miembro.

**Archivos que entran en `files`:** todos los de la carpeta excepto el
manifiesto (`agent.yaml` o `team.yaml`), `manifest.lock.json`,
`agent-card.json` y todo `evals/`.

- **La tarjeta no cuenta** porque es pública y derivada.
- **Los casos no cuentan** porque cambiar un dataset no cambia el agente.
- **`generated_from` no cuenta** porque reexportar sin cambios no crea
  versión.

**Huella de un archivo:** `sha256` de sus bytes con `\r\n` normalizado a
`\n`. Un checkout en Windows y otro en Linux dan la misma versión.

**JSON canónico:** subconjunto de RFC 8785.

- Claves ordenadas, sin espacios y UTF-8 sin escapar.
- Números finitos, con los enteros dentro de 2^53.
- Las listas conservan su orden.

Implementación de referencia: `eval_ma.bundles.canonical`. Los vectores de
`vectores/config_hash.json` deben pasar en cualquier reimplementación, y el
exportador de la API los usa como prueba.

**Comparabilidad:** dos resultados se comparan sólo si coinciden en
`config_hash`, `dataset_version` y perfil de evaluación (revisión y modelo
juez).

## Secretos

Ningún archivo de la carpeta contiene una credencial. Herramientas, MCP y
canales llevan `secret_ref`, con uno de estos esquemas:

- `agentforge://…` lo resuelve la API.
- `env://…` y `vault://…` los resuelve quien ejecuta.

evals rechaza la carpeta entera si encuentra:

- Prefijos de clave conocidos: `sk-`, `ghp_`, `github_pat_`,
  `af_live_`/`af_sandbox_`, `xox*-` y `AKIA`.
- Claves privadas PEM.
- URLs con usuario y contraseña.
- Tokens de bot de Telegram.
- Cabeceras `Bearer`.
- Cadenas de alta entropía en YAML o JSON.

El mensaje nombra el archivo y el tipo, nunca el valor, porque el error
termina en logs. El exportador de la API aplica la misma comprobación antes de
escribir.

## Casos (`*.evalset.json`)

Es un superconjunto **estricto** del conjunto dorado de la API
(`agents/evaluation/schema.py`, forma `{meta, casos}`). `export_golden_set`
escribe una lista suelta de casos; el exportador la envuelve en `{"casos": …}`
y entonces es válida sin más cambios. Añade cuatro cosas:

- **`spec_version`.**
- **`dataset_version`.** Si falta, se usa la huella del archivo.
- **`turns`.** Conversación de varios turnos; reemplaza a `question`.
- **`expected_path`.** Sólo en equipos: slugs por los que debe pasar el caso,
  en orden y a lo largo de todos los turnos. Cada turno de usuario vuelve a
  entrar por el supervisor, así que un caso de dos turnos que acaba en
  facturación es `[recepcion, soporte, recepcion, facturacion]`.

Una clave desconocida rechaza el archivo, como en la API: un typo no puede
apagar un chequeo en silencio.

## Fuentes de las convenciones

| Convención | Fuente |
|---|---|
| `AGENTS.md` con frontmatter; subagentes en carpeta propia | https://docs.langchain.com/oss/deepagents/code/subagents |
| `SKILL.md`, nombre igual a la carpeta, carga progresiva | https://agentskills.io/specification |
| Manifiesto YAML, `sub_agents[].config_path`, secretos fuera | https://adk.dev/agents/config/ |
| `*.evalset.json` y criterios con umbral junto al agente | https://adk.dev/evaluate/ |
| Configuración versionada aparte del código (assistants) | https://docs.langchain.com/langsmith/assistants |
| Datasets versionados y corridas fijadas a una versión | https://docs.langchain.com/langsmith/manage-datasets |
| Tarjeta A2A (`agent-card.json`) | https://a2a-protocol.org/latest/specification/ |
| Componentes con `id` y referencia, sin código ejecutable | https://oracle.github.io/agent-spec/ |
