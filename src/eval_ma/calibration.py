"""Evalúa una métrica binarizada contra un holdout adjudicado y comprueba réplicas del mismo perfil."""
import argparse
from collections import Counter
from itertools import combinations
import json
from math import isfinite, sqrt
from pathlib import Path
import re

from .evidence import State, parse_json

HASH = re.compile(r"[0-9a-f]{64}")
GOLD = {"pass", "fail", "ambiguous", "unreviewed"}


def read_jsonl(path):
    with Path(path).open(encoding="utf-8") as stream:
        for line, raw in enumerate(stream, 1):
            try:
                row = parse_json(raw)
                if not isinstance(row, dict):
                    raise ValueError("Se esperaba un objeto")
                yield row
            except (ValueError, KeyError) as exc:
                raise ValueError(f"Registro inválido en {path}, línea {line}") from exc


def holdout(rows, metric):
    cases, splits, versions = {}, {}, set()
    for row in rows:
        rid, group, split = row["run_id"], row["conversation_id"], row["split"]
        if not all(isinstance(s,str) and s.strip() for s in (rid,group,row["dataset_version"])):
            raise ValueError("Identidad o versión vacía")
        if row["metric"] != metric or not HASH.fullmatch(row["sha256"]) or row["label"] not in GOLD or split not in ("tune","validation"):
            raise ValueError("Huella, anotación o partición inválida")
        if rid in cases or splits.setdefault(group,split) != split:
            raise ValueError("Caso duplicado o conversación compartida entre ajuste y validación")
        cases[rid] = row
        versions.add(row["dataset_version"])
    selected = {rid:row for rid,row in cases.items() if row["split"]=="validation"}
    if len(versions)!=1 or not selected:
        raise ValueError("Se requiere una versión de dataset con casos de validación")
    return selected, versions.pop()


def predictions(rows, cases, profile_hash, metric, threshold):
    selected, seen = {}, set()
    for entry in rows:
        rid = entry["run"]["run_id"]
        if rid not in cases:
            continue
        if rid in seen or cases[rid]["sha256"] != entry["run"]["sha256"]:
            raise ValueError("Detalle duplicado o evidencia diferente del caso adjudicado")
        seen.add(rid)
        jobs = [j for j in entry["jobs"] if j["profile_hash"]==profile_hash]
        if len(jobs)>1:
            raise ValueError("Más de un trabajo para el mismo perfil y caso")
        if not jobs:
            selected[rid] = "profile_absent"
            continue
        job = jobs[0]
        if job["status"]!="done":
            if job["status"] not in ("queued","running","error"):
                raise ValueError("Estado de trabajo inválido")
            selected[rid] = "job_"+job["status"]
            continue
        results = [v for v in job["results"] if v["metric"]==metric]
        if len(results)>1:
            raise ValueError("Veredicto duplicado")
        if not results:
            selected[rid] = "metric_absent"
            continue
        verdict = results[0]
        state, score = State(verdict["state"]), verdict["score"]
        if state==State.SCORED:
            if type(score) not in (int,float) or not isfinite(score) or not 0<=score<=1:
                raise ValueError("Puntuación fuera de escala")
            selected[rid] = "pass" if score>=threshold else "fail"
        elif score is not None:
            raise ValueError("Un caso sin puntuación debe usar null")
        else:
            selected[rid] = state.value
    return selected


def ratio(n,d):
    return n/d if d else None


def wilson95(n,d):
    if not d:
        return None
    p = n/d
    z = 1.959963984540054
    denominator = 1 + z*z/d
    center = (p+z*z/(2*d))/denominator
    radius = z*sqrt(p*(1-p)/d + z*z/(4*d*d))/denominator
    return [max(0,center-radius), min(1,center+radius)]


def agreement(cases, ratings):
    pairs, states, gold = Counter(), Counter(), Counter()
    for rid,row in cases.items():
        label = row["label"]
        predicted = ratings.get(rid,"not_exported")
        gold[label] += 1
        states[predicted] += 1
        if label in ("pass","fail") and predicted in ("pass","fail"):
            pairs[label,predicted] += 1
    tp,fn,fp,tn = (pairs["fail","fail"],pairs["fail","pass"],pairs["pass","fail"],pairs["pass","pass"])
    rated = tp+fn+fp+tn
    eligible = gold["pass"]+gold["fail"]
    observed = ratio(tp+tn,rated)
    chance = ratio((tp+fn)*(tp+fp)+(tn+fp)*(tn+fn),rated*rated)
    kappa = (observed-chance)/(1-chance) if chance is not None and chance<1 else None
    return {"sample":len(cases),"gold":dict(gold),"predictions":dict(states),"paired":rated,
            "coverage_on_adjudicated":ratio(rated,eligible),"tp":tp,"fn":fn,"fp":fp,"tn":tn,
            "failure_precision":ratio(tp,tp+fp),"failure_recall_on_scored":ratio(tp,tp+fn),
            "failure_detection_all_gold":ratio(tp,gold["fail"]),
            "failure_detection_all_gold_wilson95":wilson95(tp,gold["fail"]),
            "agreement":observed,"cohen_kappa":kappa}


def compare(labels, replicas, profile_hash, metric, threshold):
    if not HASH.fullmatch(profile_hash) or not metric or not 0<=threshold<=1 or not replicas:
        raise ValueError("Perfil, métrica, umbral o réplicas inválidos")
    cases, version = holdout(labels,metric)
    predictions_by_replica = [predictions(rows,cases,profile_hash,metric,threshold) for rows in replicas]
    summaries = []
    for ratings in predictions_by_replica:
        result = agreement(cases,ratings)
        result["strata"] = {}
        for key in ("language","length_band","risk"):
            groups = {}
            for rid,row in cases.items():
                groups.setdefault(row.get(key,"(sin etiqueta)"),{})[rid] = row
            result["strata"][key] = {name:agreement(group,ratings) for name,group in groups.items()}
        summaries.append(result)
    stability = []
    for a,b in combinations(range(len(replicas)),2):
        x,y = predictions_by_replica[a],predictions_by_replica[b]
        paired = [rid for rid in cases if x.get(rid) in ("pass","fail") and y.get(rid) in ("pass","fail")]
        stable = sum(x[rid]==y[rid] for rid in paired)
        stability.append({"replicas":[a+1,b+1],"holdout":len(cases),"paired":len(paired),"same":stable,
                          "agreement_on_paired":ratio(stable,len(paired))})
    return {"dataset_version":version,"profile_hash":profile_hash,"metric":metric,"pass_at_or_above":threshold,
            "replicas":summaries,"repeatability":stability}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels",type=Path)
    parser.add_argument("details",type=Path,nargs="+",help="Un JSONL de respuestas GET /v1/runs/{id} por réplica")
    parser.add_argument("--profile",required=True)
    parser.add_argument("--metric",required=True)
    parser.add_argument("--threshold",type=float,required=True)
    args = parser.parse_args()
    result = compare(read_jsonl(args.labels),[read_jsonl(p) for p in args.details],args.profile,args.metric,args.threshold)
    print(json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2))


if __name__=="__main__":
    main()
