"""Pedir otra evaluación (p. ej. el juez) no borra de los tableros las métricas que ya tenía la respuesta."""
import json
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
import unittest

from fastapi.testclient import TestClient

from eval_ma.api import create_app
from eval_ma.evidence import State, Verdict
from eval_ma.store import Store

KEYS = {"norte": "n" * 30}
ROOT = Path(__file__).resolve().parents[1]
JUEZ = {"EVAL_JUDGE_URL": "https://juez.example/v1/chat/completions", "EVAL_JUDGE_MODEL": "modelo-fijo",
        "EVAL_JUDGE_DAILY_CAP": "5"}


class VeredictosVigentes(unittest.TestCase):
    def setUp(self):
        path = ROOT / ".runtime" / "tests" / (uuid4().hex + ".sqlite")
        self.store = Store(path)
        self.addCleanup(path.unlink, missing_ok=True)
        self.client = self.enterContext(TestClient(create_app(self.store, KEYS, 1, 100)))
        self.headers = {"Authorization": "Bearer " + KEYS["norte"], "Content-Type": "application/json"}

    def post(self, name, success):
        raw = json.dumps({"schema_version": 1, "run_id": name, "agent_id": "ventas", "tool_calls_complete": True,
                          "tool_calls": [{"name": "buscar", "success": success}],
                          "response": "Abrimos a las 8.", "contexts": ["Horario: 8 a 18."]}).encode()
        reply = self.client.post("/v1/runs", params={"mode": "production"}, content=raw, headers=self.headers)
        self.assertEqual(reply.status_code, 202, reply.text)
        return reply.json()["id"]

    def juez(self, rid, decision):
        with patch.dict("os.environ", JUEZ):
            reply = self.client.post(f"/v1/runs/{rid}/evaluations", json={"revision": "respaldo-1", "metrics": ["judge"]},
                                     headers=self.headers)
            self.assertEqual(reply.status_code, 202, reply.text)
            fake = Verdict("judged_groundedness", "groundedness-binary.1", State.SCORED, decision, "motivo")
            with patch("eval_ma.judge.score", return_value=(fake, {"prompt_tokens": 1})):
                while self.store.work_one():
                    pass

    def get(self, path):
        reply = self.client.get(path, headers=self.headers)
        self.assertEqual(reply.status_code, 200, reply.text)
        return reply.json()

    def test_el_juez_suma_su_metrica_sin_borrar_las_automaticas(self):
        uno, dos = self.post("a", True), self.post("b", False)
        while self.store.work_one():
            pass
        antes = self.get("/v1/agents")["items"][0]["metrics"]["tool_call_success_rate"]
        self.assertEqual((antes["scored"], antes["mean"]), (2, 0.5))

        self.juez(uno, 1.0)

        agente = self.get("/v1/agents")["items"][0]
        exito = agente["metrics"]["tool_call_success_rate"]
        self.assertEqual((exito["scored"], exito["mean"]), (2, 0.5))
        self.assertEqual((agente["metrics"]["judged_groundedness"]["scored"], agente["evaluated"]), (1, 2))
        resumen = self.get("/v1/summary")
        self.assertEqual(resumen["metrics"]["tool_call_success_rate"]["scored"], 2)
        self.assertEqual(resumen["metrics"]["judged_groundedness"]["scored"], 1)
        self.assertEqual(resumen["by_agent"][0]["metrics"]["tool_call_success_rate"]["scored"], 2)
        self.assertEqual(resumen["evaluated"], 2)
        self.assertNotEqual(dos, uno)

    def test_un_juez_posterior_reemplaza_al_anterior_y_uno_en_cola_no_oculta_nada(self):
        uno = self.post("a", True)
        while self.store.work_one():
            pass
        self.juez(uno, 0.0)
        # Otra configuración del juez (otro modelo) es otro trabajo: vale el más reciente.
        with patch.dict("os.environ", {**JUEZ, "EVAL_JUDGE_MODEL": "otro"}):
            self.client.post(f"/v1/runs/{uno}/evaluations", json={"revision": "respaldo-1", "metrics": ["judge"]},
                             headers=self.headers)
        # En cola: todavía no cuenta y no esconde lo ya calculado.
        juzgado = self.get("/v1/agents")["items"][0]["metrics"]
        self.assertEqual((juzgado["judged_groundedness"]["mean"], juzgado["tool_call_success_rate"]["scored"]), (0.0, 1))
        with patch.dict("os.environ", {**JUEZ, "EVAL_JUDGE_MODEL": "otro"}):
            fake = Verdict("judged_groundedness", "groundedness-binary.1", State.SCORED, 1.0, "motivo")
            with patch("eval_ma.judge.score", return_value=(fake, None)):
                while self.store.work_one():
                    pass
        juzgado = self.get("/v1/agents")["items"][0]["metrics"]["judged_groundedness"]
        self.assertEqual((juzgado["scored"], juzgado["mean"]), (1, 1.0))


if __name__ == "__main__":
    unittest.main()
