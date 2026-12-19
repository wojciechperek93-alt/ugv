#!/usr/bin/env python3
"""Centrum operatorskie UGV (M4): serwer stdlib, UI + API JSON.

Tryb demo (domyślny): mock protokołu ESP32 (sim/mock_esp32.py), działa
od razu bez sprzętu i ROS 2. Tryb real (--real): kontrakt przez
ros_adapter — status /ugv/status + /odom + /battery_state +
/ugv/mission_status + /ugv/events, teleop /cmd_vel_teleop, misje
/ugv/mission_cmd (String JSON), jawny STOP /ugv/stop_cmd (String JSON).
Bez ROS 2 status = unavailable (nie udajemy danych), komendy = 503.

Bezpieczeństwo:
- Autoryzacja: UGV_OPERATOR_TOKEN (nagłówek X-UGV-Token albo
  Authorization: Bearer ...). Z tokenem całe /api/* wymaga tokenu
  (403 bez/zły). Bez tokenu serwer wolno bindować TYLKO na loopback —
  dotyczy demo i real; bind poza loopback bez tokenu = odmowa startu.
- Bind: --host/--port > UGV_OPERATOR_HOST/UGV_OPERATOR_PORT >
  127.0.0.1:8080 (real i demo).
- Teleop tylko przy aktywnym RC (rc_ok ze statusu mostu, brak pola =
  False), komenda wygasa po 0,4 s bez odświeżenia (deadman).
- STOP zawsze dostępny (z tokenem, jeśli ustawiony) i zatrzaskuje się;
  w real reset dopiero po potwierdzeniu neutralnego stanu. Brak
  samowznowienia misji po stopie/awarii; start przy zatrzasku = 403.
- Monitoring/harmonogramy (M5) działają w demo i w real.

Uruchomienie: python3 operator/server.py [--host H] [--port 8080] [--real]
"""
import argparse, hmac, ipaddress, json, math, os, sys, threading, time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))
sys.path.insert(0, str(Path(__file__).parent))
from mock_esp32 import MockEsp32  # noqa: E402
from monitoring import (EventStore, Monitor, Notifier, Scheduler,  # noqa: E402
                        validate_schedule)
from ros_adapter import validate_waypoints  # noqa: E402
import diagnostics as diag_mod  # noqa: E402
import ptz as ptz_mod  # noqa: E402
import demo_camera  # noqa: E402

DEADMAN_S = 0.4
DATA = Path(__file__).parent / "data.json"
TOKEN_HEADER = "X-UGV-Token"


class ApiError(Exception):
    def __init__(self, code, message, extra=None):
        super().__init__(message)
        self.code, self.message, self.extra = code, message, extra or {}


def is_loopback(host):
    if host in ("localhost",):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def resolve_bind(host_cli=None, port_cli=None, real=False, token=None,
                 env=None):
    """Bind z CLI > env > domyślny 127.0.0.1:8080; poza loopback tylko
    z tokenem. Zwraca (host, port) albo rzuca ValueError."""
    env = os.environ if env is None else env
    cfg_host = cfg_port = None
    try:  # config/ugv.yaml = jedno źródło prawdy (CLI > env > config)
        sys.path.insert(0, str(Path(__file__).parent.parent / "config"))
        import ugv_config
        cfg = ugv_config.load()
        cfg_host = ugv_config.get(cfg, "operator.host")
        cfg_port = ugv_config.get(cfg, "operator.port")
    except Exception:
        pass
    host = host_cli or env.get("UGV_OPERATOR_HOST") or cfg_host or "127.0.0.1"
    port_raw = port_cli if port_cli is not None else \
        env.get("UGV_OPERATOR_PORT") or cfg_port or 8080
    try:
        port = int(port_raw)
    except (TypeError, ValueError):
        raise ValueError(f"zły port panelu: {port_raw!r}") from None
    if not 0 <= port <= 65535:
        raise ValueError(f"port poza zakresem: {port}")
    if not token and not is_loopback(host):
        raise ValueError(
            f"bind {host} poza loopback wymaga UGV_OPERATOR_TOKEN "
            f"({'real' if real else 'demo'} bez tokenu tylko localhost)")
    return host, port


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
        self.speed = 0.0
        self.mission = {"state": "idle",
                        "waypoints": [[8, 0, 0], [8, 8, 0], [0, 8, 0], [0, 0, 0]],
                        "idx": 0}
        self.events = []
        self.trajectory = [[0.0, 0.0]]
        self.lock = threading.Lock()
        self.event("system", "Tryb demo uruchomiony (mock ESP32)")

    def event(self, kind, msg):
        self.events.append({"t": time.strftime("%H:%M:%S"),
                            "kind": kind, "msg": msg})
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
                    self.event("misja",
                               f"Waypoint {self.mission['idx']+1} osiągnięty")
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
            pt = [round(self.mock.x, 2), round(self.mock.y, 2)]
            if math.hypot(pt[0] - self.trajectory[-1][0],
                          pt[1] - self.trajectory[-1][1]) >= 0.1:
                self.trajectory = (self.trajectory + [pt])[-500:]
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
                "auto": self.mode == "AUTO",
                "state": "ESTOP" if self.stop_latch else
                         ("FAULT" if self.mock.fault else "ARMED"),
                "stop_reason": reason, "stop_latch": self.stop_latch,
                "stop_confirmed": self.stop_latch,
                "battery_pct": round(self.battery, 1),
                "speed_ms": round(self.speed, 2),
                "x": round(self.mock.x, 2), "y": round(self.mock.y, 2),
                "yaw": round(self.mock.yaw, 3),
                "mission": dict(self.mission), "events": self.events[-30:],
                "trajectory": list(self.trajectory),
                "map": demo_map(),
                "diagnostics": {
                    "lidar": {"state": "unknown"},
                    "imu": {"state": "unknown"},
                    "gnss": {"state": "unknown"},
                    "boards": {"state": "ok", "value": "mock ESP32 (demo)"},
                    "router": {"state": "unknown"},
                    "bms": {"value": "demo", "current_a": round(abs(self.speed) * 2.1, 2)},
                    "temperatures": {"values": {"ESP32 (demo)": 41, "płyty (demo)": 38}},
                },
                "freshness": {"status_age_s": 0.0, "odom_age_s": 0.0,
                              "battery_age_s": 0.0, "mission_age_s": 0.0,
                              "map_age_s": 0.0},
            }


def demo_map():
    """Syntetyczna mapa occupancy DEMO (oznaczona source=demo): hala
    20x16 m, ściany na obwodzie i przeszkody; nigdy nie udaje /map."""
    w, h, res = 40, 32, 0.5
    data = [0] * (w * h)
    for r in range(h):
        for c in range(w):
            if r in (0, h - 1) or c in (0, w - 1):
                data[r * w + c] = 100
            elif (10 <= c <= 13 and 8 <= r <= 11) or \
                    (26 <= c <= 29 and 20 <= r <= 23):
                data[r * w + c] = 100
            elif c >= 34 and r >= 26:
                data[r * w + c] = -1  # nieznane
    return {"width": w, "height": h, "resolution": res,
            "origin": [-2.0, -2.0], "frame_id": "map (demo)",
            "data": data, "source": "demo", "age_s": 0.0}


SETTINGS_DEFAULTS = {
    "camera1": "", "camera2": "", "name": "UGV patrolowy",
    "camera1_model": "", "camera2_model": "",
    "ptz1_type": "", "ptz1_url": "", "ptz1_profile": "",
    "ptz2_type": "", "ptz2_url": "", "ptz2_profile": "",
}


class App:
    """Logika panelu niezależna od HTTP (testowalna z fake adapterem)."""

    def __init__(self, real=False, adapter=None, token=None,
                 data_path=None, events_path=None, monitor=None):
        self.real = real
        # token=None -> z env; token="" -> świadomie bez tokenu (testy/demo)
        self.token = os.environ.get("UGV_OPERATOR_TOKEN", "") \
            if token is None else token
        self.vehicle = None if real else DemoVehicle()
        self.adapter = adapter
        if real and self.adapter is None:
            from ros_adapter import RosAdapter
            self.adapter = RosAdapter()
        # M5: historia zdarzeń + reguły/powiadomienia + harmonogramy
        self.monitor = monitor or Monitor(
            EventStore(events_path or Path(__file__).parent / "events.db"),
            Notifier())
        self.scheduler = Scheduler(
            state_path=events_path or Path(__file__).parent / "events.db")
        self.ros_events = None
        if real:
            # Restart panelu REAL: zatrzask STOP od startu, bez
            # samowznowienia misji; ruch dopiero po jawnym resecie
            # (potwierdzony neutralny stan) i aktywnym RC.
            try:
                self.adapter.stop_latch = True
            except Exception:
                pass
            try:
                from ros_events import RosEventAdapter
                self.ros_events = RosEventAdapter(
                    self.monitor, node=getattr(self.adapter, "node", None))
            except Exception:
                self.ros_events = None
            try:
                self.monitor.flush_notifications(force=True)
            except Exception:
                pass
        self.monitor.emit("system", "Panel operatora uruchomiony")
        self.data_path = Path(data_path) if data_path else DATA
        self.store = {"schedules": [], "settings": dict(SETTINGS_DEFAULTS)}
        if self.data_path.exists():
            try:
                loaded = json.loads(self.data_path.read_text())
                self.store["schedules"] = loaded.get("schedules", [])
                self.store["settings"].update(loaded.get("settings", {}))
            except Exception: pass
        self._last_map = None
        self._camera_probe = {}
        self._camera_probe_t = 0.0
        self._stop_bg = threading.Event()
        self._bg_thread = None
        self._monitor_sig = None
        self._monitor_sig_t = 0.0

    def save(self):
        self.data_path.write_text(
            json.dumps(self.store, ensure_ascii=False, indent=1))

    def role(self, headers):
        """Rola: 'operator' (sterowanie), 'viewer' (tylko podgląd GET)
        albo None. Tokeny wyłącznie z env: UGV_OPERATOR_TOKEN,
        UGV_VIEWER_TOKEN. Bez tokenów (loopback/demo) rola operator."""
        viewer = os.environ.get("UGV_VIEWER_TOKEN", "")
        if not self.token and not viewer:
            return "operator"
        given = headers.get(TOKEN_HEADER) or ""
        if not given:
            auth = headers.get("Authorization") or ""
            given = auth[7:] if auth.lower().startswith("bearer ") else ""
        if self.token and given and hmac.compare_digest(given, self.token):
            return "operator"
        if viewer and given and hmac.compare_digest(given, viewer):
            return "viewer"
        return None

    def authorized(self, headers, write=False):
        r = self.role(headers)
        return r == "operator" if write else r is not None

    def status(self):
        if self.real:
            st = self.adapter.status()
            st.setdefault("rc_ok", False)
            st.setdefault("mission",
                          {"state": "unavailable", "waypoints": [], "idx": 0})
            st.setdefault("events", [])
            st.setdefault("stop_latch", False)
        else:
            st = self.vehicle.status()
        # Q1: jednoznaczne źródło — DEMO / REAL / NIEZNANY (brak danych
        # w real nigdy nie wygląda jak sprawny pojazd).
        st["source_label"] = ("DEMO" if st.get("demo") else
                              "REAL" if st.get("available") else "NIEZNANY")
        grid = st.get("map")
        st["map_available"] = bool(grid)
        st["map_age_s"] = grid.get("age_s") if grid else None
        st["map_source"] = grid.get("source") if grid else None
        self._last_map = grid
        st.pop("map", None)  # siatka osobno: GET /api/map (nie co 1 s w statusie)
        st.setdefault("trajectory", [])
        st.setdefault("diagnostics", {})
        st.setdefault("freshness", {})
        try:
            st["active_alerts"] = len(self.monitor.store.active_alerts())
        except Exception:
            st["active_alerts"] = None
        return st

    def map_data(self):
        st = self.status()
        return {"map": self._last_map, "trajectory": st["trajectory"],
                "x": st.get("x"), "y": st.get("y"), "yaw": st.get("yaw"),
                "waypoints": (st.get("mission") or {}).get("waypoints", []),
                "source_label": st["source_label"]}

    def cameras_status(self, force=False):
        """Dostępność kamer: realny probe URL (cache 10 s)."""
        now = time.monotonic()
        if not force and self._camera_probe and \
                now - self._camera_probe_t < 10:
            return self._camera_probe
        out = {}
        for i in (1, 2):
            url = self.store["settings"].get(f"camera{i}") or ""
            if not url and not self.real:
                # DEMO bez skonfigurowanej kamery: symulowany strumień
                # (jawnie oznaczony), żeby pulpit nie był pusty. REAL
                # bez kamery nadal = brak obrazu, bez fałszywego feedu.
                probe = {"available": True, "configured": False,
                         "source": "demo",
                         "stream_url": f"/api/demo/camera/{i}.mjpeg",
                         "snapshot_url": f"/api/demo/camera/{i}.png",
                         "error": None}
            else:
                probe = ptz_mod.probe_url(url) if url else {
                    "available": False, "configured": False,
                    "error": "brak adresu"}
            out[f"camera{i}"] = {
                **probe, "url_configured": bool(url),
                "model": self.store["settings"].get(f"camera{i}_model", ""),
                "age_s": 0.0}
        self._camera_probe, self._camera_probe_t = out, now
        return out

    def diagnostics(self):
        return diag_mod.build_diagnostics(
            self.status(), self.store["settings"],
            cameras=self.cameras_status(),
            disk_path=self.monitor.store.path)

    def demo_person_event(self):
        """DEMO: zdarzenie 'Wykryto osobę' z nieruchomą klatką z chwili
        alarmu, zapisaną do prywatnego katalogu dowodów (jak REAL) —
        nie link do bieżącego strumienia, który zmienia się po alarmie."""
        if self.real:
            raise ApiError(404, "demo/person niedostępne w trybie real")
        now = time.time()
        frame = demo_camera.render_frame(1, t=now)
        ev_dir = Path(os.environ.get(
            "UGV_EVIDENCE_DIR",
            Path.home() / ".local" / "share" / "ugv" / "evidence"))
        name = (time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
                + f"-{int(now * 1000) % 1000:03d}-demo-osoba.png")
        try:
            ev_dir.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(ev_dir, 0o700)
            except OSError:
                pass
            fd = os.open(ev_dir / name,
                         os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                os.write(fd, frame)
            finally:
                os.close(fd)
        except OSError as exc:
            raise ApiError(500, f"zapis klatki dowodowej nieudany: {exc}")
        return self.monitor.emit(
            "person_detected",
            "Wykryto osobę (DEMO — symulacja, kamera 1)",
            payload={"class": "osoba", "confidence": 0.92,
                     "uncertainty": 0.08, "source": "demo",
                     "location": None, "location_available": False,
                     "evidence": {"image_url": f"/api/evidence/{name}",
                                  "source": "demo"}})

    def ack_alert(self, event_id, action="ack", minutes=15):
        try:
            eid = int(event_id)
        except (TypeError, ValueError):
            raise ApiError(400, "ack: id zdarzenia musi być liczbą") from None
        try:
            row = self.monitor.store.ack(eid, action=action,
                                         minutes=minutes)
        except ValueError as exc:
            raise ApiError(400, str(exc)) from None
        if row is None:
            raise ApiError(404, f"zdarzenie {eid} nie istnieje")
        return {"ok": True, "event": row,
                "active_alerts": self.monitor.store.active_alerts()}

    # -- komendy ---------------------------------------------------------
    def stop(self):
        """STOP: demo zatrzask lokalny; real publikacja + zatrzask adaptera.
        Zwraca (kod HTTP, body): 200 potwierdzony, 202 opublikowany bez
        potwierdzenia, 503 nieopublikowany (zatrzask i tak ustawiony)."""
        if self.vehicle:
            v = self.vehicle
            with v.lock:
                v.stop_latch = True; v.teleop = (0.0, 0.0)
                if v.mission["state"] == "running":
                    v.mission["state"] = "paused"
                v.event("stop", "STOP operatora (zatrzask)")
            self.monitor.emit("estop", "STOP operatora (zatrzask)")
            return 200, {"ok": True, "stop_latch": True,
                         "published": True, "confirmed": True}
        result = self.adapter.stop()
        self.monitor.emit("estop", "STOP operatora (zatrzask, real)")
        if not result["published"]:
            return 503, {"ok": False, **result,
                         "error": "STOP nieopublikowany (ROS 2 niedostępne); "
                                  "zatrzask panelu ustawiony, pojazd mógł "
                                  "nie otrzymać STOP"}
        if not result["confirmed"]:
            return 202, {"ok": True, **result,
                         "warning": "STOP opublikowany, brak jeszcze "
                                    "potwierdzenia w /ugv/status"}
        return 200, {"ok": True, **result}

    def reset_stop(self):
        if self.vehicle:
            v = self.vehicle
            with v.lock:
                v.stop_latch = False
                v.event("stop", "Reset STOP przez operatora")
            return 200, {"ok": True, "stop_latch": False}
        result = self.adapter.reset_stop()
        if not result["ok"]:
            code = 409 if "neutralnego" in result.get("error", "") else 503
            return code, {"ok": False, **result}
        return 200, {"ok": True, **result}

    def teleop(self, throttle, steer):
        try:
            t, s = float(throttle), float(steer)
        except (TypeError, ValueError):
            raise ApiError(400, "teleop: throttle/steer muszą być liczbami") \
                from None
        if not (math.isfinite(t) and math.isfinite(s)):
            raise ApiError(400, "teleop: throttle/steer muszą być skończone")
        t, s = max(-1.0, min(1.0, t)), max(-1.0, min(1.0, s))
        if t == 0.0 and s == 0.0:
            # Komenda zero (deadman/puszczenie przycisku) nigdy nie jest
            # blokowana bramką RC ani zatrzaskiem — to komenda zatrzymania.
            if self.vehicle:
                with self.vehicle.lock:
                    self.vehicle.teleop = (0.0, 0.0)
                    self.vehicle.teleop_t = time.monotonic()
            else:
                try:
                    self.adapter.teleop(0.0, 0.0)
                except (RuntimeError, ValueError) as exc:
                    raise ApiError(503, str(exc)) from None
            return {"ok": True, "deadman_s": DEADMAN_S}
        st = self.status()
        if st.get("stop_latch") and (t or s):
            raise ApiError(403, "STOP aktywny (zatrzask operatora)")
        if not st.get("available"):
            raise ApiError(503, st.get("stop_reason") or "pojazd niedostępny")
        if not st.get("rc_ok"):
            raise ApiError(403, "teleop zablokowany: brak aktywnego RC")
        if self.vehicle:
            with self.vehicle.lock:
                self.vehicle.teleop = (t, s)
                self.vehicle.teleop_t = time.monotonic()
        else:
            try:
                self.adapter.teleop(t, s)
            except PermissionError as exc:
                raise ApiError(403, str(exc)) from None
            except (RuntimeError, ValueError) as exc:
                raise ApiError(503, str(exc)) from None
        return {"ok": True, "deadman_s": DEADMAN_S}

    def mission(self, action, waypoints=None):
        """Start/pauza/resume/stop/anulowanie/trasa — demo lokalnie, real
        przez RosAdapter na /ugv/mission_cmd (nigdy 501)."""
        if action not in ("start", "pause", "resume", "stop", "cancel",
                          "waypoints"):
            raise ApiError(400, f"niedozwolona akcja misji: {action!r}")
        route = None
        if waypoints is not None:
            try:
                route = validate_waypoints(waypoints)
            except ValueError as exc:
                raise ApiError(400, str(exc)) from None
        if action == "waypoints" and route is None:
            raise ApiError(400, "akcja waypoints wymaga listy waypointów")
        if self.vehicle:
            v = self.vehicle
            with v.lock:
                if action in ("start", "resume") and v.stop_latch:
                    raise ApiError(403, "STOP aktywny — reset STOP przed "
                                        "startem misji")
                if action == "waypoints" and \
                        v.mission["state"] == "running":
                    raise ApiError(409, "zatrzymaj misję przed zmianą trasy")
                if route is not None:
                    v.mission["waypoints"] = route
                    if action == "waypoints":
                        v.mission["idx"] = 0
                if action == "start":
                    v.mission["state"] = "running"; v.mission["idx"] = 0
                    v.event("misja", "Patrol start")
                elif action == "resume":
                    if v.mission["state"] != "paused":
                        raise ApiError(409, "resume tylko z pauzy")
                    v.mission["state"] = "running"; v.event("misja", "Patrol wznowiony")
                elif action == "pause":
                    v.mission["state"] = "paused"; v.event("misja", "Patrol pauza")
                elif action in ("stop", "cancel"):
                    v.mission["state"] = "idle"; v.mission["idx"] = 0
                    v.event("misja", f"Patrol {action}")
                elif action == "waypoints":
                    v.event("misja", f"Trasa zapisana: {len(route)} waypointów")
                mission = dict(v.mission)
            return {"ok": True, "mission": mission}
        st = self.status()
        if action == "waypoints" and \
                (st.get("mission") or {}).get("state") == "running":
            raise ApiError(409, "zatrzymaj misję przed zmianą trasy")
        try:
            result = self.adapter.mission(action, route)
        except PermissionError as exc:
            raise ApiError(403, str(exc)) from None
        except ValueError as exc:
            raise ApiError(400, str(exc)) from None
        except RuntimeError as exc:
            raise ApiError(503, str(exc)) from None
        self.monitor.emit("system", f"Komenda misji real: {action}")
        return {"ok": True, **result}

    # -- monitoring / harmonogramy: demo i real ---------------------------
    def monitoring_tick(self, now=None):
        """Jeden cykl M5 (~1 s): reguły statusu + due harmonogramy.
        Start z harmonogramu: demo lokalnie, real przez adapter; nigdy
        przy zatrzasku STOP / niedostępnym pojeździe / braku RC."""
        now = now or datetime.now()
        st = self.status()
        # check_status emituje przy każdym wywołaniu — wołaj przy zmianie
        # sygnatury (stan/przyczyna/dostępność/próg baterii) lub co 60 s,
        # inaczej historia zalałaby się tym samym zdarzeniem co sekundę.
        batt = st.get("battery_pct")
        sig = (st.get("available"), st.get("state"), st.get("stop_reason"),
               None if batt is None else (batt < 15, batt < 30))
        if sig != self._monitor_sig or \
                time.monotonic() - self._monitor_sig_t >= 60:
            self._monitor_sig, self._monitor_sig_t = sig, time.monotonic()
            self.monitor.check_status(st)
        started = []
        if not st.get("available") or st.get("stop_latch"):
            return started
        for sch in self.scheduler.due(self.store["schedules"], now, st):
            try:
                if self.vehicle:
                    with self.vehicle.lock:
                        if self.vehicle.stop_latch:
                            continue
                        self.vehicle.mission["state"] = "running"
                        self.vehicle.event(
                            "misja", f"Patrol z harmonogramu: {sch['name']}")
                else:
                    self.adapter.mission("start")
            except Exception as exc:  # nie deklaruj startu, którego nie było
                self.monitor.emit(
                    "system",
                    f"Patrol z harmonogramu NIE wystartował: {sch['name']} ({exc})")
                continue
            self.monitor.emit("mission_started",
                              f"Patrol z harmonogramu: {sch['name']}")
            started.append(sch["name"])
        return started

    def start_background(self):
        """Pętla tła: demo tick 0,1 s; monitoring/harmonogram ~1 s zawsze."""
        if self._bg_thread and self._bg_thread.is_alive():
            return self._bg_thread

        def loop():
            n = 0
            while not self._stop_bg.is_set():
                if self.vehicle:
                    self.vehicle.tick()
                n += 1
                if n % 10 == 0:  # co ~1 s
                    try:
                        self.monitoring_tick()
                    except Exception:
                        pass  # monitoring nie może ubić panelu
                self._stop_bg.wait(0.1)

        self._bg_thread = threading.Thread(target=loop, daemon=True)
        self._bg_thread.start()
        return self._bg_thread

    def close(self):
        self._stop_bg.set()


APP = None
HTML = (Path(__file__).parent / "index.html").read_text(encoding="utf-8")


def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def send_json(self, obj, code=200):
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers(); self.wfile.write(body)

        def _authorized_or_403(self, write=False):
            if app.authorized(self.headers, write=write):
                return True
            self.send_json(
                {"ok": False,
                 "error": f"brak lub zły token operatora "
                          f"(nagłówek {TOKEN_HEADER})"}, 403)
            return False

        def do_GET(self):
            path = urlparse(self.path).path
            if path in ("/", "/index.html"):
                body = HTML.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers(); self.wfile.write(body)
                return
            if not path.startswith("/api/"):
                return self.send_json({"ok": False, "error": "not found"}, 404)
            if not self._authorized_or_403():
                return
            if path == "/api/status":
                self.send_json(app.status())
            elif path == "/api/config":
                self.send_json(app.store)
            elif path == "/api/events":
                q = parse_qs(urlparse(self.path).query)
                try:
                    limit = max(1, min(1000, int(q.get("limit", [100])[0])))
                except ValueError:
                    return self.send_json({"ok": False, "error": "zły limit"}, 400)
                self.send_json({"events": app.monitor.store.list(
                    limit=limit, kind=q.get("kind", [None])[0],
                    min_priority=q.get("min_priority", [None])[0])})
            elif path == "/api/notifications":
                self.send_json(app.monitor.notifier.status())
            elif path == "/api/map":
                self.send_json(app.map_data())
            elif path == "/api/alerts":
                self.send_json({"alerts": app.monitor.store.active_alerts()})
            elif path == "/api/diagnostics":
                self.send_json(app.diagnostics())
            elif path == "/api/cameras":
                self.send_json({"cameras": app.cameras_status()})
            elif path.startswith("/api/evidence/"):
                # Prywatny dowód alarmu: tylko nazwa pliku (bez ścieżek),
                # katalog z UGV_EVIDENCE_DIR, autoryzacja jak całe /api/*.
                name = path[len("/api/evidence/"):]
                ev_dir = Path(os.environ.get(
                    "UGV_EVIDENCE_DIR",
                    Path.home() / ".local" / "share" / "ugv" / "evidence"))
                if not name or "/" in name or "\\" in name \
                        or name in (".", ".."):
                    return self.send_json(
                        {"ok": False, "error": "zła nazwa dowodu"}, 400)
                fpath = (ev_dir / name).resolve()
                if ev_dir.resolve() not in fpath.parents \
                        or not fpath.is_file():
                    return self.send_json(
                        {"ok": False, "error": "dowód niedostępny"}, 404)
                body = fpath.read_bytes()
                ctype = {".jpg": "image/jpeg", ".png": "image/png"}.get(
                    fpath.suffix.lower(), "application/octet-stream")
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "private, no-store")
                self.end_headers(); self.wfile.write(body)
            elif path.startswith("/api/demo/camera/"):
                # Symulowane kamery tylko w DEMO; REAL = 404 (brak obrazu).
                if app.real:
                    return self.send_json(
                        {"ok": False,
                         "error": "brak obrazu: kamery demo niedostępne "
                                  "w trybie real"}, 404)
                name = path[len("/api/demo/camera/"):]
                cam, _, ext = name.partition(".")
                if cam not in ("1", "2") or ext not in ("png", "mjpeg"):
                    return self.send_json({"ok": False, "error": "not found"}, 404)
                if ext == "png":
                    body = demo_camera.render_frame(int(cam))
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers(); self.wfile.write(body)
                    return
                self.send_response(200)
                self.send_header(
                    "Content-Type",
                    "multipart/x-mixed-replace; boundary=ugvdemo")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                try:
                    while True:
                        frame = demo_camera.render_frame(int(cam))
                        self.wfile.write(
                            b"--ugvdemo\r\nContent-Type: image/png\r\n"
                            b"Content-Length: " +
                            str(len(frame)).encode() + b"\r\n\r\n" +
                            frame + b"\r\n")
                        self.wfile.flush()
                        time.sleep(0.2)
                except (BrokenPipeError, ConnectionResetError):
                    return
            elif path == "/api/ptz/status":
                self.send_json({"ptz": ptz_mod.ptz_status(
                    app.store["settings"])})
            else:
                self.send_json({"ok": False, "error": "not found"}, 404)

        def do_POST(self):
            path = urlparse(self.path).path
            if not path.startswith("/api/"):
                return self.send_json({"ok": False, "error": "not found"}, 404)
            if not self._authorized_or_403(write=True):
                return
            try:
                length = int(self.headers.get("Content-Length", 0))
                data = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(data, dict):
                    raise ValueError("body musi być obiektem JSON")
            except Exception:
                return self.send_json({"ok": False, "error": "bad json"}, 400)
            try:
                if path == "/api/stop":  # STOP zawsze (po autoryzacji)
                    code, body = app.stop()
                    return self.send_json(body, code)
                if path == "/api/stop/reset":
                    code, body = app.reset_stop()
                    return self.send_json(body, code)
                if path == "/api/teleop":
                    return self.send_json(app.teleop(data.get("throttle", 0),
                                                     data.get("steer", 0)))
                if path == "/api/mission":
                    return self.send_json(app.mission(data.get("action"),
                                                      data.get("waypoints")))
                if path == "/api/schedules":
                    try:
                        schedules = [validate_schedule(x)
                                     for x in data.get("schedules", [])]
                    except (ValueError, AttributeError) as exc:
                        return self.send_json({"ok": False, "error": str(exc)}, 400)
                    app.store["schedules"] = schedules
                    app.save()
                    return self.send_json({"ok": True, "schedules": schedules})
                if path == "/api/events":
                    # Zdarzenie percepcji/ROS albo resync bufora offline:
                    # pełny payload normalizowany jak /ugv/events,
                    # client_id = idempotencja (bez duplikatu po resync).
                    from ros_events import normalize_ros_event
                    n = normalize_ros_event(data)
                    if n is not None:
                        r = app.monitor.emit(
                            n["kind"], n["msg"], payload=n,
                            client_id=data.get("client_id") or n["client_id"])
                    else:
                        kind = str(data.get("kind", "system"))
                        payload = data.get("payload") \
                            if isinstance(data.get("payload"), dict) else {}
                        r = app.monitor.emit(
                            kind, str(data.get("msg", kind)),
                            payload=payload or None,
                            client_id=data.get("client_id"))
                    return self.send_json({"ok": True, **r})
                if path == "/api/alerts/ack":
                    return self.send_json(app.ack_alert(
                        data.get("id"), data.get("action", "ack"),
                        data.get("minutes", 15)))
                if path == "/api/ptz":
                    try:
                        r = ptz_mod.ptz_command(
                            app.store["settings"],
                            int(data.get("camera", 1)),
                            str(data.get("action", "")))
                    except ValueError as exc:
                        return self.send_json({"ok": False,
                                               "error": str(exc)}, 400)
                    except RuntimeError as exc:
                        return self.send_json({"ok": False,
                                               "error": str(exc)}, 502)
                    return self.send_json(r)
                if path == "/api/settings":
                    allowed = {k: str(v)[:500] for k, v in data.items()
                               if k in SETTINGS_DEFAULTS}
                    try:
                        for key in ("camera1", "camera2", "ptz1_url",
                                    "ptz2_url"):
                            if key in allowed:
                                allowed[key] = ptz_mod.validate_url(
                                    allowed[key], key)
                        for key in ("ptz1_type", "ptz2_type"):
                            if key in allowed and allowed[key].lower() \
                                    not in ("", "http", "onvif"):
                                raise ValueError(
                                    f"{key}: dozwolone http/onvif/puste")
                    except ValueError as exc:
                        return self.send_json({"ok": False,
                                               "error": str(exc)}, 400)
                    app.store["settings"].update(allowed); app.save()
                    app._camera_probe = {}
                    return self.send_json({"ok": True,
                                           "settings": app.store["settings"]})
                if path == "/api/demo/person":
                    return self.send_json(app.demo_person_event())
                if path == "/api/demo/rc":  # tylko demo: symulacja utraty RC
                    if not app.vehicle:
                        return self.send_json(
                            {"ok": False,
                             "error": "demo/rc niedostępne w trybie real"}, 404)
                    app.vehicle.rc_ok = bool(data.get("rc_ok", True))
                    return self.send_json({"ok": True})
            except ApiError as exc:
                return self.send_json({"ok": False, "error": exc.message,
                                       **exc.extra}, exc.code)
            self.send_json({"ok": False, "error": "not found"}, 404)

    return Handler


class _GlobalAppProxy:
    """Kompatybilność wsteczna: Handler działający na globalnym APP
    (test_e2e ustawia server.APP i używa server.Handler)."""
    def __getattr__(self, name):
        if APP is None:
            raise RuntimeError("server.APP nie jest ustawione")
        return getattr(APP, name)


Handler = make_handler(_GlobalAppProxy())


def make_server(host, port, app):
    return ThreadingHTTPServer((host, port), make_handler(app))


def main(argv=None):
    global APP
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=None,
                    help="domyślnie UGV_OPERATOR_PORT lub 8080")
    ap.add_argument("--host", default=None,
                    help="domyślnie UGV_OPERATOR_HOST lub 127.0.0.1; "
                         "poza loopback wymaga UGV_OPERATOR_TOKEN")
    ap.add_argument("--real", action="store_true", help="ROS 2 zamiast demo")
    ap.add_argument("--data", default=os.environ.get("UGV_OPERATOR_DATA"),
                    help="plik configu panelu (harmonogramy/ustawienia)")
    ap.add_argument("--events-db",
                    default=os.environ.get("UGV_OPERATOR_EVENTS_DB"),
                    help="plik SQLite historii zdarzeń")
    args = ap.parse_args(argv)
    token = os.environ.get("UGV_OPERATOR_TOKEN", "")
    try:
        host, port = resolve_bind(args.host, args.port, real=args.real,
                                  token=token)
    except ValueError as exc:
        ap.error(str(exc))
    APP = App(real=args.real, token=token, data_path=args.data,
              events_path=args.events_db)
    APP.start_background()  # demo tick + monitoring także w real
    print(f"Centrum operatorskie: http://{host}:{port} "
          f"({'REAL/ROS2' if args.real else 'DEMO'}, "
          f"autoryzacja tokenem: {'tak' if token else 'nie (loopback)'})")
    try:
        make_server(host, port, APP).serve_forever()
    finally:
        APP.close()


if __name__ == "__main__":
    main()
