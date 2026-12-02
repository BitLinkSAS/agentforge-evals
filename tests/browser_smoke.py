"""Con un panel de validación local y --demo activo, recorre datos reales en dos tamaños."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright, expect


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            for width in (1440,390):
                page = browser.new_page(viewport={"width":width,"height":900})
                errors = []
                page.on("pageerror",lambda exc: errors.append(str(exc)))
                page.goto("http://127.0.0.1:3017",wait_until="networkidle")
                expect(page.get_by_role("heading",name="Calidad de los agentes")).to_be_visible()
                expect(page.get_by_role("button",name="devolucion-017")).to_be_visible()
                page.get_by_role("button",name="devolucion-017").click()
                expect(page.get_by_role("heading",name="devolucion-017")).to_be_visible()
                expect(page.get_by_text("Precisión de recuperación",exact=True)).to_be_visible()
                href = page.get_by_role("link",name="Descargar original").get_attribute("href")
                assert page.request.get("http://127.0.0.1:3017"+href).ok
                page.get_by_label("Casos",exact=True).select_option("critical")
                expect(page.get_by_role("button",name="derivacion-024")).to_be_visible()
                expect(page.get_by_role("button",name="devolucion-017")).to_have_count(0)
                page.get_by_label("Casos",exact=True).select_option("")
                page.get_by_role("button",name="Tema oscuro").click()
                expect(page.get_by_role("button",name="Tema claro")).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                assert not errors,errors
                if os.getenv("EVAL_SCREENSHOTS"):
                    dest = Path(os.environ["EVAL_SCREENSHOTS"])
                    dest.mkdir(parents=True,exist_ok=True)
                    page.screenshot(path=dest/f"panel-{width}.png",full_page=True)
                page.close()
        finally:
            browser.close()


if __name__=="__main__":
    main()
