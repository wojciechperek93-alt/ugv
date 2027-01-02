"""Adapter real panelu operatora: kontrakt panel -> ROS 2 -> ESP32.

Subskrypcje (stan pojazdu, nigdy nie wymyślany):
  /ugv/status          std_msgs/String, JSON z mostu (ugv_bridge):
                       {state, source, stop_reason, armed, auto, rc_ok, ...}
                       Brak pola rc_ok = False (teleop/misja zablokowane).
  /odom                nav_msgs/Odometry: pozycja x/y/yaw + prędkość.
  /battery_state       sensor_msgs/BatteryState: percentage 0..1.
  /ugv/mission_status  std_msgs/String, JSON węzła misji:
                       {state, waypoint_index, waypoints_total, current,
                        waypoints? [[x, y, yaw], ...]}
  /ugv/events          std_msgs/String, JSON {kind|type|label, msg|message}.

Publikacje (komendy operatora):
  /cmd_vel_teleop      geometry_msgs/Twist (deadman po stronie mostu/ESP32).
  /ugv/mission_cmd     std_msgs/String, JSON:
                       {"action": "start|pause|resume|stop|cancel|waypoints",
                        "waypoints": [[x, y, yaw], ...],   # opcjonalnie
                        "source": "operator_panel", "ts": <epoch>}
                       Węzeł misji ma wykonać akcję i potwierdzić ją
                       zmianą /ugv/mission_status; panel NIE deklaruje
                       stanu misji przed tym potwierdzeniem.
  /ugv/operator_heartbeat std_msgs/String, JSON {source, session_id, seq,
                       ts} — tylko z rzeczywistej aktywności przeglądarki
                       operatora (note_operator_activity z GET /api/status);
                       most mierzy wiek i wykrywa utratę WAN (Codex 10).
  /ugv/stop_cmd        std_msgs/String, JSON {"stop": true|false,
                       "source": "operator_panel", "ts": <epoch>}
                       Jawny STOP: most ma zatrzasnąć stop=1 do ESP32
                       (blokada także /cmd_vel z Nav2) do czasu
                       {"stop": false} po resecie operatora.

STOP zatrzaskuje się też po stronie adaptera: teleop/mission start są
blokowane lokalnie, a status pokazuje stop_confirmed dopiero, gdy świeży
/ugv/status po żądaniu potwierdzi zatrzymanie (source=stop, stan
ESTOP/DISARMED albo stop_reason) przy obu osiach prędkości ~0
(linear.x i angular.z; brak/nieprawidłowa/stara próbka którejkolwiek
osi = nieznana, nie zero). Potwierdzenie jest bieżące: ruch, cisza
odometrii/statusu albo zmiana źródła je cofają. Reset kasuje
zatrzask dopiero po potwierdzeniu neutralnego stanu (świeży status,
brak aktywnego źródła komend, prędkość ~0, misja nie-running) i udanej
publikacji {"stop": false}.

Bez rclpy/ROS 2 adapter zwraca available=False i odmawia publikacji
(RuntimeError) — panel pokazuje unavailable, nie udaje danych pojazdu.
Węzeł można wstrzyknąć (node=...) — tak testują testy hosta na fake'u.
"""
import json, math, threading, time, uuid

try:
    import rclpy
    from std_msgs.msg import String
    from geometry_msgs.msg import Twist
    from nav_msgs.msg import Odometry, OccupancyGrid
    from sensor_msgs.msg import BatteryState
    try:
        from diagnostic_msgs.msg import DiagnosticArray
    except Exception:
        DiagnosticArray = None
    try:
        from rclpy.qos import (DurabilityPolicy, HistoryPolicy,
                               QoSProfile, ReliabilityPolicy)
        MAP_QOS = QoSProfile(depth=1, history=HistoryPolicy.KEEP_LAST,
                             reliability=ReliabilityPolicy.RELIABLE,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
    except Exception:
        MAP_QOS = 1
    try:
        import tf2_ros
    except Exception:
        tf2_ros = None
    HAS_ROS = True
except Exception:  # host bez ROS 2: typy zastępcze, logika testowalna
    HAS_ROS = False

    class String:  # noqa: D101 - odpowiednik std_msgs/String
        def __init__(self, data=""):
            self.data = data

    class _Vec:
        def __init__(self):
            self.x = self.y = self.z = 0.0

    class Twist:  # noqa: D101 - odpowiednik geometry_msgs/Twist
        def __init__(self):
            self.linear, self.angular = _Vec(), _Vec()

    class Odometry:  # noqa: D101
        pass

    class BatteryState:  # noqa: D101
        pass

    OccupancyGrid = None   # bez ROS brak typu mapy: subskrypcja pomijana
    DiagnosticArray = None
    # QoS mapy: transient_local — mapa opublikowana przed startem panelu
    # ma być dostarczona nowemu subskrybentowi (slam_toolbox/map_server).
    MAP_QOS = {"depth": 1, "durability": "transient_local",
               "reliability": "reliable", "history": "keep_last"}
    tf2_ros = None


STATUS_FRESH_S = 2.0     # starszy /ugv/status = unavailable, rc_ok=False
ODOM_FRESH_S = 2.0
# Progi fizycznego postoju do potwierdzenia STOP (Codex 01): obrót
# w miejscu ma linear.x ~0, więc sama oś liniowa nie wystarcza.
STOP_LINEAR_EPS_MS = 0.05
STOP_ANGULAR_EPS_RADS = 0.05
BATTERY_FRESH_S = 5.0    # starsza bateria = nieznana (None), nie stara wartość
MISSION_FRESH_S = 2.0    # starszy mission_status = misja nieznana
MISSION_ACTIONS = ("start", "pause", "resume", "stop", "cancel", "waypoints")


def _as_bool(value):
    """Ścisły bool z JSON: brak pola/None/"false" = False, nie bool(str)."""
    if value is True:
        return True
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value == 1
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    return False


def validate_waypoints(raw):
    """[[x, y]|[x, y, yaw], ...] -> [[x, y, yaw], ...] albo ValueError."""
    if not isinstance(raw, (list, tuple)) or not 1 <= len(raw) <= 100:
        raise ValueError("waypoints: lista 1..100 punktów [x, y] lub [x, y, yaw]")
    out = []
    for wp in raw:
        if not isinstance(wp, (list, tuple)) or len(wp) not in (2, 3):
            raise ValueError(f"waypoint musi być [x, y] lub [x, y, yaw]: {wp!r}")
        try:
            vals = [float(v) for v in wp]
        except (TypeError, ValueError):
            raise ValueError(f"waypoint nie jest liczbowy: {wp!r}") from None
        if not all(math.isfinite(v) for v in vals):
            raise ValueError(f"waypoint poza zakresem (NaN/inf): {wp!r}")
        out.append([vals[0], vals[1], vals[2] if len(vals) == 3 else 0.0])
    return out


def _finite_number(value):
    """Skończona liczba (nie bool/str) albo None = wartość nieznana."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _get(obj, *names, default=None):
    """Atrybut lub klucz dict, po ścieżce nazw (msg.pose.pose.position)."""
    cur = obj
    for name in names:
        if cur is None:
            return default
        cur = cur.get(name, default) if isinstance(cur, dict) \
            else getattr(cur, name, default)
    return cur


def _drive_status(raw):
    """Whitelist fields from the ROS bridge. Never accept stale currents."""
    out, alerts = {}, []
    if not isinstance(raw, dict):
        return out, alerts
    for axle, label in (("front", "Przód"), ("rear", "Tył")):
        d = raw.get(axle)
        if not isinstance(d, dict) or type(d.get("trip")) is not int or not 0 <= d["trip"] <= 16383:
            continue
        trip = d["trip"]
        for bit, reason in enumerate(("odcięcie PWM L", "odcięcie PWM P",
                                      "błąd silnika L", "błąd silnika P",
                                      "wyjścia wyłączone", "timeout wejścia płyty",
                                      "utrata lub przerwa danych",
                                      "brak obrotów L", "brak obrotów P",
                                      "zmiana stanu błędu płyty",
                                      "wyłączenie termiczne", "wyłączenie przy niskim napięciu",
                                      "wyłączenie po bezczynności", "przycisk zasilania")):
            if trip & (1 << bit):
                alerts.append(label + " · " + reason)
        entry = out[axle] = {"trip": trip, "fresh": False}
        if d.get("fresh") is not True:
            alerts.append(label + " · brak danych EFeru")
            continue
        if not (type(d.get("flags")) is int and 0 <= d["flags"] < 4096 and
                type(d.get("faults")) is int and 0 <= d["faults"] <= 65535):
            continue
        wheels = {}
        for side in ("left", "right"):
            w = d.get(side)
            if not isinstance(w, dict):
                break
            if not all(type(w.get(k)) in (int, float) and -327.68 <= w[k] <= 327.67
                       for k in ("dc_a", "iq_a")):
                break
            if not all(type(w.get(k)) is int and 0 <= w[k] <= hi
                       for k, hi in (("cuts", 65535), ("limits", 65535), ("error", 255))):
                break
            wheels[side] = {k: w[k] for k in ("dc_a", "iq_a", "cuts", "limits", "error")}
        if len(wheels) == 2:
            entry.update(wheels, fresh=True, flags=d["flags"], faults=d["faults"])
            for bit, side in ((64, "L"), (128, "P")):
                if d["flags"] & bit:
                    alerts.append(label + " · ograniczenie Iq " + side)
    return out, alerts


class RosAdapter:
    def __init__(self, node=None, clock=time.monotonic,
                 map_msg_type=None, diag_msg_type=None, tf_lookup=None,
                 wall_clock=time.time):
        # tf_lookup(map_frame, odom_frame) -> (dx, dy, dyaw) | None:
        # transformacja pozycji odom->map; brak TF = pozycja na mapie
        # nieznana (ukryta), nigdy surowy odom nałożony na mapę.
        self.tf_lookup = tf_lookup
        self._tf_buffer = None
        self.clock = clock
        self.wall_clock = wall_clock
        self.lock = threading.RLock()
        self.node = node
        self._own_node = False
        self.last, self.last_t = None, 0.0          # /ugv/status
        self.odom, self.odom_t = None, 0.0          # /odom (pozycja)
        # Prędkości obu osi osobno, ze świeżością per oś; None = nieznana
        # (brak pola / NaN / inf), nigdy zastępowana zerem.
        self._vel_ms, self._vel_ms_t = None, None
        self._vel_rads, self._vel_rads_t = None, None
        self._odom_stamp_age = None  # wiek wykonania probki przy odbiorze
        # Kolejność odbioru odometrii (jak _status_seq dla statusu):
        # próbka sprzed żądania STOP nie potwierdza postoju po STOP,
        # także gdy jest jeszcze świeża (Codex, PR #28).
        self._odom_seq = 0
        self._vel_ms_seq, self._vel_rads_seq = 0, 0
        self.battery_pct, self.battery_t = None, 0.0
        self.mission_raw, self.mission_t = None, 0.0
        self.route = []                             # ostatnia trasa z panelu
        self.events = []
        self.map_grid, self.map_t = None, 0.0      # /map OccupancyGrid
        self.trajectory = []                       # ślad z /odom
        self.diagnostics, self.diag_t = {}, 0.0    # /diagnostics
        self.detection, self.detection_t = None, 0.0  # /ugv/detection_status
        self.odom_frame = "odom"
        self._heartbeat_session = uuid.uuid4().hex
        self._heartbeat_seq = 0
        self.stop_latch = False
        self.stop_confirmed = False            # fizyczne zatrzymanie
        self.stop_command_confirmed = False    # most przyjął zatrzask STOP
        self.stop_id = None
        self.stop_requested_t = 0.0
        self._stop_wall_time = 0.0
        self._odom_stamp = None
        # Najwyższy przyjęty stempel /odom (nieprzyszły): starsza lub
        # powtórzona próbka nie nadpisuje nowszego pomiaru (P1, PR #44).
        self._odom_stamp_max = None
        self._status_seq = 0
        self._stop_request_seq = 0
        self._stop_request_odom_seq = 0
        self.pubs = {}
        if self.node is None and HAS_ROS:
            if not rclpy.ok():
                rclpy.init(args=None)
            self.node = rclpy.create_node("ugv_operator_panel")
            self._own_node = True
        if self.node is not None:
            self.pubs = {
                "teleop": self.node.create_publisher(Twist, "/cmd_vel_teleop", 10),
                "mission": self.node.create_publisher(String, "/ugv/mission_cmd", 10),
                "stop": self.node.create_publisher(String, "/ugv/stop_cmd", 10),
                "heartbeat": self.node.create_publisher(
                    String, "/ugv/operator_heartbeat", 10),
            }
            self.node.create_subscription(String, "/ugv/status",
                                          self._on_status, 10)
            self.node.create_subscription(Odometry, "/odom",
                                          self._on_odom, 10)
            self.node.create_subscription(BatteryState, "/battery_state",
                                          self._on_battery, 10)
            self.node.create_subscription(String, "/ugv/mission_status",
                                          self._on_mission_status, 10)
            self.node.create_subscription(String, "/ugv/events",
                                          self._on_event, 10)
            self.node.create_subscription(String, "/ugv/detection_status",
                                          self._on_detection_status, 10)
            # Q1: mapa occupancy + diagnostyka, gdy typy ROS dostępne
            # (w testach hosta wstrzykiwane jawnie map_msg_type=...).
            map_type = map_msg_type or OccupancyGrid
            if map_type is not None:
                self.node.create_subscription(map_type, "/map",
                                              self._on_map, MAP_QOS)
            diag_type = diag_msg_type or DiagnosticArray
            if diag_type is not None:
                self.node.create_subscription(diag_type, "/diagnostics",
                                              self._on_diagnostics, 10)
            if self._own_node:
                threading.Thread(target=rclpy.spin, args=(self.node,),
                                 daemon=True).start()

    # -- subskrypcje ----------------------------------------------------
    def _on_status(self, msg):
        try:
            data = json.loads(msg.data)
        except Exception:
            return
        if not isinstance(data, dict):
            return
        with self.lock:
            self.last, self.last_t = data, self.clock()
            self._status_seq += 1
            if self.stop_latch:
                # Bieżące, nie historyczne: zmiana źródła / zła
                # telemetria cofa potwierdzenie (Codex 20).
                self.stop_command_confirmed = \
                    self._command_confirmed_locked()
                self.stop_confirmed = self._confirms_stop_locked()

    def _on_odom(self, msg):
        pos = _get(msg, "pose", "pose", "position")
        ori = _get(msg, "pose", "pose", "orientation")
        twist = _get(msg, "twist", "twist")
        x, y = _get(pos, "x"), _get(pos, "y")
        # Obie osie prędkości; brak/nieprawidłowa = nieznana (None),
        # nigdy zero (Codex 01/20). Aktualizowane także przy złej
        # pozycji, żeby ruch cofał potwierdzenie STOP.
        speed = _finite_number(_get(twist, "linear", "x"))
        yaw_rate = _finite_number(_get(twist, "angular", "z"))
        # Wiek WYKONANIA probki (header.stamp), nie tylko odbioru:
        # opozniona odometria sprzed 5 s nie potwierdza STOP (P0-B).
        # Brak/zerowy stamp = nieznany wiek = brak potwierdzenia.
        stamp = _get(msg, "header", "stamp")
        stamp_s = None
        if isinstance(stamp, (int, float)) and not isinstance(stamp, bool):
            stamp_s = float(stamp)
        elif stamp is not None:
            sec, nsec = _get(stamp, "sec"), _get(stamp, "nanosec")
            if sec is not None and nsec is not None:
                stamp_s = float(sec) + float(nsec) / 1e9
        stamp_age = None
        if stamp_s is not None and stamp_s > 0:
            age = self.wall_clock() - stamp_s
            if 0.0 <= age:
                stamp_age = max(0.0, age)
        with self.lock:
            # Monotoniczność stempla: próbka o stemplu <= najwyższego
            # przyjętego (opóźniona/powtórzona) nie nadpisuje stanu
            # prędkości ani pozycji; w szczególności starsze zero nie
            # potwierdza STOP po nowszym pomiarze ruchu.
            if stamp_age is not None and self._odom_stamp_max is not None \
                    and stamp_s <= self._odom_stamp_max:
                return
            if stamp_age is not None:
                self._odom_stamp_max = stamp_s
            now = self.clock()
            self._odom_seq += 1
            self._odom_stamp_age = stamp_age
            self._odom_stamp = stamp_s
            self._vel_ms = speed
            self._vel_ms_t = now if speed is not None else None
            self._vel_ms_seq = self._odom_seq if speed is not None else 0
            self._vel_rads = yaw_rate
            self._vel_rads_t = now if yaw_rate is not None else None
            self._vel_rads_seq = self._odom_seq \
                if yaw_rate is not None else 0
            if x is not None and y is not None:
                qx = _get(ori, "x", default=0.0) or 0.0
                qy = _get(ori, "y", default=0.0) or 0.0
                qz = _get(ori, "z", default=0.0) or 0.0
                qw = _get(ori, "w", default=1.0)
                qw = 1.0 if qw is None else qw
                yaw = math.atan2(2.0 * (qw * qz + qx * qy),
                                 1.0 - 2.0 * (qy * qy + qz * qz))
                frame = _get(msg, "header", "frame_id") or "odom"
                self.odom_frame = str(frame)
                self.odom = {"x": float(x), "y": float(y), "yaw": yaw,
                             "speed_ms": speed,
                             "yaw_rate_rads": yaw_rate}
                self.odom_t = now
                pt = [round(float(x), 2), round(float(y), 2)]
                if not self.trajectory or math.hypot(
                        pt[0] - self.trajectory[-1][0],
                        pt[1] - self.trajectory[-1][1]) >= 0.1:
                    self.trajectory = (self.trajectory + [pt])[-500:]
            if self.stop_latch:
                # Ruch / nieznana oś cofa potwierdzenie (Codex 20).
                self.stop_confirmed = self._confirms_stop_locked()

    def _on_detection_status(self, msg):
        try:
            data = json.loads(msg.data)
        except Exception:
            return
        if isinstance(data, dict):
            with self.lock:
                self.detection, self.detection_t = data, self.clock()

    def _map_position_locked(self):
        """Pozycja w frame mapy: TF odom->map albo None (nieznana).
        Bez mapy zwraca surową pozycję odom (brak warstwy do pomylenia
        układów) z position_frame=odom_frame."""
        if self.odom is None or self.clock() - self.odom_t > ODOM_FRESH_S:
            return None
        x, y, yaw = self.odom["x"], self.odom["y"], self.odom["yaw"]
        if not self.map_grid:
            return {"x": x, "y": y, "yaw": yaw,
                    "position_frame": self.odom_frame,
                    "position_known": True}
        map_frame = self.map_grid.get("frame_id") or "map"
        if self.odom_frame == map_frame:
            return {"x": x, "y": y, "yaw": yaw,
                    "position_frame": map_frame, "position_known": True}
        tf = None
        if self.tf_lookup is not None:
            try:
                tf = self.tf_lookup(map_frame, self.odom_frame)
            except Exception:
                tf = None
        elif tf2_ros is not None and self.node is not None:
            try:
                if self._tf_buffer is None:
                    self._tf_buffer = tf2_ros.Buffer()
                    tf2_ros.TransformListener(self._tf_buffer, self.node)
                t = self._tf_buffer.lookup_transform(
                    map_frame, self.odom_frame, rclpy.time.Time())
                tr, q = t.transform.translation, t.transform.rotation
                dyaw = math.atan2(2.0 * (q.w * q.z + q.x * q.y),
                                  1.0 - 2.0 * (q.y * q.y + q.z * q.z))
                tf = (tr.x, tr.y, dyaw)
            except Exception:
                tf = None
        if tf is None:
            return None  # brak TF: pozycja na mapie nieznana, ukryta
        dx, dy, dyaw = (float(tf[0]), float(tf[1]), float(tf[2]))
        c, s = math.cos(dyaw), math.sin(dyaw)
        return {"x": dx + c * x - s * y, "y": dy + s * x + c * y,
                "yaw": yaw + dyaw, "position_frame": map_frame,
                "position_known": True,
                "tf": [dx, dy, dyaw]}

    def _on_map(self, msg):
        """OccupancyGrid -> zwarta warstwa do canvas (max ~160x160,
        próbkowanie co stride; -1 nieznane, 0 wolne, 100 zajęte)."""
        info = _get(msg, "info") or {}
        w = int(_get(info, "width", default=0) or 0)
        h = int(_get(info, "height", default=0) or 0)
        res = float(_get(info, "resolution", default=0) or 0)
        data = _get(msg, "data") or []
        if w <= 0 or h <= 0 or res <= 0 or len(data) < w * h:
            return
        stride = max(1, math.ceil(max(w, h) / 160))
        cells = []
        for row in range(0, h, stride):
            for col in range(0, w, stride):
                # max z bloku: przeszkoda nie znika przy downsamplingu
                vals = [int(data[r * w + c])
                        for r in range(row, min(h, row + stride))
                        for c in range(col, min(w, col + stride))]
                known = [v for v in vals if v >= 0]
                cells.append(max(known) if known else -1)
        origin = _get(info, "origin", "position") or {}
        frame = _get(msg, "header", "frame_id") or "map"
        with self.lock:
            self.map_grid = {
                "width": math.ceil(w / stride),
                "height": math.ceil(h / stride),
                "resolution": res * stride,
                "origin": [float(_get(origin, "x", default=0) or 0),
                           float(_get(origin, "y", default=0) or 0)],
                "frame_id": str(frame), "data": cells,
                "source": "/map"}
            self.map_t = self.clock()

    def _on_diagnostics(self, msg):
        items = _get(msg, "status") or []
        out = {}
        for it in items:
            name = str(_get(it, "name", default="") or "")
            if not name:
                continue
            values = {}
            for kv in _get(it, "values") or []:
                k = _get(kv, "key")
                if k:
                    values[str(k)] = str(_get(kv, "value", default=""))
            out[name] = {"level": int(_get(it, "level", default=0) or 0),
                         "message": str(_get(it, "message", default="")
                                        or ""),
                         "values": values}
        if out:
            with self.lock:
                self.diagnostics = out
                self.diag_t = self.clock()

    def _on_battery(self, msg):
        pct = _get(msg, "percentage")
        if pct is None:
            return
        try:
            pct = float(pct)
        except (TypeError, ValueError):
            return
        if not math.isfinite(pct):  # BatteryState: NaN = nieznany poziom
            return
        # Kontrakt ROS: 0..1; część mostów wysyła 0..100 — normalizuj.
        pct = pct * 100.0 if pct <= 1.0 else pct
        with self.lock:
            self.battery_pct = max(0.0, min(100.0, pct))
            self.battery_t = self.clock()

    def _on_mission_status(self, msg):
        try:
            data = json.loads(msg.data)
        except Exception:
            return
        if isinstance(data, dict):
            with self.lock:
                self.mission_raw, self.mission_t = data, self.clock()

    def _on_event(self, msg):
        raw = getattr(msg, "data", msg)
        try:
            data = json.loads(raw)
        except Exception:
            data = {"kind": "system", "msg": str(raw)}
        if not isinstance(data, dict):
            data = {"kind": "system", "msg": str(data)}
        event = {
            "t": time.strftime("%H:%M:%S"),
            "kind": str(data.get("kind") or data.get("type")
                        or data.get("label") or "system"),
            "msg": str(data.get("msg") or data.get("message")
                       or data.get("detail") or data.get("label") or ""),
        }
        with self.lock:
            self.events = (self.events + [event])[-100:]

    # -- stan / potwierdzenia STOP --------------------------------------
    def _status_fresh_locked(self):
        return self.last is not None and \
            self.clock() - self.last_t <= STATUS_FRESH_S

    def _speed_ok_locked(self):
        """Obie osie ~0 na świeżych próbkach odebranych PO żądaniu
        STOP: True; znany ruch którejkolwiek osi: False; brak/stara/
        nieprawidłowa/przed-STOP próbka: None (nieznana — nie
        potwierdza STOP). Postój sprzed STOP nie dowodzi postoju
        po STOP, nawet gdy próbka jest jeszcze świeża (Codex, PR #28);
        kolejność odbioru rozstrzyga sekwencja, jak dla statusu."""
        now = self.clock()
        axes = ((self._vel_ms, self._vel_ms_t, self._vel_ms_seq,
                 STOP_LINEAR_EPS_MS),
                (self._vel_rads, self._vel_rads_t, self._vel_rads_seq,
                 STOP_ANGULAR_EPS_RADS))
        stamp_fresh = self._odom_stamp_age is not None and \
            self._odom_stamp_age + max(
                0.0, now - (self._vel_ms_t or now)) <= ODOM_FRESH_S
        fresh = [(value, eps) for value, t, seq, eps in axes
                 if stamp_fresh and self._odom_stamp > self._stop_wall_time
                 and value is not None and t is not None
                 and seq > self._stop_request_odom_seq
                 and t >= self.stop_requested_t
                 and now - t <= ODOM_FRESH_S]
        if any(abs(value) > eps for value, eps in fresh):
            return False
        if len(fresh) == len(axes):
            return True
        return None  # nieznana

    # Źródła/przyczyny stopu uznawane za potwierdzenie polecenia STOP;
    # dowolny inny stop_reason (np. brak RC) NIE potwierdza naszego STOP.
    _STOP_SOURCES = ("stop", "stop_panel", "stop_teleop_latch")
    _STOP_REASONS = ("STOP operatora", "E-STOP",
                     "STOP po teleopie (zatrzask; wymagane nowe polecenie)")

    def _command_stopped_locked(self):
        st = self.last or {}
        return (st.get("source") in self._STOP_SOURCES
                or str(st.get("state", "")).upper() in ("ESTOP", "DISARMED")
                or st.get("stop_reason") in self._STOP_REASONS)

    def _status_after_request_locked(self):
        """Świeży, ważny status odebrany PO żądaniu STOP."""
        if not self._status_fresh_locked():
            return False
        if self._status_seq <= self._stop_request_seq:
            return False  # status sprzed żądania niczego nie potwierdza
        st = self.last or {}
        if st.get("telemetry_valid") is not True:
            return False
        return str(st.get("state", "")).upper() in (
            "ESTOP", "FAULT", "ARMED", "DISARMED")

    def _command_confirmed_locked(self):
        """Potwierdzenie POLECENIA: most po żądaniu raportuje zatrzask."""
        return self._status_after_request_locked() and \
            self._command_stopped_locked()

    def _confirms_stop_locked(self):
        """Potwierdzenie FIZYCZNEGO zatrzymania: polecenie potwierdzone
        i ZNANE świeże prędkości obu osi ~0 (linear.x i angular.z)
        z odometrii odebranej po żądaniu STOP. Nieznana/stara/
        sprzed-STOP oś nie potwierdza."""
        if not self._command_confirmed_locked():
            return False
        return self._speed_ok_locked() is True

    def _is_neutral_locked(self):
        """Neutralny stan do resetu STOP: fizycznie potwierdzone
        zatrzymanie i ZNANA, świeża, nie-running misja. Brak aktualnych
        danych = reset zablokowany."""
        if not self._confirms_stop_locked():
            return False
        if self.mission_raw is None or \
                self.clock() - self.mission_t > MISSION_FRESH_S:
            return False  # nieznana misja nie jest neutralna
        mission = self._mission_locked()
        return mission["state"] in (
            "idle", "paused", "stopped", "done", "fault")

    def _trajectory_locked(self):
        """Ślad w frame mapy; bez TF przy obecnej mapie: ukryty ([]),
        bo punkty odom w układzie map byłyby błędne."""
        if not self.map_grid:
            return list(self.trajectory)
        p = self._map_position_locked()
        if p is None:
            return []
        tf = p.get("tf")
        if not tf:
            return list(self.trajectory)
        dx, dy, dyaw = tf
        c, s = math.cos(dyaw), math.sin(dyaw)
        return [[round(dx + c * x - s * y, 2),
                 round(dy + s * x + c * y, 2)]
                for x, y in self.trajectory]

    def _mission_locked(self):
        raw = self.mission_raw or {}
        waypoints = raw.get("waypoints")
        try:
            waypoints = validate_waypoints(waypoints) if waypoints else []
        except ValueError:
            waypoints = []
        if not waypoints:
            waypoints = [list(wp) for wp in self.route]
        idx = raw.get("idx", raw.get("waypoint_index", 0))
        return {
            "state": str(raw.get("state") or "unavailable"),
            "waypoints": waypoints,
            "idx": int(idx) if isinstance(idx, (int, float)) else 0,
            "total": raw.get("waypoints_total", len(waypoints)),
            "current": raw.get("current"),
            "status_age_s": (round(self.clock() - self.mission_t, 1)
                             if self.mission_raw is not None else None),
        }

    def status(self):
        with self.lock:
            now = self.clock()
            fresh = self._status_fresh_locked()
            raw = (self.last or {}) if fresh else {}
            # Nie przywracaj zapisanych odczytów po utracie ESP/mostu.
            valid = fresh and raw.get("telemetry_valid") is True
            boards = raw.get("boards") if valid else None
            drive, drive_alerts = _drive_status(raw.get("drive") if valid else None)
            rpm = raw.get("wheel_rpm")
            if not isinstance(rpm, dict) or raw.get("telemetry_valid", True) is not True:
                rpm = {}

            def board(side):
                values = boards.get(side) if isinstance(boards, dict) else None
                def measurement(key, low, high):
                    v = values.get(key) if isinstance(values, dict) else None
                    return v if type(v) in (float, int) and low <= v <= high else None
                return {"voltage_v": measurement("voltage_v", 0, 60),
                        "temperature_c": measurement("temperature_c", -3276.8, 3276.7)}

            if self.node is None:
                available, reason = False, "ROS 2 niedostępne na tym komputerze"
            elif not fresh:
                available = False
                reason = "brak świeżego /ugv/status (most ROS 2 nie działa)"
            else:
                available, reason = True, raw.get("stop_reason")
            if self.stop_latch:
                reason = "STOP operatora"
                # Potwierdzenie bieżące, nie historyczne: cisza
                # odometrii/statusu cofa je także bez nowej
                # wiadomości (Codex 20).
                self.stop_command_confirmed = \
                    self._command_confirmed_locked()
                self.stop_confirmed = self._confirms_stop_locked()
            odom = self.odom if (self.odom is not None and
                                 now - self.odom_t <= ODOM_FRESH_S) else {}
            vel_ms = self._vel_ms if (
                self._vel_ms is not None and self._vel_ms_t is not None
                and now - self._vel_ms_t <= ODOM_FRESH_S) else None
            vel_rads = self._vel_rads if (
                self._vel_rads is not None
                and self._vel_rads_t is not None
                and now - self._vel_rads_t <= ODOM_FRESH_S) else None
            battery = self.battery_pct if (
                self.battery_pct is not None and
                now - self.battery_t <= BATTERY_FRESH_S) else None
            if battery is None and fresh and isinstance(
                    raw.get("battery_pct"), (int, float)) and \
                    math.isfinite(raw["battery_pct"]):
                battery = float(raw["battery_pct"])
            return {
                "available": available, "demo": False,
                "state": str(raw.get("state") or
                             ("UNKNOWN" if available else "UNAVAILABLE")),
                "mode": ("AUTO" if _as_bool(raw.get("auto")) else "MANUAL")
                        if "auto" in raw else str(raw.get("mode") or ""),
                "source": raw.get("source"),
                # rc_ok tylko ze świeżego statusu mostu; brak pola = False.
                "rc_ok": bool(fresh and _as_bool(raw.get("rc_ok", False))),
                # Codex 10: łącza osobno; brak/nieświeży status = False.
                "esp_link_ok": bool(fresh and raw.get("esp_link_ok") is True),
                "operator_link_ok": bool(
                    fresh and raw.get("operator_link_ok") is True),
                "link_ok": bool(fresh and raw.get("link_ok") is True),
                "link_reason": raw.get("link_reason") if fresh else None,
                "operator_heartbeat_age_s": (
                    raw.get("operator_heartbeat_age_s") if fresh else None),
                "armed": bool(fresh and _as_bool(raw.get("armed", False))),
                "stop_reason": reason,
                "stop_id": self.stop_id,
                "stop_latch": self.stop_latch,
                "telemetry_valid": bool(valid),
                "boards": {side: board(side) for side in ("front", "rear")},
                "drive": drive, "drive_alerts": drive_alerts,
                "rearm_blocked": (raw["rearm_blocked"] if valid and
                                  type(raw.get("rearm_blocked")) is bool else None),
                "stop_confirmed": bool(self.stop_latch and self.stop_confirmed),
                "stop_command_confirmed": bool(
                    self.stop_latch and self.stop_command_confirmed),
                "stop_physically_confirmed": bool(
                    self.stop_latch and self.stop_confirmed),
                "battery_pct": (round(battery, 1)
                                if battery is not None else None),
                # 4 RPM z mostu tylko ze świeżego statusu; zła/brak
                # wartości = None per koło, nigdy zero (Codex 12).
                "wheel_rpm": {
                    w: (float(rpm[w]) if type(rpm.get(w)) in (int, float)
                        and -32768 <= rpm[w] <= 32767 else None)
                    for w in ("fl", "fr", "rl", "rr")
                },
                # Brak czujnika prądu: jawnie niedostępny (Codex 12).
                "current_a": None, "current_available": False,
                "current_source": "unavailable_no_sensor",
                # Świeża odometria z nieznaną osią = prędkość nieznana
                # (None), nie zero ani stara wartość z mostu (Codex 01/20,
                # PR #28); obie osie jawnie w statusie.
                "speed_ms": (round(vel_ms, 2) if vel_ms is not None
                             else None if odom
                             else raw.get("speed_ms")),
                "yaw_rate_rads": (round(vel_rads, 3)
                                  if vel_rads is not None else None),
                # Pozycja tylko w frame mapy (TF) albo jawnie nieznana;
                # surowy /odom (frame odom) nigdy na mapie (frame map).
                **(lambda p: {
                    "x": round(p["x"], 2) if p else None,
                    "y": round(p["y"], 2) if p else None,
                    "yaw": round(p["yaw"], 3) if p else None,
                    "position_known": bool(p),
                    "position_frame": (p or {}).get("position_frame"),
                })(self._map_position_locked()),
                "status_age_s": (round(now - self.last_t, 1)
                                 if self.last is not None else None),
                "odom_age_s": (round(now - self.odom_t, 1)
                               if self.odom is not None else None),
                "telemetry_age_s": raw.get("telemetry_age_s"),
                "mission": self._mission_locked(),
                "events": list(self.events[-30:]),
                "map": ({**self.map_grid,
                         "age_s": round(now - self.map_t, 1)}
                        if self.map_grid else None),
                "trajectory": self._trajectory_locked(),
                "diagnostics": (raw.get("diagnostics")
                                if isinstance(raw.get("diagnostics"), dict)
                                else {}) | self.diagnostics
                | ({"detection": {**self.detection,
                                  "age_s": round(now - self.detection_t, 1)}}
                   if self.detection is not None else {}),
                "diagnostics_age_s": (round(now - self.diag_t, 1)
                                      if self.diag_t else None),
                "freshness": {
                    "status_age_s": (round(now - self.last_t, 1)
                                     if self.last is not None else None),
                    "odom_age_s": (round(now - self.odom_t, 1)
                                   if self.odom is not None else None),
                    "battery_age_s": (round(now - self.battery_t, 1)
                                      if self.battery_pct is not None
                                      else None),
                    "mission_age_s": (round(now - self.mission_t, 1)
                                      if self.mission_raw is not None
                                      else None),
                    "map_age_s": (round(now - self.map_t, 1)
                                  if self.map_grid else None)},
            }

    # -- publikacje -------------------------------------------------------
    def _publish(self, name, msg):
        pub = self.pubs.get(name)
        if pub is None:
            return False
        pub.publish(msg)
        return True

    def _publish_json(self, name, payload):
        return self._publish(name, String(data=json.dumps(payload)))

    def note_operator_activity(self):
        """Heartbeat panelu z rzeczywistego żądania przeglądarki operatora.

        Wołane wyłącznie z obsługi GET /api/status dla roli operator/admin
        (server.py) — nigdy z pętli tła, więc utrata WAN zatrzymuje
        heartbeat. Zwraca False bez ROS/publishera (nie udaje aktywności).
        """
        if self.node is None:
            return False
        with self.lock:
            self._heartbeat_seq += 1
            seq = self._heartbeat_seq
        return self._publish_json("heartbeat", {
            "source": "operator_panel",
            "session_id": self._heartbeat_session, "seq": seq,
            "ts": time.time()})

    def teleop(self, throttle, steer):
        """Twist na /cmd_vel_teleop; przy zatrzasku STOP tylko zero."""
        if not (math.isfinite(throttle) and math.isfinite(steer)):
            raise ValueError("teleop: throttle/steer muszą być skończone")
        throttle = max(-1.0, min(1.0, float(throttle)))
        steer = max(-1.0, min(1.0, float(steer)))
        with self.lock:
            latched = self.stop_latch
        if latched and (throttle or steer):
            raise PermissionError("STOP aktywny (zatrzask operatora)")
        if self.node is None:
            raise RuntimeError("ROS 2 niedostępne — teleop nieopublikowany")
        msg = Twist()
        msg.linear.x = throttle * 2.0   # m/s; most przycina do max_speed
        msg.angular.z = steer           # rad/s
        if not self._publish("teleop", msg):
            raise RuntimeError("brak publishera /cmd_vel_teleop")
        return {"published": True}

    def mission(self, action, waypoints=None):
        """Komenda misji JSON na /ugv/mission_cmd (nie 501, nie udawanie).

        Zwraca potwierdzenie PUBLIKACJI; docelowy stan misji potwierdza
        dopiero /ugv/mission_status z węzła misji."""
        if action not in MISSION_ACTIONS:
            raise ValueError(f"niedozwolona akcja misji: {action!r}")
        route = validate_waypoints(waypoints) if waypoints is not None else None
        if action == "waypoints" and route is None:
            raise ValueError("akcja waypoints wymaga listy waypointów")
        with self.lock:
            if self.stop_latch and action in ("start", "resume"):
                raise PermissionError("STOP aktywny — reset STOP przed startem misji")
            if action in ("start", "resume"):
                # Bramka rezerwy energii (M3/Q3): ręczny start/resume tak
                # samo jak planowy — niska/nieznana energia = odmowa.
                import os as _os
                reserve = float(_os.environ.get("UGV_ENERGY_RESERVE_PCT", "30"))
                batt = self.battery_pct if (
                    self.battery_pct is not None
                    and self.clock() - self.battery_t <= BATTERY_FRESH_S) else None
                if batt is None and self._status_fresh_locked():
                    raw_b = (self.last or {}).get("battery_pct")
                    if isinstance(raw_b, (int, float)) and math.isfinite(raw_b):
                        batt = float(raw_b)
                if batt is None or batt < reserve:
                    raise PermissionError(
                        "energia poniżej rezerwy lub nieznana — start/resume zablokowany")
            if action in ("start", "resume", "waypoints") and \
                    not self._status_fresh_locked():
                raise PermissionError(
                    "brak świeżego /ugv/status — planowanie ruchu zablokowane")
            if route is None and action == "start" and self.route:
                route = [list(wp) for wp in self.route]
        if self.node is None:
            raise RuntimeError("ROS 2 niedostępne — komenda misji nieopublikowana")
        payload = {"action": action, "source": "operator_panel",
                   "ts": time.time()}
        if route is not None:
            payload["waypoints"] = route
        if not self._publish_json("mission", payload):
            raise RuntimeError("brak publishera /ugv/mission_cmd")
        if route is not None:
            with self.lock:
                self.route = route
        with self.lock:
            known = self._mission_locked()
        return {"published": True, "action": action,
                "awaiting_confirmation": True, "mission": known}

    def stop(self):
        """Jawny STOP: zatrzask lokalny + zero teleop + /ugv/stop_cmd +
        pauza misji. Zwraca {published, confirmed, stop_latch}."""
        return self._issue_stop(repeat=False)

    def _issue_stop(self, repeat):
        with self.lock:
            self.stop_latch = True
            if not repeat or self.stop_id is None:
                self.stop_id = uuid.uuid4().hex
            request_id = self.stop_id
            self.stop_confirmed = False
            self.stop_command_confirmed = False
            self.stop_requested_t = self.clock()
            self._stop_wall_time = self.wall_clock()
            self._stop_request_seq = self._status_seq
            self._stop_request_odom_seq = self._odom_seq
        published = []
        zero = Twist()  # linear/angular = 0
        for name, msg in (
                ("teleop", zero),
                ("stop", String(data=json.dumps(
                    {"stop": True, "source": "operator_panel",
                     "ts": time.time()}))),
                ("mission", String(data=json.dumps(
                    {"action": "pause", "reason": "operator_stop",
                     "source": "operator_panel", "ts": time.time()})))):
            try:
                published.append(self._publish(name, msg))
            except Exception:
                published.append(False)
        with self.lock:
            # Status sprzed żądania nie potwierdza; świeży po żądaniu tak,
            # jeśli już wtedy pokazywał zatrzymanie (callback mógł zdążyć).
            self.stop_command_confirmed = \
                self._command_confirmed_locked()
            self.stop_confirmed = self._confirms_stop_locked()
            own = self.stop_id == request_id
            return {"published": bool(published) and all(published),
                    "stop_id": request_id,
                    "confirmed": own and self.stop_confirmed,
                    "command_confirmed": own and self.stop_command_confirmed,
                    "physically_confirmed": own and self.stop_confirmed,
                    "stop_latch": True}

    def reset_stop(self):
        """Reset zatrzasku tylko po potwierdzeniu neutralnego stanu.

        Zwraca {ok, stop_latch, error?}; przy braku potwierdzenia zatrzask
        zostaje, a {"stop": false} NIE jest publikowane."""
        with self.lock:
            if not self.stop_latch:
                return {"ok": True, "stop_latch": False, "published": False}
            request_id = self.stop_id
            if not self._is_neutral_locked():
                return {"ok": False, "stop_id": request_id,
                        "stop_latch": True, "published": False,
                        "error": "brak potwierdzenia neutralnego stanu "
                                 "(świeży /ugv/status: source=stop/ESTOP/"
                                 "stop_reason, prędkość ~0, misja nie-running)"}
        try:
            published = self._publish_json(
                "stop", {"stop": False, "source": "operator_panel",
                         "ts": time.time()})
        except Exception:
            published = False
        if not published:
            return {"ok": False, "stop_id": request_id,
                    "stop_latch": True, "published": False,
                    "error": "nie udało się opublikować resetu STOP "
                             "(/ugv/stop_cmd) — zatrzask zostaje"}
        with self.lock:
            if self.stop_id == request_id:
                self.stop_latch = False
                self.stop_id = None
                self.stop_confirmed = False
                self.stop_command_confirmed = False
                return {"ok": True, "stop_id": request_id,
                        "stop_latch": False, "published": True}
        # Nowszy STOP w trakcie resetu ma pierwszeństwo. Ponów STOP,
        # bo transport mógł wysłać starszy reset po nowszym STOP.
        self._issue_stop(repeat=True)
        return {"ok": False, "stop_id": request_id, "stop_latch": True,
                "published": True, "error": "reset przerwany przez nowszy STOP"}
