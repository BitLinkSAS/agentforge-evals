"""Regresión desde la carpeta: evals pide a la API ejecutar cada caso y archiva el resultado.

La API se sustituye por un transporte falso que valida cada petición contra
contracts/schemas/ejecutar-caso.schema.json: si el corredor envía algo fuera
del contrato, la prueba falla aquí y no en producción.
"""
import json
from pathlib import Path
import shutil
from uuid import uuid4
import unittest

from fastapi.testclient import TestClient
import httpx

from eval_ma.api import create_app
from eval_ma.auth import service_org, service_token
from eval_ma.bundles import _validator, load_team
from eval_ma.regression import RegressionError, gate, run_bundle
from eval_ma.store import Store

ROOT = Path(__file__).resolve().parents[1]
SEED = "semilla-de-prueba-con-longitud-suficiente-0123456789"
ORG = "0a0a0a0a-0000-4000-8000-00000000000a"
TENANT = ROOT / "examples" / "bundles" / "tenants" / ORG
TEAM = TENANT / "teams" / "mesa-de-ayuda"
SOPORTE = TENANT / "agents" / "soporte"
IDS = {"recepcion": "1b1b1b1b-0000-4000-8000-000000000001", "soporte": "1b1b1b1b-0000-4000-8000-000000000002",
       "facturacion": "1b1b1b1b-0000-4000-8000-000000000003"}


class ApiFalsa:
    """Ejecuta casos como lo haría agentforge-api, recorriendo la ruta pedida."""

    def __init__(self, routes=None, mismatch=None):
        self.routes = routes or {}
        self.mismatch = mismatch
        self.requests = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/internal/evals/ejecutar-caso/", request.url.path
        org = service_org(SEED, request.headers["authorization"].removeprefix("Bearer "), "run")
        assert org == ORG, "token de servicio inválido o de otra organización"
        body = json.loads(request.content)
        _validator("ejecutar-caso").validate({"request": body})
        self.requests.append(body)
        if self.mismatch:
            return httpx.Response(409, json={"code": "version_mismatch", "current_config_hash": self.mismatch})
        # Una ruta por turno: cada turno entra por el supervisor, como en ChannelRouter.
        route = self.routes.get(body["case_id"], ["recepcion"])
        per_turn = route if route and isinstance(route[0], list) else [route]
        hops = [(slug, turn) for turn, path in enumerate(per_turn) for slug in path]
        spans = [{"span_id": f"h{i}", "trace_id": "t-" + body["case_id"], "agent_id": IDS[slug], "kind": "agent",
                  "status": "ok", "attributes": {"agentforge.hop": i, "agentforge.turn": turn}}
                 for i, (slug, turn) in enumerate(hops)]
        evidence = {"schema_version": 1, "run_id": "lo-reemplaza-evals", "trace_id": "t-" + body["case_id"],
                    "agent_id": body.get("team_id") or body.get("agent_id"), "response": "ok",
                    "spans": spans, "trace_complete": True, "tool_calls_complete": True,
                    "tool_calls": [{"name": "search_knowledge", "success": True}]}
        return httpx.Response(200, json=evidence)


class ApiCambiante(ApiFalsa):
    """Como el modelo real: cada ejecución del mismo caso responde con otro texto."""

    def __call__(self, request):
        reply = super().__call__(request)
        body = json.loads(reply.content)
        body["response"] = f"respuesta {len(self.requests)}"
        return httpx.Response(200, json=body)


class _EvalsQueSeCae:
    """Cliente de evals que pierde la conexión en el N-ésimo archivo."""

    def __init__(self, real, falla_en):
        self.real, self.falla_en, self.archivos = real, falla_en, 0

    def post(self, url, **kw):
        if url == "/v1/runs":
            self.archivos += 1
            if self.archivos == self.falla_en:
                raise httpx.ConnectError("evals no responde")
        return self.real.post(url, **kw)

    def get(self, url, **kw):
        return self.real.get(url, **kw)


class Regresion(unittest.TestCase):
    def setUp(self):
        path = ROOT / ".runtime" / "tests" / (uuid4().hex + ".sqlite")
        self.addCleanup(path.unlink, missing_ok=True)
        self.store = Store(path)
        self.evals = self.enterContext(TestClient(create_app(self.store, keys={}, sample_rate=0, daily_cap=0,
                                                             token_seed=SEED)))
        self.journal = ROOT / ".runtime" / "tests" / ("journal-" + uuid4().hex)
        self.addCleanup(shutil.rmtree, self.journal, True)

    def run_with(self, api, bundle=TEAM, tag="ensayo-1", evals_client=None):
        client = httpx.Client(base_url="https://api.agentforge.test", transport=httpx.MockTransport(api))
        return run_bundle(bundle, api_client=client, evals_client=evals_client or self.evals, seed=SEED, tag=tag,
                          journal=self.journal)

    def drain(self):
        while self.store.work_one():
            pass

    def test_cada_caso_del_equipo_se_ejecuta_con_efectos_simulados_y_queda_archivado_como_regresion(self):
        api = ApiFalsa({"ruta-factura": ["recepcion", "facturacion"], "ruta-soporte": ["recepcion", "soporte"],
                        "ruta-cobro-por-falla": [["recepcion", "soporte"], ["recepcion", "facturacion"]]})
        report = self.run_with(api)
        team = load_team(TEAM)
        self.assertEqual(len(api.requests), 3)
        self.assertTrue(all(r["team_id"] == team.id and r["config_hash"] == team.config_hash
                            and r["simulate_effects"] is True for r in api.requests))
        self.assertEqual(next(r for r in api.requests if r["case_id"] == "ruta-cobro-por-falla")["turns"],
                         ["El equipo no enciende", "Además me cobraron dos veces"])
        token = {"Authorization": "Bearer " + service_token(SEED, "ingest", ORG)}
        runs = self.evals.get("/v1/runs", params={"mode": "regression"}, headers=token).json()["items"]
        self.assertEqual(len(runs), 3)
        self.assertEqual({r["application_version"] for r in runs}, {team.config_hash})
        detail = self.evals.get(f"/v1/runs/{report.cases[0].run}", headers=token).json()
        self.assertEqual(detail["evidence"]["dataset_version"], "enrutamiento-2026-12-01")
        self.drain()
        self.assertEqual(gate(self.evals, report, seed=SEED), [])

    def test_reintentar_con_la_misma_etiqueta_no_duplica_y_otra_etiqueta_es_otra_muestra(self):
        first = self.run_with(ApiFalsa())
        retry = self.run_with(ApiFalsa())
        self.assertEqual([c.run for c in first.cases], [c.run for c in retry.cases])
        other = self.run_with(ApiFalsa(), tag="ensayo-2")
        self.assertFalse({c.run for c in first.cases} & {c.run for c in other.cases})

    def test_reintentar_la_misma_etiqueta_no_vuelve_a_ejecutar_aunque_el_modelo_responda_distinto(self):
        """El modelo no es determinista: si el reintento volviera a ejecutar, los
        bytes cambiarían y evals respondería 409. La etiqueta reutiliza lo ejecutado."""
        api = ApiCambiante()
        first = self.run_with(api)
        llamadas = len(api.requests)
        retry = self.run_with(api)
        self.assertEqual(len(api.requests), llamadas)
        self.assertEqual([c.run for c in first.cases], [c.run for c in retry.cases])

    def test_si_archivar_se_corta_a_mitad_reintentar_completa_sin_conflicto(self):
        api = ApiCambiante()
        caida = _EvalsQueSeCae(self.evals, falla_en=2)
        with self.assertRaises(httpx.ConnectError):
            self.run_with(api, evals_client=caida)
        report = self.run_with(api)
        self.assertEqual(len(report.cases), 3)
        self.assertEqual(len(api.requests), 3)

    def test_si_la_api_ya_sirve_otra_version_no_se_evalua_nada(self):
        other = "sha256:" + "f" * 64
        with self.assertRaisesRegex(RegressionError, "otra versión"):
            self.run_with(ApiFalsa(mismatch=other))
        token = {"Authorization": "Bearer " + service_token(SEED, "ingest", ORG)}
        self.assertEqual(self.evals.get("/v1/runs", headers=token).json()["items"], [])

    def test_la_puerta_falla_con_el_caso_y_la_metrica_por_debajo_del_umbral(self):
        report = self.run_with(ApiFalsa({"ruta-factura": ["recepcion", "soporte"],
                                         "ruta-soporte": ["recepcion", "soporte"],
                                         "ruta-cobro-por-falla": [["recepcion", "soporte"], ["recepcion", "facturacion"]]}))
        self.drain()
        failures = gate(self.evals, report, seed=SEED)
        self.assertEqual([(f["case_id"], f["metric"]) for f in failures], [("ruta-factura", "handoff_path_match")])

    def test_un_umbral_sobre_una_metrica_que_no_se_calculo_no_aprueba(self):
        report = self.run_with(ApiFalsa({"ruta-factura": ["recepcion", "facturacion"],
                                         "ruta-soporte": ["recepcion", "soporte"],
                                         "ruta-cobro-por-falla": [["recepcion", "soporte"], ["recepcion", "facturacion"]]}))
        self.drain()
        report.thresholds["retrieval_context_precision"] = 0.8
        failures = gate(self.evals, report, seed=SEED)
        self.assertEqual({f["metric"] for f in failures}, {"retrieval_context_precision"})
        self.assertTrue(all(f["reason"] == "no medido" for f in failures))

    def test_una_evaluacion_que_fallo_no_se_reporta_como_pendiente(self):
        report = self.run_with(ApiFalsa())
        with self.store.connection() as db:
            db.execute("UPDATE jobs SET status='error'")
        failures = gate(self.evals, report, seed=SEED)
        self.assertTrue(failures)
        self.assertTrue(all(f["metric"] == "error_de_evaluacion" for f in failures))

    def test_una_puerta_sin_resultados_todavia_no_aprueba(self):
        report = self.run_with(ApiFalsa())
        failures = gate(self.evals, report, seed=SEED)
        self.assertTrue(failures)
        self.assertTrue(all(f["metric"] == "pendiente" for f in failures))

    def test_un_agente_suelto_usa_su_perfil_y_su_politica_de_herramientas(self):
        api = ApiFalsa()
        report = self.run_with(api, bundle=SOPORTE)
        self.assertEqual({r.get("agent_id") for r in api.requests}, {IDS["soporte"]})
        self.assertFalse(any("team_id" in r for r in api.requests))
        self.assertEqual(report.profile["prohibited_tools"], ["emitir_nota_credito"])
        self.assertEqual(api.requests[0]["turns"], ["¿Cómo reinicio el equipo?"])


if __name__ == "__main__":
    unittest.main()
