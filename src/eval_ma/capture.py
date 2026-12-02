"""Importa un JSONL por HTTP. Cada cuerpo contiene la línea original, incluido su terminador."""
import argparse
import os
from pathlib import Path
import sys
import httpx


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jsonl",type=Path)
    parser.add_argument("--mode",choices=["historical","production","regression"],default="historical")
    args = parser.parse_args()
    url = os.getenv("EVAL_API_URL","http://127.0.0.1:8017").rstrip("/")+"/v1/runs"
    key = os.environ["EVAL_CAPTURE_KEY"]
    failures = 0
    with args.jsonl.open("rb") as source, httpx.Client(timeout=15,follow_redirects=False,trust_env=False) as client:
        for line,raw in enumerate(source,1):
            try:
                reply = client.post(url,params={"mode":args.mode},content=raw,
                       headers={"Content-Type":"application/json","Authorization":"Bearer "+key})
                reply.raise_for_status()
                print(reply.text)
            except httpx.HTTPError as exc:
                failures += 1
                print(f"Línea {line}: {type(exc).__name__}",file=sys.stderr)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
