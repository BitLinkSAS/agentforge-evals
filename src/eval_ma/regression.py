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
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import sys

import httpx

from .auth import service_token
from .bundles import Agent, Team, load_agent, load_team
from .contracts import Evidence, Profile

EXECUTE = "/api/internal/evals/ejecutar-caso/"


class RegressionError(RuntimeError):
    pass


@dataclass
class CaseRun:
    case_id: str
    run: int
    job: int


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
               journal: Path) -> Report:
    bundle = _load(Path(path))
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
        report.cases.append(CaseRun(case["id"], run, job.json()["job_id"]))
    return report


def gate(evals_client: httpx.Client, report: Report, *, seed: str) -> list[dict]:
    """Casos y métricas que no aprueban: por debajo del umbral, sin medir, con la
    evaluación en error o todavía pendiente. Lo que no se ha medido no aprueba."""
    auth = {"Authorization": "Bearer " + service_token(seed, "ingest", report.org)}
    failures = []
    for case in report.cases:
        detail = evals_client.get(f"/v1/runs/{case.run}", headers=auth).json()
        job = next((j for j in detail["jobs"] if j["id"] == case.job), None)
        if job and job["status"] == "error":
            failures.append({"case_id": case.case_id, "metric": "error_de_evaluacion", "score": None,
                             "threshold": None, "reason": "el worker no pudo evaluar"})
            continue
        if not job or job["status"] != "done":
            failures.append({"case_id": case.case_id, "metric": "pendiente", "score": None, "threshold": None,
                             "reason": "sin resultado todavía"})
            continue
        results = {r["metric"]: r for r in job["results"]}
        for metric, threshold in report.thresholds.items():
            result = results.get(metric)
            if result is None:
                failures.append({"case_id": case.case_id, "metric": metric, "score": None,
                                 "threshold": threshold, "reason": "no medido"})
            elif result["state"] == "not_applicable":
                continue
            elif result["score"] is None or result["score"] < threshold:
                failures.append({"case_id": case.case_id, "metric": metric, "score": result["score"],
                                 "threshold": threshold, "reason": result["reason"]})
    return failures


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
            import time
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
