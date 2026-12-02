from io import StringIO
import json
from pathlib import Path
import unittest
from uuid import uuid4

from eval_ma.backup import backup
from eval_ma.calibration import compare
from eval_ma.contracts import Profile
from eval_ma.store import Store
from scripts.export_ratings import export

ROOT = Path(__file__).resolve().parents[1]
PROFILE = "0"*64
METRIC = "judged_groundedness"


def label(n, gold="fail", **extra):
    return {"run_id":str(n),"conversation_id":str(n),"sha256":f"{n:064x}","split":"validation",
            "label":gold,"dataset_version":"sintetica-1","metric":METRIC,**extra}


def prediction(n, score, state="scored"):
    return {"run":{"run_id":str(n),"sha256":f"{n:064x}"},
            "jobs":[{"profile_hash":PROFILE,"status":"done","results":[{"metric":METRIC,"state":state,"score":score}]}]}


class Calibracion(unittest.TestCase):
    def test_abstencion_y_ambiguos_conservan_sus_denominadores(self):
        gold = [label(1),label(2),label(3,"pass"),label(4,"ambiguous"),label(5),label(6,"unreviewed")]
        ratings = [prediction(1,0),prediction(2,1),prediction(3,0),prediction(4,1),prediction(5,None,"abstained")]
        repeat = [prediction(1,1),prediction(5,None,"evaluation_error")]
        result = compare(gold,[ratings,repeat],PROFILE,METRIC,.5)
        s = result["replicas"][0]
        self.assertEqual((s["tp"],s["fn"],s["fp"],s["tn"]),(1,1,1,0))
        self.assertEqual((s["coverage_on_adjudicated"],s["failure_precision"],s["failure_recall_on_scored"]),(.75,.5,.5))
        self.assertEqual(s["failure_detection_all_gold"],1/3)
        self.assertEqual(s["predictions"]["not_exported"],1)
        self.assertEqual(result["repeatability"][0],{"replicas":[1,2],"holdout":6,"paired":1,"same":0,"agreement_on_paired":0})
        self.assertEqual(s["strata"]["risk"]["(sin etiqueta)"]["sample"],6)

    def test_rechaza_huellas_cruzadas_particiones_y_metricas(self):
        row = prediction(1,1)
        for labels, rows in (([label(1),label(2,split="tune",conversation_id="1")],[row]),
                             ([label(1,sha256="a"*64)],[row]),([label(1)],[row,row]),
                             ([label(1,metric="otra")],[row]),([label(1)],[prediction(1,0,"missing_evidence")])):
            with self.subTest(labels=labels), self.assertRaises(ValueError):
                compare(labels,[rows],PROFILE,METRIC,.5)

    def test_sin_casos_puntuados_mantiene_incertidumbre(self):
        s = compare([label(1)],[[]],PROFILE,METRIC,.5)["replicas"][0]
        self.assertIsNone(s["agreement"])
        self.assertIsNone(s["failure_recall_on_scored"])
        self.assertEqual(s["failure_detection_all_gold"],0)
        self.assertIsNone(s["cohen_kappa"])

    def test_copia_no_sobrescribe_y_exportacion_acotada(self):
        path = ROOT/".runtime"/"tests"/(uuid4().hex+".sqlite")
        target = path.with_suffix(".backup")
        self.addCleanup(path.unlink,missing_ok=True)
        self.addCleanup(target.unlink,missing_ok=True)
        store = Store(path)
        for org in ("a","b"):
            raw = json.dumps({"schema_version":1,"run_id":org,"instructions":"contenido privado"}).encode()
            store.ingest(org,"historical",raw,1,1,Profile())
        store.work_one()
        backup(path,target)
        with self.assertRaises(FileExistsError):
            backup(path,target)
        buffer = StringIO()
        export(target,"a",buffer)
        detail = json.loads(buffer.getvalue())
        self.assertEqual(detail["run"]["run_id"],"a")
        self.assertNotIn("contenido privado",buffer.getvalue())
        self.assertNotIn("reason",buffer.getvalue())
        self.assertEqual(detail["jobs"][0]["status"],"done")
