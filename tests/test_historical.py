from hashlib import sha256
from io import BytesIO, StringIO
import json
import unittest

from eval_ma.causality import score_causal_path
from eval_ma.cli import evaluate
from eval_ma.evidence import Record, State, Verdict
from eval_ma.retrieval import score_retrieval
from eval_ma.trajectory import score_tool_sequence


class HistoricalTests(unittest.TestCase):
    def test_ragas_id_semantics(self):
        p, r = score_retrieval({"retrieved_context_ids": [1, "1", 2], "reference_context_ids": ["1", "3", 4]})
        self.assertEqual((p.score, r.score), (0.5, 1 / 3))

    def test_missing_empty_and_zero_are_distinct(self):
        self.assertEqual(score_retrieval({})[0].state, State.MISSING)
        p, r = score_retrieval({"retrieved_context_ids": [], "reference_context_ids": [1]})
        self.assertEqual((p.state, p.score, r.score), (State.INAPPLICABLE, None, 0))
        p, r = score_retrieval({"retrieved_context_ids": [1], "reference_context_ids": []})
        self.assertEqual((p.score, r.state), (0, State.INAPPLICABLE))

    def test_inapplicable_and_malformed(self):
        self.assertEqual(score_retrieval({"retrieval_applicable": False})[1].state, State.INAPPLICABLE)
        result = score_retrieval({"retrieved_context_ids": [True], "reference_context_ids": []})
        self.assertEqual(result[0].state, State.ERROR)

    def test_immutable_source_and_continuation(self):
        raw = b'{"run_id":"a", "schema_version":1}\r\n'
        out = StringIO()
        self.assertEqual(evaluate(BytesIO(b'invalid\n' + raw), out), 1)
        invalid, prec, recall = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(invalid["stage"], "input")
        self.assertEqual(prec["record_sha256"], sha256(raw).hexdigest())
        self.assertEqual(recall["source_line"], 2)

    def test_invalid_json_constants_and_ambiguous_keys(self):
        for raw in (b'{"run_id":"a","run_id":"b","schema_version":1}', b'{"x":NaN}', b'{"schema_version":true,"run_id":"a"}'):
            with self.assertRaises(ValueError):
                Record(raw).fields()

    def test_state_cannot_hide_evaluation_failure(self):
        with self.assertRaises(ValueError):
            Verdict("m", "1", State.SCORED, float("nan"), "")
        with self.assertRaises(ValueError):
            Verdict("m", "1", State.ABSTAINED, 0, "")

    def test_optional_matcher_does_not_require_sdk_on_missing_or_parallel(self):
        row = {"run_id": "x", "schema_version": 1}
        def score():
            return score_tool_sequence(Record(json.dumps(row).encode()))
        self.assertEqual(score().state, State.MISSING)
        row.update(messages=[{}], reference_messages=[{}], trajectory_order="partial")
        self.assertEqual(score().state, State.INAPPLICABLE)

    def test_causal_fork_join_alternative_and_transitive_edge(self):
        row = {"causal_graph_complete": True,
               "events": [{"id": "join", "after": ["b", "a"]}, {"id": "b", "after": []},
                          {"id": "a", "after": []}, {"id": "end", "after": ["join"]}],
               "valid_paths": [{"required": ["fast"], "before": []},
                               {"required": ["a", "b", "end"], "before": [["b", "end"], ["a", "end"]]}]}
        self.assertEqual(score_causal_path(row).score, 1)
        row["events"][0]["after"] = ["a"]
        self.assertEqual(score_causal_path(row).score, 0)
        row["events"][0]["after"] = ["absent"]
        self.assertEqual(score_causal_path(row).state, State.MISSING)

    def test_invalid_cycle_is_not_task_failure(self):
        row = {"causal_graph_complete": True, "events": [{"id": "a", "after": ["a"]}],
               "valid_paths": [{"required": ["a"], "before": []}]}
        self.assertEqual(score_causal_path(row).state, State.ERROR)
        row["events"][0]["after"] = []
        row["valid_paths"].append({"required": ["a"], "before": [["a", "a"]]})
        self.assertEqual(score_causal_path(row).state, State.ERROR)
