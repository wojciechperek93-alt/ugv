"""Źródło klatek kamery: RTSP / USB (OpenCV) albo temat ROS.

Czysta logika wyboru źródła testowana na hoście; cv2 importowane
leniwie tylko przy otwarciu kamery (na hoście brak cv2 = jawny błąd,
nie udawana klatka). Grabber trzyma wyłącznie najnowszą klatkę:
zaległy bufor RTSP nie może karmić detekcji historycznym obrazem
(P0-B) — konsument dostaje klatkę ze stemplem monotonicznym pobrania,
a brak nowej klatki przez frame_timeout_s jest błędem źródła.
"""
import threading
import time


def parse_camera_source(source_mode, camera_url="", camera_index=-1):
    """(mode, url, index) -> ('ros', None) | ('rtsp', url) | ('usb', idx).

    Rzuca ValueError przy niekompletnej konfiguracji — węzeł raportuje
    wtedy unavailable z powodem zamiast cichego braku obrazu.
    """
    mode = str(source_mode or "ros").strip().lower()
    if mode == "ros":
        return "ros", None
    if mode == "rtsp":
        url = str(camera_url or "").strip()
        if not url.lower().startswith(("rtsp://", "rtsps://")):
            raise ValueError(
                "source_mode=rtsp wymaga camera_url rtsp://... "
                "(poświadczenia tylko w configu SBC, nie w repo)")
        return "rtsp", url
    if mode == "usb":
        try:
            idx = int(camera_index)
        except (TypeError, ValueError):
            idx = -1
        if idx < 0:
            raise ValueError("source_mode=usb wymaga camera_index >= 0")
        return "usb", idx
    raise ValueError(f"nieznany source_mode={mode!r} (ros|rtsp|usb)")


class LatestFrameGrabber:
    """Wątek pobierania klatek; tylko najnowsza, ze stemplem pobrania.

    capture_factory(target) -> obiekt z read() -> (ok, frame) i
    release(); domyślnie cv2.VideoCapture. Wstrzykiwalny do testów.
    Błędy odczytu liczone; reconnect po reconnect_delay_s. Klatka
    starsza niż frame_timeout_s jest zgłaszana jako brak (None),
    żeby bramka świeżości zamknęła się zamiast ufać zamrożeniu.
    """

    def __init__(self, target, capture_factory=None,
                 frame_timeout_s=2.0, reconnect_delay_s=2.0,
                 clock=time.monotonic):
        self.target = target
        self._factory = capture_factory or self._cv2_capture
        self.frame_timeout_s = float(frame_timeout_s)
        self.reconnect_delay_s = float(reconnect_delay_s)
        self._clock = clock
        self._lock = threading.Lock()
        self._frame = None
        self._frame_t = None
        self._seq = 0
        self.read_errors = 0
        self.reconnects = 0
        self.last_error = None
        self._stop = threading.Event()
        self._thread = None

    @staticmethod
    def _cv2_capture(target):
        import cv2  # opcjonalna zależność runtime SBC
        cap = cv2.VideoCapture(target)
        # minimalny bufor: nie karmić detekcji zaległymi klatkami RTSP
        try:
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        except Exception:
            pass
        return cap

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(
                target=self._run, name="ugv-camera-grabber", daemon=True)
            self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def latest(self, after_seq=0):
        """(seq, frame, frame_t) najnowszej świeżej klatki albo None.

        after_seq: konsument podaje ostatni widziany seq; ta sama
        klatka nie jest przetwarzana drugi raz jako 'nowa'.
        """
        with self._lock:
            if self._frame is None or self._seq <= after_seq:
                return None
            if self._clock() - self._frame_t > self.frame_timeout_s:
                return None
            return self._seq, self._frame, self._frame_t

    def _run(self):
        while not self._stop.is_set():
            cap = None
            try:
                cap = self._factory(self.target)
                while not self._stop.is_set():
                    ok, frame = cap.read()
                    if not ok or frame is None:
                        raise IOError("odczyt klatki kamery nieudany")
                    with self._lock:
                        self._frame = frame
                        self._frame_t = self._clock()
                        self._seq += 1
            except Exception as exc:  # źródło padło: reconnect, nie cisza
                self.read_errors += 1
                self.last_error = str(exc)
                self.reconnects += 1
                self._stop.wait(self.reconnect_delay_s)
            finally:
                if cap is not None:
                    try:
                        cap.release()
                    except Exception:
                        pass
