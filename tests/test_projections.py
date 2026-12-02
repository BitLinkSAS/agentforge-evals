from hashlib import sha256
from io import BytesIO, StringIO
import json
import unittest

from eval_ma.cli import evaluate


class ProjectionTests(unittest.TestCase):
    def run_record(self, row, platform=None, tools=False):
        raw = (json.dumps({"schema_version": 1, "run_id": "r", **row}) + "\r\n").encode()
        output = StringIO()
        code = evaluate(BytesIO(raw), output, trajectory=tools, annotation_platform=platform)
        results = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertTrue(all(r["record_sha256"] == sha256(raw).hexdigest() for r in results))
        return code, results

    def test_real_zero_and_unscored_annotations(self):
        target = {"opik_span_id": "01900000-0000-7000-8000-000000000001",
                  "opik_project": "ensayo", "phoenix_span_id": "1200000000000001"}
        row = {"retrieved_context_ids": [], "reference_context_ids": ["x"],
               "annotation_targets": {"id_based_context_precision": target, "id_based_context_recall": target}}
        code, (p, r) = self.run_record(row, "opik")
        self.assertEqual(code, 0)
        self.assertEqual(p["annotation"], {"status": "no_numeric_score"})
        self.assertEqual(r["annotation"]["body"]["scores"][0]["value"], 0)
        code, (p, r) = self.run_record(row, "phoenix")
        annotation = p["annotation"]["body"]["data"][0]
        self.assertEqual(annotation["result"]["label"], "not_applicable")
        self.assertNotIn("score", annotation["result"])
        self.assertEqual(annotation["identifier"], p["record_sha256"])
        self.assertEqual(r["annotation"]["body"]["data"][0]["result"]["score"], 0)

    def test_target_error_is_independent_of_quality(self):
        row = {"retrieved_context_ids": ["x"], "reference_context_ids": ["x"],
               "annotation_targets": {"id_based_context_precision": {"phoenix_span_id": "z"}}}
        code, (p, r) = self.run_record(row, "phoenix")
        self.assertEqual((code, p["state"], p["score"], p["annotation"]["status"]), (1, "scored", 1, "invalid_target"))
        self.assertEqual(r["annotation"]["status"], "missing_target")

    def test_openinference_absent_id_or_gap(self):
        attributes = {"openinference.span.kind": "RETRIEVER", "retrieval.documents.1.document.id": "b"}
        row = {"openinference_attributes": attributes, "retrieval_capture_complete": True,
               "reference_context_ids": ["a"]}
        for key, value in [(None, None), ("retrieval.documents.0.document.content", "texto"),
                           ("retrieval.documents.0.document.id", "a")]:
            if key:
                attributes[key] = value
            _, (p, r) = self.run_record(row)
            if key and key.endswith(".id"):
                self.assertEqual((p["score"], r["score"]), (0.5, 1))
            else:
                self.assertEqual((p["state"], r["score"]), ("missing_evidence", None))
        row["retrieval_capture_complete"] = False
        self.assertEqual(self.run_record(row)[1][0]["state"], "missing_evidence")

    def test_archived_tools_preserve_multiplicity_and_allow_parallel_calls(self):
        def step(*arguments):
            return {"role": "assistant", "tool_calls": [
                {"function": {"name": "consulta", "arguments": a}} for a in arguments]}

        a, b = '{"x":1}', '{"x":2}'
        row = {"trajectory_order": "linear", "reference_messages": [step(a, a, b)]}
        for actual, expected in [([step(b, a, a)], 1), ([step(b, a, b)], 0), ([step(a), step(a, b)], 0)]:
            row["messages"] = actual
            self.assertEqual(self.run_record(row, tools=True)[1][-1]["score"], expected)
        for bad, state in [({"name": "consulta"}, "missing_evidence"),
                           ({"name": "consulta", "arguments": '{"x":0,"x":1}'}, "evaluation_error")]:
            row["messages"] = [{"role": "assistant", "tool_calls": [{"function": bad}]}]
            self.assertEqual(self.run_record(row, tools=True)[1][-1]["state"], state)
