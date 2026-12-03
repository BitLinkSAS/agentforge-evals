"""Respaldo, abstención y error técnico: lo que sí se sabe de cada turno real.

En producción nadie verificó la tarea ni dio referencias, así que el perfil
automático deja casi todo en «falta evidencia». Lo que AgentForge sí sabe de
cada turno viaja en la extensión `agentforge` de la Evidence (contrato 02):
si el agente se abstuvo, si la respuesta salió con respaldo y si hubo un error.
Con eso cada agente tiene, desde su primer mensaje real, tres indicadores que
no dependen de un juez ni de una etiqueta humana.
"""
import json
from pathlib import Path
from uuid import uuid4
import unittest

from fastapi.testclient import TestClient

from eval_ma.api import create_app
from eval_ma.contracts import Profile
from eval_ma.evidence import Record
from eval_ma.grounding import score_grounding
from eval_ma.metrics import evaluate_record
from eval_ma.store import Store

ROOT = Path(__file__).resolve().parents[1]
KEYS = {"norte": "n" * 30}


def turno(run_id="t", **agentforge):
    extension = {"channel": "whatsapp", "environment": "production", "abstained": False,
                 "is_grounded": True, "error_code": None, **agentforge}
    return {"schema_version": 1, "run_id": run_id, "trace_complete": True, "agentforge": extension}


def veredictos(fila):
    return {v.metric: (v.state, v.score) for v in score_grounding(fila)}


class FamiliaGrounding(unittest.TestCase):
    def test_una_respuesta_con_respaldo_puntua_uno_sin_abstencion_ni_error(self):
        self.assertEqual(veredictos(turno()), {
            "grounded_response": ("scored", 1.0), "abstention": ("scored", 0.0),
            "technical_error": ("scored", 0.0)})

    def test_una_respuesta_sin_respaldo_puntua_cero(self):
        self.assertEqual(veredictos(turno(is_grounded=False))["grounded_response"], ("scored", 0.0))

    def test_abstenerse_no_cuenta_como_respuesta_sin_respaldo(self):
        resultado = veredictos(turno(abstained=True, is_grounded=None))
        self.assertEqual(resultado["abstention"], ("scored", 1.0))
        self.assertEqual(resultado["grounded_response"][0], "not_applicable")

    def test_un_error_tecnico_se_cuenta_y_la_respuesta_no_se_juzga(self):
        for fila in (turno(error_code="llm_timeout"), {**turno(), "trace_complete": False}):
            resultado = veredictos(fila)
            self.assertEqual(resultado["technical_error"], ("scored", 1.0))
            self.assertEqual(resultado["grounded_response"][0], "not_applicable")

    def test_sin_respaldo_conocido_no_se_inventa_un_cero(self):
        self.assertEqual(veredictos(turno(is_grounded=None))["grounded_response"][0], "not_applicable")

    def test_sin_la_extension_de_agentforge_todo_es_falta_de_evidencia(self):
        estados = {estado for estado, _ in veredictos({"schema_version": 1, "run_id": "x"}).values()}
        self.assertEqual(estados, {"missing_evidence"})

    def test_el_perfil_automatico_la_incluye(self):
        self.assertIn("grounding", Profile().metrics)
        crudo = json.dumps(turno()).encode()
        resultados, _ = evaluate_record(crudo, Profile())
        self.assertIn("grounded_response", {r["metric"] for r in resultados})


class ResumenPorMetricaAgenteYDia(unittest.TestCase):
    def setUp(self):
        path = ROOT / ".runtime" / "tests" / (uuid4().hex + ".sqlite")
        self.store = Store(path)
        self.addCleanup(path.unlink, missing_ok=True)
        self.client = self.enterContext(TestClient(create_app(self.store, KEYS, 1, 100)))
        self.headers = {"Authorization": "Bearer " + KEYS["norte"], "Content-Type": "application/json"}

    def ingerir(self, run_id, agente, **agentforge):
        cuerpo = json.dumps({**turno(run_id, **agentforge), "agent_id": agente}).encode()
        respuesta = self.client.post("/v1/runs", params={"mode": "production"}, content=cuerpo,
                                     headers=self.headers)
        self.assertEqual(respuesta.status_code, 202, respuesta.text)

    def resumen(self, consulta=""):
        respuesta = self.client.get("/v1/summary" + consulta, headers=self.headers)
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        return respuesta.json()

    def poblar(self):
        self.ingerir("a1", "ventas")
        self.ingerir("a2", "ventas", is_grounded=False)
        self.ingerir("a3", "ventas", abstained=True, is_grounded=None)
        self.ingerir("b1", "soporte")
        while self.store.work_one():
            pass

    def test_el_resumen_da_promedio_y_denominador_de_cada_metrica(self):
        self.poblar()
        metricas = self.resumen("?agent=ventas")["metrics"]
        self.assertEqual(metricas["grounded_response"], {"scored": 2, "mean": 0.5})
        self.assertEqual(metricas["abstention"]["scored"], 3)
        self.assertAlmostEqual(metricas["abstention"]["mean"], 1 / 3)

    def test_el_resumen_desglosa_por_agente(self):
        self.poblar()
        agentes = {a["agent_id"]: a for a in self.resumen()["by_agent"]}
        self.assertEqual(set(agentes), {"ventas", "soporte"})
        self.assertEqual(agentes["ventas"]["total"], 3)
        self.assertEqual(agentes["soporte"]["metrics"]["grounded_response"], {"scored": 1, "mean": 1.0})

    def test_el_resumen_trae_la_serie_diaria(self):
        self.poblar()
        dias = self.resumen("?agent=ventas")["daily"]
        self.assertEqual(len(dias), 1)
        self.assertEqual(dias[0]["total"], 3)
        self.assertRegex(dias[0]["day"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(dias[0]["metrics"]["grounded_response"]["mean"], 0.5)

    def test_sin_ejecuciones_las_listas_quedan_vacias(self):
        resumen = self.resumen()
        self.assertEqual((resumen["metrics"], resumen["by_agent"], resumen["daily"]), ({}, [], []))


if __name__ == "__main__":
    unittest.main()
