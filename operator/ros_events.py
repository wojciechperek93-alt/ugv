"""Adapter zdarzeń ROS /ugv/events -> Monitor (M5 + Q1 pełny payload).

map_ros_event() zachowuje kontrakt (kind, msg). normalize_ros_event()
zwraca pełny, oczyszczony payload do zapisu i banera alertów: klasa PL
(„Wykryto osobę", nigdy „intruz"), confidence + niepewność, lokalizacja
(x/y/frame_id albo lat/lon), dowód (URL klatki/zdjęcia, tylko http(s)
lub ścieżka względna panelu), źródło i czas. Sekrety i nadmiarowe pola
są odrzucane; brak lokalizacji/dowodu = None („niedostępne" w UI),
nigdy wymyślane.
RosEventAdapter subskrybuje /ugv/events (std_msgs/String, JSON);
bez rclpy/ROS raportuje available=False. Malformed = ignorowane.
"""
import json, math, threading, time
from urllib.parse import urlparse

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
    "obstacle": "Wykryto przeszkodę",
    "link_lost": "Utrata łączności",
    "fault": "Awaria (FAULT)",
    "estop": "E-stop",
    "mission_done": "Patrol zakończony",
    "mission_started": "Patrol rozpoczęty",
    "mission_stop": "STOP misji",
    "low_battery": "Niska bateria",
    "critical_battery": "Krytyczny poziom baterii",
    "system": "Zdarzenie systemowe",
}
_SECRET_KEYS = ("token", "password", "secret", "credential", "auth")


def _num(v):
    if isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _safe_url(v):
    if not isinstance(v, str) or len(v) > 1000:
        return None
    v = v.strip()
    if v.startswith("/") and not v.startswith("//"):
        return v
    u = urlparse(v)
    if u.scheme in ("http", "https") and u.netloc and not u.username:
        return v
    return None


def _location(p):
    loc = p.get("location") or p.get("position") or p.get("pose") or {}
    if not isinstance(loc, dict):
        loc = {}
    out = {}
    for src, dst in (("x", "x"), ("y", "y"), ("z", "z"),
                     ("lat", "lat"), ("latitude", "lat"),
                     ("lon", "lon"), ("lng", "lon"), ("longitude", "lon")):
        v = _num(loc.get(src, p.get(src)))
        if v is not None and dst not in out:
            out[dst] = round(v, 6)
    # Sam frame_id/zone NIE jest lokalizacją osoby: wymagane współrzędne.
    if not (("x" in out and "y" in out) or ("lat" in out and "lon" in out)):
        return None
    if p.get("location_available") is False:
        return None
    frame = loc.get("frame_id") or p.get("frame_id") or p.get("frame")
    if frame:
        out["frame_id"] = str(frame)[:64]
    zone = loc.get("zone") or p.get("zone") or p.get("area")
    if zone:
        out["zone"] = str(zone)[:128]
    return out


def normalize_ros_event(payload):
    """Payload /ugv/events -> dict(kind,msg,label_pl,confidence,
    uncertainty,location,evidence,source,ts,client_id) albo None."""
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
    label_pl = _LABELS.get(kind, kind)
    conf = _num(payload.get("confidence", payload.get("score")))
    if conf is not None:
        conf = conf / 100.0 if conf > 1.0 else conf
        conf = max(0.0, min(1.0, conf))
    unc = _num(payload.get("uncertainty"))
    if unc is not None:
        unc = unc / 100.0 if unc > 1.0 else unc
        unc = max(0.0, min(1.0, unc))
    elif conf is not None:
        unc = round(1.0 - conf, 4)
    raw_ev = payload.get("evidence")
    ev = raw_ev if isinstance(raw_ev, dict) else {}
    # Producent (attach_evidence) wysyła evidence jako string URL.
    evidence_url = _safe_url(
        (raw_ev if isinstance(raw_ev, str) else None)
        or ev.get("image_url") or ev.get("frame_url") or ev.get("url")
        or payload.get("image_url") or payload.get("frame_url")
        or payload.get("snapshot_url") or payload.get("evidence_url"))
    evidence = None
    if evidence_url or ev.get("topic") or payload.get("image_topic"):
        evidence = {"image_url": evidence_url,
                    "topic": str(ev.get("topic")
                                 or payload.get("image_topic"))[:128]
                    if (ev.get("topic") or payload.get("image_topic"))
                    else None}
    msg = str(payload.get("msg") or payload.get("message") or "").strip()
    if not msg:
        msg = label_pl
        label = payload.get("label")
        if label and str(label).lower() not in ("person", "osoba"):
            msg += f" ({str(label)[:64]}"
            if conf is not None:
                msg += f", {conf:.0%}"
            msg += ")"
        elif conf is not None:
            msg += f" ({conf:.0%})"
        if payload.get("source") == "mock":
            msg += " [mock]"
    ts = _num(payload.get("ts", payload.get("timestamp")))
    clean = {k: v for k, v in payload.items()
             if not any(s in str(k).lower() for s in _SECRET_KEYS)
             and isinstance(v, (str, int, float, bool, type(None)))}
    return {
        "kind": kind, "msg": msg[:500], "label_pl": label_pl,
        "confidence": round(conf, 4) if conf is not None else None,
        "uncertainty": unc,
        "location": _location(payload),
        "evidence": evidence,
        "source": str(payload.get("source") or "")[:64] or None,
        "camera": str(payload.get("camera") or "")[:64] or None,
        "ts": ts,
        "client_id": (str(payload.get("event_id")
                          or payload.get("client_id"))[:128]
                      if (payload.get("event_id")
                          or payload.get("client_id")) else None),
        "raw": {k: (str(v)[:256] if isinstance(v, str) else v)
                for k, v in list(clean.items())[:32]},
    }


def map_ros_event(payload):
    """Payload /ugv/events (dict albo JSON str) -> (kind, msg) albo None."""
    n = normalize_ros_event(payload)
    return (n["kind"], n["msg"]) if n else None


class RosEventAdapter:
    """Subskrypcja /ugv/events -> monitor.emit(kind, msg, payload=...)."""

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
            except Exception as exc:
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
        """Czysta ścieżka zdarzenia (testowalna bez ROS); pełny payload
        trafia do magazynu, dedup po event_id/client_id z payloadu."""
        self.received += 1
        n = normalize_ros_event(payload)
        if n is None:
            self.ignored += 1
            return None
        when = ts if ts is not None else (n["ts"] or time.time())
        try:
            try:
                result = self.monitor.emit(
                    n["kind"], n["msg"], ts=when, payload=n,
                    client_id=n["client_id"])
            except TypeError:  # monitor o starym interfejsie
                result = self.monitor.emit(n["kind"], n["msg"], ts=when)
        except Exception as exc:
            self.last_error = str(exc)
            return None
        self.mapped += 1
        return result

    def status(self):
        return {"available": self.available, "topic": self.topic,
                "received": self.received, "mapped": self.mapped,
                "ignored": self.ignored, "last_error": self.last_error}
