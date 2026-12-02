"""Extrae predicciones de una copia SQLite local para una organización, sin texto de trazas."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys


def export(database, org, output):
    with closing(sqlite3.connect(database.resolve(strict=True).as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("BEGIN")
        sql = """SELECT r.id,r.run_id,r.sha256,j.profile_hash,j.status,j.results
                 FROM runs r LEFT JOIN jobs j ON j.run=r.id WHERE r.tenant=? ORDER BY r.id,j.id"""
        previous = None
        row = None
        for rid, run_id, digest, profile, status, results in db.execute(sql,(org,)):
            if rid != previous:
                if row is not None:
                    print(json.dumps(row),file=output)
                row = {"run":{"run_id":run_id,"sha256":digest},"jobs":[]}
                previous = rid
            if profile is not None:
                scores = [{key:v[key] for key in ("metric","state","score","version")} for v in json.loads(results)]
                row["jobs"].append({"profile_hash":profile,"status":status,"results":scores})
        if row is not None:
            print(json.dumps(row),file=output)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database",type=Path)
    parser.add_argument("--org",required=True)
    parser.add_argument("--output",type=Path,required=True,help="Archivo JSONL nuevo")
    args = parser.parse_args()
    with args.output.open("x",encoding="utf-8") as stream:
        export(args.database,args.org,stream)
