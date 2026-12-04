"""Consultas por organización con proyecciones pequeñas para tableros."""
from math import ceil
import json
from .contracts import RunItem

COLUMNS = ",".join("r."+k for k in RunItem.model_fields)

# Veredicto vigente de cada (respuesta, métrica): el del último trabajo TERMINADO que calculó esa métrica.
# Antes valía sólo el último trabajo de la respuesta: pedir el juez (un perfil de una sola métrica)
# borraba de los tableros las métricas automáticas de esa respuesta, y un trabajo en cola las ocultaba.
_NEWER = """NOT EXISTS(SELECT 1 FROM jobs k, json_each(k.results) w WHERE k.run=j.run AND k.status='done'
    AND k.id>j.id AND json_extract(w.value,'$.metric')=json_extract(v.value,'$.metric'))"""
# Uso: "SELECT ..."+VERDICTS+where. Expone r (la respuesta), j (su trabajo) y v (el veredicto).
VERDICTS = (" FROM runs r JOIN jobs j ON j.run=r.id AND j.status='done' JOIN json_each(j.results) v WHERE "
            + _NEWER + " AND ")
# Una respuesta cuenta como evaluada si alguna de sus métricas vigentes puntuó.
EVALUATED = ("EXISTS(SELECT 1 FROM jobs j, json_each(j.results) v WHERE j.run=r.id AND j.status='done' "
             "AND json_extract(v.value,'$.state')='scored' AND " + _NEWER + ")")


def filters(tenant, mode=None, version=None, agent=None, since=None, until=None, focus=None):
    # tenant None sólo llega desde la credencial de plataforma (api.reader).
    parts, args = (["r.tenant=?"], [tenant]) if tenant is not None else (["1=1"], [])
    for column, value in (("mode",mode),("application_version",version),("agent_id",agent)):
        if value is not None:
            parts.append("r."+column+"=?")
            args.append(value)
    for op, value in ((">=",since),("<",until)):
        if value is not None:
            parts.append("r.recorded_at"+op+"?")
            args.append(value)
    if focus:
        parts.append({"resolved":"r.task_verified=1", "critical":"r.critical_incident=1",
                      "unverified":"r.task_verified IS NULL"}[focus])
    return " AND ".join(parts), args


def jobs(db,rid):
    output = []
    for row in db.execute("SELECT id,status,profile_hash,config,results,evaluator_usage FROM jobs WHERE run=? ORDER BY id DESC",(rid,)):
        item = dict(row)
        for key in ("config","results","evaluator_usage"):
            item[key] = json.loads(item[key]) if item[key] else None
        output.append(item)
    return output


def summary(db, where, args):
    base = " FROM runs r WHERE "+where
    row = dict(db.execute("""SELECT count(*) total, count(r.task_verified) verified,
        count(*) FILTER (WHERE r.task_verified=1) resolved, count(r.critical_incident) safety_reviewed,
        count(*) FILTER (WHERE r.critical_incident=1) critical, count(r.duration_ms) latency_count,
        count(r.cost) cost_known, sum(r.cost) cost_usd, count(*) FILTER (WHERE r.estimated=1 AND r.cost IS NOT NULL) estimated_cost_runs,
        count(*) FILTER (WHERE """+EVALUATED+""") evaluated"""+base,args).fetchone())
    row["cost_per_resolved_usd"] = (row["cost_usd"]/row["resolved"] if row["resolved"] and
                 row["cost_known"]==row["total"]==row["verified"] else None)
    for key,fraction in (("p50_ms",0.50),("p95_ms",0.95)):
        count = row["latency_count"]
        row[key] = db.execute("SELECT r.duration_ms"+base+" AND r.duration_ms IS NOT NULL ORDER BY r.duration_ms LIMIT 1 OFFSET ?",
                              [*args,ceil(fraction*count)-1]).fetchone()[0] if count else None
    row["verdict_states"] = dict(db.execute("SELECT json_extract(v.value,'$.state'),count(*)"
                                            + VERDICTS+where+" GROUP BY 1",args))
    row["by_version"] = [dict(r) for r in db.execute("""SELECT r.application_version version,
        count(*) total, count(r.task_verified) verified, count(*) FILTER(WHERE r.task_verified=1) resolved,
        count(r.critical_incident) safety_reviewed, count(*) FILTER(WHERE r.critical_incident=1) critical"""+base+" GROUP BY 1 ORDER BY total DESC, version",args)]
    row["metrics"], por_agente, por_dia = _scores(db, where, args)
    row["by_agent"] = [{"agent_id": a, "total": t, "metrics": por_agente.get(a, {})} for a, t in db.execute(
        "SELECT r.agent_id, count(*)"+base+" GROUP BY 1 ORDER BY 2 DESC, 1", args)]
    row["daily"] = [{"day": d, "total": t, "metrics": por_dia.get(d, {})} for d, t in db.execute(
        "SELECT substr(r.recorded_at,1,10), count(*)"+base+" GROUP BY 1 ORDER BY 1", args)]
    return row


def _scores(db, where, args):
    """Media y denominador de cada métrica: global, por agente y por día, en una pasada."""
    total, por_agente, por_dia = {}, {}, {}
    for agente, dia, metrica, puntuadas, media in db.execute("""SELECT r.agent_id, substr(r.recorded_at,1,10),
          json_extract(v.value,'$.metric'), count(*), avg(json_extract(v.value,'$.score'))"""
          + VERDICTS+where+" AND json_extract(v.value,'$.state')='scored' GROUP BY 1,2,3", args):
        for destino in (total, por_agente.setdefault(agente, {}), por_dia.setdefault(dia, {})):
            previo = destino.get(metrica, {"scored": 0, "sum": 0.0})
            destino[metrica] = {"scored": previo["scored"] + puntuadas, "sum": previo["sum"] + media * puntuadas}

    def cerrar(grupo):
        return {m: {"scored": v["scored"], "mean": v["sum"] / v["scored"]} for m, v in sorted(grupo.items())}
    return (cerrar(total), {a: cerrar(g) for a, g in por_agente.items()},
            {d: cerrar(g) for d, g in por_dia.items()})
