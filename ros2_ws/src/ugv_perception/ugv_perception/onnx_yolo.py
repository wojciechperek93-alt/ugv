"""Prawdziwa inferencja YOLOv8 ONNX (CPU) + opcja RKNN (RK3588 NPU).

Czysta logika pre/post-processingu w numpy (bez cv2/torch), testowana
na hoście syntetycznymi tensorami i mockiem sesji. Sesja ONNX Runtime
jest wstrzykiwana (duck-typing: run(None, {name: tensor})), więc host
nie potrzebuje onnxruntime; na SBC: pip install onnxruntime (CPU) albo
rknn-toolkit-lite2 + model .rknn (NPU RK3588, tylko konfiguracja —
konwersja wag poza repo, patrz docs/DETEKCJA.md).

Format wyjścia YOLOv8 export ONNX: (1, 4+nc, N) albo (1, N, 4+nc),
cx,cy,w,h w pikselach wejścia + prawdopodobieństwa klas COCO.
"""
import math

COCO_NAMES = [
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train",
    "truck", "boat", "traffic light", "fire hydrant", "stop sign",
    "parking meter", "bench", "bird", "cat", "dog", "horse", "sheep",
    "cow", "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella",
    "handbag", "tie", "suitcase", "frisbee", "skis", "snowboard",
    "sports ball", "kite", "baseball bat", "baseball glove", "skateboard",
    "surfboard", "tennis racket", "bottle", "wine glass", "cup", "fork",
    "knife", "spoon", "bowl", "banana", "apple", "sandwich", "orange",
    "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair",
    "couch", "potted plant", "bed", "dining table", "toilet", "tv",
    "laptop", "mouse", "remote", "keyboard", "cell phone", "microwave",
    "oven", "toaster", "sink", "refrigerator", "book", "clock", "vase",
    "scissors", "teddy bear", "hair drier", "toothbrush",
]


def letterbox(frame_bgr, size=640):
    """Klatka BGR HxWx3 uint8 -> tensor (1,3,size,size) float32 RGB 0..1.

    Skalowanie z zachowaniem proporcji + padding 114 (jak ultralytics),
    resize nearest-neighbour w numpy (bez cv2). Zwraca (tensor, scale,
    pad_x, pad_y) do odwrócenia bboxów do współrzędnych klatki.
    """
    import numpy as np
    img = np.asarray(frame_bgr)
    if img.ndim != 3 or img.shape[2] != 3 or img.size == 0:
        raise ValueError(f"zła klatka do detekcji: shape={img.shape}")
    h, w = img.shape[:2]
    size = int(size)
    scale = min(size / w, size / h)
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
    ys = (np.arange(nh) * h / nh).astype(int)
    xs = (np.arange(nw) * w / nw).astype(int)
    resized = img[np.ix_(ys, xs)]
    canvas = np.full((size, size, 3), 114, dtype=np.uint8)
    pad_x, pad_y = (size - nw) // 2, (size - nh) // 2
    canvas[pad_y:pad_y + nh, pad_x:pad_x + nw] = resized
    rgb = canvas[:, :, ::-1].astype(np.float32) / 255.0  # BGR -> RGB
    tensor = np.ascontiguousarray(rgb.transpose(2, 0, 1)[None])
    return tensor, scale, pad_x, pad_y


def _iou(a, b):
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def nms(detections, iou_threshold=0.45):
    """[(label, conf, bbox), ...] -> po NMS per klasa, malejąco conf."""
    kept = []
    for det in sorted(detections, key=lambda d: -d[1]):
        if any(k[0] == det[0] and _iou(k[2], det[2]) > iou_threshold
               for k in kept):
            continue
        kept.append(det)
    return kept


def postprocess(output, frame_w, frame_h, scale, pad_x, pad_y,
                min_confidence=0.25, iou_threshold=0.45,
                class_names=None):
    """Surowy tensor YOLOv8 -> [(label, conf, [x1,y1,x2,y2]), ...].

    Bboxy w pikselach oryginalnej klatki, przycięte do jej granic.
    Wartości NaN/inf i klasy spoza listy są odrzucane (fail-closed:
    śmieć z modelu nie staje się zdarzeniem).
    """
    import numpy as np
    names = class_names or COCO_NAMES
    arr = np.asarray(output, dtype=np.float64)
    if arr.ndim == 3:
        arr = arr[0]
    if arr.ndim != 2 or arr.size == 0:
        raise ValueError(f"zły kształt wyjścia modelu: {arr.shape}")
    # (4+nc, N) -> transpozycja; rozróżnia wymiar klas (<= 4+len(names))
    if arr.shape[0] <= 4 + len(names) and arr.shape[1] != 4 + len(names):
        arr = arr.T
    if arr.shape[1] < 5:
        raise ValueError(f"za mało kolumn wyjścia modelu: {arr.shape}")
    dets = []
    for row in arr:
        scores = row[4:4 + len(names)]
        cls = int(np.argmax(scores))
        conf = float(scores[cls])
        cx, cy, bw, bh = (float(v) for v in row[:4])
        if not all(math.isfinite(v) for v in (cx, cy, bw, bh, conf)):
            continue
        if conf < min_confidence or bw <= 0 or bh <= 0:
            continue
        x1 = (cx - bw / 2 - pad_x) / scale
        y1 = (cy - bh / 2 - pad_y) / scale
        x2 = (cx + bw / 2 - pad_x) / scale
        y2 = (cy + bh / 2 - pad_y) / scale
        bbox = [min(max(x1, 0.0), float(frame_w)),
                min(max(y1, 0.0), float(frame_h)),
                min(max(x2, 0.0), float(frame_w)),
                min(max(y2, 0.0), float(frame_h))]
        if bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
            continue
        dets.append((names[cls], conf, bbox))
    return nms(dets, iou_threshold)


class OnnxYoloDetector:
    """Adapter sesji ONNX Runtime (CPU fallback; providers z configu)."""

    source = "yolo_onnx"

    def __init__(self, session, input_size=640, min_confidence=0.25,
                 iou_threshold=0.45, class_names=None):
        if session is None:
            raise ValueError("OnnxYoloDetector wymaga sesji")
        self.session = session
        self.input_size = int(input_size)
        self.min_confidence = float(min_confidence)
        self.iou_threshold = float(iou_threshold)
        self.class_names = class_names
        inputs = session.get_inputs() if hasattr(session, "get_inputs") \
            else []
        self.input_name = inputs[0].name if inputs else "images"

    def detect(self, frame_bgr):
        import numpy as np
        img = np.asarray(frame_bgr)
        tensor, scale, pad_x, pad_y = letterbox(img, self.input_size)
        outputs = self.session.run(None, {self.input_name: tensor})
        if not outputs:
            raise ValueError("model ONNX nie zwrócił wyjścia")
        return postprocess(outputs[0], img.shape[1], img.shape[0],
                           scale, pad_x, pad_y,
                           min_confidence=self.min_confidence,
                           iou_threshold=self.iou_threshold,
                           class_names=self.class_names)


class RknnYoloDetector:
    """Adapter RKNN (NPU RK3588). Runtime wstrzykiwany; na hoście brak
    rknn-toolkit-lite2 = jawne unavailable w węźle, nie cichy fallback
    udający NPU. Wejście RKNN: NHWC uint8 RGB po letterboxie."""

    source = "yolo_rknn"

    def __init__(self, runtime, input_size=640, min_confidence=0.25,
                 iou_threshold=0.45, class_names=None):
        if runtime is None:
            raise ValueError("RknnYoloDetector wymaga runtime RKNN")
        self.runtime = runtime
        self.input_size = int(input_size)
        self.min_confidence = float(min_confidence)
        self.iou_threshold = float(iou_threshold)
        self.class_names = class_names

    def detect(self, frame_bgr):
        import numpy as np
        img = np.asarray(frame_bgr)
        tensor, scale, pad_x, pad_y = letterbox(img, self.input_size)
        nhwc = np.ascontiguousarray(
            (tensor.transpose(0, 2, 3, 1) * 255.0).astype(np.uint8))
        outputs = self.runtime.inference(inputs=[nhwc])
        if not outputs:
            raise ValueError("model RKNN nie zwrócił wyjścia")
        return postprocess(outputs[0], img.shape[1], img.shape[0],
                           scale, pad_x, pad_y,
                           min_confidence=self.min_confidence,
                           iou_threshold=self.iou_threshold,
                           class_names=self.class_names)


def make_onnx_session(model_path, providers=None):
    """Sesja ONNX Runtime; CPU zawsze jako fallback providerów."""
    import onnxruntime as ort  # opcjonalna zależność runtime SBC
    wanted = list(providers or ["CPUExecutionProvider"])
    available = ort.get_available_providers()
    chosen = [p for p in wanted if p in available]
    if "CPUExecutionProvider" in available and \
            "CPUExecutionProvider" not in chosen:
        chosen.append("CPUExecutionProvider")
    if not chosen:
        raise RuntimeError(f"brak providerów ONNX: chciane={wanted} "
                           f"dostępne={available}")
    return ort.InferenceSession(model_path, providers=chosen)


def make_rknn_runtime(model_path):
    """Runtime RKNNLite (RK3588). Błąd = unavailable, bez udawania."""
    from rknnlite.api import RKNNLite  # tylko na RK3588
    runtime = RKNNLite()
    if runtime.load_rknn(model_path) != 0:
        raise RuntimeError(f"load_rknn nieudane: {model_path}")
    if runtime.init_runtime() != 0:
        raise RuntimeError("init_runtime RKNN nieudane (NPU niedostępne?)")
    return runtime
