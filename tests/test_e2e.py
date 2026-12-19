"""E2E całej ścieżki przez adaptery/mock transport (M6, audyt RC):
panel HTTP -> misja (API) -> adapter (mock transportu ROS) -> nawigacja
(logika misji) -> napęd (mock ESP32, ścisły protokół) -> zdarzenie ->
powiadomienie (mock kanału) -> harmonogram. Plus config/ugv.yaml.
Uruchom: python3 tests/test_e2e.py
"""
import json, sys, tempfile, threading, urllib.request
from datetime import datetime
from http.server import HTTPServer
from pathlib import Path
ROOT = Path(__file__).parent.parent
for d in ("sim", "operator", "config", "ros2_ws/src/ugv_missions"):
    sys.path.insert(0, str(ROOT / d))
from mock_esp32 import MockEsp32
from ugv_missions.mission_logic import Mission, State
import monitoring, server, ugv_config

class MockTransportAdapter:
    """Adapter panelu na mock transporcie: komendy misji/teleop/STOP
    trafiają do logiki misji i mocka ESP32 jak przez ROS+bridge."""
    def __init__(self):
        self.esp = MockEsp32(); self.esp.arm(); self.esp.set_auto(True, 0.0)
        self.esp.feed('{"throttle":0,"steer":0,"stop":0}', 0.1)
        self.mission_obj = Mission([]); self.stop_latch = False; self.t = 0.1
        self.published = []
    def status(self):
        tel = self.esp.telemetry()
        return {"available": True, "state": "ARMED" if tel["armed"] else "DISARMED",
                "rc_ok": True, "battery_pct": 80, "speed_ms": tel.get("speed", 0),
                "x": tel["x"], "y": tel["y"], "yaw": tel.get("yaw", 0),
                "mission": {"state": self.mission_obj.state.value,
                            "waypoints": self.mission_obj.waypoints,
                            "idx": self.mission_obj.index},
                "events": [], "stop_latch": self.stop_latch}
    def mission_cmd(self, action, waypoints=None):
        self.published.append((action, waypoints))
        if action == "start":
            self.mission_obj = Mission(waypoints or [(1, 0)])
            self.mission_obj.start(operator=True)
            self.t += 0.1
            self.esp.feed('{"throttle":0.5,"steer":0,"stop":0}', self.t)
            self.esp.step(self.t + 0.1, 0.5)
        elif action in ("pause", "stop", "cancel"):
            self.mission_obj.pause(operator=True)
            self.esp.feed('{"throttle":0,"steer":0,"stop":1}', self.t + 0.2)
        elif action == "resume":
            self.mission_obj.resume(operator=True)
        return {"ok": True, "mission": self.status()["mission"]}
    # interfejs App: mission(action, waypoints)
    def mission(self, action, waypoints=None):
        return self.mission_cmd(action, waypoints)
    def teleop(self, t, s):
        return {"ok": True}
    def stop(self):
        self.stop_latch = True
        self.esp.feed('{"throttle":0,"steer":0,"stop":1}', self.t + 0.3)
        return {"ok": True, "stop_latch": True, "confirmed": True, "published": True}
    def reset_stop(self):
        self.stop_latch = False
        return {"ok": True, "stop_latch": False}

def post(port, path, body, token=None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json",
                 **({"X-UGV-Session": token[8:]} if token and token.startswith("session:") else {"X-UGV-Token": token} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")

def test_e2e():
    cfg = ugv_config.load()
    assert ugv_config.get(cfg, "operator.port") == 8080
    assert ugv_config.get(cfg, "vehicle.battery_profile") in ("10S", "12S")
    sent = []
    class FakeNotifier(monitoring.Notifier):
        def send(self, title, msg, priority="info"):
            sent.append((title, msg)); return {"webhook": "sent"}
    with tempfile.TemporaryDirectory() as td:
        mon = monitoring.Monitor(
            monitoring.EventStore(Path(td) / "e.db"), FakeNotifier())
        adapter = MockTransportAdapter()
        app = server.App(real=True, adapter=adapter, token="sekret-test",
                         data_path=str(Path(td) / "data.json"), monitor=mon)
        httpd = HTTPServer(("127.0.0.1", 0), server.make_handler(app))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            port = httpd.server_address[1]
            # bez tokenu: 403, bez deklaracji sukcesu
            code, _ = post(port, "/api/mission",
                           {"action": "start", "waypoints": [[1, 0]]})
            assert code == 403, code
            # sesja operatora (ruch tylko z ważną sesją)
            code, sess = post(port, "/api/session", {}, token="sekret-test")
            assert code == 200 and sess["session_id"], (code, sess)
            # panel -> misja -> nawigacja -> napęd mock
            code, body = post(port, "/api/mission",
                              {"action": "start", "waypoints": [[1, 0], [2, 0]]},
                              token="session:" + sess["session_id"])
            assert code == 200, (code, body)
            assert adapter.mission_obj.state == State.RUNNING
            assert adapter.esp.telemetry()["x"] > 0  # napęd ruszył
            # zdarzenie -> powiadomienie
            ev = mon.emit("person_detected", "Osoba przy bramie")
            assert ev["notified"] and sent
            # STOP przez panel: zatrzask, napęd stoi
            code, body = post(port, "/api/stop", {}, token="sekret-test")
            assert code in (200, 202) and adapter.stop_latch
            x0 = adapter.esp.telemetry()["x"]
            adapter.esp.step(adapter.t + 1.0, 0.5)
            assert adapter.esp.telemetry()["x"] == x0
        finally:
            httpd.shutdown()
        # harmonogram: bramka telemetrii
        sched = monitoring.Scheduler()
        s = [monitoring.validate_schedule(
            {"name": "nocny", "time": "22:00", "days": [5]})]
        now = datetime(2026, 12, 19, 22, 0)
        assert sched.due(s, now, {"available": True, "state": "ARMED", "armed": True,
                                  "auto": True, "battery_pct": 80,
                                  "rc_ok": True})
        assert not sched.due(s, now, {"available": False})
    print("test_e2e OK")

if __name__ == "__main__":
    test_e2e()
