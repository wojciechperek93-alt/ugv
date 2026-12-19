"""Adapter zdarzeń ROS /ugv/events -> Monitor (M5).

Czyste mapowanie map_ros_event() jest testowane na hoście bez ROS.
RosEventAdapter subskrybuje /ugv/events (std_msgs/String, JSON):
- z istniejącym węzłem panelu: RosEventAdapter(monitor, node=adapter.node)
  (zalecane w trybie real — jeden proces rclpy, jeden spin);
- samodzielnie: RosEventAdapter(monitor) tworzy własny węzeł i wątek
  spin; bez rclpy/ROS raportuje available=False i nic nie udaje.
Nieznane/malformed zdarzenia są ignorowane (liczone w statusie),
nie zamieniane w fałszywe alarmy.
"""
import json, threading, time

# type z /ugv/events (percepcja PL + misja EN) -> kind Monitora
EVENT_KINDS = {
    "osoba": "person_detected", "person": "person_detected",
    "person_detected": "person_detected",
    "pojazd": "vehicle_detected", "vehicle": "vehicle_detected",
    "vehicle_detected": "vehicle_detected",
    "zwierze": "animal_detected", "animal": "animal_detected",
    "animal_detected": "animal_detected",
    "obstacle": "obstacle", "przeszkoda": "obstacle",
    "link_lost": "link_lost",
    "fault": "fault", "estop": "estop",
    "mission_done": "mission_done", "mission_completed": "mission_done",
    "mission_started": "mission_started",
    "mission_stop": "mission_stop",
    "low_battery": "low_battery", "critical_battery": "critical_battery",
    "system": "system",
}
_LABELS = {
    "person_detected": "Wykryto osobę",
    "vehicle_detected": "Wykryto pojazd",
    "animal_detected": "Wykryto zwierzę",
    "obstacle": "Przeszkoda",
    "link_lost": "Utrata łączności",
    "fault": "FAULT",
    "estop": "E-stop",
    "mission_done": "Patrol zakończony",
    "mission_started": "Patrol rozpoczęty",
    "mission_stop": "STOP misji",
}


def map_ros_event(payload):
    """Payload /ugv/events (dict albo JSON str) -> (kind, msg) albo None."""
    if isinstance(payload, (str, bytes)):
        try:
            payload = json.loads(payload)
        except (ValueError, TypeError):
            return None
    if not isinstance(payload, dict):
        return None
    raw_type = payload.get("type") or payload.get("kind")
    kind = EVENT_KINDS.get(str(raw_type or "").strip().lower())
    if kind is None:
        return None
    msg = str(payload.get("msg") or payload.get("message") or "").strip()
    if not msg:
        msg = _LABELS.get(kind, kind)
        label = payload.get("label")
        if label:
            msg += f" ({label}"
            conf = payload.get("confidence")
            if isinstance(conf, (int, float)):
                msg += f", {conf:.0%}"
            msg += ")"
        if payload.get("source") == "mock":
            msg += " [mock]"
    return kind, msg


class RosEventAdapter:
    """Subskrypcja /ugv/events -> monitor.emit(kind, msg)."""

    def __init__(self, monitor, topic="/ugv/events", node=None,
                 msg_type=None):
        self.monitor = monitor
        self.topic = topic
        self.received = 0
        self.mapped = 0
        self.ignored = 0
        self.last_error = None
        self._node = node
        self._own_node = False
        self.available = False
        String = msg_type
        if String is None:
            try:
                from std_msgs.msg import String
            except Exception as exc:  # brak ROS 2 na tym komputerze
                self.last_error = f"ROS 2 niedostępne: {exc}"
                return
        try:
            if self._node is None:
                import rclpy
                if not rclpy.ok():
                    rclpy.init(args=None)
                self._node = rclpy.create_node("ugv_operator_events")
                self._own_node = True
                threading.Thread(target=rclpy.spin, args=(self._node,),
                                 daemon=True).start()
            self._node.create_subscription(String, topic, self._on_msg, 10)
            self.available = True
        except Exception as exc:
            self.last_error = f"subskrypcja {topic} nieudana: {exc}"
            self.available = False

    def _on_msg(self, msg):
        self.handle_payload(getattr(msg, "data", ""))

    def handle_payload(self, payload, ts=None):
        """Czysta ścieżka zdarzenia (testowalna bez ROS).
        Zwraca wynik monitor.emit albo None dla ignorowanych."""
        self.received += 1
        mapped = map_ros_event(payload)
        if mapped is None:
            self.ignored += 1
            return None
        kind, msg = mapped
        try:
            result = self.monitor.emit(
                kind, msg, ts=time.time() if ts is None else ts)
        except Exception as exc:
            self.last_error = str(exc)
            return None
        self.mapped += 1
        return result

    def status(self):
        return {"available": self.available, "topic": self.topic,
                "received": self.received, "mapped": self.mapped,
                "ignored": self.ignored, "last_error": self.last_error}
