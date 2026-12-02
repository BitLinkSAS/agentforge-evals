"""Prepara una anotación local de span para los contratos de Opik y Phoenix."""
import re
from uuid import UUID

from .evidence import State, Verdict


def preview(platform: str, row: dict, digest: str, verdict: Verdict) -> dict:
    """Devuelve el cuerpo JSON o la causa explícita por la que no se puede formar."""
    targets = row.get("annotation_targets", {})
    if not isinstance(targets, dict):
        raise ValueError("annotation_targets debe ser un objeto")
    target = targets.get(verdict.metric)
    if target is None:
        return {"status": "missing_target"}
    if not isinstance(target, dict):
        raise ValueError("Se requiere un objeto de destino para la métrica")
    name = f"{verdict.metric}@{verdict.version}"
    if platform == "opik":
        if verdict.state != State.SCORED:
            return {"status": "no_numeric_score"}
        span = target.get("opik_span_id")
        project = target.get("opik_project")
        if span is None or project is None:
            return {"status": "missing_target"}
        if not isinstance(span, str) or not isinstance(project, str) or not project.strip():
            raise ValueError("El destino de Opik requiere UUID y proyecto")
        score = {"id": str(UUID(span)), "project_name": project, "name": name,
                 "value": verdict.score, "source": "sdk",
                 "reason": f"{verdict.reason} [sha256={digest}]"}
        return {"status": "ready", "body": {"scores": [score]}}
    if platform != "phoenix":
        raise ValueError("Plataforma desconocida")
    span = target.get("phoenix_span_id")
    if span is None:
        return {"status": "missing_target"}
    if not isinstance(span, str) or not re.fullmatch(r"[0-9a-fA-F]{16}", span) or int(span, 16) == 0:
        raise ValueError("Phoenix requiere un span_id OpenTelemetry válido")
    result = {"label": verdict.state.value, "explanation": verdict.reason}
    if verdict.state == State.SCORED:
        result["score"] = verdict.score
    annotation = {"span_id": span.lower(), "name": name, "annotator_kind": "CODE",
                  "result": result, "identifier": digest,
                  "metadata": {"run_id": row["run_id"], "record_sha256": digest}}
    return {"status": "ready", "body": {"data": [annotation]}}
