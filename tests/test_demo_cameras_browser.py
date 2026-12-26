"""Regresja Q1/M4: zdjęcia kamer DEMO (Playwright, żywy panel).

Sprawdza: pusty adres kamery != URL dokumentu; DEMO pokazuje obie
symulowane kamery (naturalWidth>0) i przycisk symulacji osoby, bez
tokena (loopback DEMO) i z sesją (token viewer wymieniony na sesję);
symulacja osoby ładuje nieruchomą klatkę w alercie i w historii
zdarzeń (M5). Bez Playwright: SKIP (nie udaje sukcesu).
"""
import glob, json, os, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).parent.parent
PORT = 18083
BASE = f"http://127.0.0.1:{PORT}"


def screenshot_dir():
    """Katalog zrzutów (ustalenie 16): domyślnie tymczasowy, test nie
    pisze do repo. Odświeżenie docs/ui/ tylko jawnie:
    UGV_SCREENSHOT_DIR=docs/ui python3 tests/<ten test>."""
    env = os.environ.get("UGV_SCREENSHOT_DIR")
    out = Path(env) if env else Path(tempfile.mkdtemp(prefix="ugv-ui-"))
    out.mkdir(parents=True, exist_ok=True)
    return out


def launch(pw):
    try:
        return pw.chromium.launch()
    except Exception:
        for exe in sorted(glob.glob(os.path.expanduser(
                "~/.cache/ms-playwright/chromium-*/chrome-linux64/chrome"))):
            return pw.chromium.launch(executable_path=exe)
        raise


def start_server(env_extra):
    tmp = Path(tempfile.mkdtemp())
    env = dict(os.environ, **env_extra)
    srv = subprocess.Popen(
        [sys.executable, str(ROOT / "operator/server.py"),
         "--host", "127.0.0.1", "--port", str(PORT),
         "--data", str(tmp / "data.json"),
         "--events-db", str(tmp / "events.db")],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            urllib.request.urlopen(BASE + "/api/status", timeout=2)
            return srv
        except urllib.error.HTTPError:
            return srv  # serwer działa, wymaga autoryzacji
        except Exception:
            time.sleep(0.2)
    srv.kill()
    raise RuntimeError("serwer demo nie wstał")


def wait_js(page, expr, timeout_s=15):
    """Czekaj na warunek JS przez evaluate (polling). wait_for_function
    z predykatem-stringiem jest blokowane przez CSP panelu
    (script-src bez unsafe-eval) — test padał na main, zanim job
    browser w CI mógłby być zielony (ustalenie 16)."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if page.evaluate(expr):
            return
        page.wait_for_timeout(200)
    raise AssertionError(f"warunek JS niespełniony w {timeout_s}s: {expr}")


def cam_widths(page):
    wait_js(page, "[...document.querySelectorAll('img[data-demo-cam]')]"
                  ".length === 2 && [...document.querySelectorAll("
                  "'img[data-demo-cam]')].every(i => i.naturalWidth > 0)")
    return page.evaluate(
        "[...document.querySelectorAll('img[data-demo-cam]')]"
        ".map(i => i.naturalWidth)")


def scenario(page, label):
    page.goto(BASE + "/")
    widths = cam_widths(page)
    assert all(w > 0 for w in widths), (label, widths)
    assert page.locator("#btn-demo-person").count() == 1, label
    # Żaden img nie wskazuje URL dokumentu (regresja safeCamUrl('')).
    srcs = page.evaluate(
        "[...document.querySelectorAll('img.cam')].map(i => i.src)")
    assert all(s.startswith("blob:") for s in srcs), (label, srcs)
    page.click("#btn-demo-person")
    wait_js(page, "(() => { const i = document.querySelector("
                  "'#alert-banner img.evidence');"
                  " return !!(i && i.naturalWidth > 0); })()")
    page.click("#group-Alarmy")
    wait_js(page, "(() => { const i = document.querySelector("
                  "'#ev img.evidence');"
                  " return !!(i && i.naturalWidth > 0); })()")
    print(f"OK {label}: kamery {widths}, alert+historia z klatką")


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("SKIP: brak playwright")
        return 0
    # 1. DEMO bez tokena (loopback).
    srv = start_server({})
    try:
        with sync_playwright() as pw:
            browser = launch(pw)
            page = browser.new_page(viewport={"width": 1600,
                                              "height": 900})
            scenario(page, "DEMO bez tokena")
            out = screenshot_dir()
            page.click("#group-Pulpit")
            cam_widths(page)
            page.screenshot(path=str(out / "demo-kamery-poprawka.png"))
            browser.close()
    finally:
        srv.terminate()
    # 2. DEMO z sesją (token viewer -> sesja; klatki tylko z nagłówkiem).
    srv = start_server({"UGV_VIEWER_TOKEN": "viewer-test-token-123",
                        "UGV_OPERATOR_TOKEN": "operator-test-token-456"})
    try:
        with sync_playwright() as pw:
            browser = launch(pw)
            page = browser.new_page(viewport={"width": 1600,
                                              "height": 900})
            page.goto(BASE + "/")
            page.evaluate(
                "sessionStorage.setItem('ugv_token',"
                " 'operator-test-token-456')")
            scenario(page, "DEMO z sesją")
            browser.close()
    finally:
        srv.terminate()
    print("test_demo_cameras_browser PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
