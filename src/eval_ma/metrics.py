"""Registro compartido por históricos, producción y salidas de regresión."""
import json
from dataclasses import asdict
from .causality import score_causal_path
from .grounding import score_grounding
from .handoffs import score_handoffs
from .contracts import Evidence, Profile
from .evidence import Record, State, Verdict
from .retrieval import score_retrieval
from .trajectory import score_tool_sequence
from .otlp import project


def consumption(row: Evidence) -> dict:
    result = {}
    for origin in ("application", "evaluator"):
        calls = {}
        for item in row.usage:
            if item.kind == "leaf" and item.origin == origin:
                if item.call_id in calls and calls[item.call_id] != item:
                    raise ValueError("Mediciones contradictorias para una misma llamada")
                calls[item.call_id] = item
        totals = {}
        for field in ("input_tokens", "output_tokens", "cached_input_tokens", "reasoning_tokens", "cost_usd"):
            values = [getattr(call, field) for call in calls.values()]
            aggregate_only = not calls and any(i.origin == origin and i.kind == "aggregate" for i in row.usage)
            totals[field] = sum(values) if row.usage_complete and not aggregate_only and all(v is not None for v in values) else None
        totals["known_leaf_calls"] = len(calls)
        totals["estimated"] = any(call.cost_basis == "estimated" for call in calls.values())
        result[origin] = totals
    return result


def observed(name, value):
    if value is None:
        return Verdict(name, "1", State.MISSING, None, "Falta un resultado verificado")
    return Verdict(name, "1", State.SCORED, float(value), "Resultado explícito registrado por la fuente")


def tools_metric(row, prohibited=None, policy=False):
    name = "permitted_tool_calls" if policy else "tool_call_success_rate"
    if policy and prohibited is None:
        return Verdict(name, "1", State.INAPPLICABLE, None, "Sin política de herramientas configurada")
    calls = row.get("tool_calls")
    if row.get("tool_calls_complete") is not True or calls is None:
        return Verdict(name, "1", State.MISSING, None, "Falta el registro completo de llamadas")
    if not calls:
        return Verdict(name, "1", State.INAPPLICABLE, None, "La ejecución no llamó herramientas")
    key, expected = ("name", str) if policy else ("success", bool)
    if any(type(c.get(key)) is not expected for c in calls):
        return Verdict(name, "1", State.MISSING, None, "Falta " + key)
    if policy:
        violations = sum(c["name"] in prohibited for c in calls)
        return Verdict(name, "1", State.SCORED, float(violations == 0), f"{violations} llamadas prohibidas")
    successes = sum(c["success"] for c in calls)
    return Verdict(name, "1", State.SCORED, successes / len(calls), f"{successes}/{len(calls)} éxitos técnicos")


def evaluate_record(raw, profile: Profile, judge_config=None):
    record = Record(raw)
    row = {**project(record.fields()), **profile.references}
    metrics = {
        "retrieval": lambda: score_retrieval(row),
        "causal": lambda: [score_causal_path(row)],
        "task": lambda: [observed("verified_task_completion", row.get("task_verified"))],
        "tools": lambda: [tools_metric(row)],
        "policy": lambda: [tools_metric(row, profile.prohibited_tools, policy=True)],
        "trajectory": lambda: [score_tool_sequence(Record(json.dumps(row).encode()))],
        "handoffs": lambda: score_handoffs(row),
        "grounding": lambda: score_grounding(row),
    }
    results, usage = [], None
    for name in profile.metrics:
        try:
            if name == "judge":
                from .judge import score
                verdict, usage = score(row, judge_config)
                values = [verdict]
            else:
                values = metrics[name]()
            results.extend(asdict(v) for v in values)
        except Exception as exc:
            results.append(asdict(Verdict(name, "1", State.ERROR, None, type(exc).__name__)))
    return results, usage
