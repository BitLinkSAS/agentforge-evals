"""Regenera el contrato sin iniciar servidores.

openapi.json y schemas/evidence.schema.json salen de los modelos de Pydantic:
escribirlos a mano los haría divergir del servicio que los valida.
"""
import json
from pathlib import Path
from eval_ma.api import app
from eval_ma.contracts import Evidence

root = Path(__file__).resolve().parents[1]


def write(dest, document):
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(document, indent=2, ensure_ascii=False, sort_keys=True)+"\n",encoding="utf-8",newline="\n")


write(root / "contracts/openapi.json", app.openapi())
evidence = Evidence.model_json_schema()
evidence = {"$schema": "https://json-schema.org/draft/2020-12/schema",
            "$id": "https://contracts.agentforge.bitlink.com.co/evals/evidence.schema.json",
            **evidence,
            "description": "Evidence v1: una ejecución capturada. Generado desde eval_ma.contracts.Evidence; no editar a mano."}
write(root / "contracts/schemas/evidence.schema.json", evidence)
