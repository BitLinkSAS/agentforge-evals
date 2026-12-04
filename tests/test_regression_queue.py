"""Regresión pedida por la API (POST /v1/regressions) y etiquetas humanas (POST /v1/labels).

La API de AgentForge exporta la carpeta del agente a EVALS_BUNDLES_DIR cuando
cambia su versión y pide aquí la corrida; el worker la ejecuta con el mismo
corredor que `eval-regress`, espera a que se puntúe y compara con la corrida
de la versión anterior. La API lee el veredicto y marca la versión.
"""
import json
from pathlib import Path
import shutil
import time
from uuid import uuid4
import unittest

from fastapi.testclient import TestClient
import httpx

from eval_ma.api import create_app
from eval_ma.auth import service_token
from eval_ma.regression import work_regression
from eval_ma.store import Store

from test_regression import ApiFalsa, ORG, SEED

ROOT = Path(__file__).resolve().parents[1]
BUNDLES = ROOT / "examples" / "bundles"
BUENAS = {"ruta-factura": ["recepcion", "facturacion"], "ruta-soporte": ["recepcion", "soporte"],
          "ruta-cobro-por-falla": [["recepcion", "soporte"], ["recepcion", "facturacion"]]}
PEORES = {**BUENAS, "ruta-factura": ["recepcion", "soporte"]}


class Base(unittest.TestCase):
    def setUp(self):
        path = ROOT / ".runtime" / "tests" / (uuid4().hex + ".sqlite")
        self.addCleanup(path.unlink, missing_ok=True)
        self.store = Store(path)
        self.evals = self.enterContext(TestClient(create_app(self.store, keys={}, sample_rate=1, daily_cap=100,
                                                             token_seed=SEED, bundles=BUNDLES)))
        self.journal = ROOT / ".runtime" / "tests" / ("journal-" + uuid4().hex)
        self.addCleanup(shutil.rmtree, self.journal, True)
        self.auth = {"Authorization": "Bearer " + service_token(SEED, "ingest", ORG)}

    def pedir(self, slug="mesa-de-ayuda", kind="team", tag="v1", baseline=None, headers=None):
        return self.evals.post("/v1/regressions", json={"kind": kind, "slug": slug, "tag": tag, "baseline": baseline},
                               headers=headers or self.auth)

    def trabajar(self, api):
        client = httpx.Client(base_url="https://api.agentforge.test", transport=httpx.MockTransport(api))
        return work_regression(self.store, api_client=client, evals_client=self.evals, seed=SEED,
                               bundles=BUNDLES, journal=self.journal)

    def completar(self, api):
        """Lo que hace el worker en su bucle: ejecutar, puntuar y cerrar."""
        while self.trabajar(api) or self.store.work_one():
            pass

    def leer(self, rid):
        reply = self.evals.get(f"/v1/regressions/{rid}", headers=self.auth)
        self.assertEqual(reply.status_code, 200, reply.text)
        return reply.json()


class PedirRegresion(Base):
    def test_encola_y_la_misma_etiqueta_devuelve_la_misma_corrida(self):
        first = self.pedir()
        self.assertEqual(first.status_code, 202, first.text)
        self.assertEqual(first.json()["status"], "queued")
        self.assertEqual(self.pedir().json()["id"], first.json()["id"])
        self.assertNotEqual(self.pedir(tag="v2").json()["id"], first.json()["id"])

    def test_la_organizacion_sale_del_token_y_una_carpeta_ajena_o_inexistente_es_404(self):
        otra = {"Authorization": "Bearer " + service_token(SEED, "ingest", "0b0b0b0b-0000-4000-8000-00000000000b")}
        self.assertEqual(self.pedir(headers=otra).status_code, 404)
        self.assertEqual(self.pedir(slug="no-existe").status_code, 404)

    def test_un_slug_que_sale_de_la_carpeta_no_cumple_el_contrato(self):
        self.assertEqual(self.pedir(slug="../../x").status_code, 422)
        self.assertEqual(self.pedir(tag="a b").status_code, 422)

    def test_sin_credencial_401_y_una_referencia_de_otra_organizacion_404(self):
        self.assertEqual(self.evals.post("/v1/regressions", json={"kind": "team", "slug": "mesa-de-ayuda",
                                                                  "tag": "v1"}).status_code, 401)
        self.assertEqual(self.pedir(baseline=999).status_code, 404)

    def test_otra_organizacion_no_lee_la_corrida(self):
        rid = self.pedir().json()["id"]
        otra = {"Authorization": "Bearer " + service_token(SEED, "ingest", "0b0b0b0b-0000-4000-8000-00000000000b")}
        self.assertEqual(self.evals.get(f"/v1/regressions/{rid}", headers=otra).status_code, 404)


class Ejecutar(Base):
    def test_el_worker_ejecuta_puntua_y_aprueba(self):
        rid = self.pedir().json()["id"]
        self.completar(ApiFalsa(BUENAS))
        row = self.leer(rid)
        self.assertEqual(row["status"], "done", row)
        self.assertEqual(row["outcome"]["verdict"], "passed")
        self.assertEqual(row["outcome"]["failures"], [])
        self.assertEqual(row["outcome"]["metrics"]["handoff_path_match"], {"scored": 3, "mean": 1.0})
        self.assertIsNone(row["outcome"]["comparison"])
        self.assertTrue(row["config_hash"].startswith("sha256:"))

    def test_mientras_el_worker_no_puntua_queda_en_scoring(self):
        rid = self.pedir().json()["id"]
        self.assertTrue(self.trabajar(ApiFalsa(BUENAS)))
        self.assertEqual(self.leer(rid)["status"], "scoring")
        self.assertFalse(self.trabajar(ApiFalsa(BUENAS)))

    def test_si_la_api_ya_sirve_otra_version_queda_en_error_con_el_motivo(self):
        rid = self.pedir().json()["id"]
        self.completar(ApiFalsa(mismatch="sha256:" + "f" * 64))
        row = self.leer(rid)
        self.assertEqual(row["status"], "error")
        self.assertIn("otra versión", row["error"])
        self.assertIsNone(row["outcome"])

    def test_empeorar_frente_a_la_version_anterior_es_worse_con_la_metrica(self):
        base = self.pedir(tag="v1").json()["id"]
        self.completar(ApiFalsa(BUENAS))
        candidata = self.pedir(tag="v2", baseline=base).json()["id"]
        self.completar(ApiFalsa(PEORES))
        outcome = self.leer(candidata)["outcome"]
        self.assertEqual(outcome["verdict"], "worse")
        comparison = outcome["comparison"]
        self.assertTrue(comparison["comparable"])
        self.assertEqual(comparison["baseline"], base)
        self.assertEqual(comparison["cases"], 3)
        self.assertIn("handoff_path_match", comparison["worse"])
        change = comparison["metrics"]["handoff_path_match"]
        self.assertEqual(change["baseline"], 1.0)
        self.assertAlmostEqual(change["candidate"], 2 / 3)

    def test_igualar_a_la_anterior_aprueba(self):
        base = self.pedir(tag="v1").json()["id"]
        self.completar(ApiFalsa(BUENAS))
        candidata = self.pedir(tag="v2", baseline=base).json()["id"]
        self.completar(ApiFalsa(BUENAS))
        outcome = self.leer(candidata)["outcome"]
        self.assertEqual(outcome["verdict"], "passed")
        self.assertEqual(outcome["comparison"]["worse"], [])

    def test_si_la_carpeta_ya_es_de_otra_configuracion_no_ejecuta_y_queda_en_error(self):
        """La carpeta se reescribe con cada versión: la corrida pedida para la
        anterior no puede puntuar la nueva con la etiqueta de la anterior."""
        primera = self.pedir(tag="v1").json()["id"]
        self.completar(ApiFalsa(BUENAS))
        exportada = self.leer(primera)["config_hash"]
        vieja = self.evals.post("/v1/regressions", headers=self.auth, json={
            "kind": "team", "slug": "mesa-de-ayuda", "tag": "v0", "config_hash": "sha256:" + "0" * 64}).json()["id"]
        misma = self.evals.post("/v1/regressions", headers=self.auth, json={
            "kind": "team", "slug": "mesa-de-ayuda", "tag": "v2", "config_hash": exportada}).json()["id"]
        self.completar(ApiFalsa(BUENAS))
        row = self.leer(vieja)
        self.assertEqual(row["status"], "error")
        self.assertIn("otra configuración", row["error"])
        self.assertEqual(self.leer(misma)["status"], "done")

    def test_un_hash_fuera_del_formato_es_422(self):
        reply = self.evals.post("/v1/regressions", headers=self.auth, json={
            "kind": "team", "slug": "mesa-de-ayuda", "tag": "v1", "config_hash": "abc"})
        self.assertEqual(reply.status_code, 422)

    def test_la_candidata_espera_a_su_referencia_si_otro_worker_la_tiene(self):
        base = self.pedir(tag="v1").json()["id"]
        candidata = self.pedir(tag="v2", baseline=base).json()["id"]
        with self.store.connection() as db:  # otro worker la tomó y sigue en ello
            db.execute("UPDATE regressions SET status='running',claim='otro',lease=? WHERE id=?",
                       (time.time() + 3600, base))
        self.completar(ApiFalsa(PEORES))
        self.assertEqual(self.leer(candidata)["status"], "scoring")
        with self.store.connection() as db:  # el otro worker murió: su plazo venció
            db.execute("UPDATE regressions SET lease=0 WHERE id=?", (base,))
        self.completar(ApiFalsa(BUENAS))
        self.assertEqual(self.leer(base)["status"], "done")
        comparison = self.leer(candidata)["outcome"]["comparison"]
        self.assertTrue(comparison["comparable"], comparison)

    def test_una_referencia_de_otro_agente_no_se_compara(self):
        base = self.pedir(kind="agent", slug="soporte", tag="v1").json()["id"]
        self.completar(ApiFalsa())
        candidata = self.pedir(tag="v2", baseline=base).json()["id"]
        self.completar(ApiFalsa(BUENAS))
        comparison = self.leer(candidata)["outcome"]["comparison"]
        self.assertFalse(comparison["comparable"])
        self.assertEqual(comparison["worse"], [])
        self.assertTrue(comparison["reason"])


class Etiquetas(Base):
    def ingerir(self, run_id, headers=None):
        raw = json.dumps({"schema_version": 1, "run_id": run_id, "agent_id": "a1", "response": "ok"}).encode()
        reply = self.evals.post("/v1/runs", params={"mode": "production"}, content=raw,
                                headers={**(headers or self.auth), "Content-Type": "application/json"})
        self.assertEqual(reply.status_code, 202, reply.text)

    def resumen(self):
        return self.evals.get("/v1/summary", headers=self.auth).json()

    def test_la_etiqueta_humana_cuenta_como_resultado_verificado(self):
        self.ingerir("t-1")
        self.ingerir("t-2")
        self.assertEqual(self.resumen()["verified"], 0)
        reply = self.evals.post("/v1/labels", json={"run_ids": ["t-1", "t-2", "t-9"], "task_verified": True},
                                headers=self.auth)
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(reply.json(), {"labeled": ["t-1", "t-2"], "unknown": ["t-9"]})
        self.assertEqual((self.resumen()["verified"], self.resumen()["resolved"]), (2, 2))
        self.evals.post("/v1/labels", json={"run_ids": ["t-2"], "task_verified": False}, headers=self.auth)
        self.assertEqual((self.resumen()["verified"], self.resumen()["resolved"]), (2, 1))

    def test_la_evidencia_archivada_no_cambia(self):
        self.ingerir("t-1")
        run = self.evals.get("/v1/runs", headers=self.auth).json()["items"][0]
        before = self.evals.get(f"/v1/runs/{run['id']}/evidence", headers=self.auth).content
        self.evals.post("/v1/labels", json={"run_ids": ["t-1"], "task_verified": True}, headers=self.auth)
        self.assertEqual(self.evals.get(f"/v1/runs/{run['id']}/evidence", headers=self.auth).content, before)

    def test_no_se_etiqueta_lo_de_otra_organizacion(self):
        otra = {"Authorization": "Bearer " + service_token(SEED, "ingest", "0b0b0b0b-0000-4000-8000-00000000000b")}
        self.ingerir("t-ajeno", headers=otra)
        reply = self.evals.post("/v1/labels", json={"run_ids": ["t-ajeno"], "task_verified": True},
                                headers=self.auth)
        self.assertEqual(reply.json(), {"labeled": [], "unknown": ["t-ajeno"]})

    def test_el_cuerpo_fuera_del_contrato_es_422(self):
        for body in ({"run_ids": [], "task_verified": True}, {"run_ids": ["t"], "task_verified": None},
                     {"run_ids": ["t"] * 201, "task_verified": True}, {"run_ids": ["t"], "task_verified": True,
                                                                       "critical_incident": True}):
            self.assertEqual(self.evals.post("/v1/labels", json=body, headers=self.auth).status_code, 422, body)


if __name__ == "__main__":
    unittest.main()
