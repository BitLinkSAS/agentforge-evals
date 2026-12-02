"""La imagen que usa el overlay de infra (docker-compose.evals.yml)."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Imagen(unittest.TestCase):
    def test_los_esquemas_del_contrato_viajan_en_la_imagen_junto_al_codigo(self):
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("COPY contracts ./contracts", dockerfile)
        self.assertIn("pip install -e .", dockerfile)
        self.assertNotIn("contracts", (ROOT / ".dockerignore").read_text(encoding="utf-8"))

    def test_el_diario_de_regresiones_vive_en_el_volumen_y_no_en_la_raiz_de_solo_lectura(self):
        """El overlay monta la raíz de solo lectura: eval-regress tiene que escribir
        su diario en /data, que es el volumen."""
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("EVALS_JOURNAL_DIR=/data/regresiones", dockerfile)

    def test_corre_sin_privilegios_y_sin_secretos_en_la_imagen(self):
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("USER evals", dockerfile)
        ignored = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
        for path in (".env*", ".runtime", ".venv"):
            self.assertIn(path, ignored)


if __name__ == "__main__":
    unittest.main()
