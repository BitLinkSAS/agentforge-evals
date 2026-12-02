"""Arranca la validación en loopback desde cualquier directorio. Ctrl+C termina el grupo."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import time

import httpx

ROOT = Path(__file__).resolve().parents[1]
FRONT = ROOT / "frontend"


def verify_http():
    with httpx.Client(base_url="http://127.0.0.1:3017",trust_env=False,timeout=5) as client:
        for _ in range(60):
            try:
                summary = client.get("/api/evaluations/summary").json()
                if summary.get("evaluated") == 2:
                    break
            except (httpx.TransportError, ValueError):
                pass
            time.sleep(.25)
        else:
            raise RuntimeError("El panel no completó la muestra")
        assert client.get("/").status_code == 200
        assert (summary["total"],summary["verified"],summary["resolved"],summary["critical"]) == (3,2,1,1)
        assert summary["cost_per_resolved_usd"] is None
        assert len(summary["by_version"]) == 2
        cases = client.get("/api/evaluations/runs?focus=critical").json()["items"]
        assert len(cases)==1 and cases[0]["run_id"]=="derivacion-024"
        base = "/api/evaluations/runs/"+str(cases[0]["id"])
        detail = client.get(base).json()
        original = client.get(base+"/evidence")
        assert sha256(original.content).hexdigest() == detail["run"]["sha256"]
        assert detail["jobs"][0]["status"] == "done"
        assert client.get("/api/evaluations/summary",headers={"sec-fetch-site":"cross-site"}).status_code==403
        print("HTTP verificado: panel, filtros, dos versiones, veredictos y descarga íntegra.",flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo",action="store_true",help="Importa los tres históricos sintéticos")
    parser.add_argument("--built",action="store_true",help="Sirve una compilación existente de Next")
    parser.add_argument("--smoke",action="store_true",help="Verifica los tres servicios con una base nueva y termina")
    parser.add_argument("--ui",choices=("dom","browser"),help="Prueba el componente React o el navegador con una demo aislada")
    args = parser.parse_args()
    smoke = args.smoke or args.ui is not None
    key = os.getenv("EVAL_UI_KEY") or secrets.token_urlsafe(36)
    env = {**os.environ,"PYTHONPATH":str(ROOT/"src"),"EVAL_KEYS":json.dumps({"validacion-local":key}),
           "EVAL_UI_KEY":key,"EVAL_API_URL":"http://127.0.0.1:8017","EVAL_CAPTURE_KEY":key,
           "NEXT_TELEMETRY_DISABLED":"1"}
    scratch = ROOT/".runtime"/"tests"/(secrets.token_hex(12)+".sqlite") if smoke else None
    if scratch:
        env["EVAL_DB"] = str(scratch)
        env["EVAL_DEFAULT_PROFILE"] = "{}"
    node = shutil.which("node")
    cli = FRONT/"node_modules/next/dist/bin/next"
    if not node or not cli.is_file():
        parser.exit(1,"Instale las dependencias con npm ci en frontend.\n")
    procs = []
    try:
        procs.append(subprocess.Popen([sys.executable,"-m","uvicorn","eval_ma.api:app","--host","127.0.0.1","--port","8017","--no-access-log"],cwd=ROOT,env=env))
        with httpx.Client(trust_env=False,timeout=1) as client:
            for _ in range(100):
                if procs[0].poll() is not None:
                    raise RuntimeError("No se pudo iniciar la API")
                try:
                    if client.get(env["EVAL_API_URL"]+"/health").status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(.15)
            else:
                raise RuntimeError("La API no respondió")
        if args.demo or smoke:
            subprocess.run([sys.executable,"-m","eval_ma.capture","examples/panel.jsonl"],cwd=ROOT,env=env,check=True)
        procs.append(subprocess.Popen([sys.executable,"-m","eval_ma.worker"],cwd=ROOT,env=env))
        options = ["start"] if args.built or smoke else ["dev"]
        procs.append(subprocess.Popen([node,str(cli),*options,"--hostname","127.0.0.1","--port","3017"],cwd=FRONT,env=env))
        print("Panel http://127.0.0.1:3017 · OpenAPI http://127.0.0.1:8017/docs",flush=True)
        if smoke:
            verify_http()
            if args.ui == "dom":
                npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
                if not npm:
                    parser.exit(1,"Se requiere npm para probar el componente React.\n")
                subprocess.run([npm,"test"],cwd=FRONT,env={**env,"EVAL_PANEL_LIVE":"1"},check=True)
            if args.ui == "browser":
                subprocess.run([sys.executable, "tests/browser_smoke.py"], cwd=ROOT, env=env, check=True)
            return 0
        while all(p.poll() is None for p in procs):
            time.sleep(.5)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        for proc in reversed(procs):
            if proc.poll() is None:
                proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        if scratch:
            for suffix in ("","-wal","-shm"):
                Path(str(scratch)+suffix).unlink(missing_ok=True)


if __name__=="__main__":
    raise SystemExit(main())
