"""Calidad por organización y agente: la vista «todos los clientes» de la consola.

Una fila por (organización, agente) con sus comprobaciones agregadas. Vive
aparte de `reporting` y de `contracts` para poder publicarse sin tocar las
métricas: sólo lee `runs` y el resultado de la evaluación más reciente.
"""
from collections import OrderedDict
from math import ceil
import json
from threading import Lock

from pydantic import BaseModel

from .otlp import project

LATEST = "LEFT JOIN jobs j ON j.id=(SELECT MAX(id) FROM jobs WHERE run=r.id)"
NAME_KEYS = ("agentforge.agent_name", "agent_name", "name")


class MetricStats(BaseModel):
    scored: int = 0
    # Media de las puntuaciones; None si ninguna ejecución puntuó la métrica.
    mean: float | None = None
    missing_evidence: int = 0
    not_applicable: int = 0
    other: int = 0


class AgentQuality(BaseModel):
    tenant: str
    agent_id: str | None
    # Nombre con el que el agente firmó su ejecución más reciente; None si la evidencia no lo trae.
    agent_name: str | None
    total: int
    evaluated: int
    last_recorded_at: str
    latency_count: int
    p50_ms: float | None
    p95_ms: float | None
    cost_known: int
    cost_usd: float | None
    metrics: dict[str, MetricStats]


class AgentsPage(BaseModel):
    items: list[AgentQuality]


def _percentile(ordered, fraction):
    return ordered[ceil(fraction*len(ordered))-1] if ordered else None


# La evidencia es inmutable y se identifica por su huella: su nombre se lee una
# vez. Sin esto, cada consulta volvería a deserializar la última evidencia
# (hasta 2 MB) de cada agente.
_NAMES, _NAMES_LOCK, _NAMES_MAX = OrderedDict(), Lock(), 20_000


def _cached_name(digest, raw, agent_id):
    key = (digest, agent_id)
    with _NAMES_LOCK:
        if key in _NAMES:
            _NAMES.move_to_end(key)
            return _NAMES[key]
    name = _name(raw(), agent_id)
    with _NAMES_LOCK:
        _NAMES[key] = name
        while len(_NAMES) > _NAMES_MAX:
            _NAMES.popitem(last=False)
    return name


def _name(raw, agent_id):
    """El nombre que el agente de entrada declaró en sus spans. Nunca lanza."""
    try:
        # `project` normaliza una evidencia OTLP a la misma forma que la nativa.
        spans = project(json.loads(raw)).get("spans") or []
    except (ValueError, AttributeError, TypeError, KeyError, RecursionError):
        return None
    # Primero el span del propio agente; si no se identifica, el primero con nombre.
    for own in (True, False):
        for span in spans:
            if not isinstance(span, dict) or (own and span.get("agent_id") != agent_id):
                continue
            attributes = span.get("attributes")
            if not isinstance(attributes, dict):
                continue
            for key in NAME_KEYS:
                value = attributes.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()[:200]
    return None


def quality(db, where, args):
    base = " FROM runs r "+LATEST+" WHERE "+where
    groups = {}
    for row in db.execute("""SELECT r.tenant, r.agent_id, count(*) total, max(r.recorded_at) last_recorded_at,
        max(r.id) last_id, count(r.cost) cost_known, sum(r.cost) cost_usd,
        count(*) FILTER (WHERE j.status='done' AND EXISTS(SELECT 1 FROM json_each(j.results)
        WHERE json_extract(value,'$.state')='scored')) evaluated"""+base+" GROUP BY r.tenant, r.agent_id", args):
        item = dict(row)
        item.update(durations=[], metrics={}, agent_name=None)
        groups[(row["tenant"], row["agent_id"])] = item
    if not groups:
        return {"items": []}
    for row in db.execute("SELECT r.tenant, r.agent_id, r.duration_ms"+base+
                          " AND r.duration_ms IS NOT NULL ORDER BY r.duration_ms", args):
        if (row["tenant"], row["agent_id"]) in groups:
            groups[(row["tenant"], row["agent_id"])]["durations"].append(row["duration_ms"])
    for row in db.execute("""SELECT r.tenant, r.agent_id, json_extract(v.value,'$.metric') metric,
        json_extract(v.value,'$.state') state, count(*) n, sum(json_extract(v.value,'$.score')) total
        FROM runs r """+LATEST+" JOIN json_each(j.results) v WHERE "+where+" GROUP BY 1,2,3,4", args):
        if not isinstance(row["metric"], str) or (row["tenant"], row["agent_id"]) not in groups:
            continue
        stats = groups[(row["tenant"], row["agent_id"])]["metrics"].setdefault(
            row["metric"], {"scored": 0, "mean": None, "missing_evidence": 0, "not_applicable": 0, "other": 0})
        if row["state"] == "scored":
            stats["scored"] = row["n"]
            stats["mean"] = row["total"]/row["n"] if row["total"] is not None else None
        elif row["state"] in ("missing_evidence", "not_applicable"):
            stats[row["state"]] = row["n"]
        else:
            stats["other"] += row["n"]
    for item in groups.values():
        last = item["last_id"]
        digest = db.execute("SELECT sha256 FROM runs WHERE id=?", (last,)).fetchone()["sha256"]
        item["agent_name"] = _cached_name(
            digest, lambda: db.execute("SELECT raw FROM runs WHERE id=?", (last,)).fetchone()["raw"], item["agent_id"])
    items = []
    for item in groups.values():
        durations = item.pop("durations")
        item.pop("last_id")
        item.update(latency_count=len(durations), p50_ms=_percentile(durations, 0.50), p95_ms=_percentile(durations, 0.95))
        items.append(item)
    items.sort(key=lambda i: (i["tenant"], -i["total"], i["agent_id"] or ""))
    return {"items": items}
