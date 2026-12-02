"""Puntúa un JSONL existente y emite veredictos JSONL en stdout."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
from typing import BinaryIO, TextIO

from .annotations import preview
from .causality import score_causal_path
from .evidence import Record, State
from .retrieval import score_retrieval
from .trajectory import score_tool_sequence


def evaluate(stream: BinaryIO, output: TextIO, trajectory: bool = False, causal: bool = False,
             annotation_platform: str | None = None) -> int:
    failed = False
    for line, raw in enumerate(stream, start=1):
        record = Record(raw)
        identity = {"source_line": line, "record_sha256": record.digest, "mode": "historical"}
        try:
            row = record.fields()
        except (ValueError, RecursionError) as exc:
            print(json.dumps({**identity, "state": State.ERROR, "score": None,
                              "reason": str(exc), "stage": "input"}, ensure_ascii=True), file=output)
            failed = True
            continue
        identity["run_id"] = row["run_id"]
        verdicts = list(score_retrieval(row))
        if causal:
            verdicts.append(score_causal_path(row))
        if trajectory:
            verdicts.append(score_tool_sequence(record))
        for verdict in verdicts:
            item = {**identity, **asdict(verdict)}
            if annotation_platform:
                try:
                    item["annotation"] = preview(annotation_platform, row, identity["record_sha256"], verdict)
                except ValueError:
                    item["annotation"] = {"status": "invalid_target"}
                    failed = True
            print(json.dumps(item, allow_nan=False), file=output)
            failed |= verdict.state == State.ERROR
    return int(failed)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jsonl", type=Path)
    parser.add_argument("--trajectory", action="store_true", help="Incluye la comparación lineal de AgentEvals")
    parser.add_argument("--causal", action="store_true", help="Comprueba las precedencias de una trayectoria distribuida")
    parser.add_argument("--preview", choices=("opik", "phoenix"), help="Prepara anotaciones locales de span")
    options = parser.parse_args()
    with options.jsonl.open("rb") as stream:
        return evaluate(stream, sys.stdout, options.trajectory, options.causal, options.preview)


if __name__ == "__main__":
    raise SystemExit(main())
