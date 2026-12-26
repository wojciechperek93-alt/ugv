"""UX V3 panelu operatora (Playwright, DEMO): 5 grup/11 widoków,
Jazda z kamerą+mapą+prędkością, deadman, STOP/reset z potwierdzeniem,
odmowy bez świeżego statusu, alarm z dowodem, brak overflow 390x844.
Bez Playwright: SKIP."""
import glob, json, os, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).parent.parent
PORT = 18083
BASE = f"http://127.0.0.1:{PORT}"


def expect_demo_frames(page, camera):
    """Two distinct decoded blob URLs on the selected camera within 5 s."""
    started = time.monotonic()
    previous = ""
    for frame in (1, 2):
        remaining = 5000 - int((time.monotonic() - started) * 1000)
        assert remaining > 0, (camera, frame)
        handle = page.wait_for_function(
            """([camera, previous]) => {
                const imgs = document.querySelectorAll('.drive img.cam');
                const img = imgs[0];
                if (imgs.length !== 1 || img.dataset.demoCam !== camera ||
                    !img.complete || !img.naturalWidth || !img.naturalHeight ||
                    !img.currentSrc.startsWith('blob:') ||
                    img.currentSrc !== img.src || img.currentSrc === previous)
                    return false;
                return img.currentSrc;
            }""", arg=[str(camera), previous], timeout=remaining)
        previous = handle.json_value()
        handle.dispose()
        print(f"DEMO K{camera} frame {frame}: {time.monotonic()-started:.3f}s")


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


def no_overflow(page):
    return page.evaluate(
        "() => document.documentElement.scrollWidth <= innerWidth + 1")


def hold(page, label, ms=800):
    btn = page.locator(f"button[aria-label='{label}']").first
    btn.scroll_into_view_if_needed()
    btn.dispatch_event("pointerdown")
    page.wait_for_timeout(ms)


def release(page, label="Do przodu"):
    page.locator(f"button[aria-label='{label}']").first.dispatch_event(
        "pointerup")


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("SKIP: brak playwright")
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
            # --- telefon 390x844: domyślnie Jazda w DEMO ---
            phone = browser.new_page(
                viewport={"width": 390, "height": 844},
                device_scale_factor=2, is_mobile=True, has_touch=True)
            phone.goto(BASE + "/"); phone.wait_for_timeout(3000)
            body = phone.inner_text("body")
            assert "DEMO" in body and "Teleop" in body, body[:500]
            assert phone.locator(".drive img.cam").count() == 1
            nw = phone.evaluate(
                "() => document.querySelector('.drive img.cam').naturalWidth")
            assert nw > 0, nw  # rzeczywista klatka DEMO
            assert phone.locator(".drive canvas#map").count() == 1
            assert "brak danych" in phone.inner_text("#drive-obstacle")
            assert no_overflow(phone)
            phone.screenshot(path=str(out / "ux-v3-jazda-telefon.png"))

            # ruch przód/tył/lewo/prawo + deadman puszczenie
            st0 = api("/api/status")
            hold(phone, "Do przodu"); release(phone)
            phone.wait_for_timeout(700)
            st1 = api("/api/status")
            assert st1["x"] != st0["x"] or st1["y"] != st0["y"], (st0, st1)
            assert abs(st1["speed_ms"]) < 0.05
            for label in ("Do tyłu", "W lewo", "W prawo"):
                hold(phone, label, 600); release(phone, label)
                phone.wait_for_timeout(600)
                assert abs(api("/api/status")["speed_ms"]) < 0.05, label
            # pointercancel zatrzymuje
            hold(phone, "Do przodu", 500)
            phone.evaluate("() => document.dispatchEvent("
                           "new PointerEvent('pointercancel'))")
            phone.wait_for_timeout(700)
            assert abs(api("/api/status")["speed_ms"]) < 0.05
            # zmiana zakładki podczas trzymania
            hold(phone, "Do przodu", 500)
            phone.click("#group-System")
            phone.wait_for_timeout(700)
            assert abs(api("/api/status")["speed_ms"]) < 0.05
            phone.click("#group-Jazda"); phone.wait_for_timeout(800)
            # utrata sieci podczas trzymania
            hold(phone, "Do przodu", 500)
            phone.context.set_offline(True); phone.wait_for_timeout(1000)
            release(phone); phone.context.set_offline(False)
            phone.wait_for_timeout(1200)
            assert abs(api("/api/status")["speed_ms"]) < 0.05
            # brak świeżego statusu: reset niedostępny offline
            phone.click("#stop"); phone.wait_for_timeout(900)
            assert api("/api/status")["stop_latch"] is True
            phone.context.set_offline(True); phone.wait_for_timeout(3200)
            assert phone.locator("#reset-stop").is_disabled()
            phone.context.set_offline(False); phone.wait_for_timeout(2500)
            assert not phone.locator("#reset-stop").is_disabled()
            # reset z potwierdzeniem, bez samoczynnego ruchu
            pos = api("/api/status")
            phone.once("dialog", lambda d: d.accept())
            phone.click("#reset-stop"); phone.wait_for_timeout(1200)
            st = api("/api/status")
            assert st["stop_latch"] is False and abs(st["speed_ms"]) < 0.05
            assert (st["x"], st["y"]) == (pos["x"], pos["y"])
            # --- P1: bramka ruch/reset + wyścig STOP/reset ---
            teleop = []
            phone.on("request", lambda r: teleop.append(r.post_data or "")
                     if "/api/teleop" in r.url else None)
            def nonzero_sent():
                return any(json.loads(x).get("throttle") or
                           json.loads(x).get("steer")
                           for x in teleop if x)
            # status bez age i bez speed: reset i ruch zablokowane
            phone.click("#stop"); phone.wait_for_timeout(900)
            assert api("/api/status")["stop_latch"] is True
            def status_no_age(route):
                d = api("/api/status")
                d.pop("status_age_s", None); d.pop("freshness", None)
                d.pop("speed_ms", None)
                route.fulfill(content_type="application/json",
                              body=json.dumps(d))
            phone.route("**/api/status", status_no_age)
            phone.wait_for_timeout(1500)
            assert phone.locator("#reset-stop").is_disabled()
            teleop.clear(); hold(phone, "Do przodu", 500); release(phone)
            phone.wait_for_timeout(500)
            assert not nonzero_sent(), teleop
            phone.unroute("**/api/status", status_no_age)
            # status stale (age=99): ruch zablokowany mimo speed=0
            def status_stale(route):
                d = api("/api/status"); d["status_age_s"] = 99
                d["freshness"] = {"status_age_s": 99}
                route.fulfill(content_type="application/json",
                              body=json.dumps(d))
            phone.route("**/api/status", status_stale)
            phone.wait_for_timeout(1500)
            assert phone.locator("#reset-stop").is_disabled()
            teleop.clear(); hold(phone, "Do przodu", 500); release(phone)
            phone.wait_for_timeout(500)
            assert not nonzero_sent(), teleop
            phone.unroute("**/api/status", status_stale)
            phone.wait_for_timeout(1500)
            assert not phone.locator("#reset-stop").is_disabled()
            # wyścig: reset w locie (opóźniony), STOP w trakcie
            held = {}
            def hold_reset(route):
                held["route"] = route  # żądanie czeka, nie dociera do serwera
            phone.route("**/api/stop/reset", hold_reset)
            phone.once("dialog", lambda d: d.accept())
            phone.click("#reset-stop")
            for _ in range(25):
                if "route" in held: break
                phone.wait_for_timeout(200)
            assert "route" in held
            phone.click("#stop"); phone.wait_for_timeout(900)
            held["route"].continue_()  # reset dociera PO STOP i kasuje latch
            phone.unroute("**/api/stop/reset", hold_reset)
            for _ in range(25):  # UI ma ponowić STOP po zakończeniu resetu
                if api("/api/status")["stop_latch"] is True:
                    phone.wait_for_timeout(600)
                    if api("/api/status")["stop_latch"] is True: break
                phone.wait_for_timeout(200)
            st = api("/api/status")
            assert st["stop_latch"] is True, st
            assert abs(st["speed_ms"]) < 0.05
            assert "potwierdzony" in phone.inner_text("#msg"), \
                phone.inner_text("#msg")
            teleop.clear(); hold(phone, "Do przodu", 500); release(phone)
            phone.wait_for_timeout(500)
            assert not nonzero_sent(), teleop  # latch aktywny: brak ruchu
            # posprzątaj: zwykły reset działa
            phone.wait_for_timeout(1200)
            phone.once("dialog", lambda d: d.accept())
            phone.click("#reset-stop"); phone.wait_for_timeout(1200)
            assert api("/api/status")["stop_latch"] is False
            # P1a: trzymanie + przeterminowanie statusu (latch=false):
            # powrót świeżości bez nowego pointerdown NIE wznawia ruchu
            phone.wait_for_timeout(1200)
            teleop.clear(); hold(phone, "Do przodu", 600)
            assert nonzero_sent(), teleop  # ruch przy świeżym statusie
            phone.route("**/api/status", status_stale)
            phone.wait_for_timeout(1600)  # bramka zamknięta w trakcie trzymania
            teleop.clear()
            phone.unroute("**/api/status", status_stale)
            phone.wait_for_timeout(2000)  # świeżość wróciła, przycisk "trzymany"
            assert not nonzero_sent(), teleop  # brak wznowienia bez pointerdown
            assert abs(api("/api/status")["speed_ms"]) < 0.05
            teleop.clear(); hold(phone, "Do przodu", 600); release(phone)
            assert nonzero_sent(), teleop  # nowy pointerdown = ruch
            phone.wait_for_timeout(700)
            # P1a: available/RC ze statusu też zamykają bramkę
            for field in ("rc_ok", "available"):
                def make_gate(fld):
                    def status_gate(route):
                        d = api("/api/status"); d[fld] = False
                        route.fulfill(content_type="application/json",
                                      body=json.dumps(d))
                    return status_gate
                status_gate = make_gate(field)
                phone.route("**/api/status", status_gate)
                phone.wait_for_timeout(1500)
                teleop.clear(); hold(phone, "Do przodu", 500); release(phone)
                phone.wait_for_timeout(400)
                assert not nonzero_sent(), (field, teleop)
                phone.unroute("**/api/status", status_gate)
                phone.wait_for_timeout(1300)
            # P1b negatywny wyścig: utrata odpowiedzi pierwszego STOP
            # i statusu; ponowienie po resecie mimo błędu, jawny BRAK
            # potwierdzenia zamiast starego stop_latch
            phone.click("#stop"); phone.wait_for_timeout(900)
            assert api("/api/status")["stop_latch"] is True
            held2 = {}
            def hold_reset2(route):
                held2["route"] = route
            phone.route("**/api/stop/reset", hold_reset2)
            phone.once("dialog", lambda d: d.accept())
            phone.click("#reset-stop")
            for _ in range(25):
                if "route" in held2: break
                phone.wait_for_timeout(200)
            assert "route" in held2
            stop_calls = {"n": 0}
            def flaky_stop(route):
                if route.request.url.endswith("/api/stop"):
                    stop_calls["n"] += 1
                    if stop_calls["n"] == 1:
                        route.abort()  # utrata odpowiedzi pierwszego STOP
                        return
                route.continue_()
            def status_down(route):
                route.abort()
            phone.route("**/api/stop", flaky_stop)
            phone.route("**/api/status", status_down)
            phone.click("#stop"); phone.wait_for_timeout(900)
            held2["route"].continue_()  # reset kasuje latch po błędzie STOP
            phone.unroute("**/api/stop/reset", hold_reset2)
            for _ in range(25):
                if "BRAK potwierdzenia" in phone.inner_text("#msg"):
                    break
                phone.wait_for_timeout(200)
            assert "BRAK potwierdzenia" in phone.inner_text("#msg"), \
                phone.inner_text("#msg")
            assert stop_calls["n"] >= 2, stop_calls  # STOP ponowiony po resecie
            assert api("/api/status")["stop_latch"] is True  # nadrzędność STOP
            assert abs(api("/api/status")["speed_ms"]) < 0.05
            phone.unroute("**/api/stop", flaky_stop)
            phone.unroute("**/api/status", status_down)
            phone.wait_for_timeout(1800)
            phone.once("dialog", lambda d: d.accept())
            phone.click("#reset-stop"); phone.wait_for_timeout(1200)
            assert api("/api/status")["stop_latch"] is False

            # alarm z dowodem + STOP dostępny przy alarmie
            for a in api("/api/alerts")["alerts"]:
                api("/api/alerts/ack", {"id": a["id"], "action": "ack"})
            api("/api/demo/person", {})
            phone.wait_for_timeout(2600)
            banner = phone.inner_text("#alert-banner")
            assert "Wykryto osobę" in banner, (banner, api("/api/alerts"))
            top = phone.evaluate("""() => {const b=document.querySelector('#stop');
              const r=b.getBoundingClientRect();
              const el=document.elementFromPoint(r.x+r.width/2, r.y+r.height/2);
              return el && el.id}""")
            assert top == "stop", top
            phone.click("#alert-ack"); phone.wait_for_timeout(800)

            # wszystkie widoki przez grupy
            views = [("#group-Pulpit", None, "Przegląd"),
                     (None, "#tab-Mapa", "Mapa"),
                     (None, "#tab-Kamery", "Kamera 1"),
                     ("#group-Jazda", None, "Teleop"),
                     ("#group-Misje", None, "Misja patrolowa"),
                     (None, "#tab-Harmonogramy", "Harmonogramy patrolu"),
                     ("#group-Alarmy", None, "Historia zdarzeń"),
                     ("#group-System", None, "Stan i telemetria"),
                     (None, "#tab-Diagnostyka", "Diagnostyka"),
                     (None, "#tab-Zasilanie", "Zasilanie SBC"),
                     (None, "#tab-Ustawienia", "Ustawienia")]
            for group, tab, text in views:
                if group: phone.click(group)
                if tab: phone.click(tab)
                phone.wait_for_timeout(700)
                assert text in phone.inner_text("body"), (group, tab, text)
                assert no_overflow(phone), (group, tab)
            phone.close()

            # --- desktop/kiosk ---
            page = browser.new_page(viewport={"width": 1600, "height": 900})
            page.goto(BASE + "/"); page.wait_for_timeout(2500)
            assert "Pulpit" in page.inner_text("body")  # kiosk: Przegląd
            page.click("#group-Jazda")
            assert page.locator(".drive img.cam").count() == 1
            expect_demo_frames(page, 1)
            assert page.locator(".drive canvas#map").count() == 1
            assert no_overflow(page)
            page.screenshot(path=str(out / "ux-v3-jazda-pc.png"))
            # wybór kamery K2
            page.click("#cam-sel-2")
            assert "Kamera 2" in page.inner_text(".drive")
            expect_demo_frames(page, 2)
            browser.close()
        print("ux v3 browser: OK (telefon Jazda/kamera/mapa/ruch/deadman/"
              "STOP-reset/alarm/widoki, desktop, zrzuty ux-v3-*.png)")
        return 0
    finally:
        srv.terminate()


if __name__ == "__main__":
    raise SystemExit(main())
