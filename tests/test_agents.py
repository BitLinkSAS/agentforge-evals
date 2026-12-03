import json
from pathlib import Path
from uuid import uuid4
import unittest

from fastapi.testclient import TestClient

from eval_ma.agents import _name
from eval_ma.api import create_app
from eval_ma.store import Store

KEYS = {"norte":"n"*30,"sur":"s"*30}
ROOT = Path(__file__).resolve().parents[1]


class CalidadPorAgente(unittest.TestCase):
    def setUp(self):
        path = ROOT / ".runtime" / "tests" / (uuid4().hex + ".sqlite")
        self.store = Store(path)
        self.addCleanup(path.unlink, missing_ok=True)
        self.client = self.enterContext(TestClient(create_app(self.store,KEYS,1,100)))

    def headers(self,org):
        return {"Authorization":"Bearer "+KEYS[org],"Content-Type":"application/json"}

    def post(self,org,name,mode="production",**fields):
        raw = json.dumps({"schema_version":1,"run_id":name,**fields}).encode()
        reply = self.client.post("/v1/runs",params={"mode":mode},content=raw,headers=self.headers(org))
        self.assertEqual(reply.status_code,202,reply.text)
        return reply.json()

    def agents(self,org,query=""):
        reply = self.client.get("/v1/agents"+query,headers=self.headers(org))
        self.assertEqual(reply.status_code,200,reply.text)
        return reply.json()["items"]

    def span(self,agent,name):
        return {"span_id":"s-"+agent,"trace_id":"t","kind":"agent","agent_id":agent,"attributes":{"agentforge.agent_name":name}}

    def test_una_fila_por_agente_con_sus_comprobaciones_y_su_nombre(self):
        tools = dict(tool_calls_complete=True)
        self.post("norte","a1",agent_id="ventas",duration_ms=100,spans=[self.span("ventas","Viejo nombre")],
                  tool_calls=[{"name":"buscar","success":True}],**tools)
        self.post("norte","a2",agent_id="ventas",duration_ms=300,spans=[self.span("ventas","Ventas")],
                  tool_calls=[{"name":"buscar","success":False}],**tools)
        self.post("norte","b1",agent_id="soporte",duration_ms=50)
        self.post("sur","c1",agent_id="ventas",duration_ms=10)
        while self.store.work_one():
            pass

        norte = self.agents("norte")
        self.assertEqual([(i["tenant"],i["agent_id"],i["total"]) for i in norte],
                         [("norte","ventas",2),("norte","soporte",1)])
        ventas = norte[0]
        self.assertEqual((ventas["agent_name"],ventas["p50_ms"],ventas["p95_ms"],ventas["latency_count"]),
                         ("Ventas",100,300,2))
        exito = ventas["metrics"]["tool_call_success_rate"]
        self.assertEqual((exito["scored"],exito["mean"]),(2,0.5))
        self.assertEqual(ventas["evaluated"],2)
        self.assertIsNone(norte[1]["agent_name"])

    def test_los_indicadores_de_la_consola_salen_de_las_senales_que_captura_agentforge(self):
        # Los nombres de métrica que lee frontend/src/lib/calidad.ts son los que emite el evaluador.
        self.post("norte","t1",agent_id="ventas",agentforge={"is_grounded":True,"abstained":False,"error_code":None})
        self.post("norte","t2",agent_id="ventas",agentforge={"is_grounded":False,"abstained":True,"error_code":"timeout"})
        while self.store.work_one():
            pass
        metricas = self.agents("norte")[0]["metrics"]
        self.assertEqual({k:(metricas[k]["scored"],metricas[k]["mean"]) for k in
                          ("grounded_response","abstention","technical_error")},
                         {"grounded_response":(1,1.0),"abstention":(2,0.5),"technical_error":(2,0.5)})  # una abstención no se juzga por respaldo

    def test_cada_organizacion_ve_solo_sus_agentes_y_respeta_los_filtros(self):
        self.post("norte","a1",agent_id="ventas")
        self.post("norte","h1",mode="historical",agent_id="ventas")
        self.post("sur","c1",agent_id="cobros")
        self.assertEqual([i["tenant"] for i in self.agents("sur")],["sur"])
        self.assertEqual(self.agents("norte")[0]["total"],2)
        self.assertEqual(self.agents("norte","?mode=production")[0]["total"],1)
        self.assertEqual(self.agents("norte","?agent=nadie"),[])
        self.assertEqual(self.client.get("/v1/agents?org=sur",headers=self.headers("norte")).status_code,403)
        self.assertEqual(self.client.get("/v1/agents").status_code,401)

    def test_el_nombre_tolera_evidencia_sin_spans_o_con_otra_forma(self):
        self.assertIsNone(_name(b"no es json","a"))
        self.assertIsNone(_name(b'{"spans":[1,{"attributes":7},{"attributes":{"agentforge.agent_name":"  "}}]}',"a"))
        self.assertEqual(_name(json.dumps({"spans":[{"agent_id":"otro","attributes":{"agentforge.agent_name":"Otro"}},
            {"agent_id":"a","attributes":{"agentforge.agent_name":"Mío"}}]}).encode(),"a"),"Mío")
        self.assertEqual(_name(json.dumps({"spans":[{"attributes":{"agent_name":"Sin id"}}]}).encode(),"a"),"Sin id")

    def test_el_nombre_tambien_sale_de_una_evidencia_otlp(self):
        attrs = [{"key":"openinference.span.kind","value":{"stringValue":"AGENT"}},
                 {"key":"agent.id","value":{"stringValue":"ventas"}},
                 {"key":"agentforge.agent_name","value":{"stringValue":"Ventas OTLP"}}]
        span = {"traceId":"t","spanId":"s","startTimeUnixNano":"0","endTimeUnixNano":"5000000","attributes":attrs,"status":{"code":1}}
        self.post("norte","otlp",agent_id="ventas",otlp={"resourceSpans":[{"scopeSpans":[{"spans":[span]}]}]})
        self.assertEqual(self.agents("norte")[0]["agent_name"],"Ventas OTLP")

    def test_el_nombre_se_lee_una_vez_por_ejecucion(self):
        from unittest.mock import patch
        self.post("norte","a1",agent_id="ventas",spans=[self.span("ventas","Ventas")])
        self.assertEqual(self.agents("norte")[0]["agent_name"],"Ventas")
        with patch("eval_ma.agents._name",side_effect=AssertionError("no debe releer la evidencia")):
            self.assertEqual(self.agents("norte")[0]["agent_name"],"Ventas")


if __name__ == "__main__":
    unittest.main()
