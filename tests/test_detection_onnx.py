#!/usr/bin/env python3
"""Prawdziwy tor detekcji: ONNX YOLOv8 (CPU), RKNN (NPU), kamera RTSP/USB.

Host bez onnxruntime/cv2/rknn: sesja i kamera są mockami o tym samym
kontrakcie co runtime SBC; pre/post-processing liczy prawdziwy numpy
na syntetycznych klatkach/tensorach. Uruchom:
python3 tests/test_detection_onnx.py
"""
import pathlib
import sys
import time

import numpy as np

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "ros2_ws/src/ugv_perception"))
from ugv_perception.camera_source import (  # noqa: E402
    LatestFrameGrabber, parse_camera_source)
from ugv_perception.detection_logic import (  # noqa: E402
    DetectionHealth, detections_to_events)
from ugv_perception.onnx_yolo import (  # noqa: E402
    COCO_NAMES, OnnxYoloDetector, RknnYoloDetector, letterbox, nms,
    postprocess)


def yolo_output(rows, transposed=True):
    """rows: [(cx,cy,w,h,cls,conf)] w pikselach wejścia 640 -> tensor."""
    arr = np.zeros((4 + len(COCO_NAMES), max(len(rows), 1)))
    for i, (cx, cy, w, h, cls, conf) in enumerate(rows):
        arr[0, i], arr[1, i], arr[2, i], arr[3, i] = cx, cy, w, h
        arr[4 + cls, i] = conf
    return arr[None] if transposed else arr.T[None]


def test_letterbox_ksztalt_i_padding():
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    frame[:, :, 2] = 255  # czerwony w BGR
    tensor, scale, pad_x, pad_y = letterbox(frame, 640)
    assert tensor.shape == (1, 3, 640, 640) and tensor.dtype == np.float32
    assert scale == 1.0 and pad_x == 0 and pad_y == 80
    assert tensor[0, 0, 320, 320] == 1.0       # R po odwróceniu kanałów
    assert abs(float(tensor[0, 0, 0, 0]) - 114 / 255) < 1e-6  # padding


def test_postprocess_osoba_zwierze_pojazd_i_nms():
    # klatka 640x480, wejście 640: scale=1, pad_y=80
    out = yolo_output([
        (320, 320, 100, 200, 0, 0.92),    # person
        (325, 322, 100, 200, 0, 0.80),    # duplikat -> NMS
        (100, 400, 60, 40, 16, 0.77),     # dog
        (520, 380, 160, 80, 2, 0.88),     # car
        (200, 200, 50, 50, 0, 0.10),      # poniżej progu
    ])
    dets = postprocess(out, 640, 480, 1.0, 0, 80, min_confidence=0.25)
    labels = [d[0] for d in dets]
    assert labels == ["person", "car", "dog"], dets
    person = dets[0]
    assert person[2] == [270.0, 140.0, 370.0, 340.0], person
    events = detections_to_events(dets, 0.5, source="yolo_onnx")
    assert [e["type"] for e in events] == ["osoba", "pojazd", "zwierze"]
    assert all(e["source"] == "yolo_onnx" for e in events)


def test_postprocess_odrzuca_smieci():
    out = yolo_output([(320, 320, 100, 200, 0, float("nan")),
                       (float("inf"), 320, 100, 200, 0, 0.9),
                       (320, 320, -5, 200, 0, 0.9)])
    assert postprocess(out, 640, 480, 1.0, 0, 80) == []
    try:
        postprocess(np.zeros((3,)), 640, 480, 1.0, 0, 80)
        raise AssertionError("zły kształt miał rzucić")
    except ValueError:
        pass


def test_nms_per_klasa():
    dets = [("person", 0.9, [0, 0, 100, 100]),
            ("person", 0.8, [5, 5, 105, 105]),
            ("dog", 0.7, [0, 0, 100, 100])]
    assert [d[0] for d in nms(dets)] == ["person", "dog"]


class FakeSession:
    def __init__(self, output):
        self.output = output
        self.seen = None

    def get_inputs(self):
        return [type("I", (), {"name": "images"})()]

    def run(self, _none, feeds):
        self.seen = feeds["images"]
        return [self.output]


def test_onnx_detector_mock_sesji():
    out = yolo_output([(320, 320, 100, 200, 0, 0.92)])
    session = FakeSession(out)
    det = OnnxYoloDetector(session, input_size=640)
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    dets = det.detect(frame)
    assert session.seen.shape == (1, 3, 640, 640)
    assert dets[0][0] == "person" and det.source == "yolo_onnx"


class FakeRknn:
    def inference(self, inputs):
        assert inputs[0].shape == (1, 640, 640, 3)
        assert inputs[0].dtype == np.uint8
        return [yolo_output([(320, 320, 100, 200, 16, 0.81)])]


def test_rknn_detector_mock_runtime():
    det = RknnYoloDetector(FakeRknn())
    dets = det.detect(np.zeros((480, 640, 3), dtype=np.uint8))
    assert dets[0][0] == "dog" and det.source == "yolo_rknn"


def test_parse_zrodla_kamery():
    assert parse_camera_source("ros") == ("ros", None)
    assert parse_camera_source("rtsp", "rtsp://cam/stream") == \
        ("rtsp", "rtsp://cam/stream")
    assert parse_camera_source("usb", "", 2) == ("usb", 2)
    for bad in [("rtsp", ""), ("rtsp", "http://x"), ("usb", "", -1),
                ("udp", "", 0)]:
        try:
            parse_camera_source(*bad)
            raise AssertionError(f"{bad} miało rzucić")
        except ValueError:
            pass


class FakeCapture:
    def __init__(self, frames):
        self.frames = list(frames)

    def read(self):
        if self.frames:
            return True, self.frames.pop(0)
        return False, None

    def release(self):
        pass


def test_grabber_najnowsza_klatka_i_reconnect():
    f1 = np.full((4, 4, 3), 1, dtype=np.uint8)
    f2 = np.full((4, 4, 3), 2, dtype=np.uint8)
    caps = [FakeCapture([f1]), FakeCapture([f2])]
    grabber = LatestFrameGrabber(
        "rtsp://cam", capture_factory=lambda _t: caps.pop(0),
        reconnect_delay_s=0.01).start()
    try:
        deadline = time.monotonic() + 2.0
        got = None
        while time.monotonic() < deadline:
            got = grabber.latest(after_seq=0)
            if got and got[0] >= 2:
                break
            time.sleep(0.01)
        assert got is not None and got[0] >= 2, got
        assert int(got[1][0, 0, 0]) == 2  # najnowsza, nie zaległa
        assert grabber.latest(after_seq=got[0]) is None  # bez duplikatu
        assert grabber.read_errors >= 1 and grabber.reconnects >= 1
    finally:
        grabber.stop()


def test_grabber_timeout_zamyka_swiezosc():
    now = [100.0]
    grabber = LatestFrameGrabber(
        0, capture_factory=lambda _t: FakeCapture(
            [np.zeros((2, 2, 3), dtype=np.uint8)]),
        frame_timeout_s=2.0, reconnect_delay_s=10.0,
        clock=lambda: now[0]).start()
    try:
        deadline = time.monotonic() + 2.0
        while grabber.latest() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert grabber.latest() is not None
        now[0] += 3.0  # klatka przestała być świeża
        assert grabber.latest() is None
    finally:
        grabber.stop()


def test_health_bledy_i_stara_klatka():
    health = DetectionHealth()
    health.record_frame(100.0, 0.1, 100.0)
    assert health.record_inference_success(100.1)
    assert health.snapshot(100.2)["healthy"]
    for _ in range(3):
        health.record_error("decode", 100.3)
    snap = health.snapshot(100.3)
    assert not snap["healthy"] and "errors" in snap["reasons"]
    health2 = DetectionHealth()
    health2.record_frame(100.0, 60.0, 160.0)  # historyczna klatka
    assert not health2.record_inference_success(160.1)


def test_wezel_ma_backendy_i_zrodla():
    src = (ROOT / "ros2_ws/src/ugv_perception/ugv_perception"
           / "detection_node.py").read_text()
    for token in ("onnx", "rknn", "rtsp", "usb", "LatestFrameGrabber",
                  "make_onnx_session", "make_rknn_runtime",
                  "source_mode", "camera_url"):
        assert token in src, token
    cfg = (ROOT / "ros2_ws/src/ugv_perception/config"
           / "detection.yaml").read_text()
    assert "detector_mode: auto" in cfg and "source_mode: ros" in cfg


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    for name, fn in tests:
        fn()
        print(f"PASS {name}")
    print(f"{len(tests)}/{len(tests)} PASS")
