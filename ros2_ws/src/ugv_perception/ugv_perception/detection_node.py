"""Węzeł detekcji zdarzeń: kamera -> /ugv/events (prawdziwy model).

Źródło (source_mode): ros (sensor_msgs/Image z image_topic) | rtsp
(camera_url) | usb (camera_index) — RTSP/USB przez LatestFrameGrabber
(tylko najnowsza klatka, reconnect, timeout = brak klatki).
Backend (detector_mode): auto|onnx|rknn|yolo|mock|off.
- onnx: YOLOv8 .onnx przez ONNX Runtime, CPU fallback providerów;
- rknn: YOLOv8 .rknn na NPU RK3588 (rknn-toolkit-lite2, tylko SBC);
- yolo: ultralytics (dotychczasowa ścieżka, wagi .pt);
- auto: po rozszerzeniu model_path (.onnx/.rknn/.pt);
- mock: deterministyczna detekcja source="mock" (symulacja/testy);
- brak modelu/biblioteki/kamery albo off: status 'unavailable'
  z powodem, NIE ma udawanych detekcji (fail-closed P0-B).
Wyjście: /ugv/events (JSON osoba/pojazd/zwierze + label/confidence/bbox/
source), status: /ugv/detection_status (JSON, trzy czasy świeżości).
Bez uzbrojenia/konfrontacji. Sprzęt/konfiguracja: docs/DETEKCJA.md.
"""
import json
import os
import time
import uuid

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image
from std_msgs.msg import String

from .detection_logic import (DetectionHealth, EventThrottler,
                              MockDetector, YoloDetector,
                              decode_image_buffer, detections_to_events)
from .camera_source import LatestFrameGrabber, parse_camera_source
from .evidence import attach_evidence, save_evidence_frame
from .onnx_yolo import (OnnxYoloDetector, RknnYoloDetector,
                        make_onnx_session, make_rknn_runtime)


class DetectionNode(Node):
    def __init__(self):
        super().__init__("ugv_detection")
        self.declare_parameter("image_topic", "/camera/image_raw")
        self.declare_parameter("detector_mode", "auto")
        # auto|onnx|rknn|yolo|mock|off; auto = po rozszerzeniu modelu
        self.declare_parameter("model_path", "")  # .onnx/.rknn/.pt na SBC
        self.declare_parameter("source_mode", "ros")  # ros|rtsp|usb
        self.declare_parameter("camera_url", "")      # rtsp:// (config SBC)
        self.declare_parameter("camera_index", -1)    # usb: /dev/videoN
        self.declare_parameter("input_size", 640)
        self.declare_parameter("iou_threshold", 0.45)
        self.declare_parameter("onnx_providers", "CPUExecutionProvider")
        self.declare_parameter("frame_timeout_s", 2.0)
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
        # P0-B: trzy czasy niezaleznie, fail-closed.
        self.health = DetectionHealth()
        self.session_id = uuid.uuid4().hex
        self.status_seq = 0
        self.detector, self.status, self.reason = self._make_detector()
        self.source_mode, self.grabber, self._grab_seq = "ros", None, 0
        try:
            self.source_mode, target = parse_camera_source(
                self.get_parameter("source_mode").value,
                self.get_parameter("camera_url").value,
                self.get_parameter("camera_index").value)
        except ValueError as exc:
            self.detector, self.status, self.reason = \
                None, "unavailable", str(exc)
            target = None
        if target is not None and self.detector is not None:
            self.grabber = LatestFrameGrabber(
                target, frame_timeout_s=float(
                    self.get_parameter("frame_timeout_s").value)).start()
        self.pub_events = self.create_publisher(String, "/ugv/events", 10)
        self.pub_status = self.create_publisher(
            String, "/ugv/detection_status", 10)
        if self.source_mode == "ros":
            self.create_subscription(Image, self.image_topic, self.on_image,
                                     qos_profile_sensor_data)
        else:
            self.create_timer(0.05, self._poll_camera)
        self.create_timer(1.0, self.publish_status)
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
        if mode not in ("auto", "onnx", "rknn", "yolo"):
            return None, "unavailable", f"nieznany detector_mode={mode!r}"
        model_path = str(self.get_parameter("model_path").value)
        if not model_path:
            return None, "unavailable", \
                "brak model_path (wagi YOLO .onnx/.rknn/.pt na SBC)"
        if not os.path.exists(model_path):
            return None, "unavailable", f"model nie istnieje: {model_path}"
        backend = mode
        if backend == "auto":
            ext = os.path.splitext(model_path)[1].lower()
            backend = {".onnx": "onnx", ".rknn": "rknn",
                       ".pt": "yolo"}.get(ext)
            if backend is None:
                return None, "unavailable", \
                    f"auto: nieznane rozszerzenie modelu {ext!r}"
        size = int(self.get_parameter("input_size").value)
        iou = float(self.get_parameter("iou_threshold").value)
        # próg postprocessingu niższy niż zdarzeń: NMS widzi kandydatów,
        # min_confidence egzekwuje detections_to_events jak dotąd
        post_conf = min(0.25, self.min_confidence)
        try:
            if backend == "onnx":
                providers = [p.strip() for p in str(
                    self.get_parameter("onnx_providers").value).split(",")
                    if p.strip()]
                session = make_onnx_session(model_path, providers)
                return OnnxYoloDetector(
                    session, input_size=size, min_confidence=post_conf,
                    iou_threshold=iou), "ready", \
                    f"YOLO ONNX: {os.path.basename(model_path)}"
            if backend == "rknn":
                runtime = make_rknn_runtime(model_path)
                return RknnYoloDetector(
                    runtime, input_size=size, min_confidence=post_conf,
                    iou_threshold=iou), "ready", \
                    f"YOLO RKNN (NPU): {os.path.basename(model_path)}"
            from ultralytics import YOLO
            return YoloDetector(YOLO(model_path)), "ready", \
                f"YOLO: {os.path.basename(model_path)}"
        except Exception as exc:
            return None, "unavailable", f"{backend} niedostępne: {exc}"

    def _poll_camera(self):
        """RTSP/USB: najnowsza świeża klatka grabbera -> detekcja.

        Brak nowej klatki nie jest sukcesem: health starzeje się
        i bramka zamyka się po progach P0-B (fail-closed).
        """
        if self.grabber is None or self.detector is None:
            return
        got = self.grabber.latest(after_seq=self._grab_seq)
        if got is None:
            return
        self._grab_seq, frame, frame_t = got
        self.frames_received += 1
        receive_t = time.monotonic()
        self.last_frame_at = receive_t
        # wiek pobrania klatki ze źródła; czas ekspozycji kamery RTSP
        # nie jest znany węzłowi — ogranicza go bufor=1 grabbera
        # i timeout świeżości, nie deklarujemy dokładności kamery
        capture_age = max(0.0, receive_t - frame_t)
        self.health.record_frame(frame_t, capture_age, receive_t)
        h, w = frame.shape[:2]
        self._process_detections(
            lambda: self.detector.detect(frame),
            frame_id=f"camera_{self.source_mode}",
            evidence=(frame.tobytes(), "bgr8", w, h, w * 3))

    def _capture_age_s(self, msg):
        """Wiek wykonania zdjecia: czas ROS minus header.stamp.

        Brak/zerowy stamp = None (nieznany = bramka zamknieta).
        Mock (symulacja) nie ma kamery: wiek 0 jawnie.
        """
        if isinstance(self.detector, MockDetector):
            return 0.0, time.monotonic()
        stamp = getattr(getattr(msg, "header", None), "stamp", None)
        sec = getattr(stamp, "sec", None)
        nanosec = getattr(stamp, "nanosec", None)
        if sec is None or nanosec is None:
            return None, None
        stamp_s = float(sec) + float(nanosec) / 1e9
        if stamp_s <= 0:
            return None, None
        now_ros = self.get_clock().now().nanoseconds / 1e9
        return now_ros - stamp_s, stamp_s

    def on_image(self, msg):
        self.frames_received += 1
        receive_t = time.monotonic()
        self.last_frame_at = receive_t
        capture_age, capture_stamp = self._capture_age_s(msg)
        self.health.record_frame(capture_stamp, capture_age, receive_t)
        if self.detector is None:
            return  # unavailable: liczymy klatki, nie udajemy detekcji
        if isinstance(self.detector, MockDetector):
            self._process_detections(
                lambda: self.detector.detect(None),
                frame_id=getattr(msg.header, "frame_id", ""),
                evidence=(bytes(msg.data),
                          getattr(msg, "encoding", "jpeg"),
                          getattr(msg, "width", None),
                          getattr(msg, "height", None),
                          getattr(msg, "step", None)))
            return
        try:
            frame = decode_image_buffer(
                msg.data, msg.width, msg.height, msg.encoding, msg.step)
        except Exception as exc:
            self.health.record_error("decode", time.monotonic())
            self.last_error = f"dekodowanie: {exc}"
            self.get_logger().warn(f"Dekodowanie klatki nieudane: {exc}")
            self.publish_status()
            return
        self._process_detections(
            lambda: self.detector.detect(frame),
            frame_id=getattr(msg.header, "frame_id", ""),
            evidence=(bytes(msg.data), getattr(msg, "encoding", "jpeg"),
                      getattr(msg, "width", None),
                      getattr(msg, "height", None),
                      getattr(msg, "step", None)))

    def _process_detections(self, detect_fn, frame_id, evidence):
        """Wspólny tor: inferencja -> health -> zdarzenia + dowód."""
        try:
            detections = detect_fn()
        except Exception as exc:
            self.health.record_error("model", time.monotonic())
            self.last_error = str(exc)
            self.get_logger().warn(f"Detekcja klatki nieudana: {exc}")
            self.publish_status()
            return
        # Sukces tylko na swiezym obrazie; historyczna klatka nie
        # dowodzi sprawnosci (record_inference_success to egzekwuje).
        if not self.health.record_inference_success(time.monotonic()):
            self.last_error = "inferencja na nieaktualnym obrazie"
            self.publish_status()
            return
        now = time.monotonic()
        for event in detections_to_events(
                detections, self.min_confidence,
                source=self.detector.source):
            if not self.throttler.allow(event["type"], now):
                continue
            event["frame_id"] = frame_id
            # Dowód: klatka z dostępnego obrazu, prywatny zapis+retencja.
            # Pozycja osoby: brak wiarygodnej (TF+depth TBD) -> jawnie
            # niedostępna; frame_id nie jest lokalizacją.
            frame_name = None
            try:
                data, encoding, width, height, step = evidence
                frame_name = save_evidence_frame(
                    data, encoding,
                    directory=str(self.get_parameter(
                        "evidence_dir").value) or None,
                    max_files=int(self.get_parameter(
                        "evidence_max_files").value),
                    max_age_days=float(self.get_parameter(
                        "evidence_max_age_days").value),
                    kind=str(event.get("type") or "zdarzenie"),
                    width=width, height=height, step=step)
            except Exception as exc:
                self.last_error = f"zapis dowodu: {exc}"
            attach_evidence(event, frame_name, location=None)
            self.pub_events.publish(String(
                data=json.dumps(event, ensure_ascii=False)))
            self.events_published += 1

    def publish_status(self):
        stamp_ns = self.get_clock().now().nanoseconds
        self.status_seq += 1
        snap = self.health.snapshot(time.monotonic())
        status = self.status
        reason = self.reason
        if status in ("ready", "mock") and not snap["healthy"]:
            # Model zaladowany, ale ochrona niesprawna (stary obraz /
            # bledy / brak inferencji): nie raportuj ready.
            status = "unavailable"
            reason = "detekcja niesprawna: " + ",".join(snap["reasons"])
        self.pub_status.publish(String(data=json.dumps({
            "detection": status, "reason": reason,
            "status_stamp_ns": stamp_ns, "status_seq": self.status_seq,
            "session_id": self.session_id,
            "image_topic": self.image_topic,
            "source_mode": self.source_mode,
            "detector_source": getattr(self.detector, "source", None),
            "camera_read_errors": getattr(self.grabber, "read_errors", 0),
            "camera_reconnects": getattr(self.grabber, "reconnects", 0),
            "frames_received": self.frames_received,
            "last_frame_age_s": snap["receive_age_s"],
            "capture_age_s": snap["capture_age_s"],
            "inference_age_s": snap["inference_age_s"],
            "consecutive_errors": snap["consecutive_errors"],
            "last_error_kind": snap["last_error_kind"],
            "healthy": snap["healthy"],
            "events_published": self.events_published,
            "last_error": self.last_error}, ensure_ascii=False)))


def main():
    rclpy.init()
    node = DetectionNode()
    try:
        rclpy.spin(node)
    finally:
        if node.grabber is not None:
            node.grabber.stop()
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
