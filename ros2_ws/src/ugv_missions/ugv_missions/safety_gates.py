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
  nie otwiera bramki. Próbka `+Inf` to brak
  odbicia w zasięgu (wolne daleko) i jest poprawna; `NaN`, `-Inf`,
  zero, wartości ujemne i skończone spoza [range_min, range_max]
  zamykają bramkę (fail-closed). Utrata sektora (mniej próbek niż
  wynika z kątów, zawężone/przesunięte pokrycie kątowe albo zmiana
  frame_id względem pierwszego przyjętego skanu) też zamyka bramkę.

Geometria strefy STOP (Codex 05): ta sama co PolygonStop
collision_monitora Nav2 (nav2_params.yaml) — prostokąt
x -0,55..0,65, y -0,55..0,55 w base_footprint, min_points=4.
Nav2 widzi ją tylko na torze /cmd_vel; teleop /cmd_vel_teleop omijał
monitor, a bramka badała wyłącznie świeżość skanu. Dlatego zgoda
kierunkowa (przód/tył/obrót) liczona jest tutaj ze świeżego skanu
i egzekwowana w moście na każdej komendzie SBC. Wymiary strefy są
TBD do pomiaru obrysu (ustalenie 23) — zmiana w nav2_params.yaml
wymaga tej samej zmiany tutaj.
  sam znacznik czasu odbioru nie wystarcza. Próbka `+Inf` to brak
  odbicia w zasięgu (wolne daleko) i jest poprawna; `NaN`, `-Inf`,
  zero, wartości ujemne i skończone spoza [range_min, range_max]
  zamykają bramkę (fail-closed). Utrata sektora (mniej próbek niż
  wynika z kątów, zawężone/przesunięte pokrycie kątowe albo zmiana
  frame_id względem pierwszego przyjętego skanu) też zamyka bramkę.
"""
import math

# PolygonStop z nav2_params.yaml (collision_monitor), base_footprint.
STOP_POLYGON = ((0.65, 0.55), (0.65, -0.55), (-0.55, -0.55), (-0.55, 0.55))
STOP_MIN_POINTS = 4  # min_points PolygonStop


def _in_stop_polygon(x, y):
    xs = [p[0] for p in STOP_POLYGON]; ys = [p[1] for p in STOP_POLYGON]
    return min(xs) <= x <= max(xs) and min(ys) <= y <= max(ys)


def stop_zone_blocked(points, vx, omega):
    """True, gdy >=STOP_MIN_POINTS punktów skanu (base_footprint) leży
    w strefie STOP na torze żądanego ruchu: vx>0 przód (x>=0), vx<0
    tył (x<=0), omega!=0 obrót (cała strefa — obrys zamiata prostokąt).
    Ruch łukowy wymaga wolnego przodu/tyłu i obrotu (jak STOP Nav2).
    Komenda zerowa nie jest blokowana; zła komenda/punkty = blokada."""
    if not (_finite_number(vx) and _finite_number(omega)):
        return True
    if vx == 0 and omega == 0:
        return False
    try:
        pts = [(float(x), float(y)) for x, y in points]
    except (TypeError, ValueError):
        return True
    if any(not (math.isfinite(x) and math.isfinite(y)) for x, y in pts):
        return True
    inside = [(x, y) for x, y in pts if _in_stop_polygon(x, y)]
    if omega != 0 and len(inside) >= STOP_MIN_POINTS:
        return True
    if vx > 0 and sum(1 for x, _ in inside if x >= 0) >= STOP_MIN_POINTS:
        return True
    if vx < 0 and sum(1 for x, _ in inside if x <= 0) >= STOP_MIN_POINTS:
        return True
    return False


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
                 detection_frame_max_age_s=2.0,
                 detection_capture_max_age_s=2.0,
                 detection_inference_max_age_s=2.0,
                 detection_max_consecutive_errors=3):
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
        self.detection_capture_max_age_s = float(
            detection_capture_max_age_s)
        self.detection_inference_max_age_s = float(
            detection_inference_max_age_s)
        self.detection_max_consecutive_errors = int(
            detection_max_consecutive_errors)
        self._detector_session = None
        self._retired_detectors = set()
        self._detector_seq = self._detector_stamp_ns = 0
        self.detection_status = None; self.detection_status_t = None
        self.detection_frame_age_s = None
        self.detection_capture_age_s = None
        self.detection_inference_age_s = None
        self.detection_consecutive_errors = None
        self.position = None; self.position_t = None
        self.scan_t = None
        # Geometria ostatniego ważnego skanu w base_footprint:
        # punkty + pokrycie kątowe; None = brak danych = stop (Codex 05).
        self.scan_points = None
        self.scan_angles = None  # (angle_min, angle_max) w base_footprint
        # Pokrycie pierwszego przyjętego skanu (frame, angle_min,
        # angle_max, angle_increment, liczba próbek): punkt odniesienia
        # do wykrywania utraty sektora w kolejnych skanach.
        self._scan_coverage = None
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

    @staticmethod
    def _range_ok(value, range_min, range_max):
        """Jedna próbka ranges.

        +Inf = brak odbicia w zasięgu czujnika (wolne daleko) — jedyna
        dopuszczalna wartość nieskończona. NaN, -Inf, zero, ujemne,
        bool/tekst i skończone spoza [range_min, range_max] są błędem
        źródła i zamykają bramkę; w szczególności zero nie jest
        traktowane jako wolne, nawet przy range_min == 0.
        """
        if isinstance(value, bool) \
                or not isinstance(value, (int, float)):
            return False
        if math.isinf(value):
            return value > 0
        return (math.isfinite(value) and value > 0
                and range_min <= value <= range_max)

    def _scan_coverage_of(self, scan=None, **fields):
        """Walidacja LaserScan; zwraca pokrycie albo None.

        ranges niepuste, próbki wg _range_ok, spójne kąty i liczba
        próbek (brakujący sektor = za mało próbek na zadeklarowany
        zakres kątów), niepusty frame_id."""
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
            return None
        if self.expected_scan_frame is not None \
                and frame_id != self.expected_scan_frame:
            return None
        if not all(_finite_number(v) for v in
                   (angle_min, angle_max, angle_increment,
                    range_min, range_max)):
            return None
        if angle_max <= angle_min or angle_increment <= 0:
            return None
        if range_min < 0 or range_max <= range_min:
            return None
        if isinstance(ranges, (str, bytes)) or ranges is None:
            return None
        try:
            values = list(ranges)
        except TypeError:
            return None
        if not values:
            return None
        expected = int(round((angle_max - angle_min) / angle_increment)) + 1
        if abs(len(values) - expected) > 1:
            return None
        if not all(self._range_ok(v, range_min, range_max)
                   for v in values):
            return None
        return (frame_id, float(angle_min), float(angle_max),
                float(angle_increment), len(values))

    def validate_scan(self, scan=None, **fields):
        """Czy pojedynczy LaserScan jest poprawny (bez historii)."""
        return self._scan_coverage_of(scan, **fields) is not None

    def _sector_lost(self, coverage):
        """Czy pokrycie skanu skurczyło się względem przyjętego.

        Tolerancja na jitter sterownika (zmienna liczba próbek na
        obrót): max(2 kroki kątowe, 5% zakresu) na krawędź i
        max(2, 20%) próbek. Powyżej tego zawężenie/przesunięcie
        zakresu, spadek liczby próbek (grubszy krok) albo zmiana
        frame_id to utrata sektora. Skan samych +Inf NIE jest tu
        odrzucany: na otwartej przestrzeni brak odbić jest poprawny
        i nieodróżnialny od martwego sektora raportującego +Inf —
        to ograniczenie trzeba potwierdzić na rzeczywistym
        sterowniku (jak raportuje brak danych), patrz PR.
        """
        if self._scan_coverage is None:
            return False
        frame0, min0, max0, inc0, count0 = self._scan_coverage
        frame, angle_min, angle_max, _inc, count = coverage
        if frame != frame0:
            return True
        tol = max(2.0 * inc0, 0.05 * (max0 - min0))
        if angle_min > min0 + tol or angle_max < max0 - tol:
            return True
        return count < count0 - max(2, math.ceil(0.20 * count0))

    def _remember_coverage(self, coverage):
        """Zapamiętaj pokrycie odniesienia; poszerzaj je tylko o
        ekspansję większą niż tolerancja jittera, żeby pojedynczy
        szerszy skan nie zamykał bramki kolejnym normalnym."""
        if self._scan_coverage is None:
            self._scan_coverage = coverage
            return
        frame0, min0, max0, inc0, count0 = self._scan_coverage
        frame, angle_min, angle_max, inc, count = coverage
        tol = max(2.0 * inc0, 0.05 * (max0 - min0))
        self._scan_coverage = (
            frame0,
            angle_min if angle_min < min0 - tol else min0,
            angle_max if angle_max > max0 + tol else max0,
            min(inc0, inc),
            count if count > count0 + max(2, math.ceil(0.20 * count0))
            else count0)

    def update_scan(self, scan=None, now=None, stamp=_NO_STAMP,
                    scan_offset=None, **fields):
        """Przyjmij skan tylko po walidacji treści i stempla pomiaru.

        Sam czas odbioru (stary kontrakt update_scan(now)) jest
        odrzucany. Nieprawidłowa treść kasuje poprzedni skan
        (fail-closed od razu); stary stempel go nie odświeża.

        scan_offset=(x, y, yaw): położenie ramki skanu w base_footprint
        (węzeł: TF base_footprint <- frame skanu). Bez poprawnego
        offsetu świeżość skanu działa jak dotąd, ale geometria jest
        nieznana i motion_clear() zamyka ruch (fail-closed, Codex 05).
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
        coverage = self._scan_coverage_of(scan, **fields)
        if coverage is None:
            self.scan_t = None
            self.scan_points = None; self.scan_angles = None
            return False
        if self._stamp_age(stamp, now, self.scan_max_age_s) is None:
            return False
        if self.scan_t is not None and float(stamp) < self.scan_t:
            return False
        if self._sector_lost(coverage):
            # Świeży skan bez sektora: nie zostawiaj bramki otwartej
            # na poprzednim, pełnym skanie (też geometrii strefy STOP).
            self.scan_t = None
            self.scan_points = None; self.scan_angles = None
            return False
        self._remember_coverage(coverage)
        self.scan_t = float(stamp)
        self.scan_points, self.scan_angles = self._scan_geometry(
            scan, fields, scan_offset)
        return True

    def _scan_geometry(self, scan, fields, scan_offset):
        """Punkty skanu w base_footprint + pokrycie kątowe albo
        (None, None), gdy offsetu brak/jest zły (geometria nieznana)."""
        try:
            ox, oy, oyaw = scan_offset
        except (TypeError, ValueError):
            return None, None
        if not all(_finite_number(v) for v in (ox, oy, oyaw)):
            return None, None
        ranges = list(self._scan_field(scan, "ranges", fields))
        angle_min = float(self._scan_field(scan, "angle_min", fields))
        angle_max = float(self._scan_field(scan, "angle_max", fields))
        inc = float(self._scan_field(scan, "angle_increment", fields))
        cos_y, sin_y = math.cos(oyaw), math.sin(oyaw)
        points = []
        for i, r in enumerate(ranges):
            if isinstance(r, float) and math.isinf(r):
                continue  # +Inf: brak odbicia (Codex 15), nie przeszkoda
            a = angle_min + i * inc
            px, py = float(r) * math.cos(a), float(r) * math.sin(a)
            points.append((ox + px * cos_y - py * sin_y,
                           oy + px * sin_y + py * cos_y))
        return points, (angle_min + oyaw, angle_max + oyaw)

    @staticmethod
    def _covers(angles, targets):
        """Czy przedział kątowy skanu obejmuje wszystkie kąty docelowe
        (z zawijaniem co 2pi; skan 360° obejmuje wszystko)."""
        if angles is None:
            return False
        lo, hi = angles
        if hi - lo >= 2 * math.pi - 1e-9:
            return True
        for t in targets:
            if not any(lo - 1e-9 <= t + k * 2 * math.pi <= hi + 1e-9
                       for k in (-1, 0, 1)):
                return False
        return True

    def motion_clear(self, vx, omega, now):
        """(ok, powód): czy świeży skan dowodzi wolnego toru ruchu
        (vx, omega) wg strefy STOP Nav2. Brak/przeterminowanie skanu,
        nieznana geometria (brak TF ramki skanu), brak pokrycia
        kątowego kierunku albo przeszkoda w strefie = stop."""
        if not (_finite_number(vx) and _finite_number(omega)):
            return False, "zla_komenda_ruchu"
        if vx == 0 and omega == 0:
            return True, ""
        if not self.scan_ok(now) or self.scan_points is None:
            return False, "brak_geometrii_swiezego_skanu"
        # Pokrycie: narożniki strefy STOP w kierunku ruchu; obrót
        # wymaga dowodu dookoła (przód/boki/tył), nie tylko przodu.
        front = math.atan2(0.55, 0.65); rear = math.atan2(0.55, 0.55)
        if vx > 0 and not self._covers(self.scan_angles, (-front, front)):
            return False, "skan_bez_pokrycia_przodu"
        if vx < 0 and not self._covers(
                self.scan_angles, (math.pi - rear, math.pi + rear)):
            return False, "skan_bez_pokrycia_tylu"
        if omega != 0 and not self._covers(
                self.scan_angles,
                (-front, front, math.pi / 2, -math.pi / 2,
                 math.pi - rear, math.pi + rear)):
            return False, "skan_bez_pokrycia_obrotu"
        if stop_zone_blocked(self.scan_points, vx, omega):
            return False, "przeszkoda_w_strefie_stop"
        return True, ""

    def clearance(self, now):
        """Zgoda kierunkowa dla mostu: {forward, reverse, rotate}."""
        return {"forward": self.motion_clear(1.0, 0.0, now)[0],
                "reverse": self.motion_clear(-1.0, 0.0, now)[0],
                "rotate": self.motion_clear(0.0, 1.0, now)[0]}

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
    def update_detection_message(self, data, now, ros_now_ns):
        """Age at publication plus transit time. Never refresh a repeated sample."""
        def reject():
            return self.update_detection_coverage(None, now)

        if not isinstance(data, dict):
            return reject()
        stamp = data.get("status_stamp_ns")
        seq = data.get("status_seq")
        session = data.get("session_id")
        if (type(stamp) is not int or type(seq) is not int or seq <= 0
                or not isinstance(session, str) or not session
                or session in self._retired_detectors
                or not self._detector_stamp_ns < stamp <= ros_now_ns
                or ros_now_ns - stamp > self.detection_status_max_age_s * 1e9):
            return reject()
        if session == self._detector_session:
            if seq <= self._detector_seq:
                return reject()
        elif self._detector_session is not None:
            self._retired_detectors.add(self._detector_session)
        self._detector_session = session
        self._detector_stamp_ns = stamp
        self._detector_seq = seq
        transit = (ros_now_ns - stamp) / 1e9
        return self.update_detection_coverage(
            data.get("detection"), now - transit,
            last_frame_age_s=data.get("last_frame_age_s"),
            capture_age_s=data.get("capture_age_s"),
            inference_age_s=data.get("inference_age_s"),
            consecutive_errors=data.get("consecutive_errors")) and self.detection_ok(now)

    def update_detection_coverage(self, status, now,
                                  last_frame_age_s=None,
                                  capture_age_s=None,
                                  inference_age_s=None,
                                  consecutive_errors=None):
        """Status detekcji + trzy czasy niezaleznie (Codex 04 + P0-B).

        Odbior klatki (last_frame_age_s), wykonanie zdjecia
        (capture_age_s) i ostatnia poprawna inferencja
        (inference_age_s) musza byc znane i swieze; bledy dekodowania/
        modelu pod rzad (consecutive_errors) zamykaja bramke.
        Brak ktoregokolwiek pola = zamknieta (fail-closed), takze
        dla statusu ze starego wezla bez nowych pol.
        """
        def age(v):
            return float(v) if _finite_number(v) and float(v) >= 0 \
                else None
        if not _finite_number(now):
            self.detection_status = None; self.detection_status_t = None
            self.detection_frame_age_s = None
            self.detection_capture_age_s = None
            self.detection_inference_age_s = None
            self.detection_consecutive_errors = None
            return False
        self.detection_status = str(status).strip().lower() \
            if isinstance(status, str) else None
        self.detection_status_t = float(now)
        self.detection_frame_age_s = age(last_frame_age_s)
        self.detection_capture_age_s = age(capture_age_s)
        self.detection_inference_age_s = age(inference_age_s)
        self.detection_consecutive_errors = int(consecutive_errors) \
            if _finite_number(consecutive_errors) \
            and float(consecutive_errors) >= 0 \
            and float(consecutive_errors).is_integer() else None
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
        # Kazdy wiek starzeje sie od chwili statusu.
        for value, limit in (
                (self.detection_frame_age_s,
                 self.detection_frame_max_age_s),
                (self.detection_capture_age_s,
                 self.detection_capture_max_age_s),
                (self.detection_inference_age_s,
                 self.detection_inference_max_age_s)):
            if value is None:
                return False
            if value + max(0.0, status_age) > limit:
                return False
        if self.detection_consecutive_errors is None or \
                self.detection_consecutive_errors \
                >= self.detection_max_consecutive_errors:
            return False
        return True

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
