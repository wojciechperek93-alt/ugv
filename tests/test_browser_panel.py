"""Test przeglądarkowy panelu demo (Playwright/Chromium headless).

Wymaga: pip install playwright && playwright install chromium.
Bez Playwright: SKIP (nie udaje sukcesu). Uruchamia serwer demo na
wolnym porcie, robi autentyczne zrzuty docs/ui/ (desktop/ściana,
sterowanie, telefon) i testuje deadman: zwolnienie przycisku,
przełączenie zakładki i utratę połączenia zatrzymują pojazd.
"""
import json, subprocess, sys, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).parent.parent
PORT = 18081
BASE = f"http://127.0.0.1:{PORT}"


def status():
    with urllib.request.urlopen(BASE + "/api/status", timeout=5) as r:
        return json.loads(r.read())


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("SKIP: brak playwright (pip install playwright && "
              "playwright install chromium)")
        return 0
    srv = subprocess.Popen(
        [sys.executable, str(ROOT / "operator/server.py"),
         "--host", "127.0.0.1", "--port", str(PORT)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                status(); break
            except Exception:
                time.sleep(0.2)
        out = ROOT / "docs/ui"; out.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1600, "height": 900})
            page.goto(BASE + "/")
            page.wait_for_timeout(2500)
            assert "DEMO" in page.inner_text("body").upper()
            page.screenshot(path=str(out / "panel-desktop.png"))
            page.click("#tab-Sterowanie")
            page.wait_for_timeout(600)
            page.screenshot(path=str(out / "panel-sterowanie.png"))
            btn = page.locator("button", has_text="▲").first
            box = btn.bounding_box()
            page.mouse.move(box["x"] + box["width"] / 2,
                            box["y"] + box["height"] / 2)
            page.mouse.down()
            page.wait_for_timeout(700)
            moving = status()["speed_ms"]
            page.mouse.up()                      # zwolnienie deadman
            page.wait_for_timeout(900)
            stopped = status()["speed_ms"]
            assert abs(stopped) < 0.05, (moving, stopped)
            # przełączenie zakładki podczas trzymania
            page.mouse.down(); page.wait_for_timeout(500)
            page.click("#tab-Status")
            page.mouse.up(); page.wait_for_timeout(900)
            assert abs(status()["speed_ms"]) < 0.05
            # utrata połączenia: offline -> deadman stop, brak nadawania
            page.click("#tab-Sterowanie"); page.wait_for_timeout(400)
            btn = page.locator("button", has_text="▲").first
            box = btn.bounding_box()
            page.mouse.move(box["x"] + box["width"] / 2,
                            box["y"] + box["height"] / 2)
            page.mouse.down(); page.wait_for_timeout(500)
            page.context.set_offline(True)
            page.wait_for_timeout(900)
            page.mouse.up()
            page.context.set_offline(False)
            page.wait_for_timeout(900)
            assert abs(status()["speed_ms"]) < 0.05
            # telefon
            phone = browser.new_page(
                viewport={"width": 390, "height": 844},
                device_scale_factor=2, is_mobile=True)
            phone.goto(BASE + "/")
            phone.wait_for_timeout(2000)
            phone.screenshot(path=str(out / "panel-telefon.png"))
            browser.close()
        print("browser panel: OK (zrzuty docs/ui/, deadman release/tab/"
              "offline stop)")
        return 0
    finally:
        srv.terminate()


if __name__ == "__main__":
    raise SystemExit(main())
