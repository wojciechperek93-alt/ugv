#!/usr/bin/env python3
"""CYBER-2 + część CYBER-3/5: role/sesje/CSRF/limity/PTZ/UI-XSS.

Host, bez sprzętu/ROS: serwer panelu na wolnym porcie, mock opener
kamer, fragment JS wykonywany w node (jeśli dostępny).
"""
import base64, json, os, shutil, stat, subprocess, sys, tempfile
import threading, time, urllib.request, urllib.error
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "operator"))
import ptz as ptz_mod  # noqa: E402
import security as sec_mod  # noqa: E402
import server  # noqa: E402

VIEW, OPER, ADMIN = "view-tok-1", "oper-tok-1", "admin-tok-1"


def make_app(tmp, **kw):
    kw.setdefault("token", OPER)
    kw.setdefault("viewer_token", VIEW)
    kw.setdefault("admin_token", ADMIN)
    return server.App(real=kw.pop("real", False),
                      data_path=Path(tmp) / "data.json",
                      events_path=Path(tmp) / "events.db", **kw)


class Client:
    def __init__(self, app):
        self.srv = server.make_server("127.0.0.1", 0, app)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever,
                         daemon=True).start()

    def close(self):
        self.srv.shutdown()

    def req(self, path, method="GET", body=None, headers=None, raw=None,
            ctype="application/json"):
        data = raw if raw is not None else (
            json.dumps(body).encode() if body is not None else None)
        hdrs = {}
        if data is not None and ctype:
            hdrs["Content-Type"] = ctype
        hdrs.update(headers or {})
        r = urllib.request.Request(self.base + path, data=data,
                                   headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                payload = resp.read()
                return resp.status, resp.headers, payload
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def json(self, *a, **kw):
        code, headers, payload = self.req(*a, **kw)
        try:
            return code, headers, json.loads(payload or b"{}")
        except ValueError:
            return code, headers, {"_raw": payload[:200]}


def tok(t):
    return {"X-UGV-Token": t}


def test_roles_sessions_and_hardening(tmp):
    app = make_app(tmp)
    c = Client(app)
    try:
        # brak/zły token; viewer tylko odczyt
        assert c.json("/api/status")[0] == 403
        assert c.json("/api/status", headers=tok("zly"))[0] == 403
        code, hdrs, st = c.json("/api/status", headers=tok(VIEW))
        assert code == 200 and st["security"]["role"] == "viewer", st
        assert st["security"]["auth_required"] is True
        assert "sessions" in st["security"]
        assert "failed_logins" in st["security"]
        assert c.json("/api/teleop", "POST",
                      {"throttle": 0.5, "steer": 0}, tok(VIEW))[0] == 403
        assert c.json("/api/stop", "POST", {}, tok(VIEW))[0] == 403
        # operator steruje, ale nie zmienia ustawień admina
        assert c.json("/api/teleop", "POST",
                      {"throttle": 0, "steer": 0,
                       "ts": time.time()}, tok(OPER))[0] == 200
        assert c.json("/api/settings", "POST", {"name": "x"},
                      tok(OPER))[0] == 403
        assert c.json("/api/settings", "POST", {"name": "UGV test"},
                      tok(ADMIN))[0] == 200
        # sesja: wymiana tokenu, użycie, odwołanie własnej
        code, _, sess = c.json("/api/session", "POST", {}, tok(OPER))
        assert code == 200 and sess["role"] == "operator", sess
        sid = sess["session_id"]
        sh = {"X-UGV-Session": sid}
        assert c.json("/api/teleop", "POST",
                      {"throttle": 0, "steer": 0}, sh)[0] == 200
        assert c.json("/api/session", "DELETE", headers=sh)[0] == 200
        assert c.json("/api/status", headers=sh)[0] == 403  # odwołana
        # wygasła sesja
        _, _, sess2 = c.json("/api/session", "POST", {}, tok(OPER))
        for entry in app.sessions._sessions.values():
            entry["expires"] = time.time() - 1
        assert c.json("/api/status", headers={
            "X-UGV-Session": sess2["session_id"]})[0] == 403
        # admin odwołuje wszystkie; operator nie może
        _, _, s1 = c.json("/api/session", "POST", {}, tok(VIEW))
        _, _, s2 = c.json("/api/session", "POST", {}, tok(OPER))
        # za niska rola != utrata sesji (UI kasuje sesję tylko auth_error)
        code, _, denied = c.json(
            "/api/teleop", "POST", {"throttle": 0.5, "steer": 0},
            {"X-UGV-Session": s1["session_id"]})
        assert code == 403 and denied["auth_error"] is False
        assert c.json("/api/status", headers={
            "X-UGV-Session": s1["session_id"]})[0] == 200
        assert c.json("/api/sessions", "DELETE",
                      headers=tok(OPER))[0] == 403
        code, _, r = c.json("/api/sessions", "DELETE", headers=tok(ADMIN))
        assert code == 200 and r["revoked"] >= 2, r
        assert c.json("/api/status", headers={
            "X-UGV-Session": s1["session_id"]})[0] == 403
        assert c.json("/api/status", headers={
            "X-UGV-Session": s2["session_id"]})[0] == 403

        # nagłówki bezpieczeństwa + metody
        code, hdrs, _ = c.req("/", headers=tok(OPER))
        assert code == 200
        assert "default-src 'self'" in hdrs["Content-Security-Policy"]
        assert "sha256-" in hdrs["Content-Security-Policy"]
        assert hdrs["X-Content-Type-Options"] == "nosniff"
        assert hdrs["X-Frame-Options"] == "DENY"
        assert hdrs["Referrer-Policy"] == "no-referrer"
        assert "no-store" in hdrs["Cache-Control"]
        code, hdrs, _ = c.json("/api/status", "PUT", {}, tok(OPER))
        assert code == 405 and "GET" in hdrs["Allow"]

        # CSRF Origin/Referer, Content-Type, limit body
        assert c.json("/api/stop", "POST", {},
                      {**tok(OPER),
                       "Origin": "http://evil.example"})[0] == 403
        origin = c.base.replace("http://", "http://")
        assert c.json("/api/stop/reset", "POST", {},
                      {**tok(OPER), "Origin": origin})[0] == 200
        assert c.json("/api/stop", "POST", {},
                      {**tok(OPER),
                       "Referer": "http://evil.example/x"})[0] == 403
        assert c.json("/api/teleop", "POST", None, tok(OPER),
                      raw=b"throttle=1", ctype="text/plain")[0] == 415
        big = json.dumps({"name": "x" * 70000}).encode()
        assert c.json("/api/settings", "POST", None, tok(ADMIN),
                      raw=big)[0] == 413

        # świeżość komend: stara/przyszła odrzucona, świeża (ms) OK
        now = time.time()
        assert c.json("/api/teleop", "POST",
                      {"throttle": 0.5, "steer": 0, "ts": now - 10},
                      tok(OPER))[0] == 409
        assert c.json("/api/teleop", "POST",
                      {"throttle": 0.5, "steer": 0, "ts": now + 10},
                      tok(OPER))[0] == 409
        assert c.json("/api/mission", "POST",
                      {"action": "pause", "ts": now - 10},
                      tok(OPER))[0] == 409
        assert c.json("/api/teleop", "POST",
                      {"throttle": 0, "steer": 0, "ts": now * 1000},
                      tok(OPER))[0] == 200

        # diagnostyka: stan ochrony
        code, _, diag = c.json("/api/diagnostics", headers=tok(OPER))
        assert code == 200 and diag["security"]["role"] == "operator"
        assert diag["security"]["auth_required"] is True

        # dziennik security: zdarzenia, 0600, bez sekretów
        log_path = Path(tmp) / "security.jsonl"
        assert log_path.exists()
        assert stat.S_IMODE(log_path.stat().st_mode) == 0o600
        text = log_path.read_text()
        for event in ("login_ok", "login_fail", "denied",
                      "session_revoke", "config_change", "command"):
            assert f'"event": "{event}"' in text, event
        for secret in (VIEW, OPER, ADMIN, sid):
            assert secret not in text
    finally:
        c.close(); app.close()
    print("cyber2 role/sesje/hardening: OK")


def test_real_requires_auth_demo_implicit():
    class FakeAdapter:
        stop_latch = False

        def status(self):
            return {"available": False, "demo": False}

    with tempfile.TemporaryDirectory() as tmp:
        app = server.App(real=True, adapter=FakeAdapter(), token="",
                         viewer_token="", admin_token="",
                         data_path=Path(tmp) / "d.json",
                         events_path=Path(tmp) / "e.db")
        assert app.role({}) is None  # real lokalnie też wymaga auth
        c = Client(app)
        try:
            assert c.json("/api/status")[0] == 403
            assert c.json("/api/stop", "POST", {})[0] == 403
        finally:
            c.close(); app.close()
    # start REAL bez tokenów = odmowa
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("UGV_")}
    p = subprocess.run([sys.executable, str(ROOT / "operator/server.py"),
                        "--real", "--port", "0"],
                       capture_output=True, text=True, timeout=10, env=env)
    assert p.returncode != 0 and "REAL" in p.stderr, p.stderr
    # jawne demo bez tokenów: operator tylko loopback + Host loopback
    with tempfile.TemporaryDirectory() as tmp:
        app = server.App(real=False, token="", viewer_token="",
                         admin_token="",
                         data_path=Path(tmp) / "d.json",
                         events_path=Path(tmp) / "e.db")
        assert app.role({}, client_ip="127.0.0.1",
                        host="127.0.0.1:8080") == "operator"
        assert app.role({}, client_ip="192.168.1.5",
                        host="127.0.0.1:8080") is None
        assert app.role({}, client_ip="127.0.0.1",
                        host="evil.example") is None
        app.close()
    print("cyber2 real-auth/demo-loopback: OK")


def test_login_limit_and_stop_priority(tmp):
    app = make_app(tmp, login_max_failures=3, login_window_s=60,
                   max_concurrent=1)
    c = Client(app)
    try:
        for i in range(3):
            assert c.json("/api/session", "POST", {},
                          tok(f"zly-{i}"))[0] == 403
        assert c.json("/api/session", "POST", {},
                      tok("zly-4"))[0] == 429
        assert c.json("/api/session", "POST", {}, tok(OPER))[0] == 429
        # uwierzytelniony operator: STOP mimo limitu logowań
        assert c.json("/api/stop", "POST", {}, tok(OPER))[0] == 200
        # limit równoległości: 503, ale STOP ścieżką priorytetową
        assert app.request_semaphore.acquire(blocking=False)
        try:
            assert c.json("/api/status", headers=tok(OPER))[0] == 503
            assert c.json("/api/stop", "POST", {}, tok(OPER))[0] == 200
        finally:
            app.request_semaphore.release()
    finally:
        c.close(); app.close()
    print("cyber2 limit logowań/STOP priorytet: OK")


def test_security_log_rotation(tmp):
    path = Path(tmp) / "sec" / "security.jsonl"
    log = sec_mod.SecurityLog(path, max_bytes=600, backups=2)
    for i in range(40):
        assert log.log("denied", ip="127.0.0.1", path="/api/status",
                       token="sekret-nie-wolno", note=f"próba {i}")
    assert path.exists()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert Path(str(path) + ".1").exists()  # rotacja
    assert "sekret-nie-wolno" not in path.read_text()
    # awaria logu nie rzuca (ścieżka pod plikiem, nie katalogiem)
    blocker = Path(tmp) / "plik"
    blocker.write_text("x")
    bad = sec_mod.SecurityLog(blocker / "security.jsonl")
    assert bad.log("command", command="stop") is False
    print("cyber2 dziennik rotacja/0600: OK")


def test_ptz_allowlist_dns_redirect(tmp):
    saved = {k: os.environ.get(k) for k in (
        "UGV_CAMERA_ALLOWLIST", "UGV_CAMERA1_USER", "UGV_CAMERA1_PASS",
        "UGV_PTZ_USER", "UGV_PTZ_PASSWORD")}
    calls = []

    class Resp:
        def __init__(self, status=200, url=None):
            self.status, self._url = status, url

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def read(self, n=-1):
            return b"ok"

        def geturl(self):
            return self._url

    def opener_factory(resp=None):
        def opener(req, timeout=None):
            calls.append(req)
            return resp or Resp(url=req.full_url)
        return opener

    settings = {"ptz1_type": "http",
                "ptz1_url": "http://cam.local/ptz?action={action}"}
    try:
        os.environ["UGV_CAMERA_ALLOWLIST"] = \
            "cam.local:80,192.168.1.50:8080"
        os.environ["UGV_CAMERA1_USER"] = "cam1user"
        os.environ["UGV_CAMERA1_PASS"] = "cam1pass-secret"
        os.environ.pop("UGV_PTZ_USER", None)
        os.environ.pop("UGV_PTZ_PASSWORD", None)
        # allowlista + DNS prywatny: połączenie na IP, Host zachowany,
        # dane per kamera w Basic auth (nie w URL)
        r = ptz_mod.ptz_command(
            settings, 1, "left", opener=opener_factory(),
            resolver=lambda h, p: ["192.168.1.50"])
        assert r["ok"]
        req = calls[-1]
        assert "192.168.1.50" in req.full_url
        assert "cam1pass-secret" not in req.full_url
        assert req.get_header("Host") == "cam.local"
        auth = req.get_header("Authorization")
        assert base64.b64decode(auth.split()[1]).decode() == \
            "cam1user:cam1pass-secret"
        # DNS-rebinding na adres publiczny: odrzucone bez połączenia
        before = len(calls)
        try:
            ptz_mod.ptz_command(settings, 1, "left",
                                opener=opener_factory(),
                                resolver=lambda h, p: ["8.8.8.8"])
            raise AssertionError("rebinding przeszedł")
        except ValueError:
            pass
        assert len(calls) == before
        # host spoza allowlisty
        try:
            ptz_mod.ptz_command(
                {"ptz1_type": "http",
                 "ptz1_url": "http://other.local/ptz"},
                1, "left", opener=opener_factory(),
                resolver=lambda h, p: ["192.168.1.51"])
            raise AssertionError("spoza allowlisty przeszło")
        except ValueError:
            pass
        # redirect 302 i redirect na inny host: odrzucone
        for resp in (Resp(302), Resp(200, "http://evil.example/x")):
            try:
                ptz_mod.ptz_command(
                    settings, 1, "left", opener=opener_factory(resp),
                    resolver=lambda h, p: ["192.168.1.50"])
                raise AssertionError("redirect przeszedł")
            except RuntimeError:
                pass
        # ONVIF: wstrzyknięcie w profil odrzucone, poprawny działa
        onvif = {"ptz1_type": "onvif",
                 "ptz1_url": "http://cam.local/onvif/ptz_service",
                 "ptz1_profile": "x</tptz:ProfileToken><evil/>"}
        try:
            ptz_mod.ptz_command(onvif, 1, "up", opener=opener_factory(),
                                resolver=lambda h, p: ["192.168.1.50"])
            raise AssertionError("profil XML injection przeszedł")
        except ValueError:
            pass
        onvif["ptz1_profile"] = "Profile_1"
        ptz_mod.ptz_command(onvif, 1, "up", opener=opener_factory(),
                            resolver=lambda h, p: ["192.168.1.50"])
        assert b"ContinuousMove" in calls[-1].data
        # redakcja sekretu z błędu probe
        def boom(req, timeout=None):
            raise OSError("auth cam1pass-secret failed")
        probe = ptz_mod.probe_url(
            "http://cam.local/x", opener=boom, camera=1,
            resolver=lambda h, p: ["192.168.1.50"])
        assert not probe["available"]
        assert "cam1pass-secret" not in probe["error"]
        # brak allowlisty = fail-closed dla rzeczywistych połączeń
        os.environ.pop("UGV_CAMERA_ALLOWLIST")
        probe = ptz_mod.probe_url("http://127.0.0.1:9/x", timeout=0.3)
        assert not probe["available"] and "allowlist" in probe["error"]
        try:
            ptz_mod.ptz_command(settings, 1, "left")
            raise AssertionError("PTZ bez allowlisty przeszło")
        except ValueError:
            pass
        # walidacja URL
        for bad in ("http://u:p@cam.local/", "javascript:alert(1)",
                    "ftp://cam.local/"):
            try:
                ptz_mod.validate_url(bad)
                raise AssertionError(f"zły URL przeszedł: {bad}")
            except ValueError:
                pass
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    print("cyber3/5 ptz allowlista/DNS/redirect: OK")


def test_ui_xss_and_session(tmp):
    html = (ROOT / "operator/index.html").read_text(encoding="utf-8")
    # sesja preferowana, token usuwany po wymianie, brak inline handlerów
    assert 'headers["X-UGV-Session"]=session' in html
    assert 'sessionStorage.setItem("ugv_session",data.session_id)' in html
    assert 'sessionStorage.removeItem("ugv_token")' in html
    assert "onerror=" not in html
    assert "/api/demo/camera/${i}.mjpeg" in html  # kamery DEMO zachowane
    # telemetria/mapa/misja: brak surowych interpolacji dynamicznych pól
    for raw in ("${ST.battery_pct??", "${ST.speed_ms??", "${ST.x??",
                "${ST.y??", "${g.width}", "${g.resolution}",
                "${it.age_s}"):
        assert raw not in html, raw
    assert "esc(num(ST.battery_pct" in html
    node_bin = shutil.which("node")
    if not node_bin:
        print("cyber2 UI JS: pominięto wykonanie (brak node)")
        return
    esc_line = next(l for l in html.splitlines()
                    if l.startswith("const esc="))
    num_line = next(l for l in html.splitlines()
                    if l.startswith("const num="))
    telemetry = html.split("function telemetryHtml(){")[1] \
        .split("\nfunction updateDynamic")[0]
    mission = html.split("function missionText(){")[1] \
        .split("\nfunction camCard")[0]
    harness = esc_line + "\n" + num_line + """
const STATE_PL={},MODE_PL={};
let ST={state:'<script>alert(1)</script>',mode:'x',rc_ok:true,armed:true,
 battery_pct:'<img src=x onerror=alert(1)>',speed_ms:'1;evil',
 x:'<svg onload=alert(1)>',y:2,yaw:0,stop_reason:'<b>blokada</b>',
 mission:{state:'<script>evil</script>',idx:'<i>1</i>',
  waypoints:[[1,2]],total:'<u>3</u>'}};
function telemetryHtml(){""" + telemetry + """
function missionText(){""" + mission + """
const assert=require("assert");
const out=telemetryHtml()+missionText();
assert(!out.includes("<script>"),out);
assert(!out.includes("<img"),out);
assert(!out.includes("<svg"),out);
assert(out.includes("&lt;script&gt;"),out);
console.log("cyber2 UI JS XSS: OK");
"""
    path = Path(tmp) / "xss_test.js"
    path.write_text(harness)
    p = subprocess.run([node_bin, str(path)], capture_output=True,
                       text=True, timeout=15)
    assert p.returncode == 0, p.stdout + p.stderr
    print(p.stdout.strip())


def main():
    with tempfile.TemporaryDirectory() as tmp:
        test_roles_sessions_and_hardening(tmp)
    test_real_requires_auth_demo_implicit()
    with tempfile.TemporaryDirectory() as tmp:
        test_login_limit_and_stop_priority(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_security_log_rotation(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_ptz_allowlist_dns_redirect(tmp)
    with tempfile.TemporaryDirectory() as tmp:
        test_ui_xss_and_session(tmp)
    print("cyber2: OK")


if __name__ == "__main__":
    main()
