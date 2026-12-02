# Eval MA

Base Python 3.11+ para puntuar evidencia histórica en JSONL. Incluye precisión y recall por ID de Ragas, comparación de llamadas por turno adaptada de AgentEvals y verificación de precedencias multiagente. Las tres funcionan con la biblioteca estándar. La CLI puede preparar anotaciones de span para Opik y Phoenix en el mismo archivo de resultados.

## Uso desde esta carpeta

```powershell
$env:PYTHONPATH = 'src'
python -m unittest discover -s tests -v
python -m eval_ma.cli examples/historico.jsonl --causal --trajectory --preview phoenix
```

La CLI lee un objeto UTF-8 por línea. Emite una fila JSON por veredicto con el SHA-256 de los bytes de la línea, incluido su terminador. El campo `source_line` identifica errores de entrada. Un error de registro o evaluador produce salida de proceso 1 después de procesar las demás filas. Para persistir los resultados, elegir un archivo distinto del histórico. Mantener el original nativo cuando este JSONL sea una proyección.

El [ejemplo sintético](../examples/historico.jsonl) contiene un recuperador, una verificación paralela y una llamada de herramienta archivada. Los resultados esperados son precisión 0,5, recall 1, precedencia 1 y coincidencia de llamadas 1. Solo la métrica de precisión incluye un destino de anotación de ejemplo. Las demás conservan su puntuación y declaran `missing_target`.

```json
{"schema_version":1,"run_id":"caso-17","retrieved_context_ids":["d2","d1"],"reference_context_ids":["d1"],"causal_graph_complete":true,"events":[{"id":"verificar","after":[]},{"id":"buscar","after":[]},{"id":"responder","after":["buscar","verificar"]}],"valid_paths":[{"required":["buscar","verificar","responder"],"before":[["buscar","responder"],["verificar","responder"]]}]}
```

Este registro da precisión 0,5, recall 1 y precedencia 1. El resultado causal solo certifica las restricciones escritas. Los IDs del ejemplo representan ocurrencias lógicas únicas. Para reintentos, usar IDs de ocurrencia distintos y registrar el vínculo al intento original. El mapeo de IDs de spans reales a esos roles pertenece al adaptador de ingestión.

`retrieval_applicable: false` declara explícitamente una tarea sin recuperación. La ausencia de las listas genera `missing_evidence`. Una lista observada vacía conserva su significado matemático para cada denominador. IDs enteros y sus cadenas equivalentes coinciden según Ragas. Si los IDs son específicos de un índice, incluir el espacio de nombres y la versión en la proyección.

Con `--trajectory`, proporcionar `messages`, `reference_messages` y `trajectory_order: "linear"`. Se comparan roles, número y orden de mensajes, nombres y argumentos. Las llamadas en un turno pueden permutarse y conservan su multiplicidad. El contenido textual y el efecto externo requieren evaluaciones independientes. Para mensajes archivados canónicos tipo OpenAI se usa el comparador local. Si faltan argumentos, el resultado queda sin puntuación. La versión local compara JSON canónico y distingue, por ejemplo, `true` de `1` y `1` de `1.0`. Para representaciones que necesitan el normalizador original se usa el extra opcional `pip install ".[trayectorias]"`. La salida identifica la versión empleada. Una captura marcada `trajectory_capture_complete: false` queda sin puntuación.

**Recuperación con OpenInference.** Un registro puede aportar un diccionario plano `openinference_attributes` en lugar de `retrieved_context_ids`. Se requieren `openinference.span.kind = RETRIEVER`, `retrieval_capture_complete: true` y claves como `retrieval.documents.0.document.id`. La numeración empieza en cero. Una posición ausente o un documento sin ID deja la métrica sin puntuar. Para declarar explícitamente cero documentos usar `retrieved_context_ids: []`. El importador recibe atributos ya extraídos de un span. Conservar el archivo OTLP original aparte.

**Anotaciones locales.** La opción `--preview opik` o `--preview phoenix` añade a cada veredicto la vista previa de su cuerpo de API. La salida sigue siendo JSONL y la CLI no envía peticiones. En el registro de entrada, asociar cada métrica únicamente al span que le corresponde:

```json
{"annotation_targets":{"id_based_context_precision":{"opik_project":"soporte","opik_span_id":"01900000-0000-7000-8000-000000000001","phoenix_span_id":"1200000000000001"}}}
```

Una asociación ausente devuelve `missing_target`. En Opik solo se proyectan resultados numéricos, incluido el cero válido. En Phoenix una anotación puede llevar el estado y la explicación sin score. Cada veredicto local conserva el hash de evidencia y su estado. Para una trayectoria distribuida, usar el span raíz únicamente si representa la ejecución completa. La entrega por API, el control de acceso y la navegación en interfaces instaladas se validarán en la prueba de concepto.

El contrato de producción, vistas y límites de esta base se describen en [la investigación](investigacion/INFORME.md). La procedencia del código está en [NOTICE](../NOTICE).
