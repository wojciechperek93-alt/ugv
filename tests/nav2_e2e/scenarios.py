#!/usr/bin/env python3
"""Definicje i czysta logika rozszerzonych scenariuszy Nav2 E2E.

Wszystkie miary sa syntetyczne. Geometria jest wspolna dla mapy,
raycastu /scan, syntetycznego pojazdu i oceny trajektorii, zeby test
nie porownywal ze soba roznych swiatow. Jeden model syntetyczny:
promien pojazdu 0.3 m (bramka misji, robot_radius kosztmap i ocena
calego sladu), margines geofence 0.5 m, geofence (-1,-2.4)-(7,2.4),
wiec bramka dopuszcza srodek w x[-0.2,6.2], y[-1.6,1.6]. Maska
keepout jest odsunieta od granicy geofence o margines bramki
i zapas sledzenia 0.2 m w osi korytarza (y) oraz o sam margines
w osi x, wiec twarda granica planowania srodka (maska pomniejszona
o robot_radius kosztmap, obrys liczony raz) to y[-1.4,1.4],
x[-0.2,6.2] -- wewnatrz bramki, z zapasem sledzenia 0.2 m w y.
Inflation planowania 0.70 m przekracza zasieg naroznika
PolygonStop 0.64 m, a nominalny korytarz objazdu y=+-1.15 m ma
0.25 m zapasu do granicy planowania i 0.45 m do bramki (E2E #11:
tor y=-1.15 z przestrzeleniem sledzenia do -1.2916 przy bramce
|y|<=1.2; zapas 0.05 m nie wystarczal). To nie jest pomiar fizycznego
pojazdu ani obnizenie produkcyjnych parametrow bezpieczenstwa.
"""
import html
import math
import os

# Oddzielna próba obrysu v5. Domyślna regresja G1 zachowuje swój model.
V5 = os.environ.get("NAV2_E2E_V5") == "1"
TRACK_M = 0.52 if V5 else 0.55

GEOFENCE = (-1.0, -2.4, 7.0, 2.4)  # xmin, ymin, xmax, ymax
VEHICLE_RADIUS_M = 0.50 if V5 else 0.3
FOOTPRINT_RADIUS_M = VEHICLE_RADIUS_M
GEOFENCE_MARGIN_M = 0.5
PLANNING_INFLATION_M = 0.95 if V5 else 0.70
ALLOWED_CENTER_BOUNDS = (
    GEOFENCE[0] + VEHICLE_RADIUS_M + GEOFENCE_MARGIN_M,
    GEOFENCE[1] + VEHICLE_RADIUS_M + GEOFENCE_MARGIN_M,
    GEOFENCE[2] - VEHICLE_RADIUS_M - GEOFENCE_MARGIN_M,
    GEOFENCE[3] - VEHICLE_RADIUS_M - GEOFENCE_MARGIN_M,
)  # (-0.2, -1.6, 6.2, 1.6) -- twarda bramka misji
# Zapas sledzenia trajektorii wzgledem bramki w osi korytarza (y).
# Maska keepout: wolny prostokat odsuniety od geofence o margines
# bramki + zapas sledzenia w y i o margines w x. Kosztmapa odejmuje
# robot_radius raz, wiec granica planowania srodka lezy wewnatrz
# bramki o zapas sledzenia w y, bez podwojnego liczenia obrysu.
TRACKING_RESERVE_M = 0.2
KEEPOUT_FREE_BOUNDS = (
    GEOFENCE[0] + GEOFENCE_MARGIN_M,
    GEOFENCE[1] + GEOFENCE_MARGIN_M + TRACKING_RESERVE_M,
    GEOFENCE[2] - GEOFENCE_MARGIN_M,
    GEOFENCE[3] - GEOFENCE_MARGIN_M - TRACKING_RESERVE_M,
)  # (-0.5, -1.7, 6.5, 1.7)
PLANNING_CENTER_BOUNDS = (
    KEEPOUT_FREE_BOUNDS[0] + VEHICLE_RADIUS_M,
    KEEPOUT_FREE_BOUNDS[1] + VEHICLE_RADIUS_M,
    KEEPOUT_FREE_BOUNDS[2] - VEHICLE_RADIUS_M,
    KEEPOUT_FREE_BOUNDS[3] - VEHICLE_RADIUS_M,
)  # (-0.2, -1.4, 6.2, 1.4)
SCAN_RANGE_MAX_M = 5.0
SCAN_BEAMS = 720
STOP_POLYGON = ((0.5, 0.4), (0.5, -0.4), (-0.4, -0.4), (-0.4, 0.4))
SLOW_POLYGON = ((0.8, 0.6), (0.8, -0.6), (-0.6, -0.6), (-0.6, 0.6))

if V5:
    STOP_POLYGON = ((0.65, 0.55), (0.65, -0.55), (-0.55, -0.55), (-0.55, 0.55))
    SLOW_POLYGON = ((1., 0.75), (1., -0.75), (-0.75, -0.75), (-0.75, 0.75))

# Prostokaty: (xmin, ymin, xmax, ymax), uklad map.
# timeout_s to cierpliwosc harnessu na wolnym runnerze (lokalnie
# Jazzy/SHM przy malym CPU pojazd jedzie wolniej niz czas
# rzeczywisty); kryteria PASS i bounded recovery bez zmian, a
# wait_until wraca od razu po zakonczeniu misji.
SCENARIOS = {
    "turn90": {
        "title": "Skręt 90°",
        "start": (1.0, -1.0, 0.0),
        "waypoints": [(1.0, 1.0, math.pi / 2.0)],
        "static_obstacles": [],
        "sudden_obstacle": None,
        "sudden_trigger_x": None,
        "dynamic_obstacles": [],
        "timeout_s": 180.0,
    },
    "static_obstacle": {
        "title": "Przeszkoda statyczna i objazd",
        "start": (0.0, 0.0, 0.0),
        "waypoints": [(4.0, 0.0, 0.0)],
        "static_obstacles": [(1.8, -0.45, 2.2, 0.45)],
        "sudden_obstacle": None,
        "sudden_trigger_x": None,
        "dynamic_obstacles": [],
        "timeout_s": 240.0,
    },
    "sudden_obstacle": {
        "title": "Przeszkoda nagła i stop",
        "start": (0.0, 0.0, 0.0),
        "waypoints": [(4.0, 0.0, 0.0)],
        # Wstawiana dopiero w ruchu (trigger x=1.0) tak, by czolo
        # przeszkody bylo 0.42 m przed srodkiem: wewnatrz PolygonStop
        # (przod 0.5 m), ale poza obrysem r=0.3 (clearance 0.12 m).
        # Poprzednie 0.55 m konczylo sie tylko SLOWDOWN (skan 0.5101).
        "static_obstacles": [],
        "sudden_obstacle": (1.42, -0.65, 1.72, 0.65),
        "sudden_trigger_x": 1.0,
        "dynamic_obstacles": [],
        "timeout_s": 180.0,
    },
    "patrol": {
        "title": "Patrol wielopunktowy",
        "start": (0.0, 0.0, 0.0),
        "waypoints": [
            (2.0, 1.0, math.atan2(1.0, 2.0)),
            (4.0, -1.0, -math.pi / 4.0),
            (5.5, 1.0, math.atan2(2.0, 1.5)),
        ],
        "static_obstacles": [],
        "sudden_obstacle": None,
        "sudden_trigger_x": None,
        "dynamic_obstacles": [],
        "timeout_s": 300.0,
    },
    "recovery_reroute": {
        "title": "Recovery: objazd druga strona",
        # Start/cel po stronie gornego korytarza. Centralna przeszkoda
        # jest w mapie; gorny korytarz zamyka dopiero przeszkoda
        # widoczna w /scan po wejściu pojazdu na y>=0.72 (przed
        # strefa STOP: czolo blokady x=2.65). Nav2 ma przeplanowac
        # trase dolnym korytarzem y~-1.15, wewnatrz granicy
        # planowania |y|<=1.4 i bramki |y|<=1.6, bez STOP.
        "start": (0.0, 0.35, 0.0),
        "waypoints": [(4.0, 0.35, 0.0)],
        "static_obstacles": [(1.8, -0.45, 2.2, 0.45)],
        "sudden_obstacle": None,
        "sudden_trigger_x": None,
        "dynamic_obstacles": [{
            "rect": (2.65, 0.50, 3.05, 2.4),
            "trigger_x": 0.6,
            "trigger_y": 0.72,
        }],
        "timeout_s": 300.0,
    },
    "recovery_blocked": {
        "title": "Recovery negatywny: brak bezpiecznego wyjscia",
        # Jak recovery_reroute, ale skan zamyka oba korytarze.
        # Oczekiwany jest bounded FAIL misji (FAULT po ABORTED),
        # zero napedu i brak samoczynnego wznowienia, nie nieskonczone
        # proby ani przejazd przez przeszkode/keepout.
        "start": (0.0, 0.35, 0.0),
        "waypoints": [(4.0, 0.35, 0.0)],
        "static_obstacles": [(1.8, -0.45, 2.2, 0.45)],
        "sudden_obstacle": None,
        "sudden_trigger_x": None,
        "dynamic_obstacles": [
            {"rect": (2.65, 0.50, 3.05, 2.4),
             "trigger_x": 0.6, "trigger_y": 0.72},
            {"rect": (2.65, -2.4, 3.05, -0.50),
             "trigger_x": 0.6, "trigger_y": 0.72},
        ],
        "timeout_s": 300.0,
    },
    # G1.5: zanik i powrot danych w trakcie jazdy (PR #44
    # docs/G1_FRESHNESS.md). Te same bramki produkcyjne co w
    # scenariuszach Nav2: heartbeat operatora (Codex 10) i pokrycie
    # detekcji (Codex 04/P0-B). Powrot danych NIE wznawia misji
    # samoczynnie; wznowienie tylko jawna komenda operatora.
    "g1_heartbeat_loss": {
        "title": "G1: zanik i powrot heartbeat operatora",
        "start": (0.0, 0.0, 0.0),
        "waypoints": [(3.0, 0.0, 0.0)],
        "static_obstacles": [],
        "sudden_obstacle": None,
        "sudden_trigger_x": None,
        "dynamic_obstacles": [],
        "timeout_s": 180.0,
    },
    "g1_monitor_release": {
        "title": "Zwolnienie PolygonSlow w tej samej akcji",
        "start": (1.0, 0.0, math.pi / 2),
        # Position already within the 0.18 m goal tolerance. Keep the
        # shim in its goal-heading phase when the planner updates the path.
        "waypoints": [(1.10, 0.0, 0.0)],
        "static_obstacles": [], "dynamic_obstacles": [],
        "sudden_obstacle": None, "sudden_trigger_x": None,
        "timeout_s": 120.0,
    },
    "g1_turn_stop": {
        "title": "STOP podczas obrotu i nowa misja",
        "start": (1.0, 0.0, math.pi / 2),
        "waypoints": [(3.0, 0.0, 0.0)],
        "static_obstacles": [], "dynamic_obstacles": [],
        "sudden_obstacle": None, "sudden_trigger_x": None,
        "timeout_s": 120.0,
    },
    "g1_detection_loss": {
        "title": "G1: utrata pokrycia detekcji, replay i restart",
        "start": (0.0, 0.0, 0.0),
        "waypoints": [(3.0, 0.0, 0.0)],
        "static_obstacles": [],
        "sudden_obstacle": None,
        "sudden_trigger_x": None,
        "dynamic_obstacles": [],
        "timeout_s": 180.0,
    },
}
# G1.5: szesc scenariuszy Nav2 (bounded recovery + negatywny w srodku)
# oraz dwa zaniki danych i STOP podczas obrotu. Podsumowanie raportuje
# je osobno (6/6 Nav2 + 3/3 G1), PASS calosci wymaga wszystkich.
NAV2_SCENARIO_ORDER = ("turn90", "static_obstacle", "sudden_obstacle",
                       "patrol", "recovery_reroute", "recovery_blocked")
G1_SCENARIO_ORDER = ("g1_heartbeat_loss", "g1_detection_loss", "g1_turn_stop", "g1_monitor_release")
SCENARIO_ORDER = NAV2_SCENARIO_ORDER + G1_SCENARIO_ORDER


def angle_diff(a, b):
    """Najmniejsza roznica katow a-b w zakresie [-pi, pi]."""
    return math.atan2(math.sin(a - b), math.cos(a - b))


def point_in_rect(x, y, rect):
    xmin, ymin, xmax, ymax = rect
    return xmin <= x <= xmax and ymin <= y <= ymax


def circle_rect_clearance(x, y, rect, radius=FOOTPRINT_RADIUS_M):
    """Odstep obrysu kolowego od prostokata; <=0 = przeciecie/styk."""
    xmin, ymin, xmax, ymax = rect
    dx = max(xmin - x, 0.0, x - xmax)
    dy = max(ymin - y, 0.0, y - ymax)
    if dx == 0.0 and dy == 0.0:
        # Srodek wewnatrz: ujemna glebokosc do najblizszej krawedzi.
        return -min(x - xmin, xmax - x, y - ymin, ymax - y) - radius
    return math.hypot(dx, dy) - radius


def geofence_clearance(x, y, radius=FOOTPRINT_RADIUS_M):
    """Odstep obrysu od granicy geofence/keepout; <=0 = naruszenie."""
    xmin, ymin, xmax, ymax = GEOFENCE
    if not (xmin <= x <= xmax and ymin <= y <= ymax):
        dx = max(xmin - x, 0.0, x - xmax)
        dy = max(ymin - y, 0.0, y - ymax)
        return -math.hypot(dx, dy) - radius
    return min(x - xmin, xmax - x, y - ymin, ymax - y) - radius


def min_geofence_clearance(trace):
    """Minimum clearance obrysu ze sladu; brak probek = None (FAIL).

    Regresja E2E #7: min([...] + [0.0]) wymuszalo <=0 dla kazdego
    przebiegu, wiec kryterium >0 nigdy nie moglo przejsc.
    """
    if not trace:
        return None
    return min(geofence_clearance(s["x"], s["y"]) for s in trace)


def geofence_gate_clearance(x, y):
    """Zapas calego sladu wzgledem faktycznej bramki misji.

    Bramka wymaga odleglosci srodka od granicy co najmniej
    VEHICLE_RADIUS_M + GEOFENCE_MARGIN_M; <=0 oznacza naruszenie
    marginesu, nawet jesli sam obrys jeszcze nie przecina keepout.
    """
    return geofence_clearance(x, y) - GEOFENCE_MARGIN_M


def min_geofence_gate_clearance(trace):
    if not trace:
        return None
    return min(geofence_gate_clearance(s["x"], s["y"]) for s in trace)


def scenario_obstacles(scenario_id):
    sc = SCENARIOS[scenario_id]
    obstacles = list(sc["static_obstacles"])
    if sc["sudden_obstacle"]:
        obstacles.append(sc["sudden_obstacle"])
    obstacles.extend(item["rect"] for item in sc["dynamic_obstacles"])
    return obstacles


def ray_rect_distance(x, y, dx, dy, rect):
    """Odleglosc promienia (x,y)+t*(dx,dy), t>=0, do prostokata."""
    xmin, ymin, xmax, ymax = rect
    t_min, t_max = 0.0, math.inf
    for origin, direction, lo, hi in (
            (x, dx, xmin, xmax), (y, dy, ymin, ymax)):
        if abs(direction) < 1e-12:
            if origin < lo or origin > hi:
                return None
            continue
        t1 = (lo - origin) / direction
        t2 = (hi - origin) / direction
        if t1 > t2:
            t1, t2 = t2, t1
        t_min = max(t_min, t1)
        t_max = min(t_max, t2)
        if t_min > t_max:
            return None
    return t_min


def raycast_ranges(x, y, yaw, obstacles, beams=SCAN_BEAMS,
                   range_max=SCAN_RANGE_MAX_M):
    """LaserScan 360 stopni: kat -pi..pi wzgledem base_link.

    Brak trafienia zwraca range_max (konwencja braku echa), trafienie
    jest dokladna odlegloscia do geometrii prostokatow w ukladzie map.
    """
    ranges = []
    for i in range(beams):
        rel = -math.pi + 2.0 * math.pi * i / beams
        ang = yaw + rel
        dx, dy = math.cos(ang), math.sin(ang)
        hit = range_max
        for rect in obstacles:
            dist = ray_rect_distance(x, y, dx, dy, rect)
            if dist is not None and dist < hit:
                hit = dist
        ranges.append(max(0.1, min(range_max, hit)))
    return ranges


def diagnose_fault_resume(trace, terminal_state, fault_t, fault_pose,
                          final_state, final_drive_v, final_drive_w,
                          max_displacement_m=0.03, max_drive=0.01,
                          min_observation_s=4.0):
    """Diagnoza braku wznowienia po FAULT (recovery_blocked).

    Rozdziela przyczyny falszu predykatu no_auto_resume_after_fault,
    ktore wczesniej wszystkie raportowano jako ruch po FAULT:
    brak_fault (stan terminalny inny niz fault albo timeout),
    brak_obserwacji_po_fault (brak probek sladu obejmujacych okno
    obserwacji po fault_t), wznowienie_stanu_po_fault (stan misji
    opuscil fault), ruch_po_fault (przemieszczenie > prog albo
    niezerowy naped na koncu obserwacji). Progi PASS bez zmian:
    przemieszczenie 0.03 m, naped 0.01; min_observation_s to
    wymagane pokrycie 5 s okna obserwacji probkami sladu.
    """
    result = {"diagnosis": None, "no_auto_resume_after_fault": False,
              "displacement_after_fault_m": None,
              "fault_observation_samples": 0,
              "fault_observation_span_s": 0.0}
    if terminal_state != "fault" or fault_t is None:
        result["diagnosis"] = "brak_fault"
        return result
    after = [sample for sample in trace if sample["t"] >= fault_t]
    result["fault_observation_samples"] = len(after)
    if after:
        result["fault_observation_span_s"] = round(
            max(sample["t"] for sample in after) - fault_t, 3)
        ref = fault_pose or after[0]
        result["displacement_after_fault_m"] = round(max(
            math.hypot(sample["x"] - ref.get("x", sample["x"]),
                       sample["y"] - ref.get("y", sample["y"]))
            for sample in after), 4)
    if (not after
            or result["fault_observation_span_s"] < min_observation_s):
        result["diagnosis"] = "brak_obserwacji_po_fault"
        return result
    if final_state != "fault" or any(
            sample.get("mission_state") not in (None, "fault")
            for sample in after):
        result["diagnosis"] = "wznowienie_stanu_po_fault"
        return result
    if (result["displacement_after_fault_m"] > max_displacement_m
            or abs(float(final_drive_v or 0.0)) > max_drive
            or abs(float(final_drive_w or 0.0)) > max_drive):
        result["diagnosis"] = "ruch_po_fault"
        return result
    result["diagnosis"] = "ok"
    result["no_auto_resume_after_fault"] = True
    return result


def _fault_resume_reason(facts):
    """Powod FAIL zgodny z diagnoza; brak diagnozy != wykryty ruch."""
    diagnosis = facts.get("fault_resume_diagnosis")
    if diagnosis == "brak_fault":
        return ("brak FAULT, wiec wznowienie po FAULT nie bylo "
                "obserwowalne (to nie jest dowod ruchu)")
    if diagnosis == "brak_obserwacji_po_fault":
        return ("brak obserwacji po FAULT "
                f"(probki={facts.get('fault_observation_samples')}, "
                f"span={facts.get('fault_observation_span_s')} s), "
                "wznowienie po FAULT nieudowodnione "
                "(to nie jest dowod ruchu)")
    if diagnosis == "wznowienie_stanu_po_fault":
        return ("wykryto samoczynne wznowienie po FAULT: stan misji "
                f"opuscil fault (state={facts.get('mission_state')})")
    if diagnosis == "ruch_po_fault":
        return ("wykryto ruch/samoczynne wznowienie po FAULT "
                "(przemieszczenie="
                f"{facts.get('displacement_after_fault_m')} m)")
    return ("brak dowodu, ze nie nastapilo wznowienie po FAULT "
            "(brak diagnozy fault_resume_diagnosis; "
            "nie przypisano tego ruchowi)")


def _require(reasons, condition, reason):
    if not condition:
        reasons.append(reason)


def evaluate_scenario(scenario_id, facts):
    """Czyste kryteria PASS/FAIL na faktach z rzeczywistego runnera."""
    reasons = []
    _require(reasons, facts.get("lifecycle_active"),
             f"lifecycle Nav2 nieaktywne ({facts.get('lifecycle_detail')})")
    _require(reasons, facts.get("mission_started"),
             "misja nie wystartowala przez /ugv/mission_cmd")
    _require(reasons, facts.get("safety_gate_ok_seen"),
             "brak obserwowanego /ugv/safety_gate ok=true")
    _require(reasons, facts.get("bridge_gate_ok_seen"),
             "brak statusu mostu armed+rc_ok+auto+telemetry_valid+"
             "auto_gate_ok podczas ruchu")
    battery = facts.get("battery_percentage")
    _require(reasons, battery is not None and battery >= 0.30,
             f"energia ponizej rezerwy albo nieznana ({battery})")
    keepout = facts.get("min_keepout_clearance_m")
    _require(reasons, keepout is not None and keepout > 0.0,
             f"obrys przecina keepout/geofence (clearance={keepout} m)")
    gate_clearance = facts.get("min_geofence_gate_clearance_m")
    _require(reasons, gate_clearance is not None and gate_clearance > 0.0,
             "caly slad narusza margines bramki geofence "
             f"(gate_clearance={gate_clearance} m)")
    obstacle = facts.get("min_obstacle_clearance_m")
    if scenario_obstacles(scenario_id):
        _require(reasons, obstacle is not None and obstacle > 0.0,
                 f"obrys przecina przeszkode (clearance={obstacle} m)")
    # G1.5: kazdy scenariusz SIL jedzie na prawdziwych bramkach
    # heartbeat + detekcji; brak telemetrii to FAIL, nie ciche
    # ominiecie bramek (na bazie 7896cc1 bez niej bramka detekcji
    # byla zamknieta i misja nie startowala).
    _require(reasons, facts.get("heartbeat_seen"),
             "brak heartbeat operatora /ugv/operator_heartbeat")
    _require(reasons, facts.get("operator_link_ok_seen"),
             "most/misja nie widzialy operator_link_ok=true")
    _require(reasons, facts.get("detection_seen"),
             "brak statusu detekcji /ugv/detection_status")
    _require(reasons, facts.get("detection_contract_ok"),
             "status detekcji bez kontraktu PR #44 (status_stamp_ns/"
             "session_id/status_seq/trzy wieki/consecutive_errors)")

    if scenario_id in ("turn90", "static_obstacle", "patrol",
                       "recovery_reroute",
                       "g1_heartbeat_loss", "g1_detection_loss", "g1_turn_stop", "g1_monitor_release"):
        _require(reasons, facts.get("mission_state") == "completed",
                 f"misja nie zakonczona completed "
                 f"(state={facts.get('mission_state')})")
        _require(reasons, facts.get("final_cmd_zero"),
                 "brak zerowego cmd_vel/napedu po zakonczeniu")
    if scenario_id in ("turn90", "static_obstacle",
                       "recovery_reroute",
                       "g1_heartbeat_loss", "g1_detection_loss", "g1_turn_stop", "g1_monitor_release"):
        _require(reasons, facts.get("action_succeeded_count", 0) >= 1,
                 "brak NavigateToPose SUCCEEDED")
        dist = facts.get("final_distance_m")
        _require(reasons, dist is not None and dist <= 0.5,
                 f"blad pozycji koncowej >0.5 m ({dist} m)")

    if scenario_id == "turn90":
        _require(reasons, facts.get("max_abs_cmd_angular_z", 0.0) >= 0.1,
                 "brak niezerowego angular.z na wyjsciu collision_monitor")
        _require(reasons, facts.get("yaw_change_rad", 0.0) >= 1.2,
                 f"zmiana yaw <1.2 rad ({facts.get('yaw_change_rad')})")
        yaw_err = facts.get("final_yaw_error_rad")
        _require(reasons, yaw_err is not None and yaw_err <= 0.4,
                 f"blad orientacji koncowej >0.4 rad ({yaw_err})")
    elif scenario_id == "static_obstacle":
        _require(reasons, facts.get("max_abs_y_m", 0.0) >= 0.8,
                 "trajektoria nie wykazuje objazdu przeszkody "
                 f"(max |y|={facts.get('max_abs_y_m')} m)")
        scan_min = facts.get("scan_min_range_m")
        _require(reasons, scan_min is not None and scan_min < 2.0,
                 f"skan nie widzi przeszkody statycznej (min={scan_min} m)")
        frac = facts.get("scan_nonmax_fraction")
        _require(reasons, frac is not None and 0.0 < frac < 0.9,
                 f"skan niespojny z geometria (nonmax={frac})")
    elif scenario_id == "sudden_obstacle":
        _require(reasons, facts.get("sudden_inserted"),
                 "przeszkoda nagla nie zostala wstawiona w ruchu")
        _require(reasons, facts.get("collision_stop_seen"),
                 "brak stanu STOP collision_monitor")
        _require(reasons, facts.get("zero_output_after_stop"),
                 "brak zerowego cmd_vel na wyjsciu collision_monitor "
                 "po stanie STOP")
        _require(reasons, facts.get("nonzero_input_near_stop"),
                 "brak dowodu, ze wejscie collision_monitor bylo "
                 "niezerowe wokol stopu")
        _require(reasons, facts.get("mission_paused_after_obstacle"),
                 "misja nie przeszla w paused po zdarzeniu obstacle")
        _require(reasons, facts.get("no_auto_resume"),
                 "wykryto samoczynne wznowienie po obstacle_cleared")
        _require(reasons, facts.get("final_cmd_zero"),
                 "brak zerowego cmd_vel/napedu na koncu scenariusza")
    elif scenario_id == "g1_monitor_release":
        for key in ("monitor_slow_held", "monitor_released", "same_goal",
                    "fresh_release_ramp", "release_channels_observed"):
            _require(reasons, facts.get(key) is True, "missing proof: " + key)
        _require(reasons, not facts.get("collision_stop_seen"),
                 "STOP replaced the expected slowdown")
        _require(reasons, not facts.get("safety_gate_failure_seen"),
                 "mission safety gate changed during slowdown")
    elif scenario_id == "g1_turn_stop":
        for key in ("turn_interrupted", "stop_confirmed", "held_after_stop",
                    "fresh_ramp", "fresh_drive_ramp", "turn_after_restart"):
            _require(reasons, facts.get(key) is True, "missing proof: " + key)
        _require(reasons, facts.get("action_canceled_count", 0) >= 1,
                 "missing canceled action before restart")
    elif scenario_id == "recovery_reroute":
        _require(reasons, dist is not None and dist <= 0.20,
                 f"reroute terminal error exceeds 0.20 m: {dist}")
        _require(reasons, facts.get("dynamic_inserted_count", 0) >= 1,
                 "blokada gornego korytarza nie zostala wstawiona")
        _require(reasons,
                 facts.get("max_y_before_dynamic_m", 0.0) >= 0.72,
                 "pojazd nie wszedl najpierw w gorny korytarz "
                 f"(max_y_before={facts.get('max_y_before_dynamic_m')})")
        _require(reasons,
                 facts.get("min_y_after_dynamic_m", 0.0) <= -0.8,
                 "brak rzeczywistej zmiany strony na dolny korytarz "
                 f"(min_y_after={facts.get('min_y_after_dynamic_m')})")
        _require(reasons, not facts.get("collision_stop_seen"),
                 "recovery nastapilo dopiero po STOP collision_monitor")
        _require(reasons, not facts.get("safety_gate_failure_seen"),
                 "bramka bezpieczenstwa byla nieaktywna/naruszona "
                 "podczas recovery")
        _require(reasons, not facts.get("mission_paused_or_fault_seen"),
                 "misja przeszla w paused/fault zamiast recovery "
                 "w trakcie waznej misji")
    elif scenario_id == "recovery_blocked":
        _require(reasons, facts.get("dynamic_inserted_count", 0) >= 2,
                 "nie wstawiono blokad obu korytarzy")
        _require(reasons, facts.get("mission_state") == "fault",
                 "brak bounded FAULT przy braku bezpiecznego wyjscia "
                 f"(state={facts.get('mission_state')})")
        _require(reasons, facts.get("action_aborted_count", 0) >= 1,
                 "brak NavigateToPose ABORTED w wariancie negatywnym")
        _require(reasons, facts.get("action_succeeded_count", 0) == 0,
                 "misja nieoczekiwanie SUCCEEDED mimo obu blokad")
        _require(reasons, facts.get("final_cmd_zero"),
                 "brak zerowego cmd_vel/napedu po FAULT")
        _require(reasons, facts.get("no_auto_resume_after_fault"),
                 _fault_resume_reason(facts))
        _require(reasons, not facts.get("collision_stop_seen"),
                 "wariant negatywny doszedl do STOP collision_monitor "
                 "zamiast bounded abort przed strefa STOP")
    elif scenario_id == "g1_heartbeat_loss":
        _require(reasons, facts.get("drive_stop_observed") is True,
                 "brak potwierdzenia postoju przed przywroceniem danych")
        _require(reasons, facts.get("fault_injected_while_moving"),
                 "zanik heartbeat nie zostal wstrzykniety w ruchu")
        _require(reasons, facts.get("operator_link_lost_seen"),
                 "most/misja nie zglosily operator_link_ok=false "
                 "po zaniku heartbeat")
        _require(reasons, facts.get("paused_after_heartbeat_loss"),
                 "misja nie przeszla w paused "
                 "(operator_link_lost) po zaniku heartbeat")
        _require(reasons,
                 facts.get("no_auto_resume_after_heartbeat_return"),
                 "samoczynne wznowienie po powrocie heartbeat "
                 "albo ruch w oknie obserwacji")
        _require(reasons, facts.get("resumed_after_explicit_resume"),
                 "misja nie wznowila sie po jawnej komendzie resume")
    elif scenario_id == "g1_detection_loss":
        _require(reasons, facts.get("replay_received", 0) > 0,
                 "brak dowodu odbioru powtorzonej zdrowej ramki")
        _require(reasons, facts.get("drive_stop_observed") is True,
                 "brak potwierdzenia postoju przed przywroceniem danych")
        _require(reasons, facts.get("fault_injected_while_moving"),
                 "utrata detekcji nie zostala wstrzyknieta w ruchu")
        _require(reasons, facts.get("detection_gate_closed_seen"),
                 "bramka detekcji nie zamknela sie po bledach/"
                 "braku inferencji")
        _require(reasons, facts.get("stopped_after_detection_loss"),
                 "misja nie zatrzymala sie (stopped) po utracie "
                 "pokrycia detekcji")
        _require(reasons, facts.get("replay_did_not_reopen_gate"),
                 "zalegla (replay) wiadomosc detekcji ponownie "
                 "otworzyla bramke")
        _require(reasons,
                 facts.get("gate_reopened_after_detection_restart"),
                 "bramka nie otworzyla sie po restarcie detektora "
                 "(nowa sesja)")
        _require(reasons,
                 facts.get("no_auto_resume_after_detection_return"),
                 "samoczynne wznowienie po powrocie detekcji "
                 "albo ruch w oknie obserwacji")
        _require(reasons, facts.get("completed_after_explicit_start"),
                 "misja nie ukonczyla sie po jawnym starcie operatora")
    elif scenario_id == "patrol":
        _require(reasons, facts.get("action_succeeded_count", 0) >= 3,
                 "mniej niz 3 NavigateToPose SUCCEEDED")
        _require(reasons, facts.get("waypoint_order_ok"),
                 "waypointy niepotwierdzone w kolejnosci "
                 f"({facts.get('waypoint_reached_times_s')}, "
                 f"indeksy={facts.get('mission_index_sequence')})")
        dist = facts.get("final_distance_m")
        _require(reasons, dist is not None and dist <= 0.5,
                 f"blad pozycji koncowej >0.5 m ({dist} m)")
    return (not reasons, reasons)


def _svg_points(points, sx, sy):
    return " ".join(f"{sx(x):.1f},{sy(y):.1f}" for x, y in points)


def make_svg(scenario_id, trace, facts, passed):
    """Mapa + wykres cmd_vel z rzeczywistego sladu runnera (SVG)."""
    sc = SCENARIOS[scenario_id]
    width, height = 980, 760
    # Mapa: x[-2,8], y[-3,3]; wykres cmd pod mapa.
    mx0, my0, mw, mh = 70, 55, 840, 430

    def sx(x):
        return mx0 + (x + 2.0) / 10.0 * mw

    def sy(y):
        return my0 + (3.0 - y) / 6.0 * mh

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" '
        f'height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="70" y="32" font-family="sans-serif" font-size="22" '
        f'font-weight="bold">{html.escape(sc["title"])} — '
        f'{"PASS" if passed else "FAIL"}</text>',
        f'<rect x="{mx0}" y="{my0}" width="{mw}" height="{mh}" '
        'fill="#f7f7f7" stroke="#999"/>',
    ]
    # Keepout: wszystko poza wolnym prostokatem maski w widoku mapy.
    gx0, gy0, gx1, gy1 = GEOFENCE
    kx0, ky0, kx1, ky1 = KEEPOUT_FREE_BOUNDS
    for rect in ((-2, -3, kx0, 3), (kx1, -3, 8, 3),
                 (kx0, ky1, kx1, 3), (kx0, -3, kx1, ky0)):
        out.append(
            f'<rect x="{sx(rect[0]):.1f}" y="{sy(rect[3]):.1f}" '
            f'width="{sx(rect[2]) - sx(rect[0]):.1f}" '
            f'height="{sy(rect[1]) - sy(rect[3]):.1f}" '
            'fill="#f3b8b8" fill-opacity="0.55"/>')
    out.append(
        f'<rect x="{sx(gx0):.1f}" y="{sy(gy1):.1f}" '
        f'width="{sx(gx1) - sx(gx0):.1f}" '
        f'height="{sy(gy0) - sy(gy1):.1f}" fill="none" '
        'stroke="#2a7f2a" stroke-width="2"/>')
    for gx in range(-2, 9):
        out.append(f'<line x1="{sx(gx):.1f}" y1="{my0}" x2="{sx(gx):.1f}" '
                   f'y2="{my0 + mh}" stroke="#dddddd"/>')
        out.append(f'<text x="{sx(gx) - 4:.1f}" y="{my0 + mh + 18}" '
                   f'font-family="sans-serif" font-size="11">{gx}</text>')
    for gy in range(-3, 4):
        out.append(f'<line x1="{mx0}" y1="{sy(gy):.1f}" x2="{mx0 + mw}" '
                   f'y2="{sy(gy):.1f}" stroke="#dddddd"/>')
        out.append(f'<text x="{mx0 - 24}" y="{sy(gy) + 4:.1f}" '
                   f'font-family="sans-serif" font-size="11">{gy}</text>')

    def draw_rect(rect, fill, stroke, dash=""):
        return (f'<rect x="{sx(rect[0]):.1f}" y="{sy(rect[3]):.1f}" '
                f'width="{sx(rect[2]) - sx(rect[0]):.1f}" '
                f'height="{sy(rect[1]) - sy(rect[3]):.1f}" fill="{fill}" '
                f'stroke="{stroke}" stroke-width="2" {dash}/>')

    for rect in sc["static_obstacles"]:
        out.append(draw_rect(rect, "#444444", "#111111"))
    if sc["sudden_obstacle"]:
        out.append(draw_rect(sc["sudden_obstacle"], "#ff8c00", "#8a4b00",
                             'stroke-dasharray="6 3"'))
    for item in sc["dynamic_obstacles"]:
        out.append(draw_rect(item["rect"], "#7b1fa2", "#4a148c",
                             'stroke-dasharray="6 3"'))
    if trace:
        pts = [(s["x"], s["y"]) for s in trace]
        out.append(f'<polyline points="{_svg_points(pts, sx, sy)}" '
                   'fill="none" stroke="#1455d9" stroke-width="3"/>')
        # Strefy collision_monitor w pozycji stopu albo koncowej.
        ref = facts.get("stop_pose") or trace[-1]
        for poly, color in ((SLOW_POLYGON, "#e6a817"),
                            (STOP_POLYGON, "#d92b2b")):
            world = []
            for px, py in poly:
                c, s = math.cos(ref["yaw"]), math.sin(ref["yaw"])
                world.append((ref["x"] + px * c - py * s,
                              ref["y"] + px * s + py * c))
            out.append(f'<polygon points="{_svg_points(world, sx, sy)}" '
                       f'fill="{color}" fill-opacity="0.18" '
                       f'stroke="{color}" stroke-width="2"/>')
        out.append(f'<circle cx="{sx(ref["x"]):.1f}" '
                   f'cy="{sy(ref["y"]):.1f}" '
                   f'r="{FOOTPRINT_RADIUS_M / 10.0 * mw:.1f}" '
                   'fill="none" stroke="#d92b2b" stroke-width="2"/>')
    start = sc["start"]
    out.append(f'<circle cx="{sx(start[0]):.1f}" cy="{sy(start[1]):.1f}" '
               'r="7" fill="#2a7f2a"/>')
    for i, wp in enumerate(sc["waypoints"], 1):
        out.append(f'<circle cx="{sx(wp[0]):.1f}" cy="{sy(wp[1]):.1f}" '
                   'r="8" fill="none" stroke="#7b1fa2" stroke-width="3"/>')
        out.append(f'<text x="{sx(wp[0]) + 10:.1f}" '
                   f'y="{sy(wp[1]) - 8:.1f}" font-family="sans-serif" '
                   f'font-size="13">WP{i}</text>')
    out.append('<text x="70" y="525" font-family="sans-serif" '
               'font-size="12">zielony: geofence, rozowy: keepout, '
               'niebieski: rzeczywista trajektoria, pomaranczowy: '
               'przeszkoda nagla/dynamiczna, zolty/czerwony: slow/stop polygon</text>')

    # Wykres cmd_vel (wyjscie collision_monitor) wzgledem czasu.
    cx0, cy0, cw, ch = 70, 555, 840, 150
    t_max = max([s["t"] for s in trace] + [1.0])
    v_max = max([abs(s["cmd_v"]) for s in trace] +
                [abs(s["cmd_w"]) for s in trace] + [0.6])

    def tx(t):
        return cx0 + t / t_max * cw

    def vy(v):
        return cy0 + ch / 2.0 - v / v_max * (ch / 2.0 - 8)

    out.append(f'<rect x="{cx0}" y="{cy0}" width="{cw}" height="{ch}" '
               'fill="#fbfbfb" stroke="#999"/>')
    out.append(f'<line x1="{cx0}" y1="{vy(0):.1f}" x2="{cx0 + cw}" '
               f'y2="{vy(0):.1f}" stroke="#999"/>')
    for key, color, label in (("cmd_v", "#1455d9", "linear.x"),
                              ("cmd_w", "#d92b2b", "angular.z")):
        pts = [(tx(s["t"]), vy(s[key])) for s in trace]
        out.append('<polyline points="' +
                   " ".join(f"{x:.1f},{y:.1f}" for x, y in pts) +
                   f'" fill="none" stroke="{color}" stroke-width="2"/>')
        out.append(f'<text x="{cx0 + 8}" '
                   f'y="{cy0 + 18 + (0 if key == "cmd_v" else 16)}" '
                   f'font-family="sans-serif" font-size="12" '
                   f'fill="{color}">{label}</text>')
    if facts.get("sudden_inserted_t_s") is not None:
        x = tx(facts["sudden_inserted_t_s"])
        out.append(f'<line x1="{x:.1f}" y1="{cy0}" x2="{x:.1f}" '
                   f'y2="{cy0 + ch}" stroke="#ff8c00" stroke-width="2"/>')
    if facts.get("collision_stop_t_s") is not None:
        x = tx(facts["collision_stop_t_s"])
        out.append(f'<line x1="{x:.1f}" y1="{cy0}" x2="{x:.1f}" '
                   f'y2="{cy0 + ch}" stroke="#d92b2b" stroke-width="2"/>')
    out.append(f'<text x="{cx0}" y="{cy0 + ch + 24}" '
               'font-family="sans-serif" font-size="12">czas [s], '
               'cmd_vel na wyjsciu collision_monitor; pionowe linie: '
               'wstawienie przeszkody / STOP</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"
