"""Mapowanie klas detekcji na zdarzenia UGV (czysta logika, testowana).

Detekcja służy wyłącznie zdarzeniom/alarom dla operatora — bez uzbrojenia
i bez konfrontacji fizycznej. Bez modelu węzeł raportuje 'unavailable'
i nie udaje detekcji; mock-detektor jest jawnie oznaczony source="mock"
i służy symulacji/testom, nie zastępuje kamery ani modelu.
"""
import math

CLASS_MAP = {  # COCO -> zdarzenie UGV
    "person": "osoba",
    "car": "pojazd", "truck": "pojazd", "bus": "pojazd", "motorcycle": "pojazd",
    "dog": "zwierze", "cat": "zwierze", "horse": "zwierze", "bird": "zwierze",
}


def _clean_bbox(bbox):
    try:
        vals = [float(v) for v in bbox]
    except (TypeError, ValueError):
        return None
    if len(vals) != 4 or not all(math.isfinite(v) for v in vals):
        return None
    return [round(v, 1) for v in vals]


def to_event(label, confidence, min_confidence=0.5, bbox=None, source=None):
    """Etykieta COCO -> zdarzenie /ugv/events albo None (klasa/prog)."""
    kind = CLASS_MAP.get(str(label).strip().lower())
    try:
        conf = float(confidence)
    except (TypeError, ValueError):
        return None
    if kind is None or not math.isfinite(conf) or conf < min_confidence:
        return None
    event = {"type": kind, "label": str(label).strip().lower(),
             "confidence": round(conf, 3)}
    box = _clean_bbox(bbox) if bbox is not None else None
    if box is not None:
        event["bbox"] = box
    if source:
        event["source"] = source
    return event


def detections_to_events(detections, min_confidence=0.5, source=None):
    """[(label, confidence, bbox|None), ...] -> lista zdarzeń."""
    out = []
    for det in detections or []:
        label, conf = det[0], det[1]
        bbox = det[2] if len(det) > 2 else None
        event = to_event(label, conf, min_confidence, bbox=bbox, source=source)
        if event:
            out.append(event)
    return out


class MockDetector:
    """Deterministyczny mock do symulacji/testów (source='mock').

    scripted: lista (label, confidence[, bbox]) zwracana dla każdej klatki,
    albo callable(frame) -> taka lista. Klata dict z kluczem 'detections'
    ma pierwszeństwo (scenariusze symulacji). Bez losowości: mock nie
    udaje prawdziwej detekcji.
    """

    source = "mock"

    def __init__(self, scripted=None):
        self.scripted = scripted or []

    def detect(self, frame=None):
        if isinstance(frame, dict) and "detections" in frame:
            return list(frame["detections"])
        if callable(self.scripted):
            return list(self.scripted(frame))
        return list(self.scripted)


class YoloDetector:
    """Adapter modelu ultralytics YOLO (duck-typing, testowalny na hoście).

    model: obiekt z predict(frame, verbose=False) albo wywoływalny
    model(frame); wynik: lista wyników ultralytics (boxes.cls/conf/xyxy,
    names) albo lista dictów {label|name, confidence|conf, bbox|xyxy}.
    """

    source = "yolo"

    def __init__(self, model):
        if model is None:
            raise ValueError("YoloDetector wymaga modelu")
        self.model = model

    def detect(self, frame):
        predict = getattr(self.model, "predict", None)
        if callable(predict):
            try:
                results = predict(frame, verbose=False)
            except TypeError:
                results = predict(frame)
        else:
            results = self.model(frame)
        return parse_yolo_results(results)


def _to_list(value):
    """Tensor/listę ultralytics sprowadź do listy Python (bez importu torch)."""
    if value is None:
        return []
    for attr in ("detach", "cpu", "numpy", "tolist"):
        fn = getattr(value, attr, None)
        if callable(fn):
            try:
                value = fn()
            except Exception:
                break
            if attr == "tolist":
                return list(value)
    try:
        return list(value)
    except TypeError:
        return [value]


def parse_yolo_results(results):
    """Wynik ultralytics/dictów -> [(label, confidence, bbox|None), ...]."""
    out = []
    if results is None:
        return out
    if isinstance(results, dict):
        results = [results]
    for res in results:
        if isinstance(res, dict):
            label = res.get("label") or res.get("name")
            conf = res.get("confidence", res.get("conf"))
            bbox = res.get("bbox") or res.get("xyxy")
            if label is not None and conf is not None:
                out.append((str(label), float(conf), bbox))
            continue
        boxes = getattr(res, "boxes", None)
        if boxes is None:
            continue
        names = getattr(res, "names", None) or getattr(boxes, "names", {}) or {}
        classes = _to_list(getattr(boxes, "cls", None))
        confs = _to_list(getattr(boxes, "conf", None))
        xyxy = _to_list(getattr(boxes, "xyxy", None))
        for i, cls in enumerate(classes):
            label = names.get(int(cls), str(int(cls))) \
                if isinstance(names, dict) else str(cls)
            conf = float(confs[i]) if i < len(confs) else 0.0
            bbox = xyxy[i] if i < len(xyxy) else None
            out.append((str(label), conf, bbox))
    return out


class EventThrottler:
    """Ograniczenie częstości zdarzeń per typ (kamera != zalew /ugv/events)."""

    def __init__(self, min_interval_s=2.0):
        self.min_interval_s = float(min_interval_s)
        self._last = {}

    def allow(self, kind, ts):
        if self.min_interval_s <= 0:
            return True
        if ts - self._last.get(kind, -1e18) < self.min_interval_s:
            return False
        self._last[kind] = ts
        return True


# --- dekodowanie sensor_msgs/Image bez cv_bridge (numpy opcjonalny) -----
_ENCODING_CHANNELS = {
    "rgb8": 3, "bgr8": 3, "rgba8": 4, "bgra8": 4, "mono8": 1, "8uc1": 1,
    "8uc3": 3,
}


def decode_image_buffer(data, width, height, encoding, step=None):
    """Surowy bufor Image -> numpy HxWx3 uint8 w kolejności BGR.

    Ultralytics oczekuje tablicy numpy jak z OpenCV (BGR) i sam odwraca
    kanały; dlatego rgb8/rgba8 zamieniamy na BGR, mono8 powielamy.
    Rzuca ValueError dla nieobsługiwanego kodowania/rozmiaru.
    """
    import numpy as np  # lokalnie: logika zdarzeń działa bez numpy
    enc = str(encoding).strip().lower()
    channels = _ENCODING_CHANNELS.get(enc)
    if channels is None:
        raise ValueError(f"nieobsługiwane kodowanie obrazu: {encoding!r}")
    width, height = int(width), int(height)
    if width <= 0 or height <= 0:
        raise ValueError(f"zły rozmiar obrazu: {width}x{height}")
    row = width * channels
    step = int(step) if step else row
    if step < row:
        raise ValueError(f"step {step} < wiersz {row}")
    buf = np.frombuffer(bytes(data), dtype=np.uint8)
    if buf.size < step * height:
        raise ValueError(
            f"bufor obrazu za krótki: {buf.size} < {step * height}")
    img = buf[:step * height].reshape(height, step)[:, :row]
    img = img.reshape(height, width, channels)
    if channels == 1:
        img = np.repeat(img, 3, axis=2)
    elif enc in ("rgb8", "rgba8"):
        img = img[:, :, [2, 1, 0]]
    else:  # bgr8/bgra8/8uc3: pierwsze 3 kanały to już BGR
        img = img[:, :, :3]
    return np.ascontiguousarray(img)
