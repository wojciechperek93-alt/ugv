"""Demo kamery: symulowany obraz w DEMO, brak fałszywego feedu w REAL."""
import json, os, sys, tempfile, threading, time, urllib.request, urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "operator")); sys.path.insert(0, str(ROOT / "sim"))
import demo_camera  # noqa: E402
import server  # noqa: E402


def make_app(real=False):
    tmp = Path(tempfile.mkdtemp())
    adapter = None
    if real:
        class FakeAdapter:
            stop_latch = False
            def status(self):
                return {"available": False, "demo": False}
        adapter = FakeAdapter()
    return server.App(real=real, adapter=adapter, token="",
                      data_path=tmp / "data.json",
                      events_path=tmp / "events.db")


def http(app, path, method="GET"):
    srv = server.make_server("127.0.0.1", 0, app)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{srv.server_address[1]}{path}",
            method=method, data=b"{}" if method == "POST" else None,
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.headers.get_content_type(), r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get_content_type(), e.read()
    finally:
        srv.shutdown()


def test_frame_is_png_and_changes():
    a = demo_camera.render_frame(1, t=1_700_000_000)
    b = demo_camera.render_frame(1, t=1_700_000_006)
    assert a.startswith(b"\x89PNG") and len(a) > 5000
    assert a != b  # osoba/znacznik czasu się poruszają
    assert demo_camera.render_frame(2, t=1_700_000_000).startswith(b"\x89PNG")


def test_demo_endpoint_and_cameras_status():
    app = make_app()
    code, ctype, body = http(app, "/api/demo/camera/1.png")
    assert code == 200 and ctype == "image/png" and body.startswith(b"\x89PNG")
    cams = app.cameras_status(force=True)
    assert cams["camera1"]["available"] and cams["camera1"]["source"] == "demo"
    assert cams["camera2"]["stream_url"] == "/api/demo/camera/2.mjpeg"


def test_real_no_camera_no_fake_feed():
    app = make_app(real=True)
    code, _, _ = http(app, "/api/demo/camera/1.png")
    assert code == 404
    cams = app.cameras_status(force=True)
    assert not cams["camera1"]["available"]  # jawnie brak obrazu


def test_demo_person_event_has_evidence():
    # Klatka dowodowa = nieruchomy zapis z chwili alarmu w prywatnym
    # katalogu dowodów (/api/evidence/...), nie bieżący strumień demo.
    ev = Path(tempfile.mkdtemp())
    os.environ["UGV_EVIDENCE_DIR"] = str(ev)
    try:
        app = make_app()
        code, _, body = http(app, "/api/demo/person", method="POST")
        assert code == 200
        alerts = app.monitor.store.active_alerts()
        assert alerts and alerts[0]["kind"] == "person_detected"
        payload = alerts[0].get("payload") or {}
        if isinstance(payload, str):
            payload = json.loads(payload)
        url = payload["evidence"]["image_url"]
        assert url.startswith("/api/evidence/") and url.endswith(".png"), url
        assert payload["source"] == "demo"
        saved = ev / url.rsplit("/", 1)[1]
        assert saved.is_file() and saved.read_bytes().startswith(b"\x89PNG")
        assert saved.stat().st_mode & 0o777 == 0o600
        code1, _, frame1 = http(app, url)
        time.sleep(1.1)  # bieżąca klatka demo zmieniłaby się (czas/osoba)
        code2, _, frame2 = http(app, url)
        assert code1 == code2 == 200
        assert frame1 == frame2 == saved.read_bytes()  # nieruchoma klatka
    finally:
        del os.environ["UGV_EVIDENCE_DIR"]


def test_ui_contract():
    html = (ROOT / "operator" / "index.html").read_text()
    # Klatki DEMO tylko przez autoryzowany fetch PNG (nagłówki sesji),
    # nigdy bezpośredni <img src> bez autoryzacji ani token w URL.
    assert "/api/demo/camera/${i}.png" in html
    assert 'src="/api/demo/camera/' not in html
    assert "data-demo-cam" in html
    assert 'if(!u||!String(u).trim())return""' in html  # pusty adres
    assert "Obraz symulowany (DEMO)" in html
    assert "brak obrazu" in html  # REAL bez kamery
    assert "btn-demo-person" in html


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn(); print(name, "OK")
    print("test_demo_camera: PASS")
