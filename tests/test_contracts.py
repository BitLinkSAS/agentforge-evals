"""Los esquemas publicados en contracts/ son el contrato entre AgentForge y evals.

Cada regla del contrato tiene aquí un caso negativo: un esquema que acepta lo
que el documento prohíbe no protege nada, y eso sólo se ve intentándolo.
"""
import copy
import json
from pathlib import Path
import unittest

import yaml
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = ROOT / "contracts" / "schemas"
ORG = "0a0a0a0a-0000-4000-8000-00000000000a"
TENANT = ROOT / "examples" / "bundles" / "tenants" / ORG


def registry():
    resources = []
    for path in SCHEMAS.glob("*.schema.json"):
        schema = json.loads(path.read_text(encoding="utf-8"))
        resources.append((schema["$id"], Resource.from_contents(schema)))
    return Registry().with_resources(resources)


def validator(name):
    schema = json.loads((SCHEMAS / f"{name}.schema.json").read_text(encoding="utf-8"))
    return Draft202012Validator(schema, registry=registry(), format_checker=Draft202012Validator.FORMAT_CHECKER)


def load(path):
    text = path.read_text(encoding="utf-8")
    return yaml.safe_load(text) if path.suffix in (".yaml", ".yml") else json.loads(text)


class EsquemasPublicados(unittest.TestCase):
    def test_cada_esquema_es_un_json_schema_2020_12_valido_con_id_propio(self):
        names = sorted(p.name for p in SCHEMAS.glob("*.schema.json"))
        for required in ("agent", "team", "handoffs", "lock", "tool-http", "tool-mcp", "knowledge",
                         "agent-card", "evalset", "eval-config", "token-claims", "ejecutar-caso",
                         "evidence"):
            self.assertIn(f"{required}.schema.json", names)
        ids = set()
        for name in names:
            schema = json.loads((SCHEMAS / name).read_text(encoding="utf-8"))
            Draft202012Validator.check_schema(schema)
            self.assertTrue(schema["$id"].startswith("https://contracts.agentforge.bitlink.com.co/"))
            self.assertNotIn(schema["$id"], ids)
            ids.add(schema["$id"])


class EjemplosValidos(unittest.TestCase):
    """Los ejemplos de examples/bundles son la referencia ejecutable del contrato."""

    def assertValid(self, schema, document, where):
        errors = sorted(validator(schema).iter_errors(document), key=str)
        self.assertEqual([], [e.message for e in errors], where)

    def test_las_carpetas_de_ejemplo_cumplen_cada_esquema(self):
        agents = sorted((TENANT / "agents").iterdir())
        self.assertGreaterEqual(len(agents), 3)
        for agent in agents:
            self.assertValid("agent", load(agent / "agent.yaml"), agent.name)
            self.assertValid("lock", load(agent / "manifest.lock.json"), agent.name)
            self.assertValid("agent-card", load(agent / "agent-card.json"), agent.name)
            for tool in (agent / "tools" / "http").glob("*.yaml"):
                self.assertValid("tool-http", load(tool), str(tool))
            if (agent / "tools" / "mcp.yaml").exists():
                self.assertValid("tool-mcp", load(agent / "tools" / "mcp.yaml"), agent.name)
            for kb in (agent / "knowledge").glob("*.yaml"):
                self.assertValid("knowledge", load(kb), str(kb))
            for dataset in (agent / "evals").glob("*.evalset.json"):
                self.assertValid("evalset", load(dataset), str(dataset))
            if (agent / "evals" / "eval_config.yaml").exists():
                self.assertValid("eval-config", load(agent / "evals" / "eval_config.yaml"), agent.name)
        team = TENANT / "teams" / "mesa-de-ayuda"
        self.assertValid("team", load(team / "team.yaml"), "team")
        self.assertValid("handoffs", load(team / "handoffs.yaml"), "handoffs")
        self.assertValid("lock", load(team / "manifest.lock.json"), "team lock")
        self.assertValid("evalset", load(team / "evals" / "enrutamiento.evalset.json"), "team evalset")

    def test_un_conjunto_dorado_exportado_por_la_api_es_un_evalset_valido(self):
        # Forma exacta de agents/evaluation/schema.py: {meta, casos} y nada más.
        legado = {"meta": {"autor": "Equipo", "material": "Manual", "fecha": "2026-11-30"},
                  "casos": [{"id": "c1", "question": "¿Horario?", "expected_answer": "8 a 5",
                             "should_abstain": False, "must_cite": True, "expected_pages": [3],
                             "expected_tools": ["search_knowledge"], "category": "faq", "notes": "",
                             "expected_effect": {"type": "lead", "fields": {"email": "a@b.co"}}}]}
        self.assertValid("evalset", legado, "legado")


class ReglasDelContrato(unittest.TestCase):
    def setUp(self):
        self.agent = load(TENANT / "agents" / "soporte" / "agent.yaml")

    def assertInvalid(self, schema, document):
        self.assertTrue(list(validator(schema).iter_errors(document)), f"{schema} aceptó un documento prohibido")

    def test_una_clave_desconocida_en_el_manifiesto_se_rechaza_en_vez_de_ignorarse(self):
        doc = copy.deepcopy(self.agent)
        doc["sistem_prompt"] = "typo que apagaría un chequeo en silencio"
        self.assertInvalid("agent", doc)

    def test_toda_herramienta_declara_su_efecto(self):
        doc = copy.deepcopy(self.agent)
        del doc["tools"][0]["effect"]
        self.assertInvalid("agent", doc)
        doc["tools"][0]["effect"] = "maybe"
        self.assertInvalid("agent", doc)

    def test_el_slug_es_apto_para_nombre_de_carpeta(self):
        doc = copy.deepcopy(self.agent)
        doc["slug"] = "../otro-tenant"
        self.assertInvalid("agent", doc)

    def test_el_prompt_vive_en_agents_md_y_no_dentro_del_manifiesto(self):
        doc = copy.deepcopy(self.agent)
        doc["instructions"] = {"path": "prompts/otro.md"}
        self.assertInvalid("agent", doc)

    def test_las_credenciales_de_una_herramienta_http_solo_viajan_como_referencia(self):
        tool = load(TENANT / "agents" / "soporte" / "tools" / "http" / "crear-ticket.yaml")
        doc = copy.deepcopy(tool)
        doc["auth"] = {"token": "valor-en-claro"}
        self.assertInvalid("tool-http", doc)
        doc = copy.deepcopy(tool)
        doc["headers"] = {"Authorization": "Bearer abc"}
        self.assertInvalid("tool-http", doc)

    def test_el_hash_de_configuracion_tiene_forma_fija(self):
        lock = load(TENANT / "agents" / "soporte" / "manifest.lock.json")
        lock["config_hash"] = "md5:abc"
        self.assertInvalid("lock", lock)

    def test_un_token_es_de_una_organizacion_o_de_plataforma_nunca_ambos_ni_ninguno(self):
        base = {"iss": "https://api.agentforge.local/o", "aud": "agentforge-evals", "sub": "u1",
                "iat": 1, "exp": 301, "jti": "j1", "role": "admin", "scope": ["evals:read"]}
        validator("token-claims").validate({**base, "org": ORG})
        validator("token-claims").validate({**base, "platform": True, "role": "platform_admin",
                                           "scope": ["evals:read", "evals:admin"]})
        self.assertInvalid("token-claims", {**base, "org": ORG, "platform": True})
        # El rol de plataforma no se presta a un token de cliente.
        self.assertInvalid("token-claims", {**base, "org": ORG, "role": "platform_admin"})
        self.assertInvalid("token-claims", base)
        self.assertInvalid("token-claims", {**base, "org": ORG, "scope": ["evals:write"]})
        self.assertInvalid("token-claims", {**base, "org": ORG, "aud": "agentforge-sentinel"})
        # Un cliente nunca recibe el alcance de administración.
        self.assertInvalid("token-claims", {**base, "org": ORG, "scope": ["evals:admin"]})

    def test_ejecutar_un_caso_exige_simulacion_de_efectos(self):
        request = {"agent_id": "1b1b1b1b-0000-4000-8000-000000000001", "case_id": "c1",
                   "dataset_version": "sha256:" + "0" * 64,
                   "config_hash": "sha256:" + "1" * 64, "turns": ["Hola"], "simulate_effects": True}
        validator("ejecutar-caso").validate({"request": request})
        self.assertInvalid("ejecutar-caso", {"request": {**request, "simulate_effects": False}})
        self.assertInvalid("ejecutar-caso", {"request": {**request, "turns": []}})
        both = {**request, "team_id": "1b1b1b1b-0000-4000-8000-000000000009"}
        self.assertInvalid("ejecutar-caso", {"request": both})


class FormatosVerificados(unittest.TestCase):
    """Sin los validadores de formato instalados, jsonschema acepta cualquier
    cadena como date-time o uri aunque el esquema lo pida: la regla existiría
    sólo en papel."""

    def test_una_fecha_o_una_uri_mal_formadas_se_rechazan_de_verdad(self):
        common = validator("common")
        procedencia = {"source": "agentforge-api", "exported_at": "ayer por la tarde"}
        sub = Draft202012Validator(common.schema["$defs"]["generatedFrom"], registry=registry(),
                                   format_checker=Draft202012Validator.FORMAT_CHECKER)
        self.assertFalse(sub.is_valid(procedencia))
        claims = Draft202012Validator({"format": "uri"}, format_checker=Draft202012Validator.FORMAT_CHECKER)
        self.assertFalse(claims.is_valid("no es una uri"))


class VectoresDeHuella(unittest.TestCase):
    """Django y evals calculan config_hash por separado: los vectores los atan."""

    def test_los_vectores_publicados_coinciden_con_la_implementacion_de_referencia(self):
        from eval_ma.bundles import canonical_hash
        vectors = json.loads((ROOT / "contracts" / "vectores" / "config_hash.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(vectors), 3)
        for vector in vectors:
            self.assertEqual(canonical_hash(vector["material"]), vector["config_hash"], vector["nombre"])


if __name__ == "__main__":
    unittest.main()
