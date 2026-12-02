"""La carpeta del agente: lo que evals acepta leer y lo que rechaza.

Las carpetas las genera la API desde Django; evals nunca las edita. Por eso
cualquier discrepancia (lock que no casa, secreto en claro, carpeta de otra
organización) es un error de la exportación y se rechaza entera.
"""
from pathlib import Path
import shutil
import tempfile
import unittest

import yaml

from eval_ma.bundles import BundleError, load_agent, load_team, refresh_lock, scan_secrets

ROOT = Path(__file__).resolve().parents[1]
ORG = "0a0a0a0a-0000-4000-8000-00000000000a"
OTRA = "0b0b0b0b-0000-4000-8000-00000000000b"
SOURCE = ROOT / "examples" / "bundles" / "tenants"


class Copia(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        shutil.copytree(SOURCE, self.tmp / "tenants")
        self.tenant = self.tmp / "tenants" / ORG
        self.soporte = self.tenant / "agents" / "soporte"
        self.team = self.tenant / "teams" / "mesa-de-ayuda"

    def edit_yaml(self, path, change):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


class CargaDeAgente(Copia):
    def test_la_carpeta_exportada_carga_y_su_huella_coincide_con_el_lock(self):
        agent = load_agent(self.soporte)
        self.assertEqual(agent.organization_id, ORG)
        self.assertEqual(agent.slug, "soporte")
        self.assertRegex(agent.config_hash, r"^sha256:[0-9a-f]{64}$")
        self.assertIn("Eres el agente de soporte", agent.instructions)
        self.assertEqual({t["name"]: t["effect"] for t in agent.tools}["crear_ticket"], "write")
        self.assertTrue(agent.evalsets)

    def test_cambiar_el_prompt_cambia_la_version_y_el_lock_viejo_deja_de_valer(self):
        before = load_agent(self.soporte).config_hash
        prompt = self.soporte / "AGENTS.md"
        prompt.write_text(prompt.read_text(encoding="utf-8") + "\nResponde siempre en verso.\n", encoding="utf-8")
        with self.assertRaisesRegex(BundleError, "manifest.lock.json"):
            load_agent(self.soporte)
        refresh_lock(self.soporte)
        self.assertNotEqual(load_agent(self.soporte).config_hash, before)

    def test_la_fecha_de_exportacion_y_los_conjuntos_de_evaluacion_no_son_parte_de_la_version(self):
        before = load_agent(self.soporte).config_hash
        self.edit_yaml(self.soporte / "agent.yaml",
                       lambda d: d["generated_from"].update(exported_at="2030-01-01T00:00:00Z"))
        dataset = next((self.soporte / "evals").glob("*.evalset.json"))
        dataset.write_text(dataset.read_text(encoding="utf-8").replace("¿", "¿ "), encoding="utf-8")
        self.assertEqual(load_agent(self.soporte).config_hash, before)

    def test_los_finales_de_linea_de_windows_no_cambian_la_huella(self):
        before = load_agent(self.soporte).config_hash
        prompt = self.soporte / "AGENTS.md"
        prompt.write_bytes(prompt.read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(load_agent(self.soporte).config_hash, before)

    def test_un_secreto_en_claro_rechaza_la_carpeta_sin_repetir_el_valor(self):
        secreto = "sk-proj-" + "A1b2C3d4E5f6G7h8I9j0" * 2
        self.edit_yaml(self.soporte / "tools" / "http" / "crear-ticket.yaml",
                       lambda d: d.update(description="usa " + secreto))
        refresh_lock(self.soporte, check_secrets=False)
        with self.assertRaises(BundleError) as caught:
            load_agent(self.soporte)
        self.assertIn("crear-ticket.yaml", str(caught.exception))
        self.assertNotIn(secreto, str(caught.exception))

    def test_una_url_con_usuario_y_clave_es_un_secreto(self):
        self.edit_yaml(self.soporte / "tools" / "http" / "crear-ticket.yaml",
                       lambda d: d.update(url="https://bot:hunter2hunter2@tickets.example.com/api"))
        refresh_lock(self.soporte, check_secrets=False)
        with self.assertRaisesRegex(BundleError, "crear-ticket.yaml"):
            load_agent(self.soporte)

    def test_la_organizacion_del_manifiesto_tiene_que_ser_la_de_la_carpeta(self):
        self.edit_yaml(self.soporte / "agent.yaml", lambda d: d.update(organization_id=OTRA))
        refresh_lock(self.soporte)
        with self.assertRaisesRegex(BundleError, "organización"):
            load_agent(self.soporte)

    def test_el_slug_del_manifiesto_tiene_que_ser_el_nombre_de_la_carpeta(self):
        self.edit_yaml(self.soporte / "agent.yaml", lambda d: d.update(slug="ventas"))
        refresh_lock(self.soporte)
        with self.assertRaisesRegex(BundleError, "slug"):
            load_agent(self.soporte)

    def test_la_tarjeta_publica_no_filtra_identificadores_internos(self):
        card = self.soporte / "agent-card.json"
        card.write_text(card.read_text(encoding="utf-8").replace('"name"', f'"x-org": "{ORG}", "name"', 1),
                        encoding="utf-8")
        with self.assertRaisesRegex(BundleError, "agent-card.json"):
            load_agent(self.soporte)

    def test_un_manifiesto_fuera_del_contrato_se_rechaza_con_el_campo(self):
        self.edit_yaml(self.soporte / "agent.yaml", lambda d: d.update(sistem_prompt="x"))
        with self.assertRaisesRegex(BundleError, "sistem_prompt"):
            load_agent(self.soporte)


class VectoresDeSecretos(unittest.TestCase):
    """contracts/vectores/secretos.json ata este escaneo con el de la API."""

    def test_el_escaneo_detecta_y_deja_pasar_exactamente_lo_que_dicen_los_vectores(self):
        import json
        vectors = json.loads((ROOT / "contracts" / "vectores" / "secretos.json").read_text(encoding="utf-8"))
        for linea in vectors["detectar"]:
            with self.subTest(linea=linea), tempfile.TemporaryDirectory() as tmp:
                Path(tmp, "x.yaml").write_text(linea + "\n", encoding="utf-8")
                with self.assertRaises(BundleError):
                    scan_secrets(Path(tmp))
        for linea in vectors["dejar_pasar"]:
            with self.subTest(linea=linea), tempfile.TemporaryDirectory() as tmp:
                Path(tmp, "x.yaml").write_text(linea + "\n", encoding="utf-8")
                scan_secrets(Path(tmp))


class CargaDeEquipo(Copia):
    def test_el_equipo_resuelve_sus_miembros_y_su_huella_los_incluye(self):
        team = load_team(self.team)
        self.assertEqual(team.supervisor.slug, "recepcion")
        self.assertEqual(sorted(m.slug for m in team.members), ["facturacion", "soporte"])
        self.assertIn(("recepcion", "soporte"), team.edges)

    def test_cambiar_el_prompt_de_un_miembro_cambia_la_version_del_equipo(self):
        before = load_team(self.team).config_hash
        prompt = self.soporte / "AGENTS.md"
        prompt.write_text(prompt.read_text(encoding="utf-8") + "\nOtra regla.\n", encoding="utf-8")
        refresh_lock(self.soporte)
        # El equipo fijó la versión anterior del miembro: debe notarse.
        with self.assertRaisesRegex(BundleError, "soporte"):
            load_team(self.team)
        refresh_lock(self.team)
        self.assertNotEqual(load_team(self.team).config_hash, before)

    def test_un_miembro_de_otra_organizacion_no_puede_entrar_al_equipo(self):
        otro = self.tmp / "tenants" / OTRA / "agents"
        otro.mkdir(parents=True)
        shutil.copytree(self.soporte, otro / "soporte")
        self.edit_yaml(otro / "soporte" / "agent.yaml", lambda d: d.update(organization_id=OTRA))
        refresh_lock(otro / "soporte")
        self.edit_yaml(self.team / "team.yaml", lambda d: d["members"][0].update(
            config_path=f"../../../{OTRA}/agents/soporte"))
        with self.assertRaisesRegex(BundleError, "organización"):
            load_team(self.team)

    def test_un_traspaso_hacia_un_agente_que_no_es_del_equipo_se_rechaza(self):
        self.edit_yaml(self.team / "handoffs.yaml",
                       lambda d: d["edges"].append({"from": "recepcion", "to": "intruso", "when": "nunca"}))
        refresh_lock(self.team)
        with self.assertRaisesRegex(BundleError, "intruso"):
            load_team(self.team)

    def test_el_supervisor_y_los_traspasos_dan_las_rutas_validas_para_la_metrica_causal(self):
        team = load_team(self.team)
        references = team.references_for(next(c for c in team.cases if c["id"] == "ruta-factura"))
        self.assertEqual(references["expected_path"], ["recepcion", "facturacion"])
        self.assertIn(["recepcion", "facturacion"], references["handoff_edges"])


if __name__ == "__main__":
    unittest.main()
