"""Archivo inmutable y cola durable. Cada operación abre una conexión independiente."""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid

from .contracts import Evidence, Profile
from .evidence import Record
from .metrics import consumption, evaluate_record
from .otlp import project

ENGINE = "bitlink-0.2.0"


class Conflict(ValueError):
    pass


def judgeable(fields):
    """El juez sólo puede opinar con respuesta y contextos dentro de su límite: sin ellos no se gasta tope."""
    response, contexts = fields.get("response"), fields.get("contexts")
    if not isinstance(response, str) or not response.strip() or not isinstance(contexts, list) or not contexts:
        return False
    return len(json.dumps({"response": response, "contexts": contexts}, ensure_ascii=False)) <= 16000


class Limit(ValueError):
    pass


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",",":"), allow_nan=False)


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs (
                    id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, run_id TEXT NOT NULL, mode TEXT NOT NULL,
                    agent_id TEXT, application_version TEXT, recorded_at TEXT NOT NULL, duration_ms REAL,
                    task_verified INTEGER, critical_incident INTEGER, sha256 TEXT NOT NULL, raw BLOB NOT NULL,
                    consumption TEXT NOT NULL, sampling TEXT NOT NULL, cost REAL, estimated INTEGER NOT NULL,
                    UNIQUE(tenant,run_id));
                CREATE INDEX IF NOT EXISTS run_filters ON runs(tenant,recorded_at,mode,id);
                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY, run INTEGER NOT NULL REFERENCES runs(id), profile_hash TEXT NOT NULL,
                    config TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL, lease REAL, claim TEXT,
                    results TEXT NOT NULL DEFAULT '[]', evaluator_usage TEXT, paid INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(run,profile_hash));
                CREATE INDEX IF NOT EXISTS job_queue ON jobs(status,id);
                CREATE TABLE IF NOT EXISTS regressions (
                    id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, kind TEXT NOT NULL, slug TEXT NOT NULL,
                    tag TEXT NOT NULL, baseline INTEGER REFERENCES regressions(id), status TEXT NOT NULL,
                    created TEXT NOT NULL, updated TEXT NOT NULL, lease REAL, claim TEXT, target_id TEXT,
                    config_hash TEXT, report TEXT, outcome TEXT, error TEXT,
                    UNIQUE(tenant,kind,slug,tag));
                CREATE INDEX IF NOT EXISTS regression_queue ON regressions(status,id);
                CREATE TABLE IF NOT EXISTS labels (
                    tenant TEXT NOT NULL, run_id TEXT NOT NULL, task_verified INTEGER NOT NULL,
                    labeled_at TEXT NOT NULL, PRIMARY KEY(tenant,run_id));
            """)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def ingest(self, tenant, mode, raw, rate, daily_cap, default_profile, auto_judge=None):
        """`auto_judge`: (perfil, configuración, tope diario) para pedir también el juez, o None."""
        record = Record(raw)
        fields = record.fields()
        # Se rechazan infinitos por desbordamiento y sustitutos Unicode sin pareja.
        json.dumps(fields, ensure_ascii=False, allow_nan=False).encode("utf-8")
        row = Evidence.model_validate(project(fields))
        if mode == "regression" and not all(isinstance(fields.get(k),str) and fields[k].strip() for k in ("dataset_version","case_id","application_version")):
            raise ValueError("Regresión requiere dataset_version, case_id y application_version")
        usage = consumption(row)
        app = usage["application"]
        digest = record.digest
        bucket = int.from_bytes(hashlib.sha256(canonical([tenant,row.run_id]).encode()).digest()[:8],"big") / 2**64
        sampling = "selected" if mode != "production" or bucket < rate else "sampled_out"
        stamp = now()
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT id,mode,sha256,sampling FROM runs WHERE tenant=? AND run_id=?",(tenant,row.run_id)).fetchone()
            if old:
                if old["sha256"] != digest or old["mode"] != mode:
                    raise Conflict("Identidad ocupada por otra evidencia o modalidad")
                first = db.execute("SELECT id FROM jobs WHERE run=? ORDER BY id LIMIT 1",(old["id"],)).fetchone()
                return dict(id=old["id"],sha256=digest,job_id=first[0] if first and old["sampling"]=="selected" else None,sampling=old["sampling"])
            if mode == "production" and sampling == "selected":
                count = db.execute("SELECT count(*) FROM runs WHERE tenant=? AND mode='production' AND sampling='selected' AND recorded_at>=?",(tenant,stamp[:10])).fetchone()[0]
                if count >= daily_cap:
                    sampling = "daily_limit"
            rid = db.execute("""INSERT INTO runs(tenant,run_id,mode,agent_id,application_version,recorded_at,
                duration_ms,task_verified,critical_incident,sha256,raw,consumption,sampling,cost,estimated)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",(tenant,row.run_id,mode,row.agent_id,row.application_version,stamp,
                row.duration_ms,row.task_verified,row.critical_incident,digest,raw,canonical(usage),sampling,app["cost_usd"],app["estimated"])).lastrowid
            job_id = self.enqueue(db,rid,default_profile,None,0,tenant) if sampling == "selected" else None
            if auto_judge and mode == "production" and sampling == "selected" and judgeable(fields):
                profile, config, cap = auto_judge
                try:
                    self.enqueue(db,rid,profile,config,cap,tenant)
                except ValueError:
                    # Tope del día agotado (Limit): la respuesta se archiva y evalúa igual, sin juez.
                    pass
            return dict(id=rid,sha256=digest,job_id=job_id,sampling=sampling)

    def enqueue(self, db, rid, profile, judge, judge_cap, tenant):
        paid = "judge" in profile.metrics
        config = {"engine":ENGINE,"profile":profile.model_dump(mode="json"),"judge":judge if paid else None}
        payload = canonical(config)
        digest = hashlib.sha256(payload.encode()).hexdigest()
        old = db.execute("SELECT id FROM jobs WHERE run=? AND profile_hash=?",(rid,digest)).fetchone()
        if old:
            return old[0]
        stamp = now()
        if paid:
            if not judge:
                raise ValueError("El juez no está configurado")
            count = db.execute("""SELECT count(*) FROM jobs j JOIN runs r ON r.id=j.run
                                WHERE r.tenant=? AND j.paid=1 AND j.created>=?""",(tenant,stamp[:10])).fetchone()[0]
            if count >= judge_cap:
                raise Limit("Presupuesto diario de llamadas al juez agotado")
        return db.execute("INSERT INTO jobs(run,profile_hash,config,status,created,paid) VALUES(?,?,?,'queued',?,?)",
                          (rid,digest,payload,stamp,int(paid))).lastrowid

    def request_regression(self, tenant, kind, slug, tag, baseline, config_hash=None):
        """Encola una regresión. La misma etiqueta devuelve la misma fila: reintentar no duplica."""
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT * FROM regressions WHERE tenant=? AND kind=? AND slug=? AND tag=?",
                             (tenant,kind,slug,tag)).fetchone()
            if old:
                return dict(old)
            if baseline is not None and not db.execute("SELECT 1 FROM regressions WHERE id=? AND tenant=?",
                                                       (baseline,tenant)).fetchone():
                raise LookupError("Referencia desconocida")
            stamp = now()
            rid = db.execute("""INSERT INTO regressions(tenant,kind,slug,tag,baseline,status,created,updated,config_hash)
                VALUES(?,?,?,?,?,'queued',?,?,?)""",(tenant,kind,slug,tag,baseline,stamp,stamp,config_hash)).lastrowid
            return dict(db.execute("SELECT * FROM regressions WHERE id=?",(rid,)).fetchone())

    def label(self, tenant, run_ids, task_verified):
        """Etiqueta humana de resultado verificado. La evidencia archivada no cambia (I-1):
        cambia la proyección `runs.task_verified`, y la etiqueta queda en `labels`."""
        stamp, labeled, unknown = now(), [], []
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            for run_id in dict.fromkeys(run_ids):
                if db.execute("UPDATE runs SET task_verified=? WHERE tenant=? AND run_id=?",
                              (int(task_verified),tenant,run_id)).rowcount:
                    db.execute("""INSERT INTO labels(tenant,run_id,task_verified,labeled_at) VALUES(?,?,?,?)
                        ON CONFLICT(tenant,run_id) DO UPDATE SET task_verified=excluded.task_verified,
                        labeled_at=excluded.labeled_at""",(tenant,run_id,int(task_verified),stamp))
                    labeled.append(run_id)
                else:
                    unknown.append(run_id)
        return {"labeled":labeled,"unknown":unknown}

    def work_one(self):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            # Una respuesta pagada perdida no se reintenta automáticamente.
            db.execute("""UPDATE jobs SET status='error',claim=NULL WHERE status='running' AND lease<? AND paid=1""",(time.time(),))
            job = db.execute("""SELECT j.*,r.raw FROM jobs j JOIN runs r ON j.run=r.id
                WHERE j.status='queued' OR (j.status='running' AND j.lease<? AND j.paid=0) ORDER BY j.id LIMIT 1""",(time.time(),)).fetchone()
            if not job:
                return False
            claim = uuid.uuid4().hex
            db.execute("UPDATE jobs SET status='running',claim=?,lease=? WHERE id=?",(claim,time.time()+180,job["id"]))
        try:
            cfg = json.loads(job["config"])
            results, usage = evaluate_record(job["raw"],Profile.model_validate(cfg["profile"]),cfg["judge"])
            status = "done"
        except Exception:
            status, results, usage = "error", [], None
        with self.connection() as db:
            db.execute("UPDATE jobs SET status=?,results=?,evaluator_usage=?,claim=NULL WHERE id=? AND claim=?",
                       (status,canonical(results),canonical(usage),job["id"],claim))
        return True


def database():
    return Store(os.getenv("EVAL_DB",".runtime/evals.sqlite3"))
