"""Bramki bezpieczeństwa AUTO (M3/Q3): geofence, lokalizacja, skan, energia,
pokrycie detekcji osoba/zwierzę (Codex 04).

Czysta logika hosta. Brak konfiguracji obszaru / nieaktualna lokalizacja /
brak świeżego, poprawnego skanu / nieznana lub niska energia / brak
pokrycia detekcji (model niedostępny, brak świeżej klatki, status
nieaktualny) = fail-closed dla AUTO. Nie zastępuje sprzętowego
zabezpieczenia ani fizycznych pomiarów (TBD).

Kontrakty wejść (wszystkie czasy w tej samej domenie zegara co `now`,
w węźle ROS przeliczane na monotonic wg wieku stempla pomiaru):
- energia: BatteryState.percentage w zakresie 0..1 (NIE procent 0..100;
  wartości >1, np. 2.0 albo 200, są odrzucane jako błąd źródła);
- TF/lokalizacja: pozycja + stempel pomiaru TF — stary stempel nie
  odświeża lokalizacji, nawet jeśli wiadomość właśnie przyszła;
- skan: pełny LaserScan (ranges, kąty, zakres, frame_id, stempel),
  sam znacznik czasu odbioru nie wystarcza;
- detekcja: status /ugv/detection_status węzła detekcji ("ready" tylko
  z załadowanym modelem; "mock"/"unavailable" to NIE pokrycie w REAL)
  wraz z wiekiem ostatniej klatki — sam status bez świeżej klatki
  nie otwiera bramki.
"""
import math


def _dist_point_segment(p, a, b):
    px, py = p; ax, ay = a; bx, by = b
    dx, dy = bx - ax, by - ay
    if dx == dy == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


_NO_STAMP = object()  # brak argumentu != jawny brak stempla pomiaru (None)


def _finite_number(value):
    return (not isinstance(value, bool)
            and isinstance(value, (int, float))
            and math.isfinite(value))


def effective_require_gates(require_gates, use_sim_time):
    """Bramki AUTO są niewyłączalne w REAL.

    Parametr require_gates=false jest honorowany wyłącznie w symulacji
    (use_sim_time=true). Na prawdziwym pojeździe zwraca zawsze True,
    niezależnie od konfiguracji/launch argumentów.
    """
    if not use_sim_time:
        return True
    return bool(require_gates)


def effective_require_detection_coverage(require_detection, use_sim_time):
    """Pokrycie detekcji osoba/zwierzę jest niewyłączalne w REAL (04).

    Bez modelu (pusty model_path), kamery albo świeżego statusu detekcji
    AUTO nie dostaje zgody na ruch. Parametr false jest honorowany
    wyłącznie w symulacji (use_sim_time=true), jak require_gates.
    """
    if not use_sim_time:
        return True
    return bool(require_detection)


class Geofence:
    """Wielokąt obszaru pracy w układzie mapy + margines i promień pojazdu."""

    def __init__(self, polygon=None, margin_m=0.5, vehicle_radius_m=0.45):
        self.polygon = []
        if polygon:
            pts = [(float(x), float(y)) for x, y in polygon]
            if len(pts) >= 3 and all(math.isfinite(v) for p in pts for v in p):
                self.polygon = pts
        self.margin_m = max(0.0, float(margin_m))
        self.vehicle_radius_m = max(0.0, float(vehicle_radius_m))

    @property
    def configured(self):
        return len(self.polygon) >= 3

    @property
    def clearance(self):
        return self.margin_m + self.vehicle_radius_m

    def _inside(self, x, y):
        inside = False
        pts = self.polygon
        for i in range(len(pts)):
            x1, y1 = pts[i]; x2, y2 = pts[(i + 1) % len(pts)]
            if (y1 > y) != (y2 > y):
                xin = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
                if x < xin:
                    inside = not inside
        return inside

    def point_ok(self, x, y):
        if not self.configured or not (math.isfinite(x) and math.isfinite(y)):
            return False
        if not self._inside(x, y):
            return False
        pts = self.polygon
        return all(_dist_point_segment((x, y), pts[i], pts[(i + 1) % len(pts)])
                   >= self.clearance for i in range(len(pts)))

    def segment_ok(self, a, b, step_m=0.25):
        if not (self.point_ok(*a[:2]) and self.point_ok(*b[:2])):
            return False
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        n = max(1, int(length / max(0.05, step_m)) + 1)
        return all(self.point_ok(a[0] + (b[0] - a[0]) * i / n,
                                 a[1] + (b[1] - a[1]) * i / n)
                   for i in range(n + 1))

    def route_ok(self, waypoints, current=None):
        if not self.configured or not waypoints:
            return False
        pts = ([current] if current else []) + list(waypoints)
        if any(not self.point_ok(p[0], p[1]) for p in pts):
            return False
        return all(self.segment_ok(pts[i], pts[i + 1])
                   for i in range(len(pts) - 1))


class SafetyGates:
    """Stan bramek AUTO; check() zwraca (ok, powód). Fail-closed."""

    def __init__(self, geofence=None, reserve_pct=30.0,
                 localization_max_age_s=2.0, scan_max_age_s=1.0,
                 energy_max_age_s=10.0, max_position_jump_m=2.0,
                 expected_scan_frame=None, clock_skew_s=0.5,
                 require_detection=False, allow_mock_detection=False,
                 detection_status_max_age_s=5.0,
                 detection_frame_max_age_s=5.0):
        self.geofence = geofence or Geofence()
        # Rezerwa w procentach (30 = 30%); wejście energii to ułamek 0..1.
        self.reserve_pct = float(reserve_pct)
        self.localization_max_age_s = float(localization_max_age_s)
        self.scan_max_age_s = float(scan_max_age_s)
        self.energy_max_age_s = float(energy_max_age_s)
        self.max_position_jump_m = float(max_position_jump_m)
        self.expected_scan_frame = expected_scan_frame or None
        self.clock_skew_s = max(0.0, float(clock_skew_s))
        # Pokrycie detekcji (04): domyślnie czysta logika nie wymaga
        # (testy/symulacja jawnie włączają); węzeł w REAL wymusza True
        # przez effective_require_detection_coverage.
        self.require_detection = bool(require_detection)
        # Mock to pokrycie wyłącznie w symulacji (jawny opt-in węzła).
        self.allow_mock_detection = bool(allow_mock_detection)
        self.detection_status_max_age_s = float(detection_status_max_age_s)
        self.detection_frame_max_age_s = float(detection_frame_max_age_s)
        self.detection_status = None; self.detection_status_t = None
        self.detection_frame_age_s = None
        self.position = None; self.position_t = None
        self.scan_t = None
        self.battery_pct = None; self.battery_t = None
        self.position_jump = False

    # --- świeżość ------------------------------------------------------
    def _stamp_age(self, stamp, now, max_age_s):
        """Wiek pomiaru albo None, gdy stempel/now złe, z przyszłości
        (ponad tolerancję zegara) albo starsze niż max_age_s."""
        if not (_finite_number(stamp) and _finite_number(now)):
            return None
        age = float(now) - float(stamp)
        if age < -self.clock_skew_s or age > max_age_s:
            return None
        return max(0.0, age)

    def _fresh(self, stamp, now, max_age_s):
        return self._stamp_age(stamp, now, max_age_s) is not None

    # --- lokalizacja / TF ----------------------------------------------
    def update_tf(self, x, y, stamp, now):
        """Pozycja z TF wraz ze stemplem pomiaru TF.

        Stary (albo przyszły/nieprawidłowy) stempel NIE odświeża
        lokalizacji: poprzedni stan zostaje i starzeje się do blokady,
        a pozycja ze starego TF nie zastępuje świeżej.
        """
        if not (_finite_number(x) and _finite_number(y)):
            self.position = None; self.position_t = None
            return False
        if self._stamp_age(stamp, now, self.localization_max_age_s) is None:
            return False
        stamp = float(stamp)
        if self.position_t is not None and stamp < self.position_t:
            return False  # pomiar starszy od już przyjętego
        if self.position is not None and self.position_t is not None \
                and stamp - self.position_t <= self.localization_max_age_s:
            if math.hypot(x - self.position[0], y - self.position[1]) \
                    > self.max_position_jump_m:
                self.position_jump = True
        self.position = (float(x), float(y)); self.position_t = stamp
        return not self.position_jump

    def update_localization(self, x, y, now, stamp=_NO_STAMP):
        """Jak update_tf; bez stempla pomiar uznajemy za wykonany w `now`
        (tylko dla źródeł bez własnego stempla — węzeł ROS podaje TF stamp)."""
        return self.update_tf(x, y, now if stamp is _NO_STAMP else stamp, now)

    def acknowledge_position(self):
        """Operator potwierdza pozycję po skoku (jawna akcja, nie auto)."""
        self.position_jump = False

    # --- skan ------------------------------------------------------------
    @staticmethod
    def _scan_field(scan, name, fields):
        if name in fields:
            return fields[name]
        if isinstance(scan, dict):
            return scan.get(name)
        return getattr(scan, name, None)

    def validate_scan(self, scan=None, **fields):
        """Walidacja LaserScan: ranges niepuste, skończone i w zakresie
        [range_min, range_max], spójne kąty i liczba próbek, frame_id."""
        ranges = self._scan_field(scan, "ranges", fields)
        angle_min = self._scan_field(scan, "angle_min", fields)
        angle_max = self._scan_field(scan, "angle_max", fields)
        angle_increment = self._scan_field(scan, "angle_increment", fields)
        range_min = self._scan_field(scan, "range_min", fields)
        range_max = self._scan_field(scan, "range_max", fields)
        frame_id = self._scan_field(scan, "frame_id", fields)
        if frame_id is None:
            header = self._scan_field(scan, "header", fields)
            frame_id = (header.get("frame_id") if isinstance(header, dict)
                        else getattr(header, "frame_id", None))
        if not isinstance(frame_id, str) or not frame_id.strip():
            return False
        if self.expected_scan_frame is not None \
                and frame_id != self.expected_scan_frame:
            return False
        if not all(_finite_number(v) for v in
                   (angle_min, angle_max, angle_increment,
                    range_min, range_max)):
            return False
        if angle_max <= angle_min or angle_increment <= 0:
            return False
        if range_min < 0 or range_max <= range_min:
            return False
        if isinstance(ranges, (str, bytes)) or ranges is None:
            return False
        try:
            values = list(ranges)
        except TypeError:
            return False
        if not values:
            return False
        expected = int(round((angle_max - angle_min) / angle_increment)) + 1
        if abs(len(values) - expected) > 1:
            return False
        return all(_finite_number(v) and range_min <= v <= range_max
                   for v in values)

    def update_scan(self, scan=None, now=None, stamp=_NO_STAMP, **fields):
        """Przyjmij skan tylko po walidacji treści i stempla pomiaru.

        Sam czas odbioru (stary kontrakt update_scan(now)) jest
        odrzucany. Nieprawidłowa treść kasuje poprzedni skan
        (fail-closed od razu); stary stempel go nie odświeża.
        """
        if _finite_number(scan) and now is None:
            now, scan = scan, None  # legacy: brak treści = brak skanu
        explicit_no_stamp = stamp is None
        if stamp is _NO_STAMP:
            stamp = self._scan_field(scan, "stamp", fields)
            if stamp is None:
                stamp = now  # źródło bez stempla: tylko API hosta
        if explicit_no_stamp:
            return False  # węzeł: zerowy/brakujący stempel pomiaru
        if not self.validate_scan(scan, **fields):
            self.scan_t = None
            return False
        if self._stamp_age(stamp, now, self.scan_max_age_s) is None:
            return False
        if self.scan_t is not None and float(stamp) < self.scan_t:
            return False
        self.scan_t = float(stamp)
        return True

    # --- energia ---------------------------------------------------------
    def update_energy(self, percentage, now, stamp=_NO_STAMP):
        """BatteryState.percentage: ułamek 0..1, ze stemplem pomiaru.

        >1 (np. 2.0 albo 200%), <0, NaN/inf, brak wartości albo zły typ
        kasują stan energii (fail-closed). Stary stempel nie odświeża.
        """
        if not _finite_number(percentage) \
                or not (0.0 <= float(percentage) <= 1.0):
            self.battery_pct = None; self.battery_t = None
            return False
        if stamp is _NO_STAMP:
            stamp = now
        if self._stamp_age(stamp, now, self.energy_max_age_s) is None:
            return False
        if self.battery_t is not None and float(stamp) < self.battery_t:
            return False
        self.battery_pct = float(percentage) * 100.0
        self.battery_t = float(stamp)
        return True

    # --- pokrycie detekcji osoba/zwierzę (Codex 04) ----------------------
    def update_detection_coverage(self, status, now, last_frame_age_s=None):
        """Status węzła detekcji + wiek ostatniej klatki w chwili statusu.

        "ready" znaczy załadowany model; "unavailable" (np. pusty
        model_path), "mock" (poza symulacją), nieznany status, zły wiek
        klatki albo zły czas zamykają bramkę (fail-closed). Zwraca
        bieżącą ocenę pokrycia.
        """
        if not _finite_number(now):
            self.detection_status = None; self.detection_status_t = None
            self.detection_frame_age_s = None
            return False
        self.detection_status = str(status).strip().lower() \
            if isinstance(status, str) else None
        self.detection_status_t = float(now)
        self.detection_frame_age_s = float(last_frame_age_s) \
            if _finite_number(last_frame_age_s) \
            and float(last_frame_age_s) >= 0 else None
        return self.detection_ok(now)

    def detection_ok(self, now):
        if not self.require_detection:
            return True
        if not _finite_number(now) or self.detection_status_t is None:
            return False
        if self.detection_status == "ready":
            pass
        elif self.detection_status == "mock" \
                and self.allow_mock_detection:
            pass
        else:
            return False
        status_age = float(now) - self.detection_status_t
        if status_age < -self.clock_skew_s \
                or status_age > self.detection_status_max_age_s:
            return False
        if self.detection_frame_age_s is None:
            return False
        # Klatka starzeje się od chwili statusu, nie od teraz.
        frame_age = self.detection_frame_age_s + max(0.0, status_age)
        return frame_age <= self.detection_frame_max_age_s

    # --- ocena -----------------------------------------------------------
    def localization_ok(self, now):
        return (self.position is not None
                and not self.position_jump
                and self._fresh(self.position_t, now,
                                self.localization_max_age_s)
                and self.geofence.point_ok(*self.position))

    def scan_ok(self, now):
        return self._fresh(self.scan_t, now, self.scan_max_age_s)

    def energy_ok(self, now):
        return (self.battery_pct is not None
                and math.isfinite(self.battery_pct)
                and 0.0 <= self.battery_pct <= 100.0
                and self._fresh(self.battery_t, now, self.energy_max_age_s)
                and self.battery_pct >= self.reserve_pct)

    def check(self, now, waypoints=None):
        if not _finite_number(now):
            return False, "brak_czasu_oceny"
        if not self.geofence.configured:
            return False, "geofence_nieskonfigurowany"
        if not self.localization_ok(now):
            return False, "lokalizacja_nieaktualna_lub_poza_obszarem"
        if not self.scan_ok(now):
            return False, "brak_swiezego_skanu"
        if not self.energy_ok(now):
            return False, "energia_ponizej_rezerwy_lub_nieznana"
        if not self.detection_ok(now):
            return False, "brak_pokrycia_detekcji_osoba_zwierze"
        if waypoints is not None and not self.geofence.route_ok(
                waypoints, current=self.position):
            return False, "trasa_poza_obszarem"
        return True, ""
