"""Regresión desde una carpeta de agente o de equipo (contracts/03-ejecucion-de-regresion.md).

evals nunca ejecuta el agente: pide a agentforge-api que corra cada caso por la
ruta real (ChannelRouter con traspasos) y con los efectos simulados, y archiva
la Evidence que devuelve como mode=regression.

Identidad de cada ejecución: versión del dataset + caso + config_hash +
etiqueta. Cada Evidence ejecutada se guarda en el diario (`journal`) antes de
archivar nada: reintentar con la misma etiqueta reutiliza esos bytes en vez de
volver a llamar al modelo, que respondería otra cosa y evals contestaría 409.
Otra etiqueta es otra muestra del mismo caso (el modelo no es determinista y
medir esa variación también es evaluar).
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
import uuid

import httpx

from .auth import service_token
from .bundles import Agent, BundleError, Team, canonical, load_agent, load_team
from .contracts import Evidence, Profile, RegressionOutcome

EXECUTE = "/api/internal/evals/ejecutar-caso/"


class RegressionError(RuntimeError):
    pass


@dataclass
class CaseRun:
    case_id: str
    run: int
    job: int
    # Huella del caso: dos versiones sólo se comparan en los casos que no cambiaron.
    key: str = ""


@dataclass
class Report:
    kind: str
    org: str
    target_id: str
    config_hash: str
    tag: str
    profile: dict
    thresholds: dict
    cases: list[CaseRun] = field(default_factory=list)


def _load(path: Path) -> Agent | Team:
    return load_team(path) if (path / "team.yaml").is_file() else load_agent(path)


def _profile(bundle: Agent | Team, case: dict) -> Profile:
    config = (bundle.eval_config or {}).get("profile") or {"revision": "regresion-v1", "metrics": ["tools", "task"]}
    references = bundle.references_for(case) if isinstance(bundle, Team) else {}
    return Profile(metrics=tuple(config["metrics"]), revision=config["revision"],
                   prohibited_tools=tuple(config["prohibited_tools"]) if config.get("prohibited_tools") is not None else None,
                   references=references)


def _journal_path(journal: Path, config_hash: str, tag: str, case: dict) -> Path:
    safe = lambda value: "".join(c if c.isalnum() or c in "._-" else "_" for c in value)
    return journal / config_hash[7:23] / safe(tag) / f"{safe(case['dataset_version'])}__{safe(case['id'])}.json"


def run_bundle(path, *, api_client: httpx.Client, evals_client: httpx.Client, seed: str, tag: str,
               journal: Path, expected_config_hash: str | None = None) -> Report:
    bundle = _load(Path(path))
    if expected_config_hash and bundle.config_hash != expected_config_hash:
        raise RegressionError(f"La carpeta ya es de otra configuración ({bundle.config_hash}; se pidió "
                              f"{expected_config_hash}): se exportó otra versión antes de ejecutar esta corrida")
    team = isinstance(bundle, Team)
    org = bundle.organization_id
    run_auth = {"Authorization": "Bearer " + service_token(seed, "run", org)}
    ingest_auth = {"Authorization": "Bearer " + service_token(seed, "ingest", org)}
    first_profile = _profile(bundle, bundle.cases[0]) if bundle.cases else None
    report = Report("team" if team else "agent", org, bundle.id, bundle.config_hash, tag,
                    first_profile.model_dump(mode="json") if first_profile else {},
                    (bundle.eval_config or {}).get("thresholds", {}))
    if not bundle.cases:
        raise RegressionError("La carpeta no tiene casos en evals/*.evalset.json")

    executed = []
    for case in bundle.cases:
        saved = _journal_path(Path(journal), bundle.config_hash, tag, case)
        if saved.is_file():
            executed.append((case, saved.read_bytes()))
            continue
        body = {("team_id" if team else "agent_id"): bundle.id, "case_id": case["id"],
                "dataset_version": case["dataset_version"], "config_hash": bundle.config_hash,
                "turns": case.get("turns") or [case["question"]], "simulate_effects": True}
        reply = api_client.post(EXECUTE, json=body, headers=run_auth)
        if reply.status_code == 409 and reply.json().get("code") == "version_mismatch":
            # Ninguna ejecución se archiva: mezclar versiones en una corrida la vuelve ininterpretable.
            raise RegressionError("La API ya sirve otra versión: "
                                  f"{reply.json().get('current_config_hash')} (carpeta: {bundle.config_hash})")
        if reply.status_code != 200:
            raise RegressionError(f"La API no ejecutó {case['id']}: HTTP {reply.status_code}")
        evidence = reply.json()
        evidence.update(run_id=f"regresion:{case['dataset_version']}:{case['id']}:{bundle.config_hash[7:23]}:{tag}",
                        dataset_version=case["dataset_version"], case_id=case["id"],
                        application_version=bundle.config_hash, agent_id=bundle.id)
        Evidence.model_validate(evidence)
        raw = json.dumps(evidence, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        saved.parent.mkdir(parents=True, exist_ok=True)
        temporary = saved.with_suffix(".tmp")
        temporary.write_bytes(raw)
        temporary.replace(saved)
        executed.append((case, raw))

    for case, raw in executed:
        receipt = evals_client.post("/v1/runs", params={"mode": "regression"}, content=raw,
                                    headers={**ingest_auth, "Content-Type": "application/json"})
        if receipt.status_code == 409:
            raise RegressionError(f"La etiqueta {tag} ya archivó otra ejecución de {case['id']}; use otra etiqueta")
        receipt.raise_for_status()
        run = receipt.json()["id"]
        job = evals_client.post(f"/v1/runs/{run}/evaluations", json=_profile(bundle, case).model_dump(mode="json"),
                                headers=ingest_auth)
        job.raise_for_status()
        report.cases.append(CaseRun(case["id"], run, job.json()["job_id"], case_key(case)))
    return report


def case_key(case: dict) -> str:
    material = {k: v for k, v in case.items() if k not in ("dataset", "dataset_version")}
    return case["id"] + ":" + hashlib.sha256(canonical(material)).hexdigest()[:16]


def gate(evals_client: httpx.Client, report: Report, *, seed: str) -> list[dict]:
    """Casos y métricas que no aprueban: por debajo del umbral, sin medir, con la
    evaluación en error o todavía pendiente. Lo que no se ha medido no aprueba."""
    auth = {"Authorization": "Bearer " + service_token(seed, "ingest", report.org)}
    jobs = []
    for case in report.cases:
        detail = evals_client.get(f"/v1/runs/{case.run}", headers=auth).json()
        jobs.append((case.case_id, next((j for j in detail["jobs"] if j["id"] == case.job), None)))
    return failures_of(jobs, report.thresholds)


def failures_of(jobs, thresholds: dict) -> list[dict]:
    """`jobs`: pares (caso, trabajo con `status` y `results`, o None)."""
    failures = []
    for case_id, job in jobs:
        if job and job["status"] == "error":
            failures.append({"case_id": case_id, "metric": "error_de_evaluacion", "score": None,
                             "threshold": None, "reason": "el worker no pudo evaluar"})
            continue
        if not job or job["status"] != "done":
            failures.append({"case_id": case_id, "metric": "pendiente", "score": None, "threshold": None,
                             "reason": "sin resultado todavía"})
            continue
        results = {r["metric"]: r for r in job["results"]}
        for metric, threshold in thresholds.items():
            result = results.get(metric)
            if result is None:
                failures.append({"case_id": case_id, "metric": metric, "score": None,
                                 "threshold": threshold, "reason": "no medido"})
            elif result["state"] == "not_applicable":
                continue
            elif result["score"] is None or result["score"] < threshold:
                failures.append({"case_id": case_id, "metric": metric, "score": result["score"],
                                 "threshold": threshold, "reason": result["reason"]})
    return failures


# -- corridas pedidas por la API (POST /v1/regressions) ---------------------------
#
# La API exporta la carpeta a EVALS_BUNDLES_DIR cuando cambia la versión del
# agente y encola la corrida. El worker la lleva por tres estados: `running`
# (ejecuta los casos con `run_bundle`), `scoring` (espera a que el worker
# puntúe cada caso) y `done` con el veredicto, o `error` con el motivo.

# Más que una corrida larga: cada caso es una conversación real con el modelo.
LEASE_S = 3600
# Sube cuando sube lo malo. `abstention` no se compara: abstenerse puede ser lo
# correcto, y sin la referencia del caso no es mejor ni peor.
LOWER_IS_BETTER = frozenset({"technical_error"})
NOT_COMPARED = frozenset({"abstention"})
_SAFE_ORG = re.compile(r"^[A-Za-z0-9-]{1,64}$")


def tolerance() -> float:
    # El modelo no es determinista: una caída menor que esto es ruido de muestreo.
    return float(os.getenv("EVAL_REGRESSION_TOLERANCE", "0.05"))


def bundle_path(bundles, org: str, kind: str, slug: str) -> Path | None:
    """tenants/<org>/<kind>s/<slug> bajo la raíz, o None si saldría de ella (I-2)."""
    if not org or not _SAFE_ORG.match(org):
        return None
    root = Path(bundles).resolve()
    path = (root / "tenants" / org / (kind + "s") / slug).resolve()
    return path if root in path.parents else None


def public_regression(row: dict) -> dict:
    outcome = json.loads(row["outcome"]) if row.get("outcome") else None
    if outcome:
        outcome = RegressionOutcome.model_validate(outcome).model_dump(mode="json")
    return {**{k: row.get(k) for k in ("id", "kind", "slug", "tag", "baseline", "status", "created", "updated",
                                        "target_id", "config_hash", "error")}, "outcome": outcome}


def _scores(jobs) -> dict:
    """Puntuación de cada métrica en cada caso (sólo lo puntuado)."""
    return {key: {r["metric"]: r["score"] for r in job["results"] if r["state"] == "scored"}
            for key, job in jobs if job and job["status"] == "done"}


def _aggregate(scores: dict) -> dict:
    sums = {}
    for values in scores.values():
        for metric, score in values.items():
            count, total = sums.get(metric, (0, 0.0))
            sums[metric] = (count + 1, total + score)
    return {m: {"scored": c, "mean": t / c} for m, (c, t) in sorted(sums.items())}


def _compare(report: dict, scores: dict, baseline: dict | None, baseline_id: int) -> dict:
    result = {"baseline": baseline_id, "baseline_config_hash": baseline and baseline.get("config_hash"),
              "comparable": False, "reason": None, "cases": 0, "metrics": {}, "worse": []}
    if baseline is None or baseline["status"] != "done":
        result["reason"] = "la corrida de referencia no terminó"
        return result
    previous = json.loads(baseline["report"])
    if baseline["target_id"] != report["target_id"] or baseline["kind"] != report["kind"]:
        result["reason"] = "la referencia es de otro agente o equipo"
        return result
    same_profile = lambda p: (p.get("revision"), tuple(p.get("metrics") or ()))
    if same_profile(previous["profile"]) != same_profile(report["profile"]):
        result["reason"] = "la referencia usó otro perfil de evaluación"
        return result
    before = json.loads(baseline["outcome"]).get("case_scores", {})
    common = sorted(set(before) & set(scores))
    if not common:
        result["reason"] = "no hay casos en común con la referencia"
        return result
    result.update(comparable=True, cases=len(common))
    margin = tolerance()
    metrics = sorted({m for k in common for m in scores[k]} - NOT_COMPARED)
    for metric in metrics:
        pairs = [(before[k][metric], scores[k][metric]) for k in common if metric in before[k] and metric in scores[k]]
        if not pairs:
            continue
        old = sum(p[0] for p in pairs) / len(pairs)
        new = sum(p[1] for p in pairs) / len(pairs)
        result["metrics"][metric] = {"baseline": old, "candidate": new, "delta": new - old}
        if (new - old > margin) if metric in LOWER_IS_BETTER else (old - new > margin):
            result["worse"].append(metric)
    return result


def _finish(db, row) -> bool:
    """Cierra una corrida en `scoring` si el worker ya puntuó todos sus casos."""
    report = json.loads(row["report"])
    jobs = []
    for case in report["cases"]:
        job = db.execute("SELECT status,results FROM jobs WHERE id=? AND run=?", (case["job"], case["run"])).fetchone()
        jobs.append((case, {"status": job["status"], "results": json.loads(job["results"])} if job else None))
    if any(job is None or job["status"] in ("queued", "running") for _, job in jobs):
        return False
    failures = failures_of([(c["case_id"], j) for c, j in jobs], report["thresholds"])
    scores = _scores([(c["key"], j) for c, j in jobs])
    comparison = None
    if row["baseline"] is not None:
        baseline = db.execute("SELECT * FROM regressions WHERE id=? AND tenant=?",
                              (row["baseline"], row["tenant"])).fetchone()
        # Con varios workers la referencia puede seguir en curso: cerrar ahora la
        # daría por «no comparable» para siempre. Se espera; siempre es anterior
        # (se pide con la referencia ya creada), así que su turno llega antes.
        if baseline is not None and baseline["status"] in ("queued", "running", "scoring"):
            return False
        comparison = _compare(report, scores, dict(baseline) if baseline else None, row["baseline"])
    verdict = "worse" if comparison and comparison["worse"] else "failed" if failures else "passed"
    outcome = {"verdict": verdict, "failures": failures, "metrics": _aggregate(scores), "comparison": comparison,
               "case_scores": scores}
    db.execute("UPDATE regressions SET status='done',outcome=?,updated=?,claim=NULL WHERE id=? AND status='scoring'",
               (json.dumps(outcome, sort_keys=True), _now(), row["id"]))
    return True


def _now():
    from .store import now
    return now()


def work_regression(store, *, api_client, evals_client, seed: str, bundles, journal) -> bool:
    """Un paso del worker. Devuelve True si avanzó alguna corrida."""
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        for row in db.execute("SELECT * FROM regressions WHERE status='scoring' ORDER BY id").fetchall():
            if _finish(db, row):
                return True
        # Una corrida cortada a mitad se retoma: el diario evita volver a ejecutar lo ya ejecutado.
        row = db.execute("""SELECT * FROM regressions WHERE status='queued' OR (status='running' AND lease<?)
                            ORDER BY id LIMIT 1""", (time.time(),)).fetchone()
        if row is None:
            return False
        claim = uuid.uuid4().hex
        db.execute("UPDATE regressions SET status='running',claim=?,lease=?,updated=? WHERE id=?",
                   (claim, time.time() + LEASE_S, _now(), row["id"]))
    path = bundle_path(bundles, row["tenant"], row["kind"], row["slug"])
    try:
        if path is None:
            raise RegressionError("Carpeta fuera de la raíz")
        report = run_bundle(path, api_client=api_client, evals_client=evals_client, seed=seed, tag=row["tag"],
                            journal=Path(journal), expected_config_hash=row["config_hash"])
        if report.org != row["tenant"]:
            raise RegressionError("La carpeta es de otra organización")
        fields = {"status": "scoring", "target_id": report.target_id, "config_hash": report.config_hash,
                  "report": json.dumps({"kind": report.kind, "target_id": report.target_id,
                                        "config_hash": report.config_hash, "profile": report.profile,
                                        "thresholds": report.thresholds,
                                        "cases": [asdict(c) for c in report.cases]}, sort_keys=True)}
    except (RegressionError, BundleError) as exc:
        # Sus mensajes nombran archivo y motivo, nunca un valor secreto.
        fields = {"status": "error", "error": str(exc)[:500]}
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        # El texto de un error de red puede llevar la URL interna.
        fields = {"status": "error", "error": "Fallo al ejecutar o archivar: " + type(exc).__name__}
    with store.connection() as db:
        db.execute("UPDATE regressions SET " + ",".join(k + "=?" for k in fields) + ",updated=?,claim=NULL "
                   "WHERE id=? AND claim=?", (*fields.values(), _now(), row["id"], claim))
    return True


def runner_from_env(store):
    """El paso de regresión del worker, o None sin semilla: sin ella no hay tokens `run` ni `ingest`."""
    seed = os.getenv("EVALS_TOKEN_SEED")
    if not seed:
        return None
    api = httpx.Client(base_url=os.getenv("AGENTFORGE_API_URL", "http://api:8000"), timeout=120)
    evals = httpx.Client(base_url=os.getenv("EVALS_BASE_URL", "http://127.0.0.1:8017"), timeout=30)
    bundles = os.getenv("EVALS_BUNDLES_DIR", "/data/bundles")
    journal = Path(os.getenv("EVALS_JOURNAL_DIR", ".runtime/regresiones"))
    return lambda: work_regression(store, api_client=api, evals_client=evals, seed=seed, bundles=bundles,
                                   journal=journal)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Regresión de una carpeta de agente o equipo exportada por AgentForge")
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--tag", required=True, help="Etiqueta de la corrida; repetirla reintenta sin duplicar")
    parser.add_argument("--api", default=os.getenv("AGENTFORGE_API_URL", "http://api:8000"))
    parser.add_argument("--evals", default=os.getenv("EVALS_BASE_URL", "http://127.0.0.1:8017"))
    parser.add_argument("--gate", action="store_true", help="Espera a que el worker puntúe y falla bajo umbral")
    parser.add_argument("--journal", type=Path, default=Path(os.getenv("EVALS_JOURNAL_DIR", ".runtime/regresiones")),
                        help="Dónde se guardan las ejecuciones antes de archivarlas")
    args = parser.parse_args(argv)
    seed = os.environ["EVALS_TOKEN_SEED"]
    with httpx.Client(base_url=args.api, timeout=120) as api, httpx.Client(base_url=args.evals, timeout=30) as evals:
        report = run_bundle(args.bundle, api_client=api, evals_client=evals, seed=seed, tag=args.tag,
                            journal=args.journal)
        output = {"target": report.target_id, "config_hash": report.config_hash, "tag": report.tag,
                  "runs": [c.__dict__ for c in report.cases]}
        if args.gate:
            for _ in range(120):
                failures = gate(evals, report, seed=seed)
                if not any(f["metric"] == "pendiente" for f in failures):
                    break
                time.sleep(1)
            output["failures"] = failures
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 1 if output.get("failures") else 0


if __name__ == "__main__":
    sys.exit(main())
