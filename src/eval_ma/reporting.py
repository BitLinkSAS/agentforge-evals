"""Consultas por organización con proyecciones pequeñas para tableros."""
from math import ceil
import json
from .contracts import RunItem

COLUMNS = ",".join("r."+k for k in RunItem.model_fields)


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
    latest = """LEFT JOIN jobs j ON j.id=(SELECT MAX(id) FROM jobs WHERE run=r.id)"""
    base = " FROM runs r "+latest+" WHERE "+where
    row = dict(db.execute("""SELECT count(*) total, count(r.task_verified) verified,
        count(*) FILTER (WHERE r.task_verified=1) resolved, count(r.critical_incident) safety_reviewed,
        count(*) FILTER (WHERE r.critical_incident=1) critical, count(r.duration_ms) latency_count,
        count(r.cost) cost_known, sum(r.cost) cost_usd, count(*) FILTER (WHERE r.estimated=1 AND r.cost IS NOT NULL) estimated_cost_runs,
        count(*) FILTER (WHERE j.status='done' AND EXISTS(SELECT 1 FROM json_each(j.results)
        WHERE json_extract(value,'$.state')='scored')) evaluated"""+base,args).fetchone())
    row["cost_per_resolved_usd"] = (row["cost_usd"]/row["resolved"] if row["resolved"] and
                 row["cost_known"]==row["total"]==row["verified"] else None)
    for key,fraction in (("p50_ms",0.50),("p95_ms",0.95)):
        count = row["latency_count"]
        row[key] = db.execute("SELECT r.duration_ms"+base+" AND r.duration_ms IS NOT NULL ORDER BY r.duration_ms LIMIT 1 OFFSET ?",
                              [*args,ceil(fraction*count)-1]).fetchone()[0] if count else None
    row["verdict_states"] = dict(db.execute("""SELECT json_extract(v.value,'$.state'),count(*)
          FROM runs r """+latest+" JOIN json_each(j.results) v WHERE "+where+" GROUP BY 1",args))
    row["by_version"] = [dict(r) for r in db.execute("""SELECT r.application_version version,
        count(*) total, count(r.task_verified) verified, count(*) FILTER(WHERE r.task_verified=1) resolved,
        count(r.critical_incident) safety_reviewed, count(*) FILTER(WHERE r.critical_incident=1) critical"""+base+" GROUP BY 1 ORDER BY total DESC, version",args)]
    return row
