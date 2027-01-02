#!/usr/bin/env python3
"""Centrum operatorskie UGV (M4): serwer stdlib, UI + API JSON.

Tryb demo (domyślny): mock protokołu ESP32 (sim/mock_esp32.py), działa
od razu bez sprzętu i ROS 2. Tryb real (--real): kontrakt przez
ros_adapter — status /ugv/status + /odom + /battery_state +
/ugv/mission_status + /ugv/events, teleop /cmd_vel_teleop, misje
/ugv/mission_cmd (String JSON), jawny STOP /ugv/stop_cmd (String JSON).
Bez ROS 2 status = unavailable (nie udajemy danych), komendy = 503.

Bezpieczeństwo (CYBER-2/3/5 + A2):
- Role z env (bez domyślnych haseł, porównanie timing-safe):
  UGV_VIEWER_TOKEN = odczyt, UGV_OPERATOR_TOKEN = sterowanie/misje,
  UGV_ADMIN_TOKEN = ustawienia/adresy kamer/odwołanie sesji.
  Identyczne tokeny dwóch ról = błąd konfiguracji (App/main odrzuca,
  fail-closed). Brak UGV_ADMIN_TOKEN = brak operacji admina: operator
  NIE dziedziczy admina.
- Bootstrap/rotacja/odwołanie sesji spójnie: POST /api/session
  wymienia token roli (nagłówek X-UGV-Token / Bearer) na krótkotrwałą
  sesję X-UGV-Session (TTL UGV_SESSION_TTL_S, domyślnie 900 s),
  wiązaną z IP i odciskiem tokenu; ponowny bootstrap ze starą sesją
  atomowo ją odwołuje (rotacja), rotacja/zmiana tokenu roli
  unieważnia sesje wydane na stary token. DELETE /api/session =
  własna, admin DELETE /api/sessions = wszystkie. Limit nieudanych
  logowań per IP (UGV_LOGIN_MAX_FAILURES/UGV_LOGIN_WINDOW_S, 429).
- Komendy ruchu tylko z ważną sesją operatora (teleop niezerowy,
  mission start/resume; jawne demo loopback bez tokenów = sesja
  demo operatora). Sam token roli ruchu nie wykonuje — najpierw
  bootstrap sesji. STOP działa zawsze, także bez sesji i bez tokenu
  (ścieżka priorytetowa, poza limitem logowań/równoległości; nadal
  Origin/Referer zgodny z Host). Teleop zerowy też zawsze.
- REAL wymaga uwierzytelnienia także na loopback; real bez żadnego
  tokenu w env = odmowa startu (main) i odmowa operacji (role None),
  poza STOP. Tylko jawne DEMO bez tokenów, z loopback i Host
  loopback, dostaje rolę operator. Bind poza loopback wymaga
  skonfigurowanego tokenu.
- Ścieżki danych domyślnie poza repo: UGV_STATE_DIR >
  XDG_STATE_HOME/ugv > ~/.local/state/ugv (brak HOME: /var/lib/ugv);
  demo w podkatalogu demo. data.json/events.db/security.jsonl nie
  powstają w repo przy braku env; jawne --data/--events-db /
  UGV_OPERATOR_DATA/UGV_OPERATOR_EVENTS_DB mają pierwszeństwo.
- POST/DELETE: Origin/Referer zgodny z Host (jeśli obecny), nagłówek
  tokenu/sesji (CSRF), Content-Type application/json, body <= 64 KiB
  (413), timeout odczytu, limit równoległości (503) z wyjątkiem STOP
  (ścieżka priorytetowa). Metody tylko GET/POST/DELETE (405).
  Teleop/misja z timestampem klienta (ts, s lub ms) starszym niż 2 s
  albo z przyszłości są odrzucane.
- Nagłówki CSP/nosniff/frame DENY/no-referrer/no-store na każdej
  odpowiedzi. Dziennik security (operator/security.py): JSONL 0600
  z rotacją, bez sekretów; stan ochrony w /api/status i
  /api/diagnostics (security: auth_required/role/sessions/
  failed_logins).
- Bind: --host/--port > UGV_OPERATOR_HOST/UGV_OPERATOR_PORT >
  127.0.0.1:8080 (real i demo).
- Teleop tylko przy aktywnym RC (rc_ok ze statusu mostu, brak pola =
  False), komenda wygasa po 0,4 s bez odświeżenia (deadman).
- STOP zawsze dostępny (też bez sesji/tokenu) i zatrzaskuje się;
  w real reset dopiero po potwierdzeniu neutralnego stanu. Brak
  samowznowienia misji po stopie/awarii; start przy zatrzasku = 403.
- Monitoring/harmonogramy (M5) działają w demo i w real.
- POWER (Issue #3): status zasilania SBC ze świeżością w /api/status
  (pole power) i zakładce Zasilanie; wake/shutdown/restart/harmonogram
  wake przez /api/power/* z nonce+idempotencją. W DEMO działa mock
  kontrolera domowego; w REAL adapter jest jawnie nieaktywny bez
  konfiguracji (503) — autorytetem przy wyłączonym SBC jest osobny
  kontroler domowy power/home_controller.py (role wake/shutdown/
  view/admin, VPN). Wake nie uzbraja; wyłączenie nie jest E-stopem.

Uruchomienie: python3 operator/server.py [--host H] [--port 8080] [--real]
"""
import argparse, base64, hashlib, hmac, ipaddress, json, math, os, re
import sys, threading, time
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
import security as sec_mod  # noqa: E402
sys.path.insert(0, str(ROOT))
from power.power_controller import (  # noqa: E402
    PowerController, PowerError, ReplayGuard, create_adapter)

DEADMAN_S = 0.4
TOKEN_HEADER = "X-UGV-Token"
SESSION_HEADER = "X-UGV-Session"
ROLES = {"viewer": 1, "operator": 2, "admin": 3}
MAX_BODY_BYTES = 64 * 1024
COMMAND_MAX_AGE_S = 2.0
COMMAND_MAX_FUTURE_S = 0.5  # tolerancja skew zegara klienta


def _env_num(name, default, lo, hi, cast=int):
    try:
        return max(lo, min(hi, cast(os.environ.get(name, default))))
    except (TypeError, ValueError):
        return default


def resolve_state_dir(env=None, real=False):
    """Domyślny katalog danych panelu, zawsze poza repo:
    UGV_STATE_DIR (dokładnie ten katalog) > XDG_STATE_HOME/ugv >
    ~/.local/state/ugv > /var/lib/ugv (brak HOME). Demo bez jawnego
    UGV_STATE_DIR używa podkatalogu demo (nie miesza się z REAL)."""
    env = os.environ if env is None else env
    explicit = env.get("UGV_STATE_DIR")
    if explicit:
        return Path(explicit).expanduser()
    base = sec_mod.default_state_dir(env)
    return base if real else base / "demo"


def default_data_paths(env=None, real=False):
    """(data.json, events.db, security.jsonl) w katalogu stanu."""
    state = resolve_state_dir(env=env, real=real)
    return state / "data.json", state / "events.db", \
        state / "security.jsonl"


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
            f"bind {host} poza loopback wymaga tokenu roli "
            f"(UGV_OPERATOR_TOKEN/UGV_ADMIN_TOKEN/UGV_VIEWER_TOKEN; "
            f"{'real' if real else 'demo'} bez tokenu tylko localhost)")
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
                 data_path=None, events_path=None, monitor=None,
                 viewer_token=None, admin_token=None, session_ttl=None,
                 login_max_failures=None, login_window_s=None,
                 security_log_path=None, max_concurrent=None, env=None,
                 power_controller=None):
        self.real = real
        self._env = os.environ if env is None else env
        # token=None -> z env; token="" -> świadomie bez tokenu operatora
        # (testy/demo). Analogicznie viewer_token/admin_token.
        self.token = self._env.get("UGV_OPERATOR_TOKEN", "") \
            if token is None else token
        self.viewer_token = self._env.get("UGV_VIEWER_TOKEN", "") \
            if viewer_token is None else viewer_token
        self.admin_token = self._env.get("UGV_ADMIN_TOKEN", "") \
            if admin_token is None else admin_token
        self._validate_role_tokens(self._configured_tokens())
        # Ścieżki danych: jawny argument > env > katalog stanu poza
        # repo (UGV_STATE_DIR/XDG/~/.local/state/ugv[/demo]); nigdy
        # operator/data.json ani operator/events.db z domyślnej ścieżki.
        _def_data, _def_events, _def_seclog = default_data_paths(
            env=self._env, real=real)
        self.state_dir = _def_data.parent
        self.data_path = Path(data_path or
                              self._env.get("UGV_OPERATOR_DATA") or
                              _def_data)
        self.events_path = Path(events_path or
                                self._env.get("UGV_OPERATOR_EVENTS_DB") or
                                _def_events)
        self.session_ttl = session_ttl if session_ttl is not None else \
            _env_num("UGV_SESSION_TTL_S", 900, 1, 86400)
        self.sessions = sec_mod.SessionStore(self.session_ttl)
        self.login_limiter = sec_mod.LoginRateLimiter(
            login_max_failures if login_max_failures is not None else
            _env_num("UGV_LOGIN_MAX_FAILURES", 10, 1, 1000),
            login_window_s if login_window_s is not None else
            _env_num("UGV_LOGIN_WINDOW_S", 300, 1, 86400))
        if security_log_path is None and \
                not self._env.get("UGV_SECURITY_LOG"):
            # jawna baza zdarzeń (testy): log obok niej; inaczej
            # katalog stanu. Nigdy repo.
            security_log_path = (self.events_path.parent /
                                 "security.jsonl") if events_path or \
                self._env.get("UGV_OPERATOR_EVENTS_DB") else _def_seclog
        self.security_log = sec_mod.SecurityLog(
            security_log_path, env=self._env)
        self.max_concurrent = max_concurrent if max_concurrent is not None \
            else _env_num("UGV_MAX_CONCURRENT", 16, 1, 256)
        self.request_semaphore = threading.BoundedSemaphore(
            self.max_concurrent)
        self._last_teleop_log = 0.0
        self.vehicle = None if real else DemoVehicle()
        # POWER: DEMO = mock kontrolera domowego (niezależny od demo
        # pojazdu); REAL = jawnie nieaktywny bez konfiguracji —
        # właściwy kontroler domowy działa poza SBC
        # (power/home_controller.py).
        self.power = power_controller or PowerController(
            create_adapter("real" if real else "demo"))
        self.power_replay = ReplayGuard()
        self.adapter = adapter
        if real and self.adapter is None:
            from ros_adapter import RosAdapter
            self.adapter = RosAdapter()
        # M5: historia zdarzeń + reguły/powiadomienia + harmonogramy
        self.monitor = monitor or Monitor(
            EventStore(self.events_path), Notifier())
        self.scheduler = Scheduler(state_path=self.events_path)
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
        self._drive_sig = None

    def save(self):
        parent_existed = self.data_path.parent.exists()
        self.data_path.parent.mkdir(parents=True, exist_ok=True)
        if not parent_existed:
            try:
                os.chmod(self.data_path.parent, 0o700)
            except OSError:
                pass
        self.data_path.write_text(
            json.dumps(self.store, ensure_ascii=False, indent=1))
        try:
            os.chmod(self.data_path, 0o600)
        except OSError:
            pass

    # -- uwierzytelnienie / role ----------------------------------------
    def _configured_tokens(self):
        return {"admin": self.admin_token, "operator": self.token,
                "viewer": self.viewer_token}

    @staticmethod
    def _validate_role_tokens(tokens):
        """Identyczne tokeny dwóch ról = błąd konfiguracji
        (fail-closed): jeden sekret nie może dawać dwóch ról ani
        podnosić niższej roli do wyższej."""
        seen = {}
        for role, value in tokens.items():
            if not value:
                continue
            for other_role, other in seen.items():
                if hmac.compare_digest(str(value), str(other)):
                    raise ValueError(
                        f"tokeny ról {other_role} i {role} są identyczne "
                        "— każda rola wymaga odrębnego tokenu "
                        "(UGV_VIEWER_TOKEN/UGV_OPERATOR_TOKEN/"
                        "UGV_ADMIN_TOKEN)")
            seen[role] = value

    def rotate_tokens(self, viewer_token=None, operator_token=None,
                      admin_token=None):
        """Rotacja tokenów ról (None = bez zmian, "" = usunięcie):
        waliduje odrębność, a sesje ról, których token się zmienił,
        odwołuje. Zwraca liczbę odwołanych sesji."""
        new = self._configured_tokens()
        for role, value in (("viewer", viewer_token),
                            ("operator", operator_token),
                            ("admin", admin_token)):
            if value is not None:
                new[role] = value
        self._validate_role_tokens(new)
        changed = [role for role in new
                   if new[role] != self._configured_tokens()[role]]
        self.viewer_token = new["viewer"]
        self.token = new["operator"]
        self.admin_token = new["admin"]
        revoked = sum(self.sessions.revoke_role(role) for role in changed)
        if changed:
            self.sec_log("config_change", what="token_rotation",
                         roles=",".join(sorted(changed)),
                         revoked_sessions=revoked)
        return revoked

    @property
    def auth_required(self):
        """REAL zawsze; DEMO tylko gdy skonfigurowano jakikolwiek token."""
        return self.real or any(self._configured_tokens().values())

    @property
    def _demo_implicit(self):
        return not self.real and not any(self._configured_tokens().values())

    def _token_role(self, given):
        if not given:
            return None
        matched = None
        # porównaj ze wszystkimi tokenami (timing-safe, bez wycieku roli)
        for role, configured in self._configured_tokens().items():
            if configured and hmac.compare_digest(
                    str(given), str(configured)):
                matched = role
        return matched

    def _role_fingerprint(self, role):
        """Odcisk bieżącego tokenu roli do wiązania sesji; demo bez
        tokenów ma stały odcisk demo (po ustawieniu tokenu sesje demo
        przestają działać)."""
        configured = self._configured_tokens().get(role)
        if configured:
            return sec_mod.SessionStore.credential_fingerprint(configured)
        if role == "operator" and self._demo_implicit:
            return sec_mod.SessionStore.credential_fingerprint(
                "ugv-demo-implicit-operator")
        return None

    @staticmethod
    def _given_token(headers):
        given = headers.get(TOKEN_HEADER) or ""
        if not given:
            auth = headers.get("Authorization") or ""
            given = auth[7:] if auth.lower().startswith("bearer ") else ""
        return given

    def authenticate(self, headers, client_ip=None, host=None):
        """{role, method} — sesja ma pierwszeństwo i nie ma fallbacku
        na token (utrata/odwołanie sesji = brak sterowania). Sesja
        działa tylko z IP bootstrapu i dopóki token jej roli się nie
        zmienił (rotacja tokenu = odwołanie sesji). Jawne demo bez
        tokenów: operator tylko z loopback i dla Host loopback
        (ochrona przed DNS-rebinding). REAL bez tokenów: zawsze None."""
        session_id = headers.get(SESSION_HEADER) or ""
        if session_id:
            entry = self.sessions.lookup_entry(session_id, ip=client_ip)
            if entry is not None:
                bound = entry.get("fingerprint")
                current = self._role_fingerprint(entry["role"])
                if bound is not None and (current is None or
                                          not hmac.compare_digest(
                                              str(bound), str(current))):
                    self.sessions.revoke(session_id)
                    entry = None
            role = entry["role"] if entry else None
            return {"role": role,
                    "method": "session" if role else "session_invalid"}
        given = self._given_token(headers)
        if given:
            role = self._token_role(given)
            return {"role": role,
                    "method": "token" if role else "token_invalid"}
        if self._demo_implicit:
            ip_ok = client_ip is None or is_loopback(str(client_ip))
            host_name = re.sub(r":\d+$", "", str(host or "")).strip("[]")
            host_ok = host is None or host_name in (
                "localhost", "::1") or is_loopback(host_name)
            if ip_ok and host_ok:
                return {"role": "operator", "method": "demo"}
        return {"role": None, "method": "none"}

    def role(self, headers, client_ip=None, host=None):
        return self.authenticate(headers, client_ip, host)["role"]

    def role_satisfies(self, role, min_role):
        """Ścisła hierarchia ról: operator NIE jest adminem, także gdy
        UGV_ADMIN_TOKEN nie jest ustawiony (brak admina = brak
        operacji admina)."""
        if role is None:
            return False
        return ROLES.get(role, 0) >= ROLES[min_role]

    def authorized(self, headers, write=False, min_role=None,
                   client_ip=None, host=None):
        role = self.role(headers, client_ip, host)
        if min_role is None:
            min_role = "operator" if write else "viewer"
        return self.role_satisfies(role, min_role)

    def security_status(self, role=None):
        return {
            "auth_required": self.auth_required,
            "role": role,
            "sessions": self.sessions.count(),
            "failed_logins": self.login_limiter.recent_count(),
            "failed_logins_total": self.login_limiter.total_failures,
            "demo_implicit_operator": self._demo_implicit,
            "admin_configured": bool(self.admin_token),
            "session_ttl_s": self.session_ttl,
        }

    def sec_log(self, event, **fields):
        """Dziennik security; awaria logu nigdy nie blokuje operacji
        (w szczególności STOP)."""
        try:
            return self.security_log.log(event, **fields)
        except Exception:
            return False

    # -- POWER (wake/shutdown/restart/harmonogram wake) ----------------
    def power_status(self):
        """Status POWER ze świeżością; REAL bez konfiguracji jawnie
        nieaktywny (inactive_reason), bez fałszywego online."""
        return self.power.refresh()

    def power_command(self, action, data, actor="operator"):
        """Komenda POWER z ochroną replay/duplikat (nonce + okno
        czasu + idempotency_key), jak w kontrolerze domowym."""
        data = data or {}
        try:
            verdict, cached = self.power_replay.check(
                actor, f"power_{action}", data.get("nonce"),
                data.get("ts"), data.get("idempotency_key"))
        except PowerError as exc:
            raise ApiError(exc.http_status, exc.message,
                           {"code": exc.code,
                            "power": self.power.status()}) from None
        if verdict == "duplicate":
            return {**cached, "duplicate": True}
        try:
            if action == "schedule":
                entries = self.power.set_schedule(
                    data.get("schedule"))
                result = {"ok": True, "schedule": entries,
                          "power": self.power.status()}
            elif action in ("wake", "shutdown", "restart"):
                fn = getattr(self.power, action)
                result = {"ok": True, "power": fn(actor=actor)}
            else:
                raise ApiError(404, f"nieznana komenda POWER: {action}")
        except PowerError as exc:
            raise ApiError(exc.http_status, exc.message,
                           {"code": exc.code,
                            "power": self.power.status()}) from None
        except ValueError as exc:
            raise ApiError(400, str(exc)) from None
        self.power_replay.record_result(
            actor, f"power_{action}", data.get("idempotency_key"),
            result)
        return result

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
        st["security"] = self.security_status()
        st["power"] = self.power_status()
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
                probe = ptz_mod.probe_url(url, camera=i) if url else {
                    "available": False, "configured": False,
                    "error": "brak adresu"}
            out[f"camera{i}"] = {
                **probe, "url_configured": bool(url),
                "model": self.store["settings"].get(f"camera{i}_model", ""),
                "age_s": 0.0}
        self._camera_probe, self._camera_probe_t = out, now
        return out

    def diagnostics(self, role=None):
        out = diag_mod.build_diagnostics(
            self.status(), self.store["settings"],
            cameras=self.cameras_status(),
            disk_path=self.monitor.store.path)
        out["security"] = self.security_status(role)
        return out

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
    @staticmethod
    def check_freshness(data):
        """Timestamp klienta (ts/timestamp/client_ts, s albo ms), jeśli
        podany, musi być świeży: <=2 s wstecz, nie z przyszłości
        (tolerancja skew 0,5 s). Brak timestampu = kompatybilność."""
        raw = None
        for key in ("ts", "timestamp", "client_ts"):
            if isinstance(data, dict) and data.get(key) is not None:
                raw = data[key]
                break
        if raw is None:
            return
        try:
            ts = float(raw)
        except (TypeError, ValueError):
            raise ApiError(400, "timestamp komendy musi być liczbą") \
                from None
        if not math.isfinite(ts):
            raise ApiError(400, "timestamp komendy musi być skończony")
        if ts > 1e11:  # milisekundy
            ts /= 1000.0
        age = time.time() - ts
        if age > COMMAND_MAX_AGE_S:
            raise ApiError(409, f"komenda przeterminowana "
                                f"({age:.1f} s > {COMMAND_MAX_AGE_S} s)")
        if age < -COMMAND_MAX_FUTURE_S:
            raise ApiError(409, "timestamp komendy z przyszłości")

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
        # Dziennik dopiero po wysłaniu STOP. Awaria zapisu nie zmienia
        # odpowiedzi o publikacji ani nie tworzy potwierdzenia postoju.
        self._drive_event("estop", "STOP panelu (REAL)", {
            k: result.get(k) for k in ("stop_id", "published",
                                       "command_confirmed", "physically_confirmed")})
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
        self._drive_event("stop_reset", "Reset STOP panelu " +
                          ("przyjęty" if result["ok"] else "odrzucony"),
                          {k: result.get(k) for k in
                           ("stop_id", "ok", "published", "stop_latch")})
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
    def _drive_event(self, kind, message, payload):
        try:
            self.monitor.emit(kind, message, payload=payload)
            return True
        except Exception:
            # Nie loguj wyjątku z bazy ani surowych danych z sieci.
            print(f"Nie zapisano zdarzenia {kind}", file=sys.stderr)
            return False

    def _record_drive_change(self, st):
        # Tylko REAL. Porównujemy stany, nie każdą zmianę RPM.
        flags = ("available", "telemetry_valid", "state", "mode", "armed",
                 "rc_ok", "rearm_blocked", "esp_link_ok", "operator_link_ok",
                 "stop_id", "stop_latch", "stop_command_confirmed",
                 "stop_physically_confirmed")
        board_data = st.get("boards") or {}
        sig = tuple(st.get(k) for k in flags) + tuple(
            (board_data.get(side) or {}).get("voltage_v") is not None
            for side in ("front", "rear"))
        for axle in ("front", "rear"):
            d = (st.get("drive") or {}).get(axle) or {}
            sig += (d.get("fresh"), d.get("trip"), d.get("flags"), d.get("faults"))
            for wheel in ("left", "right"):
                sig += tuple((d.get(wheel) or {}).get(k) for k in ("cuts", "limits", "error"))
        if sig == self._drive_sig:
            return
        payload = {k: st.get(k) for k in flags + (
            "wheel_rpm", "boards", "drive", "drive_alerts", "speed_ms", "yaw_rate_rads",
            "current_available", "current_a", "status_age_s", "telemetry_age_s")}
        if st.get("stop_latch"):
            if st.get("stop_physically_confirmed"):
                msg = "STOP panelu · postój według odometrii"
            elif st.get("stop_command_confirmed"):
                msg = "STOP panelu · potwierdzone polecenie, postój niepotwierdzony"
            else:
                msg = "STOP panelu · brak bieżącego potwierdzenia"
        else:
            msg = "Napęd · " + str(st.get("state") or "brak danych")
        if st.get("drive_alerts"):
            msg += " · " + " / ".join(st["drive_alerts"])
        if st.get("rearm_blocked"):
            msg += " · blokada ponownego uzbrojenia"
        if not st.get("telemetry_valid"):
            msg += " · brak aktualnej telemetrii"
        if self._drive_event("drive_state", msg, payload):
            self._drive_sig = sig

    def monitoring_tick(self, now=None):
        """Jeden cykl M5 (~1 s): reguły statusu + due harmonogramy.
        Start z harmonogramu: demo lokalnie, real przez adapter; nigdy
        przy zatrzasku STOP / niedostępnym pojeździe / braku RC."""
        now = now or datetime.now()
        st = self.status()
        if self.real:
            self._record_drive_change(st)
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


def _csp_header():
    """CSP z hashami inline script/style z index.html (bez
    'unsafe-inline' dla skryptów); kamery LAN jako img http(s),
    dowód jako blob:. Inline handlery onerror usunięte z UI."""
    def hashes(tag):
        out = []
        for block in re.findall(rf"<{tag}>(.*?)</{tag}>", HTML, re.S):
            digest = hashlib.sha256(block.encode()).digest()
            out.append("'sha256-" +
                       base64.b64encode(digest).decode() + "'")
        return " ".join(out) or "'unsafe-inline'"
    return ("default-src 'self'; "
            f"script-src 'self' {hashes('script')}; "
            f"style-src 'self' {hashes('style')}; "
            "img-src 'self' http: https: blob: data:; "
            "connect-src 'self'; object-src 'none'; base-uri 'none'; "
            "frame-ancestors 'none'; form-action 'self'")


CSP_HEADER = _csp_header()
# endpoint POST -> minimalna rola (admin >= operator >= viewer;
# operator NIE jest adminem). /api/stop i ruch teleop/misji mają
# osobne reguły w _post (STOP zawsze, ruch tylko z sesją).
POST_ROLES = {
    "/api/stop/reset": "operator",
    "/api/teleop": "operator", "/api/mission": "operator",
    "/api/schedules": "operator", "/api/events": "operator",
    "/api/alerts/ack": "operator", "/api/ptz": "operator",
    "/api/settings": "admin", "/api/demo/person": "operator",
    "/api/demo/rc": "operator",
    "/api/power/wake": "operator", "/api/power/shutdown": "operator",
    "/api/power/restart": "operator", "/api/power/schedule": "operator",
}


def make_handler(app):
    denied_log_times = {}
    teleop_log_time = [0.0]

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            try:  # timeout odczytu żądania (slow-loris), nie tylko body
                self.connection.settimeout(15)
            except OSError:
                pass

        def log_message(self, *a): pass

        # -- odpowiedzi z nagłówkami bezpieczeństwa ----------------------
        def _security_headers(self):
            self.send_header("Content-Security-Policy", CSP_HEADER)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")

        def send_json(self, obj, code=200, extra_headers=None):
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type",
                             "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self._security_headers()
            for key, value in (extra_headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def send_bytes(self, body, ctype, code=200):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self._security_headers()
            self.end_headers()
            self.wfile.write(body)

        # -- pomocnicze --------------------------------------------------
        @property
        def client_ip(self):
            return self.client_address[0] if self.client_address else None

        def _log_denied(self, path, reason, role=None):
            key = (self.client_ip, path, reason)
            now = time.monotonic()
            if now - denied_log_times.get(key, 0) < 10:
                return
            denied_log_times[key] = now
            app.sec_log("denied", ip=self.client_ip, path=path,
                        reason=reason, role=role)

        def _origin_host_ok(self, path):
            """POST/DELETE: Origin/Referer (jeśli obecny) zgodny z Host."""
            host = (self.headers.get("Host") or "").strip()
            if not host or any(c in host for c in " \t\r\n/@"):
                self._log_denied(path, "bad_host")
                self.send_json({"ok": False, "error": "zły nagłówek Host"},
                               400)
                return False
            for header in ("Origin", "Referer"):
                value = self.headers.get(header)
                if not value:
                    continue
                parsed = urlparse(value)
                if parsed.scheme not in ("http", "https") or \
                        (parsed.netloc or "").lower() != host.lower():
                    self._log_denied(path, f"foreign_{header.lower()}")
                    self.send_json(
                        {"ok": False,
                         "error": f"{header} niezgodny z Host (CSRF)"}, 403)
                    return False
            return True

        def _require(self, min_role, path):
            """Auth per operacja; zwraca auth dict albo None (odpowiedź
            już wysłana). Zły token liczy się do limitu logowań; poprawny
            token/sesja zawsze przechodzi (STOP nie jest blokowany
            limitem prób z tego IP)."""
            auth = app.authenticate(self.headers, self.client_ip,
                                    self.headers.get("Host"))
            if app.role_satisfies(auth["role"], min_role):
                return auth
            if auth["method"] == "token_invalid":
                if app.login_limiter.is_limited(self.client_ip):
                    self._log_denied(path, "login_rate_limited")
                    self.send_json(
                        {"ok": False,
                         "error": "za dużo nieudanych prób logowania — "
                                  "spróbuj później"}, 429,
                        {"Retry-After": str(app.login_limiter.window_s)})
                    return None
                app.login_limiter.record_failure(
                    self.client_ip, app._given_token(self.headers))
                app.sec_log("login_fail", ip=self.client_ip, path=path)
            else:
                self._log_denied(path, auth["method"], auth["role"])
            self.send_json(
                {"ok": False, "auth_error": auth["role"] is None,
                 "error": f"brak lub zły token / brak uprawnień "
                          f"(wymagana rola {min_role}; nagłówek "
                          f"{TOKEN_HEADER} albo {SESSION_HEADER})"}, 403)
            return None

        def _read_json_body(self, path):
            """Content-Type/limit/timeout; zwraca dict albo None."""
            ctype = (self.headers.get("Content-Type") or "") \
                .split(";")[0].strip().lower()
            if ctype != "application/json":
                self._log_denied(path, "bad_content_type")
                self.send_json(
                    {"ok": False,
                     "error": "Content-Type musi być application/json"},
                    415)
                return None
            if self.headers.get("Transfer-Encoding"):
                self.send_json({"ok": False,
                                "error": "Transfer-Encoding niedozwolone"},
                               400)
                return None
            try:
                length = int(self.headers.get("Content-Length", 0))
            except (TypeError, ValueError):
                length = -1
            if length < 0:
                self.send_json({"ok": False, "error": "zły Content-Length"},
                               400)
                return None
            if length > MAX_BODY_BYTES:
                self.close_connection = True
                self._log_denied(path, "body_too_large")
                self.send_json(
                    {"ok": False,
                     "error": f"body przekracza {MAX_BODY_BYTES} B"}, 413)
                return None
            try:
                self.connection.settimeout(5)
                raw = self.rfile.read(length) if length else b""
            except (TimeoutError, OSError):
                self.send_json({"ok": False,
                                "error": "timeout odczytu body"}, 408)
                return None
            finally:
                try:
                    self.connection.settimeout(30)
                except OSError:
                    pass
            try:
                data = json.loads(raw or b"{}")
                if not isinstance(data, dict):
                    raise ValueError("body musi być obiektem JSON")
            except Exception:
                self.send_json({"ok": False, "error": "bad json"}, 400)
                return None
            return data

        # -- routing ------------------------------------------------------
        def _handle(self, method):
            path = urlparse(self.path).path
            # STOP: osobna ścieżka priorytetowa, poza limitem równoległości
            priority = method == "POST" and path == "/api/stop"
            acquired = False
            if not priority:
                acquired = app.request_semaphore.acquire(blocking=False)
                if not acquired:
                    return self.send_json(
                        {"ok": False,
                         "error": "panel przeciążony — spróbuj ponownie"},
                        503, {"Retry-After": "1"})
            try:
                try:
                    self.connection.settimeout(30)
                except OSError:
                    pass
                if method == "GET":
                    self._get(path)
                elif method == "POST":
                    self._post(path)
                else:
                    self._delete(path)
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                if acquired:
                    app.request_semaphore.release()

        def do_GET(self): self._handle("GET")
        def do_POST(self): self._handle("POST")
        def do_DELETE(self): self._handle("DELETE")

        def _method_not_allowed(self):
            path = urlparse(self.path).path
            self._log_denied(path, "method_not_allowed")
            self.send_json({"ok": False, "error": "method not allowed"},
                           405, {"Allow": "GET, POST, DELETE"})

        do_PUT = do_PATCH = do_HEAD = do_OPTIONS = do_TRACE = \
            lambda self: self._method_not_allowed()

        def _get(self, path):
            if path in ("/", "/index.html"):
                return self.send_bytes(HTML.encode(),
                                       "text/html; charset=utf-8")
            if not path.startswith("/api/"):
                return self.send_json({"ok": False, "error": "not found"},
                                      404)
            if app.real and path.startswith("/api/demo/camera/"):
                # REAL: brak fałszywego feedu (404 także bez auth —
                # nie ujawnia żadnych danych pojazdu)
                return self.send_json(
                    {"ok": False,
                     "error": "brak obrazu: kamery demo niedostępne "
                              "w trybie real"}, 404)
            auth = self._require("viewer", path)
            if auth is None:
                return
            if path == "/api/status":
                # Codex 10: heartbeat tylko z tego żądania przeglądarki
                # operatora/admina (nie viewer, nie pętla tła) — utrata
                # WAN zatrzymuje heartbeat i misja pauzuje AUTO.
                if app.real and auth["role"] in ("operator", "admin"):
                    try:
                        app.adapter.note_operator_activity()
                    except Exception:
                        pass  # brak heartbeat = fail-closed po stronie mostu
                st = app.status()
                st["security"] = app.security_status(auth["role"])
                self.send_json(st)
            elif path == "/api/config":
                self.send_json(app.store)
            elif path == "/api/events":
                q = parse_qs(urlparse(self.path).query)
                try:
                    limit = max(1, min(1000, int(q.get("limit", [100])[0])))
                except ValueError:
                    return self.send_json({"ok": False,
                                           "error": "zły limit"}, 400)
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
                self.send_json(app.diagnostics(role=auth["role"]))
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
                self.send_bytes(body, ctype)
            elif path.startswith("/api/demo/camera/"):
                name = path[len("/api/demo/camera/"):]
                cam, _, ext = name.partition(".")
                if cam not in ("1", "2") or ext not in ("png", "mjpeg"):
                    return self.send_json({"ok": False,
                                           "error": "not found"}, 404)
                if ext == "png":
                    return self.send_bytes(
                        demo_camera.render_frame(int(cam)), "image/png")
                self.send_response(200)
                self.send_header(
                    "Content-Type",
                    "multipart/x-mixed-replace; boundary=ugvdemo")
                self._security_headers()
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
            elif path == "/api/power/status":
                self.send_json({"ok": True,
                                "power": app.power_status()})
            elif path == "/api/power/schedule":
                self.send_json({"ok": True,
                                "schedule": app.power.schedule})
            else:
                self.send_json({"ok": False, "error": "not found"}, 404)

        def _post_session(self, path):
            """POST /api/session: token roli -> krótkotrwała sesja."""
            if app.login_limiter.is_limited(self.client_ip):
                self._log_denied(path, "login_rate_limited")
                return self.send_json(
                    {"ok": False,
                     "error": "za dużo nieudanych prób logowania — "
                              "spróbuj później"}, 429,
                    {"Retry-After": str(app.login_limiter.window_s)})
            data = self._read_json_body(path)
            if data is None:
                return
            given = app._given_token(self.headers) or \
                str(data.get("token") or "")
            role = app._token_role(given) if given else None
            if role is None and not given:
                # jawne demo bez tokenów: sesja operatora z loopback
                # (stara sesja w nagłówku = rotacja, nie przeszkoda)
                auth = app.authenticate({}, self.client_ip,
                                        self.headers.get("Host"))
                if auth["method"] == "demo":
                    role = auth["role"]
            if role is None:
                app.login_limiter.record_failure(self.client_ip, given)
                app.sec_log("login_fail", ip=self.client_ip, path=path)
                return self.send_json(
                    {"ok": False, "error": "brak lub zły token roli"}, 403)
            # Rotacja: bootstrap z tokenem przy ważnej sesji tej samej
            # roli atomowo odwołuje starą sesję. Zły token starej
            # sesji nie odwołuje; token innej roli jej nie rotuje.
            old_id = self.headers.get(SESSION_HEADER) or ""
            old = app.sessions.lookup_entry(old_id, ip=self.client_ip) \
                if old_id else None
            rotated = bool(old and old["role"] == role)
            session_id, expires = app.sessions.create(
                role, self.client_ip,
                fingerprint=app._role_fingerprint(role),
                replace_id=old_id if rotated else None)
            app.sec_log("login_ok", ip=self.client_ip, role=role,
                        rotated=rotated)
            self.send_json({"ok": True, "session_id": session_id,
                            "role": role, "expires_at": expires,
                            "ttl_s": app.session_ttl, "rotated": rotated,
                            "header": SESSION_HEADER})

        def _discard_body_lenient(self):
            """STOP: treść body nie może zablokować zatrzymania —
            odrzuć ją bez walidacji JSON/Content-Type."""
            try:
                length = int(self.headers.get("Content-Length", 0))
            except (TypeError, ValueError):
                length = 0
            if length <= 0:
                return
            if length > MAX_BODY_BYTES:
                self.close_connection = True
                return
            try:
                self.connection.settimeout(5)
                self.rfile.read(length)
            except (TimeoutError, OSError):
                self.close_connection = True
            finally:
                try:
                    self.connection.settimeout(30)
                except OSError:
                    pass

        @staticmethod
        def _teleop_is_zero(data):
            try:
                return float(data.get("throttle", 0)) == 0.0 and \
                    float(data.get("steer", 0)) == 0.0
            except (TypeError, ValueError):
                return False

        def _is_motion_command(self, path, data):
            if path == "/api/teleop":
                return not self._teleop_is_zero(data)
            if path == "/api/mission":
                return data.get("action") in ("start", "resume")
            return False

        def _post(self, path):
            if not path.startswith("/api/"):
                return self.send_json({"ok": False, "error": "not found"},
                                      404)
            if not self._origin_host_ok(path):
                return
            if path == "/api/session":
                return self._post_session(path)
            if path == "/api/stop":
                # STOP zawsze: bez sesji, bez tokenu, poza limitem
                # logowań (Origin/Host sprawdzone wyżej). Zatrzymanie
                # jest kierunkiem bezpiecznym.
                self._discard_body_lenient()
                auth = app.authenticate(self.headers, self.client_ip,
                                        self.headers.get("Host"))
                code, body = app.stop()
                app.sec_log("command", ip=self.client_ip,
                            role=auth["role"] or "unauthenticated",
                            method=auth["method"], command="stop",
                            stop_id=body.get("stop_id"), published=body.get("published"),
                            confirmed=body.get("confirmed"), result=code)
                return self.send_json(body, code)
            if path in ("/api/teleop", "/api/mission"):
                data = self._read_json_body(path)
                if data is None:
                    return
                if path == "/api/teleop" and self._teleop_is_zero(data):
                    # Komenda zerowa = zatrzymanie: zawsze, jak STOP.
                    try:
                        return self.send_json(app.teleop(0.0, 0.0))
                    except ApiError as exc:
                        return self.send_json(
                            {"ok": False, "error": exc.message,
                             **exc.extra}, exc.code)
                auth = self._require("operator", path)
                if auth is None:
                    return
                if self._is_motion_command(path, data) and \
                        auth["method"] not in ("session", "demo"):
                    # Ruch tylko z ważną sesją: sam token roli służy
                    # do bootstrapu sesji, nie do sterowania.
                    self._log_denied(path, "session_required",
                                     auth["role"])
                    return self.send_json(
                        {"ok": False, "auth_error": False,
                         "session_required": True,
                         "error": "komenda ruchu wymaga ważnej sesji "
                                  "operatora — najpierw POST /api/session "
                                  f"z tokenem roli, potem nagłówek "
                                  f"{SESSION_HEADER}"}, 403)
            else:
                auth = self._require(POST_ROLES.get(path, "operator"),
                                     path)
                if auth is None:
                    return
                data = self._read_json_body(path)
                if data is None:
                    return
            try:
                if path == "/api/stop/reset":
                    code, body = app.reset_stop()
                    app.sec_log("command", ip=self.client_ip,
                                role=auth["role"], command="stop_reset",
                                stop_id=body.get("stop_id"), result=code)
                    return self.send_json(body, code)
                if path == "/api/teleop":
                    app.check_freshness(data)
                    result = app.teleop(data.get("throttle", 0),
                                        data.get("steer", 0))
                    now = time.monotonic()
                    if (data.get("throttle") or data.get("steer")) and \
                            now - teleop_log_time[0] > 10:
                        teleop_log_time[0] = now
                        app.sec_log("command", ip=self.client_ip,
                                    role=auth["role"], command="teleop")
                    return self.send_json(result)
                if path == "/api/mission":
                    app.check_freshness(data)
                    result = app.mission(data.get("action"),
                                         data.get("waypoints"))
                    app.sec_log("command", ip=self.client_ip,
                                role=auth["role"], command="mission",
                                action=str(data.get("action"))[:40])
                    return self.send_json(result)
                if path == "/api/schedules":
                    try:
                        schedules = [validate_schedule(x)
                                     for x in data.get("schedules", [])]
                    except (ValueError, AttributeError) as exc:
                        return self.send_json({"ok": False,
                                               "error": str(exc)}, 400)
                    app.store["schedules"] = schedules
                    app.save()
                    app.sec_log("config_change", ip=self.client_ip,
                                role=auth["role"], what="schedules",
                                count=len(schedules))
                    return self.send_json({"ok": True,
                                           "schedules": schedules})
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
                    app.sec_log("command", ip=self.client_ip,
                                role=auth["role"], command="ptz",
                                camera=data.get("camera"),
                                action=str(data.get("action"))[:40])
                    return self.send_json(r)
                if path == "/api/settings":
                    allowed = {k: str(v)[:500] for k, v in data.items()
                               if k in SETTINGS_DEFAULTS}
                    try:
                        entries = ptz_mod.parse_allowlist()
                        for key in ("camera1", "camera2", "ptz1_url",
                                    "ptz2_url"):
                            if key in allowed:
                                allowed[key] = ptz_mod.validate_url(
                                    allowed[key], key,
                                    enforce_allowlist=bool(entries))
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
                    app.sec_log("config_change", ip=self.client_ip,
                                role=auth["role"], what="settings",
                                keys=",".join(sorted(allowed)))
                    app.sec_log("update", ip=self.client_ip,
                                role=auth["role"], what="settings")
                    return self.send_json({"ok": True,
                                           "settings": app.store["settings"]})
                if path == "/api/demo/person":
                    return self.send_json(app.demo_person_event())
                if path.startswith("/api/power/"):
                    action = path.rsplit("/", 1)[1]
                    result = app.power_command(action, data,
                                               actor=auth["role"])
                    app.sec_log("command", ip=self.client_ip,
                                role=auth["role"],
                                command=f"power_{action}")
                    return self.send_json(result)
                if path == "/api/demo/rc":  # tylko demo: symulacja utraty RC
                    if not app.vehicle:
                        return self.send_json(
                            {"ok": False,
                             "error": "demo/rc niedostępne w trybie real"},
                            404)
                    app.vehicle.rc_ok = bool(data.get("rc_ok", True))
                    return self.send_json({"ok": True})
            except ApiError as exc:
                return self.send_json({"ok": False, "error": exc.message,
                                       **exc.extra}, exc.code)
            self.send_json({"ok": False, "error": "not found"}, 404)

        def _delete(self, path):
            if not path.startswith("/api/"):
                return self.send_json({"ok": False, "error": "not found"},
                                      404)
            if not self._origin_host_ok(path):
                return
            if path == "/api/session":
                session_id = self.headers.get(SESSION_HEADER) or ""
                role = app.sessions.lookup(session_id, ip=self.client_ip)
                if role is None:
                    self._log_denied(path, "session_invalid")
                    return self.send_json(
                        {"ok": False,
                         "error": "brak aktywnej sesji do odwołania"}, 403)
                app.sessions.revoke(session_id, ip=self.client_ip)
                app.sec_log("session_revoke", ip=self.client_ip, role=role,
                            scope="own")
                return self.send_json({"ok": True, "revoked": 1})
            if path == "/api/sessions":
                auth = self._require("admin", path)
                if auth is None:
                    return
                revoked = app.sessions.revoke_all()
                app.sec_log("session_revoke", ip=self.client_ip,
                            role=auth["role"], scope="all",
                            count=revoked)
                return self.send_json({"ok": True, "revoked": revoked})
            auth = self._require("viewer", path)
            if auth is None:
                return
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
    ap.add_argument("--data", default=None,
                    help="plik configu panelu (domyślnie "
                         "UGV_OPERATOR_DATA albo katalog stanu: "
                         "UGV_STATE_DIR/XDG_STATE_HOME/ugv/"
                         "~/.local/state/ugv, demo: podkatalog demo)")
    ap.add_argument("--events-db", default=None,
                    help="plik SQLite historii zdarzeń (domyślnie "
                         "UGV_OPERATOR_EVENTS_DB albo katalog stanu)")
    args = ap.parse_args(argv)
    tokens = {role: os.environ.get(env, "") for role, env in (
        ("viewer", "UGV_VIEWER_TOKEN"), ("operator", "UGV_OPERATOR_TOKEN"),
        ("admin", "UGV_ADMIN_TOKEN"))}
    try:
        App._validate_role_tokens(tokens)
    except ValueError as exc:
        ap.error(str(exc))
    if args.real and not any(tokens.values()):
        ap.error("tryb REAL wymaga uwierzytelnienia także na loopback: "
                 "ustaw UGV_OPERATOR_TOKEN (i opcjonalnie "
                 "UGV_VIEWER_TOKEN/UGV_ADMIN_TOKEN); brak domyślnych haseł")
    try:
        host, port = resolve_bind(
            args.host, args.port, real=args.real,
            token=next((t for t in tokens.values() if t), ""))
    except ValueError as exc:
        ap.error(str(exc))
    try:
        APP = App(real=args.real, token=tokens["operator"],
                  viewer_token=tokens["viewer"],
                  admin_token=tokens["admin"],
                  data_path=args.data, events_path=args.events_db)
    except ValueError as exc:
        ap.error(str(exc))
    APP.start_background()  # demo tick + monitoring także w real
    roles = ",".join(r for r, t in tokens.items() if t) or \
        "brak (jawne DEMO, tylko loopback)"
    print(f"Centrum operatorskie: http://{host}:{port} "
          f"({'REAL/ROS2' if args.real else 'DEMO'}, role tokenów: {roles})")
    try:
        make_server(host, port, APP).serve_forever()
    finally:
        APP.close()


if __name__ == "__main__":
    main()
