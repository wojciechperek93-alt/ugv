"""Testy centrum operatorskiego: serwer demo + ścieżki użytkownika."""
import json, subprocess, sys, time, urllib.request, urllib.error
from pathlib import Path
ROOT = Path(__file__).parent.parent
PORT = 18099
B = f"http://127.0.0.1:{PORT}"

def call(path, data=None):
    req = urllib.request.Request(B + path,
        data=json.dumps(data).encode() if data is not None else None,
        headers={"Content-Type": "application/json"},
        method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")

def main():
    srv = subprocess.Popen([sys.executable, str(ROOT/"operator/server.py"),
                            "--port", str(PORT), "--host", "127.0.0.1"])
    try:
        for _ in range(50):
            try:
                code, st = call("/api/status"); break
            except Exception: time.sleep(0.1)
        assert code == 200 and st["demo"] and st["rc_ok"], st
        with urllib.request.urlopen(B + "/", timeout=5) as r:
            html = r.read().decode()
        assert "STOP" in html and "Teleop" in html
        # teleop przy RC + deadman: ruch, potem wygaśnięcie
        code, _ = call("/api/teleop", {"throttle": 0.6, "steer": 0}); assert code == 200
        time.sleep(0.35)
        _, st = call("/api/status"); assert st["x"] > 0, st
        time.sleep(0.6)
        _, st = call("/api/status"); x1 = st["x"]; time.sleep(0.8)
        _, st = call("/api/status"); assert abs(st["x"] - x1) < 0.05, "deadman nie zatrzymał"
        # bramka RC
        call("/api/demo/rc", {"rc_ok": False})
        code, _ = call("/api/teleop", {"throttle": 0.5, "steer": 0}); assert code == 403
        call("/api/demo/rc", {"rc_ok": True})
        # misja start/pauza, STOP zatrzask i brak samowznowienia
        call("/api/mission", {"action": "start"})
        time.sleep(0.3)
        _, st = call("/api/status"); assert st["mission"]["state"] == "running"
        call("/api/stop", {})
        _, st = call("/api/status")
        assert st["state"] == "ESTOP" and st["mission"]["state"] == "paused"
        code, _ = call("/api/teleop", {"throttle": 0.5, "steer": 0}); assert code == 403
        call("/api/stop/reset", {})
        _, st = call("/api/status"); assert st["mission"]["state"] == "paused"
        # harmonogram + ustawienia
        call("/api/schedules", {"schedules": [{"time": "22:00", "name": "nocny"}]})
        _, cfg = call("/api/config"); assert cfg["schedules"][0]["name"] == "nocny"
        print("operator: OK")
    finally:
        srv.terminate()

if __name__ == "__main__":
    main()
