# 05 · Rutas y variables

## Servicios

| Servicio | Proceso | Puerto | Expuesto |
|---|---|---|---|
| `evals-api` | `uvicorn eval_ma.api:app` | 8017 | Sólo en la red interna del compose. El acceso externo espera a la decisión del frontal ([04](04-acceso-y-credenciales.md)) |
| `evals-worker` | `eval-worker` | — | No |
| `evals-ui` (opcional) | Next (`frontend/`) | 3017 | Sólo en local, hasta la decisión del frontal |

## Endpoints

**evals** (`contracts/openapi.json`):

| Método y ruta | Uso |
|---|---|
| `POST /v1/runs?mode=historical\|production\|regression` | Captura |
| `POST /v1/runs/{id}/evaluations` | Reevaluar con otro perfil |
| `GET /v1/runs` | Listado |
| `GET /v1/runs/{id}` | Detalle |
| `GET /v1/runs/{id}/evidence` | Bytes originales |
| `GET /v1/runs/{id}/evaluations/{jid}/annotations` | Anotaciones para Opik o Phoenix |
| `GET /v1/summary` | Resumen |
| `POST /v1/regressions` | Regresión de una carpeta exportada, pedida por la API ([03](03-ejecucion-de-regresion.md)) |
| `GET /v1/regressions/{id}` | Estado y veredicto de la corrida |
| `POST /v1/labels` | Etiqueta humana `task_verified` de ejecuciones ya archivadas |
| `GET /v1/operations` | Cola |
| `GET /health` | Salud |

**agentforge-api**, endpoints nuevos (ticket pareja):

| Método y ruta | Credencial | Documento |
|---|---|---|
| `POST /api/internal/evals/ejecutar-caso/` | Token de servicio `run` | [03](03-ejecucion-de-regresion.md) |
| `GET /api/agents/<id>/bundle/` | Cookie JWT; agente de una organización de la que el usuario es miembro (ajeno → 404) | [01](01-carpeta-del-agente.md) (zip de la carpeta) |
| `GET /api/agents/teams/<id>/bundle/` | Cookie JWT | [01](01-carpeta-del-agente.md) |
| `POST /api/evals/token/` | Cookie JWT (cliente) | [04](04-acceso-y-credenciales.md) |
| `POST /api/platform/evals/token/` | Cookie JWT (superusuario con segundo factor) | [04](04-acceso-y-credenciales.md) |
| `manage.py exportar_agentes_evals --org <id> [--agente <id> \| --equipo <id>] --destino <dir>` | Operador | [01](01-carpeta-del-agente.md) |

## Variables de entorno

**agentforge-api:**

| Variable | Por defecto | Efecto |
|---|---|---|
| `EVALS_BASE_URL` | vacío | Sin valor no se captura ni sale nada a la red |
| `EVALS_TOKEN_SEED` | vacío | Semilla HKDF compartida con evals, de al menos 32 caracteres. `manage.py check` avisa con `evals.W001` si falta y hay URL |
| `EVALS_CAPTURE_ORGS` | vacío | Organizaciones capturadas, separadas por comas; `*` = todas |
| `EVALS_CAPTURE_RATE` | `1` | Fracción de turnos enviados (0–1) |
| `EVALS_TOKEN_TTL` | `300` | Vida del JWT de lectura, en segundos (máximo 900) |

Si `EVALS_BASE_URL` es `http://` hacia algo que no es loopback ni un nombre
interno del compose, `manage.py check` avisa con `evals.W002`.

**agentforge-evals:**

| Variable | Por defecto | Efecto |
|---|---|---|
| `EVALS_TOKEN_SEED` | vacío | La misma semilla. Activa los tokens `afe1.*` |
| `EVALS_JWT_ISSUER` | vacío | `OIDC_ISSUER` de Django, exacto |
| `EVALS_JWKS_URL` | vacío | `<OIDC_ISSUER>/.well-known/jwks.json`; se cachea 300 s |
| `EVALS_JWKS` | vacío | JWKS en línea (pruebas o redes sin salida) |
| `EVAL_KEYS` | vacío | Llaves estáticas por organización, sólo para la demo local |
| `EVAL_DB` | `.runtime/evals.sqlite3` | Archivo de la base. En el compose va en un volumen |
| `EVAL_SAMPLE_RATE` | `1` | Fracción de producción que se puntúa |
| `EVAL_ONLINE_DAILY_CAP` | `1000` | Tope de trabajos automáticos por organización y día |
| `EVAL_DEFAULT_PROFILE` | métricas deterministas | Perfil automático |
| `EVALS_BUNDLES_DIR` | `/data/bundles` | Raíz `tenants/…` de las carpetas exportadas |
| `AGENTFORGE_API_URL` | `http://api:8000` | Para `eval-regress` y el worker |
| `EVALS_BASE_URL` (worker) | `http://127.0.0.1:8017` | Dónde archiva el worker lo que ejecuta una regresión; en el compose, `http://evals-api:8017` |
| `EVALS_JOURNAL_DIR` | `/data/regresiones` en la imagen | Diario de las regresiones |
| `EVAL_REGRESSION_TOLERANCE` | `0.05` | Caída de una métrica frente a la versión anterior que se considera ruido |
| `EVAL_JUDGE_*` | tope 0 | Juez opcional; ver el README |
| `EVAL_JUDGE_AUTO` | apagado | Pide el juez para cada ejecución de producción con contexto, bajo `EVAL_JUDGE_DAILY_CAP` |

Arrancar sin ninguna credencial configurada falla: evals no arranca abierto.
