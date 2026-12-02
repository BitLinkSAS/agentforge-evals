"""Métrica multiagente: ¿el equipo pasó el caso por los agentes correctos?

La ruta se lee de los spans de agente (un span por salto, en orden de inicio)
y se compara con la ruta esperada del caso y con los traspasos que el equipo
declara en handoffs.yaml.
"""
import json
import unittest

from eval_ma.contracts import Profile
from eval_ma.metrics import evaluate_record

IDS = {"r": "recepcion", "s": "soporte", "f": "facturacion"}
REFERENCES = {"expected_path": ["recepcion", "facturacion"],
              "handoff_edges": [["recepcion", "soporte"], ["recepcion", "facturacion"], ["soporte", "facturacion"]],
              "agent_slugs": IDS, "max_handoffs": 2}


def evidence(*hops, complete=True, turns=None):
    turns = turns or [0] * len(hops)
    spans = [{"span_id": f"s{i}", "trace_id": "t", "agent_id": agent, "kind": "agent", "status": "ok",
              "attributes": {"agentforge.hop": i, "agentforge.turn": turn}}
             for i, (agent, turn) in enumerate(zip(hops, turns))]
    spans.append({"span_id": "tool", "trace_id": "t", "agent_id": hops[0] if hops else None, "kind": "tool"})
    return json.dumps({"schema_version": 1, "run_id": "r1", "trace_id": "t", "spans": spans,
                       "trace_complete": complete}).encode()


def verdicts(raw, references=REFERENCES):
    results, _ = evaluate_record(raw, Profile(metrics=("handoffs",), references=references))
    return {r["metric"]: r for r in results}


class RutaDelEquipo(unittest.TestCase):
    def test_la_ruta_esperada_puntua_uno_en_ruta_y_en_traspasos(self):
        result = verdicts(evidence("r", "f"))
        self.assertEqual(result["handoff_path_match"]["score"], 1.0)
        self.assertEqual(result["handoff_edges_valid"]["score"], 1.0)

    def test_pasar_por_el_agente_equivocado_falla_la_ruta_aunque_el_traspaso_sea_legal(self):
        result = verdicts(evidence("r", "s"))
        self.assertEqual(result["handoff_path_match"]["score"], 0.0)
        self.assertIn("recepcion → soporte", result["handoff_path_match"]["reason"])
        self.assertEqual(result["handoff_edges_valid"]["score"], 1.0)

    def test_un_traspaso_no_declarado_en_el_equipo_se_marca(self):
        result = verdicts(evidence("r", "f", "s"))
        self.assertEqual(result["handoff_edges_valid"]["score"], 0.0)
        self.assertIn("facturacion → soporte", result["handoff_edges_valid"]["reason"])

    def test_superar_el_maximo_de_traspasos_del_equipo_invalida_la_ruta(self):
        result = verdicts(evidence("r", "s", "f", "f"), {**REFERENCES, "handoff_edges": REFERENCES["handoff_edges"] + [["facturacion", "facturacion"]]})
        self.assertEqual(result["handoff_edges_valid"]["score"], 0.0)
        self.assertIn("máximo", result["handoff_edges_valid"]["reason"])

    def test_volver_a_entrar_por_el_supervisor_en_un_turno_nuevo_no_es_un_traspaso(self):
        """Cada turno de usuario entra por el supervisor (ChannelRouter). La vuelta
        soporte → recepción entre turnos no la decidió ningún agente: no se juzga."""
        references = {**REFERENCES, "expected_path": ["recepcion", "soporte", "recepcion", "facturacion"]}
        result = verdicts(evidence("r", "s", "r", "f", turns=[0, 0, 1, 1]), references)
        self.assertEqual(result["handoff_path_match"]["score"], 1.0)
        self.assertEqual(result["handoff_edges_valid"]["score"], 1.0, result["handoff_edges_valid"]["reason"])
        self.assertIn("2 traspasos", result["handoff_edges_valid"]["reason"])

    def test_dentro_del_mismo_turno_la_vuelta_al_supervisor_si_es_un_traspaso(self):
        result = verdicts(evidence("r", "s", "r", turns=[0, 0, 0]))
        self.assertEqual(result["handoff_edges_valid"]["score"], 0.0)
        self.assertIn("soporte → recepcion", result["handoff_edges_valid"]["reason"])

    def test_sin_traza_completa_no_se_puntua(self):
        result = verdicts(evidence("r", "f", complete=False))
        self.assertEqual(result["handoff_path_match"]["state"], "missing_evidence")
        self.assertIsNone(result["handoff_path_match"]["score"])

    def test_un_agente_desconocido_en_la_traza_es_evidencia_insuficiente_no_un_cero(self):
        result = verdicts(evidence("r", "x"))
        self.assertEqual(result["handoff_path_match"]["state"], "missing_evidence")

    def test_sin_referencias_del_equipo_la_metrica_no_aplica(self):
        result = verdicts(evidence("r", "f"), {})
        self.assertEqual(result["handoff_path_match"]["state"], "not_applicable")


if __name__ == "__main__":
    unittest.main()
