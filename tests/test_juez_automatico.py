"""Juez automático: sólo si se enciende, sólo producción con contexto y nunca por encima del tope diario."""
import json
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
import unittest

from fastapi.testclient import TestClient

from eval_ma.api import create_app
from eval_ma.store import Store

KEYS = {"norte": "n" * 30, "sur": "s" * 30}
ROOT = Path(__file__).resolve().parents[1]
JUEZ = {"EVAL_JUDGE_URL": "https://juez.example/v1/chat/completions", "EVAL_JUDGE_MODEL": "modelo-fijo",
        "EVAL_JUDGE_DAILY_CAP": "2", "EVAL_JUDGE_AUTO": "1"}


class JuezAutomatico(unittest.TestCase):
    def setUp(self):
        path = ROOT / ".runtime" / "tests" / (uuid4().hex + ".sqlite")
        self.store = Store(path)
        self.addCleanup(path.unlink, missing_ok=True)

    def abrir(self, entorno):
        with patch.dict("os.environ", entorno):
            return self.enterContext(TestClient(create_app(self.store, KEYS, 1, 100)))

    def post(self, client, org, name, mode="production", **fields):
        body = {"schema_version": 1, "run_id": name, "agent_id": "ventas", **fields}
        reply = client.post("/v1/runs", params={"mode": mode}, content=json.dumps(body).encode(),
                            headers={"Authorization": "Bearer " + KEYS[org], "Content-Type": "application/json"})
        self.assertEqual(reply.status_code, 202, reply.text)
        return reply.json()

    def pagados(self, org=None):
        with self.store.connection() as db:
            sql = "SELECT count(*) FROM jobs j JOIN runs r ON r.id=j.run WHERE j.paid=1"
            return db.execute(sql + (" AND r.tenant=?" if org else ""), (org,) if org else ()).fetchone()[0]

    def test_pide_el_juez_hasta_el_tope_de_cada_organizacion(self):
        client = self.abrir(JUEZ)
        con = dict(response="Abrimos a las 8.", contexts=["Horario: 8 a 18."])
        for nombre in ("a", "b", "c"):
            recibo = self.post(client, "norte", nombre, **con)
            self.assertIsNotNone(recibo["job_id"])  # el perfil automático gratuito sigue intacto
        self.assertEqual(self.pagados("norte"), 2)
        self.post(client, "sur", "a", **con)
        self.assertEqual(self.pagados("sur"), 1)
        # Reenviar la misma evidencia no gasta otra llamada.
        self.post(client, "sur", "a", **con)
        self.assertEqual(self.pagados("sur"), 1)

    def test_sin_contexto_o_fuera_de_produccion_no_gasta_tope(self):
        client = self.abrir(JUEZ)
        self.post(client, "norte", "sin-contexto", response="Hola")
        self.post(client, "norte", "contexto-vacio", response="Hola", contexts=[])
        self.post(client, "norte", "enorme", response="x" * 17000, contexts=["y"])
        self.post(client, "norte", "r", mode="regression", response="Hola", contexts=["c"],
                  dataset_version="d1", case_id="c1", application_version="v1")
        self.assertEqual(self.pagados(), 0)

    def test_apagado_por_defecto(self):
        client = self.abrir({k: v for k, v in JUEZ.items() if k != "EVAL_JUDGE_AUTO"})
        self.post(client, "norte", "a", response="Abrimos a las 8.", contexts=["Horario: 8 a 18."])
        self.assertEqual(self.pagados(), 0)

    def test_encendido_sin_juez_configurado_no_arranca(self):
        for falta in ({"EVAL_JUDGE_AUTO": "1", "EVAL_JUDGE_DAILY_CAP": "5"}, {**JUEZ, "EVAL_JUDGE_DAILY_CAP": "0"}):
            with self.subTest(falta=falta), patch.dict("os.environ", falta, clear=False):
                import os
                for clave in ("EVAL_JUDGE_URL", "EVAL_JUDGE_MODEL"):
                    if clave not in falta:
                        os.environ.pop(clave, None)
                with self.assertRaises(ValueError):
                    with TestClient(create_app(self.store, KEYS, 1, 100)):
                        pass


if __name__ == "__main__":
    unittest.main()
