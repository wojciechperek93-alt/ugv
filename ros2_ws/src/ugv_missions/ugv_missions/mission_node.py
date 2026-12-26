"""Węzeł misji patrolowej: waypointy -> Nav2 NavigateToPose (ActionClient).

Komendy operatora: /ugv/mission_cmd (std_msgs/String JSON
{"action":"start|pause|resume|stop|cancel|waypoints|obstacle|
obstacle_cleared|protective_cleared","waypoints":[[x,y,yaw],...]};
plain-text też działa). protective_cleared = operator potwierdził,
że strefa ochronna jest czysta po detekcji osoby/zwierzęcia.
Łączność: /ugv/link_status JSON {esp_ok, operator_ok} (Codex 10:
ESP/USB i panel/WAN osobno; legacy ok/lost też parsowane, legacy "ok"
nie dowodzi operatora). Przeszkoda też z /ugv/events
(JSON {"type": "obstacle"} — np. przyszły radar mmWave), a detekcja
osoby/zwierzęcia ({"type": "osoba"|"zwierze"} z węzła detekcji)
pauzuje misję tak samo jak przeszkoda (Codex 04). Pokrycie detekcji:
status /ugv/detection_status — bez załadowanego modelu (pusty
model_path), świeżej klatki albo świeżego statusu bramka AUTO jest
zamknięta; w REAL niewyłączalne poza symulacją.
Status: /ugv/mission_status (JSON), zdarzenia: /ugv/events (JSON
{"type": kind, "msg": ...}: mission_started/mission_done/link_lost/
obstacle/fault/mission_stop).

Bezpieczeństwo (logika w mission_logic, testowana na hoście):
- przeszkoda/detekcja osoba-zwierzę/utrata łączności => cancel celu
  Nav2 + STOP (zerowy Twist
  na stop_topic) i PAUSED; brak samoczynnego wznowienia — resume tylko
  komendą operatora i tylko gdy łączność wróciła / przeszkoda zniknęła;
- ABORTED/REJECTED Nav2 => FAULT + STOP, bez automatycznych ponowień;
- callbacki nieaktualnych celów (generacja celu) są ignorowane;
- gdy serwer akcji Nav2 jeszcze nie działa po komendzie start, wysyłka
  celu czeka do nav_server_wait_s (aktywacja lifecycle Nav2 może się
  opóźnić), potem FAULT — pojazd nie rusza bez Nav2.
Wymaga RC+operatora na etapie fizycznym (bramka ESP32 niezależna).
"""
import json
import math
import time

import rclpy
from action_msgs.msg import GoalStatus
from geometry_msgs.msg import PoseStamped, Twist
from nav2_msgs.action import NavigateToPose
from rclpy.action import ActionClient
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import BatteryState, LaserScan
from std_msgs.msg import String
from tf2_ros import Buffer, TransformListener

from .mission_logic import (LinkWatchdog, Mission, NavResult, State,
                            goal_response_action, parse_link_status,
                            protective_event_kind, yaw_to_quaternion)
from .safety_gates import (Geofence, SafetyGates,
                           effective_require_detection_coverage,
                           effective_require_gates)

_GOAL_STATUS = {
    GoalStatus.STATUS_SUCCEEDED: NavResult.SUCCEEDED,
    GoalStatus.STATUS_CANCELED: NavResult.CANCELED,
    GoalStatus.STATUS_ABORTED: NavResult.ABORTED,
}


class MissionNode(Node):
    def __init__(self):
        super().__init__("ugv_mission")
        self.declare_parameter("waypoints", [0.0, 0.0, 0.0])  # płaska x,y,yaw
        self.declare_parameter("nav_action_name", "/navigate_to_pose")
        self.declare_parameter("frame_id", "map")
        self.declare_parameter("stop_topic", "/cmd_vel")
        # ile czekać na serwer akcji Nav2 po starcie misji, zanim FAULT
        self.declare_parameter("nav_server_wait_s", 60.0)
        # D4: timeout pojedynczego celu; 0 = wyłączony. Wartość
        # terenowa do ustalenia przed odbiorem — 0 NIE jest walidacją
        # i misja produkcyjna nie jest wtedy gotowa do odbioru.
        self.declare_parameter("goal_timeout_s", 0.0)
        # D4: okno braku postępu (distance_remaining); 0 = wyłączone.
        self.declare_parameter("progress_window_s", 0.0)
        self.declare_parameter("progress_min_m", 0.05)
        # Codex 10/D2: AUTO wymaga świeżego heartbeat panelu; timeout
        # mierzy most (operator_heartbeat_timeout_s), tu polityka pauzy.
        self.declare_parameter("require_operator_link", True)
        # Bramki M3/Q3: w REAL niewyłączalne (require_gates=false jest
        # ignorowane poza symulacją use_sim_time=true), AUTO fail-closed.
        self.declare_parameter("require_gates", True)
        # Pokrycie detekcji osoba/zwierzę (04): w REAL wymuszane True
        # niezależnie od parametru; false honorowane tylko w symulacji
        # (use_sim_time=true), mock-detektor też tylko w symulacji.
        self.declare_parameter("require_detection_coverage", False)
        self.declare_parameter("scan_frame_id", "")  # pusty = dowolny niepusty
        self.declare_parameter("geofence_polygon", [0.0])  # płaska x,y,x,y...
        self.declare_parameter("geofence_margin_m", 0.5)
        self.declare_parameter("vehicle_radius_m", 0.45)
        self.declare_parameter("energy_reserve_pct", 30.0)
        self.declare_parameter("scan_topic", "/scan")
        try:
            self.declare_parameter("use_sim_time", False)
        except Exception:
            pass  # rclpy deklaruje use_sim_time automatycznie
        flat = [float(v) for v in self.get_parameter("waypoints").value]
        if len(flat) % 3:
            self.get_logger().error(
                f"waypoints: długość {len(flat)} nie jest wielokrotnością 3")
            flat = flat[:len(flat) - len(flat) % 3]
        wps = [tuple(flat[i:i + 3]) for i in range(0, len(flat), 3)]
        poly_flat = [float(v) for v in
                     self.get_parameter("geofence_polygon").value]
        polygon = [(poly_flat[i], poly_flat[i + 1])
                   for i in range(0, len(poly_flat) - 1, 2)] \
            if len(poly_flat) >= 6 else None
        try:
            use_sim_time = bool(self.get_parameter("use_sim_time").value)
        except Exception:
            use_sim_time = False
        self._require_gates = effective_require_gates(
            self.get_parameter("require_gates").value, use_sim_time)
        if self._require_gates and not bool(
                self.get_parameter("require_gates").value):
            self.get_logger().warn(
                "require_gates=false zignorowane w REAL "
                "(bramki AUTO niewylaczalne poza symulacja)")
        self._require_detection = effective_require_detection_coverage(
            self.get_parameter("require_detection_coverage").value,
            use_sim_time)
        if self._require_detection and not bool(
                self.get_parameter("require_detection_coverage").value):
            self.get_logger().warn(
                "require_detection_coverage=false zignorowane w REAL "
                "(brak modelu/pokrycia detekcji = brak zgody na AUTO)")
        self.gates = SafetyGates(
            Geofence(polygon,
                     margin_m=float(self.get_parameter("geofence_margin_m").value),
                     vehicle_radius_m=float(
                         self.get_parameter("vehicle_radius_m").value)),
            reserve_pct=float(self.get_parameter("energy_reserve_pct").value),
            expected_scan_frame=str(
                self.get_parameter("scan_frame_id").value) or None,
            require_detection=self._require_detection,
            allow_mock_detection=use_sim_time)
        try:
            self.mission = Mission(
                wps, gates=self.gates,
                require_gates=self._require_gates,
                require_operator_link=bool(
                    self.get_parameter("require_operator_link").value))
        except ValueError as exc:
            self.get_logger().error(f"waypoints: {exc}")
            self.mission = Mission(
                [], gates=self.gates,
                require_gates=self.mission_require_gates(),
                require_operator_link=bool(
                    self.get_parameter("require_operator_link").value))
        self._nav = ActionClient(
            self, NavigateToPose,
            str(self.get_parameter("nav_action_name").value))
        self._goal_handle = None
        self._goal_seq = 0          # generacja celu: stare callbacki ignorowane
        self._pending_goal = None   # (seq, index, waypoint) czeka na serwer
        self._pending_since = None
        self._goal_sent_at = None
        self.create_subscription(String, "/ugv/mission_cmd", self.on_cmd, 10)
        self.create_subscription(String, "/ugv/link_status", self.on_link, 10)
        # Rzeczywisty watchdog: świeżość /ugv/status z mostu (nie ręczne
        # publikowanie link_status); most też publikuje /ugv/link_status.
        self.create_subscription(String, "/ugv/status", self.on_status, 10)
        self._watchdog = LinkWatchdog(timeout_s=2.0,
                                      start_t=time.monotonic())
        self._cancel_pending = False
        self._cancel_confirmed = None
        self.create_subscription(String, "/ugv/events", self.on_event, 10)
        # Pokrycie detekcji (04): status węzła detekcji zasila bramkę;
        # brak wiadomości = status nieaktualny = bramka zamknięta.
        self.create_subscription(String, "/ugv/detection_status",
                                 self.on_detection_status, 10)
        # Sensor QoS (best-effort, volatile): sterowniki LiDAR zwykle
        # publikują best-effort, a subskrypcja reliable (depth=10)
        # nie połączyłaby się z takim publisherem i bramka skanu
        # nigdy by się nie otworzyła. Best-effort subskrybent przyjmuje
        # też publishera reliable; zgubiona ramka = starszy skan,
        # który bramka świeżości i tak odrzuci (fail-closed).
        self.create_subscription(
            LaserScan, str(self.get_parameter("scan_topic").value),
            self._on_scan, qos_profile_sensor_data)
        self.create_subscription(BatteryState, "/battery_state",
                                 self._on_battery, 10)
        self._tf_buffer = Buffer()
        self._tf_listener = TransformListener(self._tf_buffer, self)
        self.pub_status = self.create_publisher(String, "/ugv/mission_status", 10)
        self.pub_events = self.create_publisher(String, "/ugv/events", 10)
        self.pub_stop = self.create_publisher(
            Twist, str(self.get_parameter("stop_topic").value), 10)
        self.pub_stop_cmd = self.create_publisher(String, "/ugv/stop_cmd", 10)
        # Stan bramek dla niezależnej bramki wyjściowej AUTO w moście:
        # most odcina każde źródło /cmd_vel przy ok=false/braku stanu.
        self.pub_safety_gate = self.create_publisher(
            String, "/ugv/safety_gate", 10)
        self.create_timer(1.0, self._tick)
        if float(self.get_parameter("goal_timeout_s").value) <= 0 or \
                float(self.get_parameter("progress_window_s").value) <= 0:
            self.get_logger().warn(
                "D4: goal_timeout_s/progress_window_s wyłączone (0) — "
                "wartości terenowe TBD przed odbiorem, misja "
                "produkcyjna niegotowa do odbioru")
        self.get_logger().info(f"Misja: {len(wps)} waypointów, stan idle")
        self._publish_safety_gate()  # start: bramka zamknięta do pomiarów
        self.publish_status()

    def mission_require_gates(self):
        return self._require_gates

    def _stamp_monotonic(self, stamp):
        """Stempel pomiaru (zegar ROS) -> monotonic wg jego wieku.

        None dla stempla zerowego/brakującego: pomiar bez czasu nie
        odświeża bramki (fail-closed)."""
        try:
            stamp_ns = int(stamp.sec) * 1_000_000_000 + int(stamp.nanosec)
        except (AttributeError, TypeError, ValueError):
            return None
        if stamp_ns <= 0:
            return None
        age_s = (self.get_clock().now().nanoseconds - stamp_ns) / 1e9
        return time.monotonic() - age_s

    def _publish_safety_gate(self):
        pub = getattr(self, "pub_safety_gate", None)
        if pub is None:
            return
        now = time.monotonic()
        try:
            ok, reason = self.gates.check(now)
            # Codex 05: zgoda kierunkowa strefy STOP (geometria skanu),
            # egzekwowana w moście także na teleopie. Błąd oceny =
            # wszystkie kierunki zamknięte (fail-closed).
            clear = self.gates.clearance(now)
        except Exception:
            ok, reason = False, "blad_oceny_bramki"
            clear = {"forward": False, "reverse": False, "rotate": False}
        # Zatrzask detekcji/przeszkody (Codex 04) zamyka też bramkę
        # wyjściową mostu, nie tylko misję (inny tor /cmd_vel nie
        # przejedzie); zgoda kierunkowa Codex 05 publikowana obok.
        mission = getattr(self, "mission", None)
        if ok and mission is not None and mission.protective_present:
            ok = False
            reason = f"detekcja_{mission.protective_kind or 'osoba'}"
        elif ok and mission is not None and mission.obstacle_present:
            ok, reason = False, "przeszkoda_w_strefie"
        pub.publish(String(data=json.dumps({
            "ok": bool(ok), "reason": reason, "source": "mission_gates",
            "clear_forward": bool(clear["forward"]),
            "clear_reverse": bool(clear["reverse"]),
            "clear_rotate": bool(clear["rotate"]),
            "stamp": self.get_clock().now().nanoseconds / 1e9})))

    def _scan_offset(self, frame_id):
        """(x, y, yaw) ramki skanu w base_footprint z TF albo None
        (brak TF = geometria nieznana = stop ruchu, Codex 05)."""
        if not frame_id:
            return None
        if frame_id == "base_footprint":
            return (0.0, 0.0, 0.0)
        try:
            tf = self._tf_buffer.lookup_transform(
                "base_footprint", frame_id, rclpy.time.Time())
            t = tf.transform.translation; q = tf.transform.rotation
            yaw = math.atan2(2.0 * (q.w * q.z + q.x * q.y),
                             1.0 - 2.0 * (q.y * q.y + q.z * q.z))
            return (float(t.x), float(t.y), float(yaw))
        except Exception:
            return None

    def _on_scan(self, msg):
        # Pełny LaserScan + stempel pomiaru; walidacja w SafetyGates
        # (ranges/kąty/zakres/frame), sam odbiór wiadomości nie wystarcza.
        now = time.monotonic()
        self.gates.update_scan({
            "ranges": list(msg.ranges),
            "angle_min": msg.angle_min, "angle_max": msg.angle_max,
            "angle_increment": msg.angle_increment,
            "range_min": msg.range_min, "range_max": msg.range_max,
            "frame_id": msg.header.frame_id,
        }, now, stamp=self._stamp_monotonic(msg.header.stamp),
            scan_offset=self._scan_offset(msg.header.frame_id))
        self._publish_safety_gate()

    def _on_battery(self, msg):
        # BatteryState.percentage to ułamek 0..1; >1/NaN odrzuca bramka,
        # nie przeliczamy procentów 0..100 na ułamek.
        now = time.monotonic()
        self.gates.update_energy(
            msg.percentage, now,
            stamp=self._stamp_monotonic(msg.header.stamp))
        self._publish_safety_gate()

    def _update_localization(self):
        try:
            tf = self._tf_buffer.lookup_transform(
                str(self.get_parameter("frame_id").value),
                "base_footprint", rclpy.time.Time())
            t = tf.transform.translation
            # Stempel TF, nie czas lookupu: stary TF nie odświeża bramki.
            self.gates.update_tf(
                t.x, t.y, self._stamp_monotonic(tf.header.stamp),
                time.monotonic())
        except Exception:
            pass  # brak TF = lokalizacja nieaktualna = bramka zamknięta

    # --- wejścia ---------------------------------------------------------
    def on_cmd(self, msg):
        raw = msg.data.strip()
        cmd, waypoints = raw.lower(), None
        if raw.startswith("{"):
            try:
                data = json.loads(raw)
                cmd = str(data.get("action", "")).lower()
                waypoints = data.get("waypoints")
            except (ValueError, TypeError, AttributeError):
                self.get_logger().warn(f"Zła komenda misji JSON: {raw!r}")
                return
        m = self.mission
        if cmd in ("waypoints", "route") or (cmd == "start" and waypoints):
            try:
                m.set_waypoints(waypoints or [])
            except Exception as exc:
                self.get_logger().warn(f"waypoints odrzucone: {exc}")
                return
            if cmd != "start":
                self.publish_status(); return
        if cmd == "start":
            if m.start(operator=True):
                self._clear_mission_stop()
        elif cmd == "pause":
            m.pause()
        elif cmd == "resume":
            if m.resume(operator=True):
                self._clear_mission_stop()
        elif cmd in ("stop", "cancel"):
            m.stop()
        elif cmd == "obstacle":
            m.obstacle()
        elif cmd == "obstacle_cleared":
            m.obstacle_cleared()
        elif cmd == "protective_cleared":
            # Tylko operator zdejmuje zatrzask detekcji (04); samo
            # potwierdzenie nie wznawia misji.
            m.protective_cleared()
        else:
            self.get_logger().warn(f"Nieznana komenda misji: {cmd!r}")
            return
        self._execute_actions()
        self._publish_safety_gate()
        self.publish_status()

    def on_status(self, msg):
        try:
            data = json.loads(msg.data)
        except (ValueError, TypeError):
            return
        if not isinstance(data, dict):
            return
        # D3: zmiana sesji mostu wykrywana niezależnie od telemetrii
        # (restart szybszy niż watchdog też pauzuje misję).
        before = self.mission.state
        self.mission.bridge_session(data.get("bridge_boot_id"))
        if self.mission.state is not before:
            self.get_logger().warn(
                "Restart mostu wykryty: misja wstrzymana, cel anulowany")
            self._execute_actions()
            self.publish_status()
        if data.get("telemetry_valid") is True:
            self._watchdog.feed(time.monotonic())
            # D1: tryb CH4 z telemetrii; przejęcie manualne pauzuje
            # misję i anuluje cel, powrót AUTO nie wznawia.
            before = self.mission.state
            self.mission.set_auto_mode(data.get("auto") is True)
            if self.mission.state is not before:
                self.get_logger().warn(
                    "Przejęcie manualne (CH4): misja wstrzymana, "
                    "cel anulowany")
                self._execute_actions()
                self.publish_status()

    def on_link(self, msg):
        parsed = parse_link_status(msg.data)
        if parsed is None:
            self.get_logger().warn(
                f"/ugv/link_status: odrzucona ramka {msg.data!r}",
                throttle_duration_sec=5.0)
            return
        esp_ok, operator_ok = parsed
        # Każda strona osobno; utrata dowolnej pauzuje AUTO (cancel+STOP),
        # powrót nie wznawia samoczynnie.
        if esp_ok:
            self.mission.link_restored()
        else:
            self.mission.link_lost()
        if operator_ok:
            self.mission.operator_link_restored()
        else:
            self.mission.operator_link_lost()
        self._execute_actions()
        self.publish_status()

    def on_event(self, msg):
        # Przeszkoda z zewnątrz (np. radar) ORAZ detekcja osoby/
        # zwierzęcia (04) pauzują misję; własne zdarzenia misji i
        # pojazd nie sterują misją. Detekcja nie niesie odległości,
        # więc każda jest traktowana jak w strefie ochronnej.
        try:
            ev = json.loads(msg.data)
        except (ValueError, TypeError):
            return
        if not isinstance(ev, dict) or ev.get("source") == "mission":
            return
        if ev.get("type") == "obstacle":
            self.mission.obstacle()
        else:
            kind = protective_event_kind(ev)
            if kind is None:
                return
            self.get_logger().warn(
                f"Detekcja {kind}: pauza misji (strefa ochronna)")
            self.mission.protective_detection(kind)
        self._execute_actions()
        self._publish_safety_gate()
        self.publish_status()

    def on_detection_status(self, msg):
        # Pokrycie detekcji (04): ready+świeża klatka otwiera bramkę,
        # unavailable/mock/brak klatki zamyka; utrata w trakcie jazdy
        # zatrzymuje misję od razu, nie dopiero w ticku.
        try:
            data = json.loads(msg.data)
        except (ValueError, TypeError):
            data = None
        if isinstance(data, dict):
            self.gates.update_detection_coverage(
                data.get("detection"), time.monotonic(),
                last_frame_age_s=data.get("last_frame_age_s"),
                capture_age_s=data.get("capture_age_s"),
                inference_age_s=data.get("inference_age_s"),
                consecutive_errors=data.get("consecutive_errors"))
        else:
            self.gates.update_detection_coverage(
                None, time.monotonic(), last_frame_age_s=None)
        self._publish_safety_gate()
        if not self.mission.tick_gates():
            self.get_logger().warn(
                f"Bramka AUTO: {self.mission.blocked_reason}")
            self._execute_actions()
            self._publish_safety_gate()
            self.publish_status()

    # --- wykonanie akcji logiki ------------------------------------------
    def _execute_actions(self):
        for act in self.mission.drain_actions():
            kind = act["action"]
            if kind == "send_goal":
                self._queue_goal(act["index"], act["waypoint"])
            elif kind == "cancel_goal":
                self._cancel_goal(act.get("reason", ""))
            elif kind == "stop":
                self._publish_stop(act.get("reason", ""))
            elif kind == "event":
                self._publish_event(act["kind"], act.get("msg", ""))

    def _queue_goal(self, index, waypoint):
        self._goal_seq += 1
        self._pending_goal = (self._goal_seq, index, waypoint)
        self._pending_since = time.monotonic()
        self._update_localization()
        self._publish_safety_gate()
        if not self.mission.tick_gates():
            self.get_logger().warn(
                f"Bramka AUTO: {self.mission.blocked_reason}")
            self._execute_actions()
        self._try_send_pending()

    def _try_send_pending(self):
        if self._pending_goal is None:
            return
        if self.mission.state is not State.RUNNING:
            self._pending_goal = None  # pauza/stop przed wysyłką: nie wysyłaj
            return
        if not self._nav.server_is_ready():
            wait_s = float(self.get_parameter("nav_server_wait_s").value)
            if wait_s > 0 and time.monotonic() - self._pending_since > wait_s:
                self._pending_goal = None
                self.get_logger().error(
                    "Serwer akcji Nav2 niedostępny — misja FAULT")
                self.mission.nav_unavailable()
                self._execute_actions()
                self.publish_status()
            return
        seq, index, (x, y, yaw) = self._pending_goal
        self._pending_goal = None
        goal = NavigateToPose.Goal()
        goal.pose = PoseStamped()
        goal.pose.header.frame_id = str(self.get_parameter("frame_id").value)
        goal.pose.header.stamp = self.get_clock().now().to_msg()
        goal.pose.pose.position.x = float(x)
        goal.pose.pose.position.y = float(y)
        qx, qy, qz, qw = yaw_to_quaternion(float(yaw))
        goal.pose.pose.orientation.x = qx
        goal.pose.pose.orientation.y = qy
        goal.pose.pose.orientation.z = qz
        goal.pose.pose.orientation.w = qw
        self._goal_sent_at = time.monotonic()
        future = self._nav.send_goal_async(
            goal, feedback_callback=lambda fb, s=seq: self._on_feedback(s, fb))
        future.add_done_callback(
            lambda fut, s=seq, i=index: self._on_goal_response(s, i, fut))
        self.get_logger().info(f"Nav2: cel {index} -> ({x:.2f}, {y:.2f}, {yaw:.2f})")

    def _on_goal_response(self, seq, index, future):
        try:
            handle = future.result()
        except Exception as exc:
            if seq != self._goal_seq:
                return
            self.get_logger().error(f"Nav2 send_goal błąd: {exc}")
            self.mission.nav_result(NavResult.REJECTED, index=index,
                                    detail=str(exc))
            self._after_nav_result()
            return
        accepted = handle is not None and bool(handle.accepted)
        action = goal_response_action(
            seq, self._goal_seq, self.mission.state is State.RUNNING,
            accepted)
        if action == "cancel":
            # Late acceptance: pauza/STOP przed handle — stary cel MUSI
            # zostać anulowany, inaczej Nav2 dalej jedzie. Anulowania nie
            # zgłaszamy jako zakończonego bez potwierdzenia future.
            self.get_logger().warn(
                "Nav2: late acceptance nieaktualnego celu — cancel")
            self._request_cancel(handle, "late_acceptance")
            self.publish_status()
            return
        if action == "ignore":
            if seq == self._goal_seq:
                self.get_logger().warn("Nav2 odrzucił cel")
                self.mission.nav_result(NavResult.REJECTED, index=index,
                                        detail="cel odrzucony przez Nav2")
                self._after_nav_result()
            return
        self._goal_handle = handle
        handle.get_result_async().add_done_callback(
            lambda fut, s=seq, i=index: self._on_result(s, i, fut))

    def _on_feedback(self, seq, feedback_msg):
        if seq != self._goal_seq:
            return
        fb = getattr(feedback_msg, "feedback", None)
        dist = getattr(fb, "distance_remaining", None)
        self.mission.nav_feedback(
            dist, now=time.monotonic(),
            min_progress_m=float(
                self.get_parameter("progress_min_m").value))

    def _on_result(self, seq, index, future):
        if seq != self._goal_seq:
            return  # wynik anulowanego/starego celu — logika też go odrzuca
        self._goal_handle = None
        self._goal_sent_at = None
        try:
            wrapped = future.result()
            status = wrapped.status
        except Exception as exc:
            self.get_logger().error(f"Nav2 wynik błąd: {exc}")
            self.mission.nav_result(NavResult.UNKNOWN, index=index,
                                    detail=str(exc))
            self._after_nav_result()
            return
        result = _GOAL_STATUS.get(status, NavResult.UNKNOWN)
        self.get_logger().info(f"Nav2: wynik celu {index}: {result.value}")
        self.mission.nav_result(result, index=index)
        self._after_nav_result()

    def _after_nav_result(self):
        self._execute_actions()
        self.publish_status()

    def _request_cancel(self, handle, reason):
        self._cancel_pending = True
        self._cancel_confirmed = None
        try:
            fut = handle.cancel_goal_async()
        except Exception as exc:
            self._cancel_pending = False
            self._cancel_confirmed = False
            self.get_logger().warn(f"Nav2 cancel błąd: {exc}")
            return
        self.get_logger().info(f"Nav2: cancel celu ({reason}), czekam na "
                               "potwierdzenie")
        if fut is not None and hasattr(fut, "add_done_callback"):
            fut.add_done_callback(self._on_cancel_done)

    def _on_cancel_done(self, future):
        self._cancel_pending = False
        try:
            resp = future.result()
            self._cancel_confirmed = bool(
                getattr(resp, "goals_canceling", None))
        except Exception:
            self._cancel_confirmed = False
        self.get_logger().info(
            f"Nav2: cancel potwierdzony={self._cancel_confirmed}")
        self.publish_status()

    def _cancel_goal(self, reason):
        self._pending_goal = None
        self._goal_seq += 1  # unieważnij callbacki bieżącego celu
        handle, self._goal_handle = self._goal_handle, None
        self._goal_sent_at = None
        if handle is not None:
            self._request_cancel(handle, reason)

    def _publish_stop(self, reason):
        # Zatrzask STOP do mostu (/ugv/stop_cmd source=mission): bramka
        # mostu zatrzymuje bieżące komendy Nav2 także po anulowaniu celu
        # i utracie łączności, nie tylko jeden zerowy Twist. Reset tylko
        # jawną komendą operatora start/resume (własne źródło misji;
        # zatrzask panelu operatora pozostaje niezależny).
        self.pub_stop.publish(Twist())
        self.pub_stop_cmd.publish(String(data=json.dumps(
            {"stop": True, "source": "mission", "reason": reason})))
        self._publish_event("mission_stop", f"STOP misji: {reason}")

    def _clear_mission_stop(self):
        self.pub_stop_cmd.publish(String(data=json.dumps(
            {"stop": False, "source": "mission"})))

    def _publish_event(self, kind, msg):
        self.pub_events.publish(String(data=json.dumps(
            {"type": kind, "msg": msg, "source": "mission"},
            ensure_ascii=False)))

    # --- cykliczne ---------------------------------------------------------
    def _tick(self):
        change = self._watchdog.check(time.monotonic())
        if change == "lost":
            self.get_logger().warn("Watchdog: brak świeżego /ugv/status")
            self.mission.link_lost()
            self._execute_actions()
        elif change == "ok":
            self.mission.link_restored()  # bez auto-resume
        self._update_localization()
        self._publish_safety_gate()
        if not self.mission.tick_gates():
            self.get_logger().warn(
                f"Bramka AUTO: {self.mission.blocked_reason}")
            self._execute_actions()
        self._try_send_pending()
        # D4: timeout celu i brak postępu jako osobne kryteria FAULT
        # (logika czysta, wartości jawne z parametrów; 0 = wyłączone).
        if not self.mission.tick_deadlines(
                time.monotonic(),
                goal_timeout_s=float(
                    self.get_parameter("goal_timeout_s").value),
                progress_window_s=float(
                    self.get_parameter("progress_window_s").value)):
            self.get_logger().error(
                "D4: timeout/brak postępu celu Nav2 — FAULT")
            self._execute_actions()
        self.publish_status()

    def publish_status(self):
        m = self.mission
        self.pub_status.publish(String(data=json.dumps({
            "state": m.state.value, "waypoint_index": m.index,
            "waypoints_total": len(m.waypoints),
            "current": m.current, "blocked_reason": m.blocked_reason,
            "link_ok": m.link_ok, "obstacle_present": m.obstacle_present,
            "protective_present": m.protective_present,
            "protective_kind": m.protective_kind,
            "detection_coverage": self.gates.detection_status,
            "detection_required": self.gates.require_detection,
            "esp_link_ok": m.esp_link_ok,
            "operator_link_ok": m.operator_link_ok,
            "goal_active": self._goal_handle is not None
                           or self._pending_goal is not None,
            "cancel_pending": self._cancel_pending,
            "cancel_confirmed": self._cancel_confirmed,
            "nav_server_ready": self._nav.server_is_ready(),
            "distance_remaining": m.last_feedback,
            "auto_mode": m.auto_mode,
            "bridge_boot_id": m.bridge_boot_id,
            "goal_timeout_s": float(
                self.get_parameter("goal_timeout_s").value),
            "progress_window_s": float(
                self.get_parameter("progress_window_s").value),
            "log_tail": m.log[-5:]}, ensure_ascii=False)))


def main():
    rclpy.init()
    node = MissionNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
