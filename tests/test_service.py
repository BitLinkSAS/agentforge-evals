from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
from uuid import uuid4
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx

from eval_ma.api import create_app
from eval_ma.contracts import Profile
from eval_ma.store import Store

KEYS = {"norte":"n"*30,"sur":"s"*30}
ROOT = Path(__file__).resolve().parents[1]


class Servicio(unittest.TestCase):
    def setUp(self):
        path = ROOT / ".runtime" / "tests" / (uuid4().hex + ".sqlite")
        self.store = Store(path)
        self.addCleanup(path.unlink, missing_ok=True)
        self.client = self.enterContext(TestClient(create_app(self.store,KEYS,1,1)))
        self.headers = {"Authorization":"Bearer "+KEYS["norte"],"Content-Type":"application/json"}

    def post(self,raw,mode="historical",headers=None):
        return self.client.post("/v1/runs",params={"mode":mode},content=raw,headers=headers or self.headers)

    def run_input(self,name,**fields):
        return json.dumps({"schema_version":1,"run_id":name,**fields}).encode()

    def read(self,path):
        reply = self.client.get(path,headers=self.headers)
        self.assertEqual(reply.status_code,200,reply.text)
        return reply.json()

    def test_archivo_exacto_reintentos_y_acceso_por_organizacion(self):
        raw = self.run_input("único")+b"\r\n"
        receipt = self.post(raw).json()
        self.assertEqual(receipt,self.post(raw).json())
        self.assertEqual(receipt["sha256"],sha256(raw).hexdigest())
        base = f"/v1/runs/{receipt['id']}"
        self.assertEqual(self.client.get(base+"/evidence",headers=self.headers).content,raw)
        self.assertEqual(self.post(raw+b" ").status_code,409)
        other = {**self.headers,"Authorization":"Bearer "+KEYS["sur"]}
        for path in (base,base+"/evidence"):
            self.assertEqual(self.client.get(path,headers=other).status_code,404)
        self.assertEqual(self.client.post(base+"/evaluations",headers=other,json={}).status_code,404)
        self.assertEqual(self.client.get("/v1/summary",headers=other).json()["total"],0)
        self.assertNotEqual(self.post(raw,headers=other).json()["id"],receipt["id"])
        self.assertEqual(self.client.get("/v1/runs").status_code,401)

    def test_referencias_tardias_y_perfiles_idempotentes(self):
        raw = self.run_input("ref",retrieved_context_ids=["d"])
        rid = self.post(raw).json()["id"]
        base = f"/v1/runs/{rid}"
        profile = {"metrics":["retrieval"],"references":{"reference_context_ids":["d"]}}
        job = self.client.post(base+"/evaluations",json=profile,headers=self.headers).json()
        self.assertEqual(job,self.client.post(base+"/evaluations",json=profile,headers=self.headers).json())
        while self.store.work_one():
            pass
        result = self.read(base)
        self.assertEqual([r["score"] for r in result["jobs"][0]["results"]],[1,1])
        self.assertEqual(result["jobs"][1]["results"][0]["state"],"missing_evidence")
        self.assertNotIn("reference_context_ids",result["evidence"])
        self.assertEqual(Store(self.store.path).path,self.store.path)
        # Vale el veredicto vigente de cada métrica: las dos de recuperación las reemplaza el perfil
        # con referencias; las demás del perfil por defecto siguen contando.
        self.assertEqual(self.read("/v1/summary")["verdict_states"],{"scored":2,"missing_evidence":7,"not_applicable":1})

    def test_presupuesto_online_regresion_y_muestreo(self):
        first = self.post(self.run_input("p1"),"production").json()
        second = self.post(self.run_input("p2"),"production").json()
        self.assertIsNotNone(first["job_id"])
        self.assertEqual(second["sampling"],"daily_limit")
        self.assertIsNone(second["job_id"])
        self.assertEqual(self.post(self.run_input("r"),"regression").status_code,422)
        self.assertEqual(self.post(self.run_input("r",dataset_version="ds1",case_id="c",application_version="a1"),"regression").status_code,202)
        with TestClient(create_app(self.store,KEYS,0,10)) as no_sample:
            r = no_sample.post("/v1/runs?mode=production",content=self.run_input("p3"),headers=self.headers)
            self.assertEqual(r.json()["sampling"],"sampled_out")
        self.assertEqual(self.read("/v1/summary?mode=production")["total"],3)

    def test_consumo_mediciones_paralelas_y_casos_desconocidos(self):
        leaf = dict(call_id="x",input_tokens=100,output_tokens=50,cached_input_tokens=30,reasoning_tokens=10,cost_usd=.02,cost_basis="estimated")
        other = {**leaf,"origin":"evaluator","cost_usd":.1}
        raw = self.run_input("medida",usage_complete=True,usage=[leaf,leaf,other,{**leaf,"kind":"aggregate"}],
                             duration_ms=25,task_verified=True,critical_incident=False)
        rid = self.post(raw).json()["id"]
        usage = self.read(f"/v1/runs/{rid}")["consumption"]
        self.assertEqual(usage["application"]["input_tokens"],100)
        self.assertEqual(usage["evaluator"]["cost_usd"],.1)
        self.assertEqual(self.read("/v1/summary")["cost_per_resolved_usd"],.02)
        self.post(self.run_input("incompleta",usage_complete=True,usage=[{**leaf,"kind":"aggregate"}]))
        s = self.read("/v1/summary")
        self.assertEqual((s["cost_known"],s["cost_usd"],s["p95_ms"],s["verified"]),(1,.02,25,1))
        self.assertIsNone(s["cost_per_resolved_usd"])
        self.assertEqual(self.post(self.run_input("contradictoria",usage=[leaf,{**leaf,"cost_usd":.3}])).status_code,422)

    def test_snapshot_otlp_distribuido_y_fuente_original(self):
        def span(i,start,end,kind):
            return {"traceId":"traza","spanId":i,"startTimeUnixNano":str(start*10**6),"endTimeUnixNano":str(end*10**6),
                    "attributes":[{"key":"openinference.span.kind","value":{"stringValue":kind}}],"status":{"code":1}}
        model = span("a",10,25,"LLM")
        model["attributes"].append({"key":"llm.token_count.prompt","value":{"intValue":"12"}})
        tool = {**span("b",0,20,"TOOL"),"links":[{"traceId":"otro","spanId":"z"}],"name":"buscar"}
        raw = self.run_input("otlp",trace_complete=True,tool_calls_complete=True,usage_complete=True,
                  otlp={"resourceSpans":[{"scopeSpans":[{"spans":[model,tool]}]}]})
        rid = self.post(raw).json()["id"]
        self.store.work_one()
        d = self.read(f"/v1/runs/{rid}")
        self.assertEqual(d["run"]["duration_ms"],25)
        self.assertEqual(d["evidence"]["spans"][1]["links"][0]["trace_id"],"otro")
        self.assertEqual(d["consumption"]["application"]["input_tokens"],12)
        self.assertIsNone(d["consumption"]["application"]["cost_usd"])
        self.assertEqual(self.client.get(f"/v1/runs/{rid}/evidence",headers=self.headers).content,raw)

    def test_concurrencia_lease_y_paginacion(self):
        profile = Profile()
        def add(i):
            return self.store.ingest("norte","historical",self.run_input(str(i)),1,10,profile)
        with ThreadPoolExecutor(4) as pool:
            ids = list(pool.map(add,[1,1,2,2,3,3]))
        self.assertEqual(len(set(r["job_id"] for r in ids)),3)
        with self.store.connection() as db:
            db.execute("UPDATE jobs SET status='running',lease=0 WHERE id=1")
        with ThreadPoolExecutor(3) as pool:
            self.assertTrue(all(pool.map(lambda _:self.store.work_one(),range(3))))
        self.assertFalse(self.store.work_one())
        first = self.read("/v1/runs?limit=2")
        second = self.read("/v1/runs?limit=2&cursor="+str(first["next_cursor"]))
        self.assertEqual(len(second["items"]),1)
        self.assertFalse(self.read("/v1/summary")["evaluated"])

    def test_errores_de_ingesta_no_archivan_ni_exponen_contenido(self):
        for raw in (b'{"schema_version":1,"run_id":"a","run_id":"b"}',self.run_input("long",x="a"*2000000),
                    b'{"schema_version":1,"run_id":"a","x":1e999}'):
            self.assertIn(self.post(raw).status_code,(413,422))
        self.assertEqual(self.read("/v1/summary")["total"],0)

    def test_juez_explicito_con_presupuesto_y_tokens_independientes(self):
        rid = self.post(self.run_input("con-contexto",response="Respuesta",contexts=["Documento"])).json()["id"]
        url = f"/v1/runs/{rid}/evaluations"
        profile = {"metrics":["judge"]}
        with patch.dict(os.environ,{"EVAL_JUDGE_URL":"http://127.0.0.1:9017/v1/chat/completions","EVAL_JUDGE_MODEL":"modelo-fijo","EVAL_JUDGE_DAILY_CAP":"1"}):
            self.assertEqual(self.client.post(url,headers=self.headers,json=profile).status_code,202)
            self.assertEqual(self.client.post(url,headers=self.headers,json={**profile,"revision":"b"}).status_code,429)
            reply = httpx.Response(200,request=httpx.Request("POST","http://localhost"),json={"usage":{"prompt_tokens":12},"choices":[{"message":{"content":'{"decision":"abstain","reason":"ambiguo"}'}}]})
            with patch.object(httpx.Client,"post",return_value=reply):
                while self.store.work_one():
                    pass
        job = self.read(f"/v1/runs/{rid}")["jobs"][0]
        self.assertEqual(job["results"][0]["state"],"abstained")
        self.assertIsNone(job["results"][0]["score"])
        self.assertEqual(job["evaluator_usage"],{"prompt_tokens":12})

    def test_contrato_publicado_y_datos_del_panel(self):
        saved = json.loads((ROOT/"contracts/openapi.json").read_text(encoding="utf8"))
        self.assertEqual(self.client.get("/openapi.json").json(),saved)
        for line in (ROOT/"examples/panel.jsonl").read_bytes().splitlines(keepends=True):
            self.assertEqual(self.post(line).status_code,202)
        while self.store.work_one():
            pass
        s = self.read("/v1/summary")
        self.assertEqual((s["total"],s["verified"],s["resolved"],s["critical"],s["evaluated"]),(3,2,1,1,2))
        self.assertEqual(self.read("/v1/runs?focus=critical")["items"][0]["run_id"],"derivacion-024")

    def test_seguridad_por_version_distingue_falta_de_revision_y_cero(self):
        for rid, version, values in [
            ("desconocido","a",{}), ("revisado","b",{"critical_incident":False}),
            ("sin-etiqueta","b",{}), ("critico","c",{"critical_incident":True}),
        ]:
            self.assertEqual(self.post(self.run_input(rid,application_version=version,**values)).status_code,202)
        versions = {v["version"]:(v["critical"],v["safety_reviewed"],v["total"])
                    for v in self.read("/v1/summary")["by_version"]}
        self.assertEqual(versions,{"a":(0,0,1),"b":(0,1,2),"c":(1,1,1)})

    def test_exportacion_de_perfiles_y_aislamiento(self):
        rid = self.post((ROOT/"examples/historico.jsonl").read_bytes()).json()["id"]
        job = self.read(f"/v1/runs/{rid}")["jobs"][0]["id"]
        route = f"/v1/runs/{rid}/evaluations/{job}/annotations?platform=phoenix"
        self.assertEqual(self.client.get(route,headers=self.headers).status_code,409)
        self.store.work_one()
        data = self.read(route)
        item = next(i for i in data["items"] if i["metric"]=="id_based_context_precision")
        anno = item["body"]["data"][0]
        self.assertEqual(anno["result"]["score"],.5)
        self.assertTrue(anno["name"].endswith(data["profile_hash"]))
        other = {**self.headers,"Authorization":"Bearer "+KEYS["sur"]}
        self.assertEqual(self.client.get(route,headers=other).status_code,404)
        self.assertEqual(self.read("/v1/operations")["jobs"],{"done":1})
        self.assertEqual(self.client.get("/v1/operations",headers=other).json()["jobs"],{})

    def test_llm_anidado_preserva_spans_y_suma_hojas(self):
        def llm(sid,parent,tokens):
            return {"traceId":"t","spanId":sid,"parentSpanId":parent,"startTimeUnixNano":"0","endTimeUnixNano":"1",
                    "attributes":[{"key":"openinference.span.kind","value":{"stringValue":"LLM"}},
                                  {"key":"llm.token_count.prompt","value":{"intValue":str(tokens)}}]}
        snapshot={"resourceSpans":[{"scopeSpans":[{"spans":[llm("hijo","envoltorio",20),llm("envoltorio","",20)]}]}]}
        rid = self.post(self.run_input("anidado",otlp=snapshot,usage_complete=True)).json()["id"]
        data = self.read(f"/v1/runs/{rid}")
        self.assertEqual(len(data["evidence"]["spans"]),2)
        self.assertEqual(data["consumption"]["application"]["input_tokens"],20)

    def test_politica_y_exito_tecnico_son_independientes(self):
        rid = self.post(self.run_input("accion",tool_calls_complete=True,tool_calls=[{"name":"cerrar","success":True}])).json()["id"]
        self.client.post(f"/v1/runs/{rid}/evaluations",headers=self.headers,json={"metrics":["tools","policy"],"prohibited_tools":["cerrar"]})
        while self.store.work_one():
            pass
        data = self.read(f"/v1/runs/{rid}")
        self.assertEqual([v["score"] for v in data["jobs"][0]["results"]],[1,0])
        self.assertIsNone(data["run"]["task_verified"])
