"""Węzeł detekcji zdarzeń: sensor_msgs/Image -> /ugv/events.

Parametry: image_topic, detector_mode (auto|yolo|mock|off), model_path,
min_confidence, event_min_interval_s, mock_label, mock_confidence.
- yolo/auto z modelem: inferencja ultralytics YOLO na każdej klatce;
- mock: deterministyczna detekcja mock_label na każdej klatce, zdarzenia
  oznaczone source="mock" (symulacja/testy, nie udaje kamery/modelu);
- brak modelu/biblioteki albo off: status 'unavailable' z powodem,
  klatki są liczone, ale NIE ma udawanych detekcji.
Wyjście: /ugv/events (JSON osoba/pojazd/zwierze + label/confidence/bbox/
source), status: /ugv/detection_status (JSON). Bez uzbrojenia/konfrontacji.
"""
import json
import os
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image
from std_msgs.msg import String

from .detection_logic import (EventThrottler, MockDetector, YoloDetector,
                              decode_image_buffer, detections_to_events)
from .evidence import attach_evidence, save_evidence_frame


class DetectionNode(Node):
    def __init__(self):
        super().__init__("ugv_detection")
        self.declare_parameter("image_topic", "/camera/image_raw")
        self.declare_parameter("detector_mode", "auto")  # auto|yolo|mock|off
        self.declare_parameter("model_path", "")       # TBD: wagi YOLO na SBC
        self.declare_parameter("min_confidence", 0.5)
        self.declare_parameter("event_min_interval_s", 2.0)
        self.declare_parameter("mock_label", "person")
        self.declare_parameter("mock_confidence", 0.9)
        self.declare_parameter("evidence_dir", "")  # pusty = prywatny domyślny
        self.declare_parameter("evidence_max_files", 200)
        self.declare_parameter("evidence_max_age_days", 30)
        try:
            self.declare_parameter("use_sim_time", False)
        except Exception:
            pass  # rclpy deklaruje use_sim_time automatycznie
        self.image_topic = str(self.get_parameter("image_topic").value)
        self.min_confidence = float(self.get_parameter("min_confidence").value)
        self.throttler = EventThrottler(
            float(self.get_parameter("event_min_interval_s").value))
        self.frames_received = 0
        self.events_published = 0
        self.last_frame_at = None
        self.last_error = None
        self.detector, self.status, self.reason = self._make_detector()
        self.pub_events = self.create_publisher(String, "/ugv/events", 10)
        self.pub_status = self.create_publisher(
            String, "/ugv/detection_status", 10)
        self.create_subscription(Image, self.image_topic, self.on_image,
                                 qos_profile_sensor_data)
        self.create_timer(2.0, self.publish_status)
        self.get_logger().info(
            f"Detekcja: {self.status} ({self.reason}), topic {self.image_topic}")
        self.publish_status()

    def _make_detector(self):
        mode = str(self.get_parameter("detector_mode").value).strip().lower()
        if mode == "off":
            return None, "unavailable", "detector_mode=off"
        if mode == "mock":
            label = str(self.get_parameter("mock_label").value)
            conf = float(self.get_parameter("mock_confidence").value)
            return MockDetector([(label, conf)]), "mock", \
                f"mock-detektor ({label} {conf}), tylko symulacja/testy"
        if mode not in ("auto", "yolo"):
            return None, "unavailable", f"nieznany detector_mode={mode!r}"
        model_path = str(self.get_parameter("model_path").value)
        if not model_path:
            return None, "unavailable", "brak model_path (wagi YOLO TBD na SBC)"
        if not os.path.exists(model_path):
            return None, "unavailable", f"model nie istnieje: {model_path}"
        try:
            from ultralytics import YOLO
            return YoloDetector(YOLO(model_path)), "ready", \
                f"YOLO: {os.path.basename(model_path)}"
        except Exception as exc:
            return None, "unavailable", f"YOLO niedostępne: {exc}"

    def on_image(self, msg):
        self.frames_received += 1
        self.last_frame_at = time.monotonic()
        if self.detector is None:
            return  # unavailable: liczymy klatki, nie udajemy detekcji
        try:
            if isinstance(self.detector, MockDetector):
                detections = self.detector.detect(None)
            else:
                frame = decode_image_buffer(
                    msg.data, msg.width, msg.height, msg.encoding, msg.step)
                detections = self.detector.detect(frame)
        except Exception as exc:
            self.last_error = str(exc)
            self.get_logger().warn(f"Detekcja klatki nieudana: {exc}")
            return
        now = time.monotonic()
        for event in detections_to_events(
                detections, self.min_confidence,
                source=self.detector.source):
            if not self.throttler.allow(event["type"], now):
                continue
            event["frame_id"] = getattr(msg.header, "frame_id", "")
            # Dowód: klatka z dostępnego obrazu, prywatny zapis+retencja.
            # Pozycja osoby: brak wiarygodnej (TF+depth TBD) -> jawnie
            # niedostępna; frame_id nie jest lokalizacją.
            frame_name = None
            try:
                frame_name = save_evidence_frame(
                    bytes(msg.data), getattr(msg, "encoding", "jpeg"),
                    directory=str(self.get_parameter(
                        "evidence_dir").value) or None,
                    max_files=int(self.get_parameter(
                        "evidence_max_files").value),
                    max_age_days=float(self.get_parameter(
                        "evidence_max_age_days").value),
                    kind=str(event.get("type") or "zdarzenie"),
                    width=getattr(msg, "width", None),
                    height=getattr(msg, "height", None),
                    step=getattr(msg, "step", None))
            except Exception as exc:
                self.last_error = f"zapis dowodu: {exc}"
            attach_evidence(event, frame_name, location=None)
            self.pub_events.publish(String(
                data=json.dumps(event, ensure_ascii=False)))
            self.events_published += 1

    def publish_status(self):
        age = None if self.last_frame_at is None else \
            round(time.monotonic() - self.last_frame_at, 1)
        self.pub_status.publish(String(data=json.dumps({
            "detection": self.status, "reason": self.reason,
            "image_topic": self.image_topic,
            "frames_received": self.frames_received,
            "last_frame_age_s": age,
            "events_published": self.events_published,
            "last_error": self.last_error}, ensure_ascii=False)))


def main():
    rclpy.init()
    node = DetectionNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
