"""Test widżetu „Przejazd DEMO” (#17, Playwright/Chromium headless).

Bez Playwright: SKIP (nie udaje sukcesu). Kryteria z Issue #17:
konwersja m/s -> km/h (moduł), max sesji, dystans trapezowy przy
stałych odstępach 1 s, próbka nieważna/luka bez dopisywania dystansu,
utrata połączenia, DEMO -> REAL (trwały przebieg REAL, Codex 12),
reload od zera, widoczność 1600x900 i 390x844 bez przewijania
i poziomego scrolla, tryb jasny i ciemny. Na końcu autentyczne
zrzuty uruchomionego demo do katalogu tymczasowego
(niespodzianka-17-*.png.base64, konwencja repo: PNG base64;
docs/ui tylko jawnie przez UGV_SCREENSHOT_DIR).
"""
import base64, copy, glob, json, os, subprocess, sys, tempfile, time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent.parent
PORT = 18087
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


def real_status():
    with urllib.request.urlopen(BASE + "/api/status", timeout=5) as r:
        return json.loads(r.read())


def values(page):
    return page.evaluate("""() => {
      const g = id => document.querySelector(id);
      const box = g('#trip-demo');
      return {hidden: box.hidden,
              speed: g('#trip-speed').dataset.value,
              speedText: g('#trip-speed').textContent,
              max: g('#trip-max').dataset.value,
              dist: g('#trip-dist').dataset.value,
              state: g('#trip-state').textContent};
    }""")


def wait_values(page, **want):
    """Czeka (czas rzeczywisty) aż widżet pokaże oczekiwane wartości."""
    deadline = time.time() + 8
    last = None
    while time.time() < deadline:
        last = values(page)
        ok = True
        for key, expected in want.items():
            got = last[key]
            if isinstance(expected, float):
                ok = ok and got != "" and abs(float(got) - expected) < 1e-6
            else:
                ok = ok and got == expected
        if ok:
            return last
        time.sleep(0.05)
    raise AssertionError(f"widżet: oczekiwano {want}, jest {last}")


def logic_test(browser, template):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    queue = []

    def payload(speed, source="DEMO"):
        body = copy.deepcopy(template)
        body["speed_ms"] = speed
        body["demo"] = source == "DEMO"
        body["source_label"] = source
        body["available"] = True
        return body

    hang = {"on": False}

    def handler(route):
        item = queue.pop(0) if queue else None
        if item == "HANG":  # fetch zawieszony: brak odpowiedzi i błędu
            hang["on"] = True
            return
        if hang["on"] and item != "RELEASE":
            return  # kolejne odświeżenia też wiszą
        if item == "RELEASE":
            hang["on"] = False
            item = payload(5.0)
        if item is None:
            item = payload(0.0)
        if item == "ABORT":
            route.abort()
        else:
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(item))

    page.route("**/api/status", handler)
    page.clock.install()
    # pauza: performance.now() stoi, odstępy próbek są dokładnie 1 s
    page.clock.pause_at(1700000000000)
    queue.append(payload(0.0))
    page.goto(BASE + "/")
    # pierwsza poprawna próbka: widżet widoczny, sesja od zera
    wait_values(page, hidden=False, speed=0.0, max=0.0, dist=0.0)

    def step(item, ms=1000):
        queue.append(item)
        if ms == 1000:
            page.clock.run_for(ms)
        else:  # luka: zegar skacze, timer odświeżania odpala raz
            page.clock.fast_forward(ms)

    # konwersja modułu: |-2,5| m/s = 9,0 km/h; trapez (0+2,5)/2*1 s
    step(payload(-2.5))
    wait_values(page, speed=9.0, max=9.0, dist=1.25)
    # stały odstęp 1 s: +2,5 m
    step(payload(-2.5))
    wait_values(page, speed=9.0, max=9.0, dist=3.75)
    # próbka nieważna: brak bieżącej prędkości, max/dystans jako ostatnie
    step(payload(None))
    got = wait_values(page, speed="", max=9.0, dist=3.75)
    assert got["speedText"] == "—", got
    assert "brak danych" in got["state"], got
    # wznowienie po przerwie nie dolicza przerwy; nowy max 18,0 km/h
    step(payload(5.0))
    wait_values(page, speed=18.0, max=18.0, dist=3.75)
    # luka 3 s (>2,5 s) przy tej samej prędkości: dystans bez zmian
    step(payload(5.0), ms=3000)
    wait_values(page, speed=18.0, max=18.0, dist=3.75)
    # utrata połączenia: stara prędkość nie jest „aktualna”
    step("ABORT")
    got = wait_values(page, speed="", max=18.0, dist=3.75)
    assert "brak danych" in got["state"], got
    # po połączeniu przerwa nadal niedoliczona
    step(payload(5.0))
    wait_values(page, speed=18.0, max=18.0, dist=3.75)
    # tylko prawdziwa liczba JSON: tekst/hex/pusty/bool to nie zero
    # i nie podlega niejawnej konwersji (np. "0x10" != 57,6 km/h)
    for bad in ("0x10", "2.5", "", True):
        step(payload(bad))
        got = wait_values(page, speed="", max=18.0, dist=3.75)
        assert got["speedText"] == "—", (bad, got)
    step(payload(5.0))
    wait_values(page, speed=18.0, max=18.0, dist=3.75)
    # zawieszony fetch (bez odpowiedzi i bez błędu): lokalny watchdog
    # po >2,5 s od ostatniej próbki oznacza brak danych, max/dystans
    # zostają jako ostatnie wyniki, integracja zatrzymana
    step("HANG")
    page.clock.run_for(2000)
    got = wait_values(page, speed="", max=18.0, dist=3.75)
    assert got["speedText"] == "—", got
    assert "brak danych" in got["state"], got
    # powrót po zawieszeniu nie dolicza przerwy
    step("RELEASE")
    wait_values(page, speed=18.0, max=18.0, dist=3.75)
    # DEMO -> REAL (Codex 12): widżet zostaje jako trwały przebieg
    # REAL z localStorage (start od zapisu, tu pusty: dist 0), sesja
    # DEMO nie przechodzi do REAL; kolejna próbka REAL dolicza dystans
    step(payload(5.0, source="REAL"))
    got = wait_values(page, hidden=False, speed=18.0, max=18.0, dist=0.0)
    assert "REAL" in got["state"], got
    step(payload(5.0, source="REAL"))
    wait_values(page, hidden=False, speed=18.0, max=18.0, dist=5.0)
    # powrót DEMO zaczyna nową sesję (max tylko z nowej próbki),
    # a zapisany przebieg REAL wraca po ponownym przełączeniu
    step(payload(1.0))
    wait_values(page, hidden=False, speed=3.6, max=3.6, dist=0.0)
    step(payload(5.0, source="REAL"))
    wait_values(page, hidden=False, speed=18.0, max=18.0, dist=5.0)
    step(payload(1.0))
    wait_values(page, hidden=False, speed=3.6, max=3.6, dist=0.0)
    # reload: nowa sesja od zera
    queue.append(payload(0.0))
    page.reload()
    wait_values(page, hidden=False, speed=0.0, max=0.0, dist=0.0)
    page.close()
    print("trip demo logic: OK (konwersja, max, trapez, luka, brak "
          "danych, DEMO->REAL, reload)")


def layout_and_shots(browser):
    out = screenshot_dir()
    shots = [("pc", {"width": 1600, "height": 900}, "dark", False),
             ("telefon", {"width": 390, "height": 844}, "light", True)]
    for name, viewport, theme, mobile in shots:
        ctx = browser.new_context(viewport=viewport, is_mobile=mobile,
                                  device_scale_factor=1,
                                  color_scheme=theme)
        ctx.add_init_script(
            f"localStorage.setItem('ugv_theme', '{theme}')")
        page = ctx.new_page()
        page.goto(BASE + "/")
        page.wait_for_selector("#trip-demo:not([hidden])", timeout=8000)
        assert page.evaluate(
            "() => document.documentElement.dataset.theme") == theme
        # widżet widoczny od razu po starcie (desktop: Pulpit,
        # telefon: Sterowanie), bez kliknięcia i bez przewijania
        assert page.evaluate("scrollY") == 0
        top = page.locator("#trip-demo").bounding_box()
        assert top and top["y"] >= 0
        assert top["y"] + top["height"] <= viewport["height"], top
        assert top["x"] >= 0
        assert top["x"] + top["width"] <= viewport["width"], top
        assert page.evaluate(
            "() => document.documentElement.scrollWidth") \
            <= viewport["width"] + 1
        if not mobile:
            page.click("#group-Jazda")
            page.wait_for_timeout(500)
        # prawdziwa jazda DEMO deadmanem: widżet ma pokazać ruch
        btn = page.locator("button[aria-label='Do przodu']").first
        btn.scroll_into_view_if_needed()
        box = btn.bounding_box()
        assert box, "brak przycisku jazdy"
        page.mouse.move(box["x"] + box["width"] / 2,
                        box["y"] + box["height"] / 2)
        page.mouse.down()
        page.wait_for_timeout(2300)
        # zrzut z góry strony, nadal przy trzymanym deadmanie
        page.evaluate("scrollTo(0, 0)")
        page.wait_for_timeout(300)
        got = values(page)
        assert float(got["speed"]) > 0, (name, got)
        assert float(got["max"]) > 0, (name, got)
        assert float(got["dist"]) > 0, (name, got)
        geo = page.evaluate("""() => {
          const r = s => { const b = document.querySelector(s)
            .getBoundingClientRect();
            return {x: b.x, y: b.y, w: b.width, h: b.height,
                    right: b.right, bottom: b.bottom}; };
          return {trip: r('#trip-demo'), stop: r('#stop'),
                  reset: r('#reset-stop'),
                  scrollW: document.documentElement.scrollWidth,
                  innerW: innerWidth, innerH: innerHeight,
                  scrollY: scrollY};
        }""")
        trip = geo["trip"]
        assert geo["scrollY"] == 0, geo
        assert trip["y"] >= 0 and trip["bottom"] <= geo["innerH"], geo
        assert trip["x"] >= 0 and trip["right"] <= geo["innerW"], geo
        assert geo["scrollW"] <= geo["innerW"] + 1, geo
        for other in ("stop", "reset"):
            o = geo[other]
            overlap = (trip["x"] < o["right"] and o["x"] < trip["right"]
                       and trip["y"] < o["bottom"]
                       and o["y"] < trip["bottom"])
            assert not overlap, (name, other, geo)
        png = page.screenshot()
        page.mouse.up()
        (out / f"niespodzianka-17-{name}.png").write_bytes(png)
        (out / f"niespodzianka-17-{name}.png.base64").write_text(
            base64.b64encode(png).decode() + "\n")
        ctx.close()
        print(f"trip demo {name} ({theme}): OK speed={got['speed']} "
              f"max={got['max']} dist={got['dist']}")


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("SKIP: brak playwright (pip install playwright && "
              "playwright install chromium)")
        return 0
    env = dict(os.environ, UGV_STATE_DIR=tempfile.mkdtemp())
    srv = subprocess.Popen(
        [sys.executable, str(ROOT / "operator/server.py"),
         "--host", "127.0.0.1", "--port", str(PORT)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    try:
        template = None
        for _ in range(60):
            try:
                template = real_status()
                break
            except Exception:
                time.sleep(0.2)
        assert template and template.get("demo"), template
        with sync_playwright() as pw:
            browser = launch(pw)
            try:
                logic_test(browser, template)
                layout_and_shots(browser)
            finally:
                browser.close()
        print("trip demo browser: OK")
        return 0
    finally:
        srv.terminate()


if __name__ == "__main__":
    raise SystemExit(main())
