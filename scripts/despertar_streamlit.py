"""
Abre el dashboard de Streamlit Community Cloud con un navegador real (Chromium sin
pantalla) para que cuente como visita. Si la app esta dormida, pulsa el boton para
despertarla y espera a que cargue.

Lo ejecuta .github/workflows/keepalive.yml. En local:
    pip install playwright && playwright install chromium
    python scripts/despertar_streamlit.py [URL]
"""
from __future__ import annotations

import os
import sys

from playwright.sync_api import TimeoutError as PWTimeout
from playwright.sync_api import sync_playwright

URL = (sys.argv[1] if len(sys.argv) > 1 else os.getenv("STREAMLIT_APP_URL", "")).strip() or \
    "https://b2b-sales-analytics-wvsq29jzdd7xz7vjy5mmaf.streamlit.app/"
TEXTO_APP = "B2B Sales Analytics"  # titulo que muestra la app cuando ya cargo


def app_cargada(page) -> bool:
    # La app corre dentro de un iframe; se busca el titulo en todos los frames
    for frame in page.frames:
        try:
            if frame.get_by_text(TEXTO_APP, exact=False).first.is_visible(timeout=1000):
                return True
        except Exception:
            pass
    return False


def main() -> int:
    with sync_playwright() as p:
        navegador = p.chromium.launch()
        page = navegador.new_page()
        print(f"Abriendo {URL}")
        page.goto(URL, wait_until="domcontentloaded", timeout=90_000)

        boton = page.get_by_role("button", name="get this app back up", exact=False)
        try:
            boton.wait_for(state="visible", timeout=15_000)
            print("La app estaba dormida: pulsando el boton para despertarla")
            boton.click()
        except PWTimeout:
            print("La app estaba despierta")

        # Esperar hasta 3 minutos a que la app termine de cargar (incluye la consulta a Supabase)
        for _ in range(36):
            if app_cargada(page):
                print("OK: la app cargo correctamente")
                navegador.close()
                return 0
            page.wait_for_timeout(5_000)

        page.screenshot(path="streamlit_keepalive.png", full_page=True)
        print("ERROR: la app no cargo a tiempo (ver streamlit_keepalive.png)")
        navegador.close()
        return 1


if __name__ == "__main__":
    sys.exit(main())
