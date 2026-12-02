"""Adaptación de las métricas por ID de Ragas v0.4.1. Véase NOTICE."""
import re

from .evidence import State, Verdict

VERSION = "ragas-0.4.1+evalma.1"
DOCUMENT_ATTRIBUTE = re.compile(r"retrieval\.documents\.(0|[1-9][0-9]*)\.(.+)")


def _archived_document_ids(attrs: dict) -> list | None:
    """Recupera el orden original de un span OpenInference con atributos planos."""
    documents = {}
    for key, value in attrs.items():
        if not key.startswith("retrieval.documents."):
            continue
        match = DOCUMENT_ATTRIBUTE.fullmatch(key)
        if not match:
            raise ValueError("Clave de documento mal formada")
        position, attribute = match.groups()
        document = documents.setdefault(int(position), {})
        document[attribute] = value
    positions = sorted(documents)
    if not positions or positions != list(range(len(positions))):
        return None
    ids = [documents[position].get("document.id") for position in positions]
    return None if None in ids else ids


def _ids(values: object) -> set[str]:
    if not isinstance(values, list) or any(type(item) not in (int, str) for item in values):
        raise ValueError("Los IDs deben ser una lista de enteros o cadenas")
    return {str(item) for item in values}


def score_retrieval(row: dict) -> tuple[Verdict, Verdict]:
    names = ("id_based_context_precision", "id_based_context_recall")

    def unavailable(state: State, reason: str) -> tuple[Verdict, Verdict]:
        return (Verdict(names[0], VERSION, state, None, reason),
                Verdict(names[1], VERSION, state, None, reason))

    if row.get("retrieval_applicable") is False:
        return unavailable(State.INAPPLICABLE, "La tarea está etiquetada sin recuperación")
    if row.get("retrieval_capture_complete") is False:
        return unavailable(State.MISSING, "La captura de recuperación está incompleta")
    if "openinference_attributes" in row:
        attrs = row["openinference_attributes"]
        if not isinstance(attrs, dict) or "retrieved_context_ids" in row:
            return unavailable(State.ERROR, "Se requiere una única representación del recuperador")
        if attrs.get("openinference.span.kind") != "RETRIEVER" or row.get("retrieval_capture_complete") is not True:
            return unavailable(State.MISSING, "Se requiere un span RETRIEVER con captura completa")
        try:
            row = {**row, "retrieved_context_ids": _archived_document_ids(attrs)}
        except ValueError:
            return unavailable(State.ERROR, "Posición de documento inválida")
    fields = ("retrieved_context_ids", "reference_context_ids")
    missing = [key for key in fields if row.get(key) is None]
    if missing:
        return unavailable(State.MISSING, ", ".join(missing))
    try:
        retrieved, reference = (_ids(row[key]) for key in fields)
    except ValueError as exc:
        return unavailable(State.ERROR, str(exc))
    hits = len(retrieved & reference)

    def ratio(name: str, total: int, basis: str) -> Verdict:
        if total == 0:
            return Verdict(name, VERSION, State.INAPPLICABLE, None, f"Denominador vacío: {basis}")
        return Verdict(name, VERSION, State.SCORED, hits / total, f"{hits}/{total} {basis}")

    return ratio(names[0], len(retrieved), "recuperados únicos"), ratio(names[1], len(reference), "relevantes únicos")
