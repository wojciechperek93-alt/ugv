#!/usr/bin/env python3
"""Centrum operatorskie UGV (M4): serwer stdlib, UI + API JSON.

Tryb demo (domyślny): mock protokołu ESP32 (sim/mock_esp32.py), działa
od razu bez sprzętu i ROS 2. Tryb real (--real): status z ROS 2
/ugv/status i teleop na /cmd_vel_teleop przez ros_adapter; bez ROS 2
status = unavailable (nie udajemy danych).

Bezpieczeństwo: teleop tylko przy aktywnym RC (rc_ok ze statusu),
komenda teleop wygasa po 0,4 s bez odświeżenia (deadman), STOP zawsze
dostępny i zatrzaskuje się do świadomego resetu, brak samowznowienia
misji po stopie/awarii.
Uruchomienie: python3 operator/server.py [--port 8080] [--real]
"""
import argparse, json, math, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))
sys.path.insert(0, str(Path(__file__).parent))
from mock_esp32 import MockEsp32  # noqa: E402
from monitoring import (EventStore, Monitor, Notifier, Scheduler,  # noqa: E402
                        validate_schedule)

DEADMAN_S = 0.4
DATA = Path(__file__).parent / "data.json"


class DemoVehicle:
    """Pojazd demo na mocku protokołu: pozycja, bateria, misja, zdarzenia."""
    def __init__(self):
        self.mock = MockEsp32()
        self.mock.arm()
        self.mock.set_auto(True, time.monotonic())
        self.rc_ok = True
        self.battery = 87.0
        self.mode = "MANUAL"
        self.stop_latch = False
        self.teleop = (0.0, 0.0)
        self.teleop_t = 0.0
        self.mission = {"state": "idle", "waypoints": [[8, 0], [8, 8], [0, 8], [0, 0]], "idx": 0}
        self.events = []
        self.lock = threading.Lock()
        self.event("system", "Tryb demo uruchomiony (mock ESP32)")

    def event(self, kind, msg):
        self.events.append({"t": time.strftime("%H:%M:%S"), "kind": kind, "msg": msg})
        self.events = self.events[-100:]

    def tick(self, dt=0.1):
        with self.lock:
            now = time.monotonic()
            if now - self.teleop_t > DEADMAN_S:
                self.teleop = (0.0, 0.0)  # deadman: brak odświeżenia = stop
            t, s = self.teleop
            if self.mission["state"] == "running" and not self.stop_latch:
                wp = self.mission["waypoints"][self.mission["idx"]]
                dx, dy = wp[0] - self.mock.x, wp[1] - self.mock.y
                if math.hypot(dx, dy) < 0.4:
                    self.event("misja", f"Waypoint {self.mission['idx']+1} osiągnięty")
                    self.mission["idx"] += 1
                    if self.mission["idx"] >= len(self.mission["waypoints"]):
                        self.mission["state"] = "idle"; self.mission["idx"] = 0
                        self.event("misja", "Patrol zakończony")
                    t, s = 0.0, 0.0
                else:
                    ang = math.atan2(dy, dx) - self.mock.yaw
                    ang = math.atan2(math.sin(ang), math.cos(ang))
                    t, s = 0.35, max(-0.6, min(0.6, ang))
            frame = json.dumps({"throttle": round(t, 3), "steer": round(s, 3),
                                "stop": 1 if self.stop_latch else 0},
                               separators=(",", ":"))
            self.mock.feed(frame, now)
            v, om = self.mock.step(now, dt)
            self.speed = v
            self.battery = max(0.0, self.battery - abs(v) * dt * 0.002)

    def status(self):
        with self.lock:
            reason = None
            if self.stop_latch: reason = "STOP operatora"
            elif not self.rc_ok: reason = "brak RC"
            elif self.mock.fault: reason = "FAULT napędu"
            return {
                "available": True, "demo": True, "rc_ok": self.rc_ok,
                "armed": self.mock.armed, "mode": self.mode,
                "state": "ESTOP" if self.stop_latch else
                         ("FAULT" if self.mock.fault else "ARMED"),
                "stop_reason": reason, "battery_pct": round(self.battery, 1),
                "speed_ms": round(getattr(self, "speed", 0.0), 2),
                "x": round(self.mock.x, 2), "y": round(self.mock.y, 2),
                "yaw": round(self.mock.yaw, 3),
                "mission": self.mission, "events": self.events[-30:],
            }


class App:
    def __init__(self, real=False):
        self.real = real
        self.vehicle = None if real else DemoVehicle()
        self.adapter = None
        if real:
            from ros_adapter import RosAdapter
            self.adapter = RosAdapter()
        # M5: historia zdarzeń + reguły/powiadomienia + harmonogramy
        self.monitor = Monitor(
            EventStore(Path(__file__).parent / "events.db"), Notifier())
        self.scheduler = Scheduler()
        self.monitor.emit("system", "Panel operatora uruchomiony")
        self.store = {"schedules": [], "settings":
                      {"camera1": "", "camera2": "", "name": "UGV patrolowy"}}
        if DATA.exists():
            try: self.store.update(json.loads(DATA.read_text()))
            except Exception: pass

    def save(self):
        DATA.write_text(json.dumps(self.store, ensure_ascii=False, indent=1))

    def status(self):
        if self.real:
            st = self.adapter.status()
            st.setdefault("mission", {"state": "unavailable", "waypoints": [], "idx": 0})
            st.setdefault("events", [])
            return st
        return self.vehicle.status()


APP = None
HTML = (Path(__file__).parent / "index.html").read_text(encoding="utf-8")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            body = HTML.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers(); self.wfile.write(body)
        elif self.path == "/api/status":
            self.send_json(APP.status())
        elif self.path == "/api/config":
            self.send_json(APP.store)
        elif self.path.startswith("/api/events"):
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(self.path).query)
            self.send_json({"events": APP.monitor.store.list(
                limit=int(q.get("limit", [100])[0]),
                kind=q.get("kind", [None])[0],
                min_priority=q.get("min_priority", [None])[0])})
        elif self.path == "/api/notifications":
            self.send_json(APP.monitor.notifier.status())
        else:
            self.send_json({"error": "not found"}, 404)

    def do_POST(self):
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except Exception:
            return self.send_json({"error": "bad json"}, 400)
        v = APP.vehicle
        if self.path == "/api/stop":  # STOP zawsze, bez warunków
            if v:
                with v.lock:
                    v.stop_latch = True; v.teleop = (0, 0)
                    if v.mission["state"] == "running": v.mission["state"] = "paused"
                    v.event("stop", "STOP operatora (zatrzask)")
                APP.monitor.emit("estop", "STOP operatora (zatrzask)")
            elif APP.adapter: APP.adapter.stop()
            return self.send_json({"ok": True, "stop_latch": True})
        if self.path == "/api/stop/reset":
            if v:
                with v.lock:
                    v.stop_latch = False; v.event("stop", "Reset STOP przez operatora")
            return self.send_json({"ok": True})
        if self.path == "/api/teleop":
            st = APP.status()
            if not st.get("rc_ok"):
                return self.send_json({"error": "teleop zablokowany: brak aktywnego RC"}, 403)
            if st.get("stop_reason") == "STOP operatora":
                return self.send_json({"error": "STOP aktywny"}, 403)
            t = max(-1, min(1, float(data.get("throttle", 0))))
            s = max(-1, min(1, float(data.get("steer", 0))))
            if v:
                with v.lock: v.teleop, v.teleop_t = (t, s), time.monotonic()
            elif APP.adapter: APP.adapter.teleop(t, s)
            return self.send_json({"ok": True, "deadman_s": DEADMAN_S})
        if self.path == "/api/mission":
            action = data.get("action")
            if v:
                with v.lock:
                    if action == "start" and not v.stop_latch:
                        v.mission["state"] = "running"; v.event("misja", "Patrol start")
                    elif action == "pause":
                        v.mission["state"] = "paused"; v.event("misja", "Patrol pauza")
                    elif action == "stop":
                        v.mission["state"] = "idle"; v.mission["idx"] = 0
                        v.event("misja", "Patrol stop")
                    elif action == "waypoints":
                        v.mission["waypoints"] = [[float(a), float(b)]
                                                   for a, b in data["waypoints"]]
                    else:
                        return self.send_json({"error": "niedozwolona akcja"}, 400)
                return self.send_json({"ok": True, "mission": v.mission})
            return self.send_json({"error": "misje real: przez ROS 2/Nav2 (M3)"}, 501)
        if self.path == "/api/schedules":
            try:
                APP.store["schedules"] = [validate_schedule(x)
                                          for x in data.get("schedules", [])]
            except ValueError as exc:
                return self.send_json({"error": str(exc)}, 400)
            APP.save(); return self.send_json({"ok": True,
                                               "schedules": APP.store["schedules"]})
        if self.path == "/api/events":  # zdarzenie z percepcji/ROS (M3/M5)
            kind = str(data.get("kind", "system"))
            r = APP.monitor.emit(kind, str(data.get("msg", kind)))
            return self.send_json({"ok": True, **r})
        if self.path == "/api/settings":
            APP.store["settings"].update(data); APP.save()
            return self.send_json({"ok": True, "settings": APP.store["settings"]})
        if self.path == "/api/demo/rc":  # tylko demo: symulacja utraty RC
            if v: v.rc_ok = bool(data.get("rc_ok", True))
            return self.send_json({"ok": True})
        self.send_json({"error": "not found"}, 404)


def main():
    global APP
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--real", action="store_true", help="ROS 2 zamiast demo")
    args = ap.parse_args()
    APP = App(real=args.real)
    if APP.vehicle:
        def loop():
            from datetime import datetime
            n = 0
            while True:
                APP.vehicle.tick(); n += 1
                if n % 10:  # monitoring/harmonogram co ~1 s, tick co 0,1 s
                    time.sleep(0.1); continue
                st = APP.vehicle.status()
                APP.monitor.check_status(st)
                for sch in APP.scheduler.due(APP.store["schedules"],
                                             datetime.now(), st):
                    with APP.vehicle.lock:
                        if not APP.vehicle.stop_latch:
                            APP.vehicle.mission["state"] = "running"
                            APP.vehicle.event("misja",
                                              f"Patrol z harmonogramu: {sch['name']}")
                    APP.monitor.emit("mission_started",
                                     f"Patrol z harmonogramu: {sch['name']}")
                time.sleep(0.1)
        threading.Thread(target=loop, daemon=True).start()
    print(f"Centrum operatorskie: http://{args.host}:{args.port} "
          f"({'REAL/ROS2' if args.real else 'DEMO'})")
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
