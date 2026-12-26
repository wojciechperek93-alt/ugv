"""Q1 test przeglądarkowy panelu demo (Playwright/Chromium headless).

Ścieżki: start (pulpit ścienny), misja+trasa, alert globalny z innej
zakładki + potwierdzenie offline/resync, utrata sieci, status,
diagnostyka, STOP, telefon, tryb dzień/noc. Zrzuty DEMO do
katalogu tymczasowego (q1-*.png; docs/ui tylko przez
UGV_SCREENSHOT_DIR, plakietka DEMO widoczna w nagłówku).
Bez Playwright: SKIP (nie udaje sukcesu).
"""
import glob, json, os, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).parent.parent
PORT = 18082
BASE = f"http://127.0.0.1:{PORT}"


def screenshot_dir():
    """Katalog zrzutów (ustalenie 16): domyślnie tymczasowy, test nie
    pisze do repo. Odświeżenie docs/ui/ tylko jawnie:
    UGV_SCREENSHOT_DIR=docs/ui python3 tests/<ten test>."""
    env = os.environ.get("UGV_SCREENSHOT_DIR")
    out = Path(env) if env else Path(tempfile.mkdtemp(prefix="ugv-ui-"))
    out.mkdir(parents=True, exist_ok=True)
    return out


def api(path, body=None):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
        method="POST" if body is not None else "GET")
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def launch(pw):
    try:
        return pw.chromium.launch()
    except Exception:
        for exe in sorted(glob.glob(os.path.expanduser(
                "~/.cache/ms-playwright/chromium-*/chrome-linux64/chrome"))):
            return pw.chromium.launch(executable_path=exe)
        raise


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("SKIP: brak playwright (pip install playwright && "
              "playwright install chromium)")
        return 0
    tmp = Path(tempfile.mkdtemp())
    srv = subprocess.Popen(
        [sys.executable, str(ROOT / "operator/server.py"),
         "--host", "127.0.0.1", "--port", str(PORT),
         "--data", str(tmp / "data.json"),
         "--events-db", str(tmp / "events.db")],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                api("/api/status"); break
            except Exception:
                time.sleep(0.2)
        out = screenshot_dir()
        with sync_playwright() as pw:
            browser = launch(pw)
            page = browser.new_page(viewport={"width": 1600, "height": 900})
            page.goto(BASE + "/")
            page.wait_for_timeout(2500)
            body = page.inner_text("body")
            assert "DEMO" in body and "Pulpit" in body, body[:400]
            assert "warstwa occupancy" in body  # mapa demo oznaczona
            # kamery DEMO: symulowany obraz oznaczony, nie "brak obrazu"
            assert "Kamera 1" in body and "SYMULACJA" in body.upper()
            page.screenshot(path=str(out / "q1-pulpit-desktop.png"))

            # misja + trasa
            page.click("#group-Misje"); page.wait_for_timeout(500)
            page.fill("#wp-text", "4, 0\n4, 4\n0, 4")
            page.click("#btn-save-route"); page.wait_for_timeout(800)
            page.click("[data-mission='start']"); page.wait_for_timeout(1200)
            assert api("/api/status")["mission"]["state"] == "running"
            page.click("[data-mission='pause']"); page.wait_for_timeout(600)
            assert api("/api/status")["mission"]["state"] == "paused"

            # alert globalny widoczny z innej zakładki, STOP niezasłonięty
            api("/api/events", {"type": "osoba", "confidence": 0.82,
                                "location": {"zone": "brama", "x": 2, "y": 3,
                                             "frame_id": "map"}})
            page.click("#group-System"); page.wait_for_timeout(2600)
            banner = page.inner_text("#alert-banner")
            assert "Wykryto osobę" in banner and "intruz" not in banner.lower()
            assert "niepewność: 18%" in banner and "brama" in banner
            assert "klatka/dowód: niedostępne" in banner
            top = page.evaluate("""() => {const b=document.querySelector('#stop');
              const r=b.getBoundingClientRect();
              const el=document.elementFromPoint(r.x+r.width/2, r.y+r.height/2);
              return el && el.id}""")
            assert top == "stop", top
            page.screenshot(path=str(out / "q1-alert.png"))

            # potwierdzenie offline -> bufor -> resync po powrocie sieci
            page.context.set_offline(True)
            page.click("#alert-ack"); page.wait_for_timeout(700)
            assert "kolejce" in page.inner_text("#queue-badge")
            page.context.set_offline(False)
            page.wait_for_timeout(3500)
            assert api("/api/alerts")["alerts"] == []
            page.reload(); page.wait_for_timeout(2600)
            assert "Wykryto osobę" not in page.inner_text("#alert-banner")

            # utrata sieci: status NIEZNANY/BRAK POŁĄCZENIA, potem powrót
            page.context.set_offline(True); page.wait_for_timeout(2200)
            assert "BRAK POŁĄCZENIA" in page.inner_text("header")
            page.context.set_offline(False); page.wait_for_timeout(2200)
            assert "DEMO" in page.inner_text("#source-badge")

            # diagnostyka: brak danych, nie zielony
            page.click("#group-System"); page.click("#tab-Diagnostyka"); page.wait_for_timeout(1800)
            diag = page.inner_text("#diag-body")
            assert "LiDAR" in diag and "brak danych" in diag
            assert "GNSS" in diag and "Router" in diag
            page.screenshot(path=str(out / "q1-diagnostyka.png"))

            # tryb dzień/noc
            page.click("#theme-btn"); page.wait_for_timeout(300)
            theme = page.evaluate(
                "document.documentElement.dataset.theme")
            assert theme in ("light", "dark")
            page.click("#theme-btn")

            # STOP zawsze: zatrzask + reset
            page.click("#stop"); page.wait_for_timeout(900)
            assert api("/api/status")["stop_latch"] is True
            page.click("#group-System"); page.wait_for_timeout(600)
            page.once("dialog", lambda d: d.accept())
            page.click("#btn-reset-stop"); page.wait_for_timeout(900)
            assert api("/api/status")["stop_latch"] is False

            for a in api("/api/alerts")["alerts"]:  # czysty zrzut telefonu
                api("/api/alerts/ack", {"id": a["id"], "action": "ack"})
            # telefon: zwarty widok, duży STOP
            phone = browser.new_page(
                viewport={"width": 390, "height": 844},
                device_scale_factor=2, is_mobile=True, has_touch=True)
            phone.goto(BASE + "/"); phone.wait_for_timeout(2500)
            box = phone.locator("#stop").bounding_box()
            assert box and box["height"] >= 52 and box["width"] >= 120, box
            assert "DEMO" in phone.inner_text("body")
            phone.screenshot(path=str(out / "q1-telefon.png"))
            browser.close()
        print("q1 browser: OK (pulpit/misja/alert offline-resync/sieć/"
              f"diagnostyka/STOP/telefon, zrzuty {out}/q1-*.png)")
        return 0
    finally:
        srv.terminate()


if __name__ == "__main__":
    raise SystemExit(main())
