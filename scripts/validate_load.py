"""Carga HTTP y restauración reproducibles en loopback. Usa exclusivamente históricos sintéticos."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, ExitStack
from hashlib import sha256
import json
from math import ceil
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
from uuid import uuid4

import httpx

from eval_ma.backup import backup

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def child(command, env):
    proc = subprocess.Popen([sys.executable, *command], env=env, cwd=ROOT,
                            stdout=subprocess.DEVNULL)
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


@contextmanager
def service(env, key):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with child(["-m", "uvicorn", "eval_ma.api:app", "--port", str(port),
                "--host", "127.0.0.1", "--no-access-log", "--log-level", "error"], env) as proc:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=20,
                          headers={"Authorization":"Bearer " + key, "Content-Type":"application/json"}) as client:
            for _ in range(100):
                if proc.poll() is not None:
                    raise RuntimeError("La API de prueba terminó al iniciar")
                try:
                    if client.get("/v1/operations").is_success:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(.1)
            else:
                raise TimeoutError("La API de prueba no respondió")
            yield client


def wait_for_results(client, total, workers):
    start = time.monotonic()
    while time.monotonic()-start < max(45,total):
        counts = client.get("/v1/operations").raise_for_status().json()["jobs"]
        if counts.get("done") == total:
            return
        if counts.get("error") or any(proc.poll() is not None for proc in workers):
            raise RuntimeError("Caída de un worker o error de trabajo")
        time.sleep(.05)
    raise TimeoutError(f"La cola no llegó a {total} trabajos finalizados")


def trial(runs, clients, worker_count):
    folder = ROOT/".runtime"/"load"/uuid4().hex
    folder.mkdir(parents=True)
    live, restored = folder/"captura.sqlite", folder/"restaurada.sqlite"
    key = secrets.token_urlsafe(32)
    env = {**os.environ, "PYTHONPATH":str(ROOT/"src"), "EVAL_DB":str(live), "EVAL_SAMPLE_RATE":"1",
           "EVAL_KEYS":json.dumps({"ensayo":key}), "EVAL_DEFAULT_PROFILE":"{}", "EVAL_ONLINE_DAILY_CAP":str(runs+1)}
    sample = json.loads((ROOT/"examples/historico.jsonl").read_bytes())
    archive = [json.dumps({**sample, "run_id":f"sintetico-{i}", "task_verified": i%2==0,
                           "usage_complete":True, "usage":[{"origin":"application","call_id":f"llm-{i}",
                           "cost_usd":.001, "cost_basis":"measured","input_tokens":10,"output_tokens":4}]},
                          ensure_ascii=False).encode("utf8") + b"\n" for i in range(runs+1)]
    identities = {}
    with service(env,key) as client:
        with ExitStack() as pool:
            workers = [pool.enter_context(child(["-m","eval_ma.worker"],env)) for _ in range(worker_count)]
            def submit(i):
                tick = time.perf_counter()
                receipt = client.post("/v1/runs?mode=production",content=archive[i]).raise_for_status().json()
                elapsed_ms = (time.perf_counter()-tick)*1000
                if receipt["sha256"] != sha256(archive[i]).hexdigest() or receipt["job_id"] is None:
                    raise AssertionError("Recepción sin correspondencia con el original")
                return i, receipt["id"], elapsed_ms
            started = time.perf_counter()
            # Solicitudes duplicadas en el mismo lote de tráfico.
            indices = [i for i in range(runs) for _ in range(2 if i%5==0 else 1)]
            with ThreadPoolExecutor(max_workers=clients) as executor:
                receipts = list(executor.map(submit,indices))
            ingested = time.perf_counter()
            for i,rid,_ in receipts:
                if identities.setdefault(i,rid) != rid:
                    raise AssertionError("Un reintento cambió la identidad del histórico")
            wait_for_results(client,runs,workers)
            finished = time.perf_counter()
        # La copia debe conservar tanto trabajos terminados como uno aún pendiente.
        i,rid,_ = submit(runs)
        identities[i] = rid
        before = client.get("/v1/summary").raise_for_status().json()
        if before["total"] != runs+1 or before["evaluated"] != runs:
            raise AssertionError("La cola o la muestra perdieron ejecuciones")
        backup(live, restored)
    env["EVAL_DB"] = str(restored)
    with service(env,key) as client:
        if client.get("/v1/summary").raise_for_status().json() != before:
            raise AssertionError("La copia cambió indicadores o denominadores")
        result = subprocess.run([sys.executable,"-m","eval_ma.worker","--drain"],env=env,cwd=ROOT,timeout=45)
        result.check_returncode()
        after = client.get("/v1/summary").raise_for_status().json()
        if after["evaluated"] != runs+1 or abs(after["cost_usd"]-(runs+1)*.001)>1e-8:
            raise AssertionError("La conciliación posterior a la restauración falló")
        for i,rid in identities.items():
            if client.get(f"/v1/runs/{rid}/evidence").raise_for_status().content != archive[i]:
                raise AssertionError("La copia cambió los bytes originales")
            detail = client.get(f"/v1/runs/{rid}").raise_for_status().json()
            if len(detail["jobs"]) != 1 or detail["jobs"][0]["status"] != "done":
                raise AssertionError("Duplicación o pérdida de trabajos")
    times = sorted(ms for _,_,ms in receipts)
    report = {"unique_load_runs":runs,"http_requests":len(times),"clients":clients,"workers":worker_count,
              "receipt_p50_ms":round(times[ceil(len(times)*.5)-1],2),
              "receipt_p95_ms":round(times[ceil(len(times)*.95)-1],2),
              "requests_per_second":round(len(times)/(ingested-started),2),
              "seconds_until_evaluated":round(finished-started,2),"restored_byte_identical":runs+1,
              "resumed_pending_jobs":1,"reconciled_application_usd": round(after["cost_usd"],6)}
    (folder/"result.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf8")
    print(json.dumps(report,indent=2))
    print(folder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs",type=int,default=120)
    parser.add_argument("--clients",type=int,default=6)
    parser.add_argument("--workers",type=int,default=2)
    opts = parser.parse_args()
    if min(opts.runs, opts.clients, opts.workers) < 1:
        parser.error("Los tamaños deben ser positivos")
    trial(opts.runs,opts.clients,opts.workers)
