"""Prueba de compatibilidad con el SDK real cuando se instala el extra."""
from importlib.util import find_spec
import json
import unittest

from eval_ma.evidence import Record, State
from eval_ma.trajectory import score_tool_sequence


@unittest.skipUnless(find_spec("agentevals"), "Requiere el extra trayectorias")
class AgentEvalsIntegrationTests(unittest.TestCase):
    def test_tool_arguments_change_result(self):
        from agentevals.trajectory.match import create_trajectory_match_evaluator

        native = create_trajectory_match_evaluator(trajectory_match_mode="strict", tool_args_match_mode="exact")
        def message(city):
            return [{"role": "assistant", "content": "", "tool_calls": [
                {"type": "function", "id": "c1", "function": {
                    "name": "lookup", "arguments": json.dumps({"city": city})}}]}]

        row = {"run_id": "a", "schema_version": 1, "trajectory_order": "linear",
               "messages": message("Bogotá"), "reference_messages": message("Bogotá")}
        for city, expected in [("Bogotá", 1), ("Cali", 0)]:
            row["messages"] = message(city)
            verdict = score_tool_sequence(Record(json.dumps(row).encode()))
            self.assertEqual(verdict.state, State.SCORED)
            self.assertEqual(verdict.score, expected)
            self.assertEqual(native(outputs=row["messages"], reference_outputs=row["reference_messages"])["score"],
                             bool(expected))
