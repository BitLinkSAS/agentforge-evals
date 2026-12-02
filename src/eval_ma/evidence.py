"""Identidad del registro original y contrato de salida independiente del proveedor."""
from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
import json
import math


class State(StrEnum):
    SCORED = "scored"
    MISSING = "missing_evidence"
    INAPPLICABLE = "not_applicable"
    ABSTAINED = "abstained"
    ERROR = "evaluation_error"


@dataclass(frozen=True, slots=True)
class Verdict:
    metric: str
    version: str
    state: State
    score: float | None
    reason: str

    def __post_init__(self) -> None:
        if self.state == State.SCORED:
            if self.score is None or not math.isfinite(self.score) or not 0 <= self.score <= 1:
                raise ValueError("Esta familia de métricas requiere un número finito entre 0 y 1")
        elif self.score is not None:
            raise ValueError("Un estado sin puntuación debe llevar score=null")


def _unique_fields(pairs: list) -> dict:
    result = {}
    for field, value in pairs:
        if field in result:
            raise ValueError("Clave JSON duplicada")
        result[field] = value
    return result


def _reject_constant(token: str) -> None:
    raise ValueError(f"Constante JSON no válida: {token}")


def parse_json(text: str):
    return json.loads(text, object_pairs_hook=_unique_fields, parse_constant=_reject_constant)


@dataclass(frozen=True, slots=True)
class Record:
    # Los bytes originales son inmutables. Cada evaluador recibe una proyección nueva.
    raw: bytes

    @property
    def digest(self) -> str:
        return sha256(self.raw).hexdigest()

    def fields(self) -> dict:
        row = parse_json(self.raw.decode("utf-8"))
        if not isinstance(row, dict) or type(row.get("schema_version")) is not int or row["schema_version"] != 1:
            raise ValueError("Se requiere un objeto de evidencia con schema_version=1")
        if not isinstance(row.get("run_id"), str) or not row["run_id"].strip():
            raise ValueError("Falta run_id")
        return row
