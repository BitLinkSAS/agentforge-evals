"""Contrasta la exportación real de la API con las revisiones upstream fijadas en docs/repos.lock.json."""
import argparse
import json
from pathlib import Path
import subprocess
from uuid import uuid4

from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
import yaml

from eval_ma.api import create_app
from eval_ma.store import Store

ROOT = Path(__file__).resolve().parents[1]
TARGETS = {
    "opik":("sdks/code_generation/fern/openapi/openapi.yaml","/v1/private/spans/feedback-scores","put"),
    "phoenix":("schemas/openapi.json","/v1/span_annotations","post"),
}


class OpenApiLoader(yaml.SafeLoader):
    """En YAML 1.2, el escalar '=' de este esquema es una cadena."""


OpenApiLoader.add_constructor("tag:yaml.org,2002:value",OpenApiLoader.construct_scalar)


def normalize_bounds(node):
    """El generador de Opik conserva la notación 3.0 de exclusividad en un documento 3.1."""
    if isinstance(node, list):
        for child in node:
            normalize_bounds(child)
    elif isinstance(node, dict):
        for flag, bound in (("exclusiveMaximum","maximum"),("exclusiveMinimum","minimum")):
            if type(node.get(flag)) is bool:
                exclusive = node.pop(flag)
                if exclusive:
                    node[flag] = node.pop(bound)
        for value in node.values():
            normalize_bounds(value)


def validators(checkouts):
    pins = {r["repository"].split("/")[-1]:r["commit"]
            for r in json.loads((ROOT/"docs/repos.lock.json").read_text(encoding="utf8"))}
    for name,(path,route,method) in TARGETS.items():
        raw = subprocess.check_output(["git","-C",str(checkouts/name),"show",pins[name]+":"+path])
        schema = yaml.load(raw,Loader=OpenApiLoader) if name=="opik" else json.loads(raw)
        if name=="opik":
            normalize_bounds(schema["components"]["schemas"])
        body = schema["paths"][route][method]["requestBody"]["content"]["application/json"]["schema"]
        yield name, Draft202012Validator({**body,"components":schema["components"]},format_checker=FormatChecker())


def check(checkouts):
    path = ROOT/".runtime"/"tests"/(uuid4().hex+".sqlite")
    store = Store(path)
    token = "synthetic-contract-validation"
    headers = {"Authorization":"Bearer "+token,"Content-Type":"application/json"}
    try:
        with TestClient(create_app(store,{"ensayo":token})) as client:
            template = json.loads((ROOT/"examples/historico.jsonl").read_bytes())
            # Conservar ejemplos con resultado positivo, cero y evidencia ausente.
            records = [template, {**template,"run_id":"sin-aciertos","reference_context_ids":["otro"]},
                       {**template,"run_id":"sin-referencia","reference_context_ids":None}]
            jobs = []
            for record in records:
                r = client.post("/v1/runs?mode=historical",json=record,headers=headers).raise_for_status().json()
                jobs.append((r["id"],r["job_id"]))
            while store.work_one():
                pass
            for name,validator in validators(checkouts):
                checked, skipped = 0, 0
                for rid,jid in jobs:
                    result = client.get(f"/v1/runs/{rid}/evaluations/{jid}/annotations",
                                        params={"platform":name},headers=headers).raise_for_status().json()
                    item = next(i for i in result["items"] if i["metric"]=="id_based_context_precision")
                    if item["status"]=="ready":
                        validator.validate(item["body"])
                        checked += 1
                    elif name=="opik" and item["status"]=="no_numeric_score":
                        skipped += 1
                    else:
                        raise AssertionError(item["status"])
                if (checked,skipped) != ((2,1) if name=="opik" else (3,0)):
                    raise AssertionError("Recuento inesperado")
                print(f"{name}: {checked} cuerpos válidos, {skipped} omisiones explícitas")
    finally:
        path.unlink(missing_ok=True)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkouts",type=Path,help="Carpeta con los clones de opik y phoenix")
    check(parser.parse_args().checkouts)
