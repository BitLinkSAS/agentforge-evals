# Bitlink · Evaluación de agentes

Servicio independiente de evaluación de históricos, trazas de producción y resultados de regresión. La API conserva el cuerpo original de cada ejecución, el worker puntúa una proyección y el dashboard navega desde el indicador hasta su evidencia. La organización proviene de la credencial del servidor.

## Abrir la validación local

Desde esta carpeta, con Python 3.11+ y Node 22 o superior. El equipo de referencia usa Node 22. El comando de arranque usa los puertos de loopback 8017 y 3017.

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
npm.cmd --prefix frontend ci
.\.venv\Scripts\python.exe scripts/local.py --demo
~~~

Abrir [el panel](http://127.0.0.1:3017) o [la referencia interactiva de la API](http://127.0.0.1:8017/docs). El arranque genera un secreto en memoria, inicia tres procesos y crea la base SQLite en `.runtime/evals.sqlite3`. Ctrl+C los detiene. Omitir `--demo` para trabajar con el archivo existente. Se puede seleccionar otra base mediante `EVAL_DB`. Para servir la versión compilada, ejecutar `npm.cmd --prefix frontend run build` y añadir `--built` al arranque. La semilla usa tres históricos sintéticos, y repetir la carga conserva los mismos IDs y veredictos.

**Prueba de lectura del panel.** La muestra tiene tres ejecuciones, dos resultados de tarea verificados, una resuelta y un incidente crítico. Seleccionar «Incidentes críticos» lleva a `derivacion-024`. En el conjunto completo el costo por tarea resuelta queda sin valor porque falta consumo en una ejecución. La incidencia proviene de la etiqueta explícita de la fuente.

## Servicios y API

| Operación | Contrato |
|---|---|
| `POST /v1/runs?mode=historical\|production\|regression` | Un objeto JSON UTF-8 por petición. Devuelve 202 con ID, SHA-256, decisión de muestreo y trabajo si corresponde. Misma organización, ID, modalidad y bytes devuelven el recibo original. Un conflicto devuelve 409 |
| `POST /v1/runs/{id}/evaluations` | Evalúa el original con otro perfil versionado o con referencias tardías. El mismo perfil devuelve el mismo trabajo |
| `GET /v1/runs` | Lista paginada por cursor. Filtros por origen, agente, versión, período y situación de negocio |
| `GET /v1/runs/{id}` | Evidencia proyectada, evaluaciones, motivos, configuración y consumo por origen |
| `GET /v1/runs/{id}/evidence` | Bytes recibidos y ETag con el SHA-256 |
| `GET /v1/runs/{id}/evaluations/{jid}/annotations?platform=opik\|phoenix` | Prepara cuerpos de anotación y motivos de omisión por métrica. La entrega a una instancia externa es una integración posterior |
| `GET /v1/summary` | Indicadores y denominadores para el tablero o BI. Misma selección que el listado |
| `GET /v1/observability` | Serie diaria por organización, agente y día UTC: volumen, consumo, latencia en histograma (cubetas del 15 %), llamadas al juez y veredictos vigentes; además versiones, regresiones y las 100 ejecuciones más recientes. Alimenta la vista `/observabilidad` de la consola |
| `POST /v1/regressions` | Encola la regresión de una carpeta exportada de la organización del token. `GET /v1/regressions/{id}` da el estado y el veredicto (`passed`, `failed`, `worse` frente a la versión anterior) |
| `POST /v1/labels` | Etiqueta humana `task_verified` de ejecuciones archivadas, sin tocar la evidencia |
| `GET /v1/operations` | Cola por estado, antigüedad del primer trabajo pendiente y decisiones de muestreo por organización |
| `GET /health` | Disponibilidad de la API y de la base de datos |

El esquema [OpenAPI](contracts/openapi.json) alimenta los [tipos del dashboard](frontend/src/types/generated.ts). La autenticación de servicio es `Authorization: Bearer <secreto>`. Para usar una clave propia en la validación, definir `EVAL_UI_KEY` antes del arranque y `EVAL_CAPTURE_KEY` con el mismo valor en la terminal del importador. La API directa admite varias organizaciones mediante `EVAL_KEYS`, un objeto JSON organización → secreto ASCII único de al menos 24 caracteres. El lanzador local crea un único ámbito. La captura admite cuerpos de hasta 2 MB.

~~~powershell
python -m eval_ma.capture examples/historico.jsonl --mode historical
python -m eval_ma.cli examples/historico.jsonl --trajectory --causal --preview phoenix
~~~

Para el envío desde producción, un proceso posterior a la ejecución entrega la instantánea completa al mismo POST con `mode=production`. Los productores pueden reintentar con los bytes archivados. En regresión el productor ejecuta el candidato por separado y entrega un run_id nuevo con `dataset_version`, `case_id` y `application_version`.

## Integración con AgentForge

Los contratos con `agentforge-api` están en [contracts/](contracts/README.md). Son cinco documentos con sus esquemas JSON, vectores de referencia y ejemplos ejecutables:

- **Una carpeta por agente y por equipo**, exportada desde Django: `tenants/<org>/agents/<slug>/` con `agent.yaml`, `AGENTS.md`, herramientas, conocimiento, casos y `manifest.lock.json`. Su versión es `config_hash`.
- **Trazas de producción** que la API envía por un outbox.
- **Regresión.** `eval-regress <carpeta> --tag <etiqueta> [--gate]` pide a la API ejecutar cada caso con los efectos simulados. La métrica `handoffs` puntúa la ruta de un equipo multiagente.
- **Credenciales sin usuarios propios:**
  - Token de servicio `afe1.<ingest|run>.<org>.<mac>`, derivado de `EVALS_TOKEN_SEED`.
  - JWT de lectura de Django: el cliente ve su organización y la plataforma todas, sin escribir.
  - `EVAL_KEYS` queda para la demo local.

`Dockerfile` construye la imagen que usa `agentforge-infra/docker-compose.evals.yml` (perfil `evals`).

## Evaluadores y operación

- El perfil predeterminado cubre precisión y recall por ID, trayectoria de herramientas, precedencias causales, resultado verificado, éxito técnico y política de herramientas. Los permisos se definen en `prohibited_tools`. Un perfil sin política declara esa comprobación no aplicable.
- Ejemplo de reevaluación con referencia tardía: `{"revision":"oro-2","metrics":["retrieval"],"references":{"reference_context_ids":["manual-17"]}}`. Las referencias del perfil prevalecen solo en su proyección. Cada evaluación guarda perfil, identificador del motor, hash de configuración y versión de cada métrica.
- `EVAL_DEFAULT_PROFILE` selecciona las métricas automáticas. `EVAL_SAMPLE_RATE` admite 0–1. `EVAL_ONLINE_DAILY_CAP` limita trabajos automáticos por organización y día UTC. Toda ejecución válida queda archivada aunque se excluya del muestreo. Cada worker se inicia con `python -m eval_ma.worker` y `--drain` permite procesar la cola pendiente y salir. Con `EVALS_TOKEN_SEED` también ejecuta las regresiones pedidas por la API; `--only jobs` o `--only regressions` las separa en dos procesos.
- El juez opcional usa un endpoint compatible con Chat Completions. Configurar `EVAL_JUDGE_URL` con la ruta completa, `EVAL_JUDGE_MODEL`, `EVAL_JUDGE_KEY` si corresponde y `EVAL_JUDGE_DAILY_CAP` en API y worker. Solicitar después el perfil `{"revision":"respaldo-1","metrics":["judge"]}`. El máximo por defecto es cero llamadas. Solo se envían `response` y `contexts` de la ejecución solicitada. El límite se expresa en llamadas, con entrada acotada a 16.000 caracteres serializados y salida de hasta 256 tokens. La facturación depende del proveedor. La implementación registra el consumo reportado y las abstenciones. Una reserva pagada vencida queda en error para evitar otra llamada involuntaria.
- Con `EVAL_JUDGE_AUTO=1` (solo en la API) cada ejecución de producción seleccionada que traiga `response` y `contexts` dentro del límite pide también ese perfil, mientras quede `EVAL_JUDGE_DAILY_CAP` para su organización ese día. Agotado el tope, la ejecución se archiva y evalúa igual, sin juez. Sin juez configurado o con tope 0, la API no arranca. Un modelo que razona antes de responder puede agotar los 256 tokens sin veredicto: usar uno sin razonamiento.
- El archivo conserva contexto, mensajes, instrucciones, prompts, identificación y atributos del proveedor. Planes explícitos, resúmenes y conteos pueden llegar como evidencia. El alcance concreto de OpenTelemetry, GPU, memoria funcional y precios está en [el plan de integración](docs/INTEGRACION-AGENTFORGE.md).
- El panel muestra el período **de recepción** en UTC y la cobertura de la evaluación más reciente por ejecución. Los denominadores de tarea y seguridad cuentan resultados verificados de la fuente. Los estados sin puntuación conservan `score=null`. El detalle conserva todas las evaluaciones, incluso las anteriores a una abstención. Para comparar modelos juez, identificar explícitamente los perfiles en el detalle.

## Repetir las verificaciones

~~~powershell
$env:PYTHONPATH = 'src'
python -m unittest discover -s tests -v
python scripts/export_contract.py
npm.cmd --prefix frontend run types
npm.cmd --prefix frontend run build
python scripts/local.py --smoke
python scripts/local.py --ui dom
git diff --exit-code -- contracts frontend/src/types
~~~

La opción `--ui dom` monta el componente React en jsdom, comprueba la cobertura por versión y recorre el BFF real hasta descargar la evidencia original. La opción `--ui browser` prueba escritorio y móvil en Chromium. Ambas inician una demo aislada y cierran sus procesos al terminar. El recorrido de navegador requiere Playwright para Python y Chromium instalado mediante `python -m playwright install chromium`. La dependencia opcional `.[trayectorias]` amplía la normalización de AgentEvals. Los resultados y límites de la validación realizada están en [el plan de integración](docs/INTEGRACION-AGENTFORGE.md).

## Procedencia y decisión

Se incorporaron las adaptaciones de Ragas y AgentEvals junto con sus [avisos](NOTICE) y licencias. OpenInference aporta convenciones de instrumentación. Opik es la integración prioritaria de observabilidad y Phoenix es la alternativa con el mismo archivo y evaluadores. DeepEval queda como contraste para la calibración. El frontend y el servicio de consolidación son implementaciones del proyecto. La selección evita arrastrar seis servidores y sus almacenes para validar una sola ejecución.

[Comparativa y mapa de archivos](docs/investigacion/INFORME.md) · [Matriz Foundry y Ragas](docs/investigacion/METRICAS.md) · [Pruebas de aceptación y calibración](docs/investigacion/DISENO-Y-PRUEBA.md) · [Revisiones de origen](docs/repos.lock.json)
