"""Vista de observabilidad: serie diaria real por organización y agente (/v1/observability)."""
import json
from pathlib import Path
from uuid import uuid4
import unittest

from fastapi.testclient import TestClient

from eval_ma.api import create_app
from eval_ma.observability import LATENCY_BOUNDS_MS, bucket
from eval_ma.store import Store

KEYS = {"norte": "n" * 30, "sur": "s" * 30}
ROOT = Path(__file__).resolve().parents[1]


class Observabilidad(unittest.TestCase):
    def setUp(self):
        path = ROOT / ".runtime" / "tests" / (uuid4().hex + ".sqlite")
        self.store = Store(path)
        self.addCleanup(path.unlink, missing_ok=True)
        self.client = self.enterContext(TestClient(create_app(self.store, KEYS, 1, 100)))

    def headers(self, org):
        return {"Authorization": "Bearer " + KEYS[org], "Content-Type": "application/json"}

    def post(self, org, name, **fields):
        body = {"schema_version": 1, "run_id": name, **fields}
        reply = self.client.post("/v1/runs", params={"mode": "production"}, content=json.dumps(body).encode(),
                                 headers=self.headers(org))
        self.assertEqual(reply.status_code, 202, reply.text)
        return reply.json()

    def observe(self, org, query=""):
        reply = self.client.get("/v1/observability" + query, headers=self.headers(org))
        self.assertEqual(reply.status_code, 200, reply.text)
        return reply.json()

    def fecha(self, run_id, cuando):
        with self.store.connection() as db:
            db.execute("UPDATE runs SET recorded_at=? WHERE run_id=?", (cuando, run_id))

    def uso(self, entrada, salida, costo):
        return dict(usage_complete=True, usage=[{"call_id": "c1", "input_tokens": entrada, "output_tokens": salida,
                                                 "cached_input_tokens": 0, "cost_usd": costo,
                                                 "cost_basis": "measured"}])

    def test_una_fila_por_agente_y_dia_con_consumo_latencia_y_metricas(self):
        span = {"span_id": "s", "trace_id": "t", "kind": "agent", "agent_id": "ventas",
                "attributes": {"agentforge.agent_name": "Ventas"}}
        self.post("norte", "a", agent_id="ventas", duration_ms=100, model="modelo-x",
                  application_version="v1", agentforge={"error_code": None}, **self.uso(100, 10, 0.5))
        self.post("norte", "b", agent_id="ventas", duration_ms=3000, application_version="v2",
                  agentforge={"error_code": "timeout"}, task_verified=True, **self.uso(50, 5, 0.25))
        self.post("norte", "c", agent_id="ventas", duration_ms=20, application_version="v1", spans=[span])
        self.post("sur", "d", agent_id="cobros")
        self.fecha("a", "2026-11-01T10:00:00+00:00")
        self.fecha("b", "2026-11-02T10:00:00+00:00")
        self.fecha("c", "2026-11-02T11:00:00+00:00")
        while self.store.work_one():
            pass

        datos = self.observe("norte")
        self.assertEqual(datos["latency_bounds_ms"], LATENCY_BOUNDS_MS)
        dias = {d["day"]: d for d in datos["days"]}
        self.assertEqual(sorted(dias), ["2026-11-01", "2026-11-02"])
        dos = dias["2026-11-02"]
        self.assertEqual((dos["runs"], dos["resolved"], dos["verified"], dos["cost_known"], dos["cost_usd"]),
                         (2, 1, 1, 1, 0.25))
        self.assertEqual((dos["tokens_known"], dos["input_tokens"], dos["output_tokens"]), (1, 50, 5))
        self.assertEqual(dos["latency"], {str(bucket(3000)): 1, str(bucket(20)): 1})
        # «c» no trae señal de error: no puntúa y no cuenta como éxito.
        errores = dos["metrics"]["technical_error"]
        self.assertEqual((errores["scored"], errores["sum"]), (1, 1.0))

        agente, = datos["agents"]
        self.assertEqual((agente["tenant"], agente["agent_id"], agente["agent_name"]), ("norte", "ventas", "Ventas"))
        self.assertEqual([(v["version"], v["runs"]) for v in agente["versions"]], [("v1", 2), ("v2", 1)])
        # Nombre y modelo son los de la ejecución más reciente («c»), que no declaró modelo.
        self.assertIsNone(agente["model"])

        reciente = datos["recent"]
        self.assertEqual([r["recorded_at"][:10] for r in reciente], ["2026-11-02", "2026-11-02", "2026-11-01"])
        self.assertEqual(reciente[1]["scores"]["technical_error"], 1.0)
        self.assertIs(reciente[1]["task_verified"], True)

    def test_el_periodo_acota_la_serie_pero_no_las_versiones(self):
        self.post("norte", "viejo", agent_id="ventas", application_version="v1")
        self.post("norte", "nuevo", agent_id="ventas", application_version="v2")
        self.fecha("viejo", "2026-10-01T10:00:00+00:00")
        self.fecha("nuevo", "2026-11-10T10:00:00+00:00")
        datos = self.observe("norte", "?since=2026-11-01")
        self.assertEqual([d["day"] for d in datos["days"]], ["2026-11-10"])
        self.assertEqual([v["version"] for v in datos["agents"][0]["versions"]], ["v1", "v2"])
        self.assertEqual(len(datos["recent"]), 1)
        self.assertEqual(self.client.get("/v1/observability?since=2026-11-02&until=2026-11-01",
                                         headers=self.headers("norte")).status_code, 422)

    def test_cada_organizacion_ve_solo_lo_suyo(self):
        self.post("norte", "a", agent_id="ventas")
        self.post("sur", "b", agent_id="cobros")
        self.assertEqual({d["tenant"] for d in self.observe("sur")["days"]}, {"sur"})
        self.assertEqual(self.client.get("/v1/observability?org=norte", headers=self.headers("sur")).status_code, 403)

    def test_las_regresiones_se_cuelgan_de_su_agente(self):
        self.post("norte", "a", agent_id="ventas")
        fila = self.store.request_regression("norte", "agent", "ventas", "v1-abc", None, "sha256:" + "a" * 64)
        with self.store.connection() as db:
            db.execute("UPDATE regressions SET target_id='ventas', status='done', outcome=? WHERE id=?",
                       (json.dumps({"verdict": "passed"}), fila["id"]))
        regresion, = self.observe("norte")["agents"][0]["regressions"]
        self.assertEqual((regresion["tag"], regresion["status"], regresion["verdict"]), ("v1-abc", "done", "passed"))

    def test_cuenta_las_llamadas_al_juez_y_sus_tokens(self):
        self.post("norte", "a", agent_id="ventas")
        with self.store.connection() as db:
            run = db.execute("SELECT id FROM runs").fetchone()[0]
            for n, (entrada, salida) in enumerate(((600, 70), (650, 256))):
                db.execute("""INSERT INTO jobs(run,profile_hash,config,status,created,results,evaluator_usage)
                    VALUES(?,?,?,'done','2026-11-01',?,?)""", (run, "juez%d" % n, json.dumps({"judge": {"model": "m"}}),
                    json.dumps([{"metric": "judged_groundedness", "state": "scored", "score": 1.0}]),
                    json.dumps({"prompt_tokens": entrada, "completion_tokens": salida})))
        dia, = self.observe("norte")["days"]
        self.assertEqual((dia["judge_calls"], dia["judge_input_tokens"], dia["judge_output_tokens"]), (2, 1250, 326))
        # Dos trabajos con la misma métrica: vale sólo el más reciente.
        self.assertEqual(dia["metrics"]["judged_groundedness"]["scored"], 1)

    def test_las_cubetas_crecen_quince_por_ciento(self):
        self.assertEqual(bucket(0), 0)
        self.assertEqual(bucket(10), 0)
        self.assertEqual(bucket(10.5), 1)
        self.assertEqual(bucket(10 ** 9), len(LATENCY_BOUNDS_MS))


if __name__ == "__main__":
    unittest.main()
