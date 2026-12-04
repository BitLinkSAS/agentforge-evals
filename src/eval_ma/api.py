"""API privada para captura y consulta. El worker nunca ejecuta el agente ni sus herramientas."""
from contextlib import asynccontextmanager
from datetime import date
import hmac
import json
import os
from typing import Annotated, Literal
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from . import agents, observability, reporting
from .auth import Authenticator, Principal
from .annotations import preview
from .contracts import (Detail, Evidence, LabelReceipt, LabelRequest, Mode, Page, Profile, Receipt, Regression,
                        RegressionRequest, Summary)
from .evidence import State, Verdict
from .judge import configuration
from .otlp import project
from .regression import bundle_path, public_regression
from .store import Conflict, Limit, database

auth = HTTPBearer(auto_error=False)
MAX_BYTES = 2_000_000
# Mismo perfil que la petición manual documentada: si ya se juzgó, pedirlo otra vez devuelve ese trabajo.
AUTO_JUDGE_PROFILE = Profile.model_validate({"revision": "respaldo-1", "metrics": ["judge"]})


def create_app(store=None, keys=None, sample_rate=None, daily_cap=None, token_seed=None, jwt_issuer=None, jwks=None,
               bundles=None):
    @asynccontextmanager
    async def lifespan(app):
        app.state.db = store or database()
        app.state.keys = keys if keys is not None else json.loads(os.environ.get("EVAL_KEYS","{}"))
        seed = token_seed if token_seed is not None else os.getenv("EVALS_TOKEN_SEED")
        inline = jwks if jwks is not None else (json.loads(os.environ["EVALS_JWKS"]) if os.getenv("EVALS_JWKS") else None)
        app.state.auth = Authenticator(app.state.keys, seed, jwt_issuer or os.getenv("EVALS_JWT_ISSUER"),
                                       inline, os.getenv("EVALS_JWKS_URL"))
        if not isinstance(app.state.keys,dict) or not all(
            isinstance(t,str) and t and isinstance(k,str) and k.isascii() and len(k)>=24 for t,k in app.state.keys.items()
        ) or len(set(app.state.keys.values()))!=len(app.state.keys):
            raise ValueError("Configure un secreto único de al menos 24 caracteres por organización")
        app.state.rate = float(os.getenv("EVAL_SAMPLE_RATE","1")) if sample_rate is None else sample_rate
        app.state.cap = int(os.getenv("EVAL_ONLINE_DAILY_CAP","1000")) if daily_cap is None else daily_cap
        app.state.bundles = bundles or os.getenv("EVALS_BUNDLES_DIR","/data/bundles")
        app.state.profile = Profile.model_validate_json(os.getenv("EVAL_DEFAULT_PROFILE","{}"))
        if "judge" in app.state.profile.metrics or not 0 <= app.state.rate <= 1 or app.state.cap < 0:
            raise ValueError("Configuración automática inválida")
        # Juez automático: explícito (EVAL_JUDGE_AUTO) y siempre bajo el tope diario por organización.
        app.state.auto_judge = None
        if os.getenv("EVAL_JUDGE_AUTO","").strip().lower() in ("1","true","yes","si","sí"):
            judge_config, judge_cap = configuration(), int(os.getenv("EVAL_JUDGE_DAILY_CAP","0"))
            if judge_config is None or judge_cap <= 0:
                raise ValueError("EVAL_JUDGE_AUTO requiere EVAL_JUDGE_URL, EVAL_JUDGE_MODEL y un tope mayor que cero")
            app.state.auto_judge = (AUTO_JUDGE_PROFILE, judge_config, judge_cap)
        yield

    api = FastAPI(title="Bitlink · Evaluación de agentes",version="0.2.0",lifespan=lifespan)

    def principal(credentials: HTTPAuthorizationCredentials | None = Depends(auth)) -> Principal:
        found = api.state.auth.authenticate(credentials.credentials if credentials else "")
        if found is None:
            raise HTTPException(401,"Se requiere una credencial válida",headers={"WWW-Authenticate":"Bearer"})
        return found

    def tenant(who: Principal = Depends(principal)) -> str:
        # Escribir es exclusivo del servicio de su organización: ni el cliente ni la plataforma.
        if who.kind != "service":
            raise HTTPException(403,"Esta credencial sólo permite lectura")
        return who.org

    def reader(who: Principal = Depends(principal), org: str | None = Query(None, max_length=64)) -> str | None:
        """Organización visible. None sólo para la plataforma: todas."""
        if who.kind == "platform":
            return org
        if org is not None and org != who.org:
            raise HTTPException(403,"La organización la fija la credencial")
        return who.org

    def evidence_reader(who: Principal = Depends(principal), org: str | None = Depends(reader)) -> str | None:
        if not who.can("evals:evidence"):
            raise HTTPException(403,"Se requiere el alcance evals:evidence")
        return org

    @api.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        return JSONResponse({"detail":"Parámetros fuera del contrato"},422)

    @api.middleware("http")
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    def scope(org: str | None=Depends(reader), mode: Mode | None=None, version: str | None=None, agent: str | None=None,
              since: date | None=None, until: date | None=None,
              focus: Literal["resolved","critical","unverified"] | None=None):
        if since and until and until <= since:
            raise HTTPException(422,"El fin del período debe ser posterior al inicio")
        return reporting.filters(org,mode,version,agent,since.isoformat() if since else None,
                                 until.isoformat() if until else None,focus)

    def find(db,rid,org,fields):
        if org is None:
            row = db.execute("SELECT "+fields+" FROM runs r WHERE r.id=?",(rid,)).fetchone()
        else:
            row = db.execute("SELECT "+fields+" FROM runs r WHERE r.id=? AND r.tenant=?",(rid,org)).fetchone()
        if row is None:
            raise HTTPException(404,"Ejecución desconocida")
        return row

    @api.get("/health")
    def health():
        with api.state.db.connection() as db:
            db.execute("SELECT 1").fetchone()
        return {"status":"ok"}

    @api.post("/v1/runs",response_model=Receipt,status_code=202,openapi_extra={"requestBody":{
        "required":True,"content":{"application/json":{"schema":{"$ref":"#/components/schemas/Evidence"}}}}})
    async def ingest(request: Request, mode: Mode, org: str=Depends(tenant)):
        if request.headers.get("content-type","").split(";")[0].strip().lower() != "application/json":
            raise HTTPException(415,"Se requiere application/json")
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw)+len(chunk)>MAX_BYTES:
                raise HTTPException(413,"La evidencia excede 2 MB")
            raw.extend(chunk)
        try:
            return await run_in_threadpool(api.state.db.ingest,org,mode,bytes(raw),api.state.rate,api.state.cap,api.state.profile,
                                           api.state.auto_judge)
        except Conflict:
            raise HTTPException(409,"Ese run_id ya identifica otra evidencia") from None
        except (ValueError,ValidationError,RecursionError,OverflowError):
            raise HTTPException(422,"Evidencia inválida. Revise el esquema y las mediciones por llamada") from None

    @api.get("/v1/runs",response_model=Page)
    def runs(query=Depends(scope), limit: Annotated[int, Query(ge=1,le=200)]=40, cursor: int | None=None):
        where, args = query
        if cursor is not None:
            where += " AND r.id<?"
            args.append(cursor)
        with api.state.db.connection() as db:
            rows = list(db.execute("SELECT "+reporting.COLUMNS+" FROM runs r WHERE "+where+" ORDER BY r.id DESC LIMIT ?",[*args,limit+1]))
        return {"items":[dict(r) for r in rows[:limit]],"next_cursor":rows[limit-1]["id"] if len(rows)>limit else None}

    @api.get("/v1/summary",response_model=Summary)
    def overview(query=Depends(scope)):
        with api.state.db.connection() as db:
            db.execute("BEGIN")
            return reporting.summary(db,*query)

    @api.get("/v1/agents",response_model=agents.AgentsPage)
    def by_agent(query=Depends(scope)):
        """Calidad por organización y agente. La plataforma ve todas; el cliente, la suya."""
        with api.state.db.connection() as db:
            db.execute("BEGIN")
            return agents.quality(db,*query)

    @api.get("/v1/observability",response_model=observability.Observability)
    def observe(org: str | None=Depends(reader), mode: Mode | None=None, agent: str | None=None,
                since: date | None=None, until: date | None=None):
        """Serie diaria por organización y agente para la vista de observabilidad."""
        if since and until and until <= since:
            raise HTTPException(422,"El fin del período debe ser posterior al inicio")
        end = until.isoformat() if until else None
        where, args = reporting.filters(org,mode,None,agent,since.isoformat() if since else None,end)
        # Versiones y nombres miran también antes del período: un despliegue se reconoce frente a lo anterior.
        agents_where, agents_args = reporting.filters(org,mode,None,agent,None,end)
        with api.state.db.connection() as db:
            db.execute("BEGIN")
            return observability.collect(db,where,args,agents_where,agents_args,org)

    @api.get("/v1/operations")
    def operations(org: str | None=Depends(reader)):
        # La plataforma sin filtro ve la cola entera; "1=1" mantiene una sola forma de consulta.
        where, args = ("r.tenant=?",(org,)) if org is not None else ("1=1",())
        with api.state.db.connection() as db:
            db.execute("BEGIN")
            scope = " FROM jobs j JOIN runs r ON j.run=r.id WHERE "+where
            return {"jobs":dict(db.execute("SELECT j.status,count(*)"+scope+" GROUP BY j.status",args)),
                    "oldest_queued_at":db.execute("SELECT min(j.created)"+scope+" AND j.status='queued'",args).fetchone()[0],
                    "production_sampling":dict(db.execute("""SELECT sampling,count(*) FROM runs r
                        WHERE """+where+" AND mode='production' GROUP BY sampling",args))}

    @api.get("/v1/runs/{rid}",response_model=Detail)
    def detail(rid: int, org: str | None=Depends(evidence_reader)):
        with api.state.db.connection() as db:
            row = find(db,rid,org,reporting.COLUMNS+",raw,consumption")
            return {"run":dict(row),"evidence":project(json.loads(row["raw"])),"jobs":reporting.jobs(db,rid),
                    "consumption":json.loads(row["consumption"])}

    @api.get("/v1/runs/{rid}/evidence",response_class=Response)
    def evidence(rid: int, org: str | None=Depends(evidence_reader)):
        with api.state.db.connection() as db:
            row = find(db,rid,org,"raw,sha256")
            return Response(row["raw"],media_type="application/json",headers={"ETag":'"'+row["sha256"]+'"'})

    @api.post("/v1/runs/{rid}/evaluations",status_code=202)
    def enqueue(rid: int, profile: Profile, org: str=Depends(tenant)):
        with api.state.db.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            find(db,rid,org,"id")
            try:
                judge = configuration() if "judge" in profile.metrics else None
                job = api.state.db.enqueue(db,rid,profile,judge,int(os.getenv("EVAL_JUDGE_DAILY_CAP","0")),org)
            except Limit:
                raise HTTPException(429,"Límite diario de evaluaciones pagadas") from None
            except ValueError:
                raise HTTPException(422,"La configuración solicitada no está disponible") from None
        return {"job_id":job}

    @api.get("/v1/runs/{rid}/evaluations/{jid}/annotations")
    def annotations(rid: int, jid: int, platform: Literal["phoenix","opik"], org: str | None=Depends(evidence_reader)):
        with api.state.db.connection() as db:
            run = find(db,rid,org,"raw,sha256")
            job = db.execute("SELECT profile_hash,results,status FROM jobs WHERE id=? AND run=?",(jid,rid)).fetchone()
            if not job:
                raise HTTPException(404,"Evaluación desconocida")
            if job["status"] != "done":
                raise HTTPException(409,"La evaluación aún no tiene resultados exportables")
        row = json.loads(run["raw"])
        items = []
        for source in json.loads(job["results"]):
            result = Verdict(**{**source,"state":State(source["state"])})
            try:
                item = preview(platform,row,run["sha256"],result)
            except (TypeError,ValueError):
                item = {"status":"invalid_target"}
            if item["status"] == "ready":
                # Cada perfil conserva su identidad cuando puntúa el mismo span.
                field = "data" if platform=="phoenix" else "scores"
                annotation = item["body"][field][0]
                annotation["name"] += "@"+job["profile_hash"]
                if platform=="phoenix" and result.metric=="judged_groundedness":
                    annotation["annotator_kind"] = "LLM"
            items.append({"metric":result.metric,**item})
        return {"platform":platform,"evidence_sha256":run["sha256"],"profile_hash":job["profile_hash"],"items":items}

    @api.post("/v1/regressions",response_model=Regression,status_code=202)
    def regress(body: RegressionRequest, org: str=Depends(tenant)):
        """Encola la regresión de una carpeta exportada de la organización del token (contracts/03)."""
        path = bundle_path(api.state.bundles,org,body.kind,body.slug)
        if path is None or not (path / ("team.yaml" if body.kind=="team" else "agent.yaml")).is_file():
            raise HTTPException(404,"Carpeta desconocida")
        try:
            row = api.state.db.request_regression(org,body.kind,body.slug,body.tag,body.baseline,body.config_hash)
        except LookupError:
            raise HTTPException(404,"Regresión de referencia desconocida") from None
        return public_regression(row)

    @api.get("/v1/regressions/{rid}",response_model=Regression)
    def regression(rid: int, org: str | None=Depends(reader)):
        with api.state.db.connection() as db:
            if org is None:
                row = db.execute("SELECT * FROM regressions WHERE id=?",(rid,)).fetchone()
            else:
                row = db.execute("SELECT * FROM regressions WHERE id=? AND tenant=?",(rid,org)).fetchone()
        if row is None:
            raise HTTPException(404,"Regresión desconocida")
        return public_regression(dict(row))

    @api.post("/v1/labels",response_model=LabelReceipt)
    def label(body: LabelRequest, org: str=Depends(tenant)):
        """Etiqueta humana: la persona que atendió dice si la tarea se resolvió."""
        return api.state.db.label(org,body.run_ids,body.task_verified)

    original = api.openapi
    def openapi():
        schema = original()
        evidence_schema = Evidence.model_json_schema(ref_template="#/components/schemas/{model}")
        schema["components"]["schemas"].update(evidence_schema.pop("$defs",{}))
        schema["components"]["schemas"]["Evidence"] = evidence_schema
        return schema
    api.openapi = openapi
    return api


app = create_app()
