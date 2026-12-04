"""Serie diaria por organización y agente: la vista de observabilidad de la consola.

Una fila por (organización, agente, día UTC) con volumen, consumo, latencia y los
veredictos vigentes de cada métrica (la misma regla que el resumen,
`reporting.VERDICTS`). La latencia va en un histograma de cubetas fijas para
que la consola pueda sumar días y agentes y sacar percentiles sin pedir cada
ejecución. Además, por agente: nombre, modelo, versiones vistas y regresiones.
"""
from bisect import bisect_left
from collections import OrderedDict
import json
from threading import Lock

from pydantic import BaseModel

from .agents import _name
from .reporting import VERDICTS

# Límite superior de cada cubeta en ms: cada una es 15 % más ancha que la anterior,
# de 10 ms a ~10 minutos. Lo que pase del último límite cae en una cubeta más.
LATENCY_BOUNDS_MS = [round(10 * 1.15 ** i, 1) for i in range(80)]
RECENT_LIMIT = 100


class MetricDay(BaseModel):
    scored: int = 0
    # Suma de las puntuaciones: la media es sum/scored.
    sum: float = 0.0
    missing_evidence: int = 0
    not_applicable: int = 0
    other: int = 0


class AgentDay(BaseModel):
    tenant: str
    agent_id: str | None
    day: str
    runs: int
    verified: int
    resolved: int
    safety_reviewed: int
    critical: int
    cost_known: int
    cost_usd: float
    tokens_known: int
    input_tokens: int
    output_tokens: int
    cached_input_tokens: int
    judge_calls: int
    judge_input_tokens: int
    judge_output_tokens: int
    # Índice de cubeta (texto, por JSON) → ejecuciones con esa duración.
    latency: dict[str, int]
    metrics: dict[str, MetricDay]


class VersionSeen(BaseModel):
    version: str | None
    first_seen: str
    last_seen: str
    runs: int


class RegressionSeen(BaseModel):
    id: int
    tag: str
    status: str
    verdict: str | None
    config_hash: str | None
    updated: str


class ObservedAgent(BaseModel):
    tenant: str
    agent_id: str | None
    agent_name: str | None
    # Modelo que declaró su ejecución más reciente.
    model: str | None
    versions: list[VersionSeen]
    regressions: list[RegressionSeen]


class RecentRun(BaseModel):
    id: int
    tenant: str
    agent_id: str | None
    recorded_at: str
    application_version: str | None
    duration_ms: float | None
    cost_usd: float | None
    input_tokens: int | None
    output_tokens: int | None
    task_verified: bool | None
    critical_incident: bool | None
    # Puntuación vigente de cada métrica que puntuó.
    scores: dict[str, float]


class Observability(BaseModel):
    latency_bounds_ms: list[float]
    agents: list[ObservedAgent]
    days: list[AgentDay]
    recent: list[RecentRun]


def bucket(duration_ms: float) -> int:
    return bisect_left(LATENCY_BOUNDS_MS, duration_ms)


# La evidencia es inmutable y se identifica por su huella: nombre y modelo se leen una vez.
_IDENTITY, _IDENTITY_LOCK, _IDENTITY_MAX = OrderedDict(), Lock(), 20_000


def _identity(digest, raw, agent_id):
    key = (digest, agent_id)
    with _IDENTITY_LOCK:
        if key in _IDENTITY:
            _IDENTITY.move_to_end(key)
            return _IDENTITY[key]
    data = raw()
    model = None
    try:
        value = json.loads(data).get("model")
        model = value.strip()[:120] if isinstance(value, str) and value.strip() else None
    except (ValueError, AttributeError, TypeError, RecursionError):
        pass
    found = (_name(data, agent_id), model)
    with _IDENTITY_LOCK:
        _IDENTITY[key] = found
        while len(_IDENTITY) > _IDENTITY_MAX:
            _IDENTITY.popitem(last=False)
    return found


def _app(field):
    return "json_extract(r.consumption,'$.application." + field + "')"


def collect(db, where, args, agents_where, agents_args, tenant):
    """`where` acota el período; `agents_where`, sin fecha de inicio, da versiones y nombres."""
    base = " FROM runs r WHERE " + where
    days = {}
    for row in db.execute("""SELECT r.tenant, r.agent_id, substr(r.recorded_at,1,10) day, count(*) runs,
        count(r.task_verified) verified, count(*) FILTER (WHERE r.task_verified=1) resolved,
        count(r.critical_incident) safety_reviewed, count(*) FILTER (WHERE r.critical_incident=1) critical,
        count(r.cost) cost_known, coalesce(sum(r.cost),0) cost_usd,
        count(""" + _app("input_tokens") + ") tokens_known, coalesce(sum(" + _app("input_tokens") + """),0) input_tokens,
        coalesce(sum(""" + _app("output_tokens") + "),0) output_tokens, coalesce(sum(" + _app("cached_input_tokens")
                          + "),0) cached_input_tokens" + base + " GROUP BY 1,2,3", args):
        item = dict(row)
        item.update(judge_calls=0, judge_input_tokens=0, judge_output_tokens=0, latency={}, metrics={})
        days[(row["tenant"], row["agent_id"], row["day"])] = item
    if days:
        for row in db.execute("SELECT r.tenant, r.agent_id, substr(r.recorded_at,1,10), r.duration_ms" + base
                              + " AND r.duration_ms IS NOT NULL", args):
            item = days.get(tuple(row[:3]))
            if item is not None:
                key = str(bucket(row[3]))
                item["latency"][key] = item["latency"].get(key, 0) + 1
        for tenant_id, agent, day, metric, state, n, total in db.execute(
                """SELECT r.tenant, r.agent_id, substr(r.recorded_at,1,10), json_extract(v.value,'$.metric'),
                json_extract(v.value,'$.state'), count(*), sum(json_extract(v.value,'$.score'))"""
                + VERDICTS + where + " GROUP BY 1,2,3,4,5", args):
            item = days.get((tenant_id, agent, day))
            if item is None or not isinstance(metric, str):
                continue
            stats = item["metrics"].setdefault(metric, {"scored": 0, "sum": 0.0, "missing_evidence": 0,
                                                       "not_applicable": 0, "other": 0})
            if state == "scored":
                stats["scored"] += n
                stats["sum"] += total or 0.0
            elif state in ("missing_evidence", "not_applicable"):
                stats[state] += n
            else:
                stats["other"] += n
        # Cada llamada al juez cuenta, también las de trabajos que otro posterior dejó sin vigencia.
        for row in db.execute("""SELECT r.tenant, r.agent_id, substr(r.recorded_at,1,10), count(*),
            coalesce(sum(json_extract(j.evaluator_usage,'$.prompt_tokens')),0),
            coalesce(sum(json_extract(j.evaluator_usage,'$.completion_tokens')),0)
            FROM runs r JOIN jobs j ON j.run=r.id AND j.status='done' WHERE """ + where
                              + " AND json_extract(j.config,'$.judge') IS NOT NULL GROUP BY 1,2,3", args):
            item = days.get(tuple(row[:3]))
            if item is not None:
                item.update(judge_calls=row[3], judge_input_tokens=row[4], judge_output_tokens=row[5])

    agents = {}
    for row in db.execute("""SELECT r.tenant, r.agent_id, r.application_version, min(r.recorded_at), max(r.recorded_at),
        count(*), max(r.id) FROM runs r WHERE """ + agents_where + " GROUP BY 1,2,3 ORDER BY 4", agents_args):
        agent = agents.setdefault((row[0], row[1]), {"tenant": row[0], "agent_id": row[1], "versions": [],
                                                     "regressions": [], "last_id": 0})
        agent["versions"].append({"version": row[2], "first_seen": row[3], "last_seen": row[4], "runs": row[5]})
        agent["last_id"] = max(agent["last_id"], row[6])
    for agent in agents.values():
        last = agent.pop("last_id")
        digest = db.execute("SELECT sha256 FROM runs WHERE id=?", (last,)).fetchone()[0]
        agent["agent_name"], agent["model"] = _identity(
            digest, lambda: db.execute("SELECT raw FROM runs WHERE id=?", (last,)).fetchone()[0], agent["agent_id"])
    scope, scope_args = ("tenant=?", (tenant,)) if tenant is not None else ("1=1", ())
    for row in db.execute("SELECT id, tenant, target_id, tag, status, config_hash, updated, json_extract(outcome,'$.verdict')"
                          " FROM regressions WHERE " + scope + " ORDER BY id", scope_args):
        agent = agents.get((row[1], row[2]))
        if agent is not None:
            agent["regressions"].append({"id": row[0], "tag": row[3], "status": row[4], "config_hash": row[5],
                                         "updated": row[6], "verdict": row[7]})

    recent = [dict(r) for r in db.execute("""SELECT r.id, r.tenant, r.agent_id, r.recorded_at, r.application_version,
        r.duration_ms, r.cost cost_usd, """ + _app("input_tokens") + " input_tokens, " + _app("output_tokens")
                                          + """ output_tokens, r.task_verified, r.critical_incident"""
                                          + base + " ORDER BY r.id DESC LIMIT ?", [*args, RECENT_LIMIT])]
    if recent:
        scores = {item["id"]: item.setdefault("scores", {}) for item in recent}
        marks = ",".join("?" * len(scores))
        for rid, metric, score in db.execute("SELECT r.id, json_extract(v.value,'$.metric'), json_extract(v.value,'$.score')"
                                             + VERDICTS + "r.id IN (" + marks + ") AND json_extract(v.value,'$.state')='scored'",
                                             list(scores)):
            if isinstance(metric, str) and score is not None:
                scores[rid][metric] = score
    for item in recent:
        for key in ("task_verified", "critical_incident"):
            item[key] = None if item[key] is None else bool(item[key])

    return {"latency_bounds_ms": LATENCY_BOUNDS_MS,
            "agents": sorted(agents.values(), key=lambda a: (a["tenant"], a["agent_id"] or "")),
            "days": sorted(days.values(), key=lambda d: (d["day"], d["tenant"], d["agent_id"] or "")),
            "recent": recent}
