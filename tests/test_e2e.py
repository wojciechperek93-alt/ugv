"""E2E całej ścieżki bez sprzętu (M6):
mock ESP32 -> logika misji -> panel API (App) -> zdarzenie ->
powiadomienie (mock kanału) -> harmonogram.
Uruchom: python3 tests/test_e2e.py
"""
import json, sys, tempfile, threading, urllib.request
from datetime import datetime
from http.server import HTTPServer
from pathlib import Path
ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "sim")); sys.path.insert(0, str(ROOT / "operator"))
sys.path.insert(0, str(ROOT / "ros2_ws/src/ugv_missions"))
from mock_esp32 import MockEsp32
from ugv_missions.mission_logic import Mission, State
import monitoring, server

def test_e2e():
    # 1) mock ESP32: arm + AUTO + zerowa ramka -> gotowość, ruch, STOP
    m = MockEsp32(); m.arm(); m.set_auto(True, 0.0)
    m.feed('{"throttle":0,"steer":0,"stop":0}', 0.1)
    m.feed('{"throttle":0.5,"steer":0,"stop":0}', 0.2)
    m.step(0.3, 0.5); tel = m.telemetry()
    assert tel["armed"] == 1 and tel["x"] > 0, tel
    m.feed('{"throttle":0,"steer":0,"stop":1}', 0.4)
    x0 = m.telemetry()["x"]; m.step(0.5, 0.5); assert m.telemetry()["x"] == x0
    # 2) misja: start operatora, przeszkoda, brak samowznowienia
    mis = Mission([(1, 0), (2, 0)]); mis.start(operator=True)
    mis.obstacle(); assert mis.state == State.PAUSED
    mis.obstacle_cleared(); assert mis.state == State.PAUSED
    mis.resume(operator=True); mis.waypoint_reached(); mis.waypoint_reached()
    assert mis.state == State.COMPLETED
    # 3) panel API + zdarzenie + powiadomienie mock + harmonogram
    sent = []
    class FakeNotifier(monitoring.Notifier):
        def send(self, title, msg, priority="info"):
            sent.append((title, msg)); return {"webhook": "sent"}
    with tempfile.TemporaryDirectory() as td:
        mon = monitoring.Monitor(
            monitoring.EventStore(Path(td) / "e.db"), FakeNotifier())
        ev = mon.emit("person_detected", "Osoba przy bramie")
        assert ev["notified"] and sent
        assert mon.store.list()[0]["kind"] == "person_detected"
        sched = monitoring.Scheduler()
        s = [monitoring.validate_schedule(
            {"name": "nocny", "time": "22:00", "days": [5]})]
        now = datetime(2026, 12, 19, 22, 0)  # sobota
        assert sched.due(s, now, {"state": "ARMED", "battery_pct": 80,
                                  "rc_ok": True})
        assert not sched.due(s, now, {"state": "FAULT", "battery_pct": 80,
                                      "rc_ok": True})
    app = server.App(real=False)
    server.APP = app
    httpd = HTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        port = httpd.server_address[1]
        st = json.loads(urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/status", timeout=5).read())
        assert "battery_pct" in st and "state" in st, st
    finally:
        httpd.shutdown()
    print("test_e2e OK")

if __name__ == "__main__":
    test_e2e()
