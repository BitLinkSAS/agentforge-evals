"""Quién ve qué: el cliente sólo lo suyo, la plataforma todo y nunca escribe.

La organización sale siempre de la credencial, nunca del cuerpo ni de un
parámetro elegido por el cliente (I-2 de AgentForge).
"""
import json
from pathlib import Path
import time
from uuid import uuid4
import unittest

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt
from jwt.algorithms import RSAAlgorithm

from eval_ma.api import create_app
from eval_ma.auth import service_token
from eval_ma.store import Store

ROOT = Path(__file__).resolve().parents[1]
SEED = "semilla-de-prueba-con-longitud-suficiente-0123456789"
ISSUER = "https://api.agentforge.test/o"
ORG_A = "0a0a0a0a-0000-4000-8000-00000000000a"
ORG_B = "0b0b0b0b-0000-4000-8000-00000000000b"


def keypair(kid):
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = json.loads(RSAAlgorithm.to_jwk(private.public_key()))
    return private, {**public, "kid": kid, "use": "sig", "alg": "RS256"}


KEY, JWK = keypair("k1")
STRANGER, _ = keypair("k1")


class Acceso(unittest.TestCase):
    def setUp(self):
        path = ROOT / ".runtime" / "tests" / (uuid4().hex + ".sqlite")
        self.addCleanup(path.unlink, missing_ok=True)
        app = create_app(Store(path), keys={}, sample_rate=1, daily_cap=10,
                         token_seed=SEED, jwt_issuer=ISSUER, jwks={"keys": [JWK]})
        self.client = self.enterContext(TestClient(app))
        self.run_a = self.ingest(ORG_A, "a-1")
        self.run_b = self.ingest(ORG_B, "b-1")

    def ingest(self, org, run_id):
        raw = json.dumps({"schema_version": 1, "run_id": run_id, "agent_id": "agente"}).encode()
        reply = self.client.post("/v1/runs", params={"mode": "historical"}, content=raw,
                                 headers={"Authorization": "Bearer " + service_token(SEED, "ingest", org),
                                          "Content-Type": "application/json"})
        self.assertEqual(reply.status_code, 202, reply.text)
        return reply.json()["id"]

    def bearer(self, key=KEY, **claims):
        now = int(time.time())
        body = {"iss": ISSUER, "aud": "agentforge-evals", "sub": "u1", "iat": now, "exp": now + 300,
                "jti": uuid4().hex, "role": "viewer", "scope": ["evals:read"], **claims}
        body = {k: v for k, v in body.items() if v is not None}
        return {"Authorization": "Bearer " + jwt.encode(body, key, algorithm="RS256", headers={"kid": "k1"})}

    def get(self, path, headers, **params):
        return self.client.get(path, headers=headers, params=params)

    # -- servicio --------------------------------------------------------

    def test_el_token_de_servicio_identifica_su_organizacion_y_no_sirve_para_otra(self):
        token = service_token(SEED, "ingest", ORG_A)
        forged = token.replace(ORG_A, ORG_B)
        self.assertEqual(self.get("/v1/runs", {"Authorization": "Bearer " + forged}).status_code, 401)
        own = self.get("/v1/runs", {"Authorization": "Bearer " + token}).json()["items"]
        self.assertEqual([r["run_id"] for r in own], ["a-1"])

    def test_el_token_para_ejecutar_casos_no_sirve_para_ingerir(self):
        token = service_token(SEED, "run", ORG_A)
        reply = self.client.post("/v1/runs", params={"mode": "historical"}, content=b'{"schema_version":1,"run_id":"x"}',
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        self.assertEqual(reply.status_code, 401)

    def test_los_vectores_de_derivacion_publicados_coinciden(self):
        vectors = json.loads((ROOT / "contracts" / "vectores" / "service_token.json").read_text(encoding="utf-8"))
        for vector in vectors:
            self.assertEqual(service_token(vector["seed"], vector["purpose"], vector["org"]), vector["token"])

    # -- cliente ---------------------------------------------------------

    def test_el_cliente_ve_solo_las_ejecuciones_de_su_organizacion(self):
        headers = self.bearer(org=ORG_A)
        items = self.get("/v1/runs", headers).json()["items"]
        self.assertEqual([r["run_id"] for r in items], ["a-1"])
        self.assertEqual(self.get("/v1/summary", headers).json()["total"], 1)
        # Con acceso a evidencia, una ejecución ajena no existe para el cliente.
        full = self.bearer(org=ORG_A, role="owner", scope=["evals:read", "evals:evidence"])
        for path in (f"/v1/runs/{self.run_b}", f"/v1/runs/{self.run_b}/evidence"):
            self.assertEqual(self.get(path, full).status_code, 404)

    def test_el_cliente_no_puede_elegir_otra_organizacion_por_parametro(self):
        reply = self.get("/v1/runs", self.bearer(org=ORG_A), org=ORG_B)
        self.assertEqual(reply.status_code, 403)

    def test_sin_alcance_de_evidencia_el_cliente_ve_agregados_pero_no_el_original(self):
        headers = self.bearer(org=ORG_A)
        self.assertEqual(self.get(f"/v1/runs/{self.run_a}", headers).status_code, 403)
        self.assertEqual(self.get(f"/v1/runs/{self.run_a}/evidence", headers).status_code, 403)
        full = self.bearer(org=ORG_A, role="admin", scope=["evals:read", "evals:evidence"])
        self.assertEqual(self.get(f"/v1/runs/{self.run_a}/evidence", full).status_code, 200)
        self.assertEqual(self.get(f"/v1/runs/{self.run_a}", full).status_code, 200)

    def test_un_token_de_lectura_no_escribe(self):
        headers = {**self.bearer(org=ORG_A, role="owner", scope=["evals:read", "evals:evidence"]),
                   "Content-Type": "application/json"}
        reply = self.client.post("/v1/runs", params={"mode": "historical"},
                                 content=b'{"schema_version":1,"run_id":"x"}', headers=headers)
        self.assertEqual(reply.status_code, 403)
        self.assertEqual(self.client.post(f"/v1/runs/{self.run_a}/evaluations", json={}, headers=headers).status_code, 403)

    def test_tokens_caducados_ajenos_o_de_otra_audiencia_se_rechazan(self):
        now = int(time.time())
        for headers in (self.bearer(org=ORG_A, iat=now - 900, exp=now - 600),
                        self.bearer(org=ORG_A, aud="agentforge-sentinel"),
                        self.bearer(org=ORG_A, iss="https://otro.example/o"),
                        self.bearer(key=STRANGER, org=ORG_A),
                        self.bearer(org=ORG_A, iat=now, exp=now + 86400)):
            self.assertEqual(self.get("/v1/runs", headers).status_code, 401)

    # -- plataforma ------------------------------------------------------

    def test_la_plataforma_ve_todas_las_organizaciones_y_puede_acotar_una(self):
        headers = self.bearer(platform=True, role="platform_admin",
                              scope=["evals:read", "evals:evidence", "evals:admin"])
        everything = self.get("/v1/runs", headers).json()["items"]
        self.assertEqual(sorted((r["tenant"], r["run_id"]) for r in everything),
                         [(ORG_A, "a-1"), (ORG_B, "b-1")])
        only_b = self.get("/v1/runs", headers, org=ORG_B).json()["items"]
        self.assertEqual([r["run_id"] for r in only_b], ["b-1"])
        self.assertEqual(self.get(f"/v1/runs/{self.run_b}/evidence", headers).status_code, 200)
        self.assertEqual(self.get("/v1/summary", headers).json()["total"], 2)
        self.assertEqual(self.get("/v1/operations", headers).status_code, 200)

    def test_la_plataforma_nunca_escribe_en_datos_de_un_cliente(self):
        headers = {**self.bearer(platform=True, role="platform_admin", scope=["evals:read", "evals:admin"]),
                   "Content-Type": "application/json"}
        reply = self.client.post("/v1/runs", params={"mode": "historical"},
                                 content=b'{"schema_version":1,"run_id":"x"}', headers=headers)
        self.assertEqual(reply.status_code, 403)
        self.assertEqual(self.client.post(f"/v1/runs/{self.run_b}/evaluations", json={}, headers=headers).status_code, 403)


if __name__ == "__main__":
    unittest.main()
