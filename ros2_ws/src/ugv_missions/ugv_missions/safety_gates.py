"""Bramki bezpieczeństwa AUTO (M3/Q3): geofence, lokalizacja, skan, energia.

Czysta logika hosta. Brak konfiguracji obszaru / nieaktualna lokalizacja /
brak świeżego skanu / nieznana lub niska energia = fail-closed dla AUTO.
Nie zastępuje sprzętowego zabezpieczenia ani fizycznych pomiarów (TBD).
"""
import math


def _dist_point_segment(p, a, b):
    px, py = p; ax, ay = a; bx, by = b
    dx, dy = bx - ax, by - ay
    if dx == dy == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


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
    """Stan bramek AUTO; check() zwraca (ok, powód)."""

    def __init__(self, geofence=None, reserve_pct=30.0,
                 localization_max_age_s=2.0, scan_max_age_s=1.0,
                 energy_max_age_s=10.0, max_position_jump_m=2.0):
        self.geofence = geofence or Geofence()
        self.reserve_pct = float(reserve_pct)
        self.localization_max_age_s = float(localization_max_age_s)
        self.scan_max_age_s = float(scan_max_age_s)
        self.energy_max_age_s = float(energy_max_age_s)
        self.max_position_jump_m = float(max_position_jump_m)
        self.position = None; self.position_t = None
        self.scan_t = None
        self.battery_pct = None; self.battery_t = None
        self.position_jump = False

    def update_localization(self, x, y, now):
        if not (math.isfinite(x) and math.isfinite(y)):
            self.position = None; self.position_t = None
            return False
        if self.position is not None and self.position_t is not None \
                and now - self.position_t <= self.localization_max_age_s:
            if math.hypot(x - self.position[0], y - self.position[1]) \
                    > self.max_position_jump_m:
                self.position_jump = True
        self.position = (float(x), float(y)); self.position_t = float(now)
        return not self.position_jump

    def acknowledge_position(self):
        """Operator potwierdza pozycję po skoku (jawna akcja, nie auto)."""
        self.position_jump = False

    def update_scan(self, now):
        self.scan_t = float(now)

    def update_energy(self, pct, now):
        if pct is None or not math.isfinite(pct):
            self.battery_pct = None; self.battery_t = None
            return
        self.battery_pct = float(pct); self.battery_t = float(now)

    def localization_ok(self, now):
        return (self.position is not None and self.position_t is not None
                and not self.position_jump
                and now - self.position_t <= self.localization_max_age_s
                and self.geofence.point_ok(*self.position))

    def scan_ok(self, now):
        return self.scan_t is not None and now - self.scan_t <= self.scan_max_age_s

    def energy_ok(self, now):
        return (self.battery_pct is not None and self.battery_t is not None
                and now - self.battery_t <= self.energy_max_age_s
                and self.battery_pct >= self.reserve_pct)

    def check(self, now, waypoints=None):
        if not self.geofence.configured:
            return False, "geofence_nieskonfigurowany"
        if not self.localization_ok(now):
            return False, "lokalizacja_nieaktualna_lub_poza_obszarem"
        if not self.scan_ok(now):
            return False, "brak_swiezego_skanu"
        if not self.energy_ok(now):
            return False, "energia_ponizej_rezerwy_lub_nieznana"
        if waypoints is not None and not self.geofence.route_ok(
                waypoints, current=self.position):
            return False, "trasa_poza_obszarem"
        return True, ""
