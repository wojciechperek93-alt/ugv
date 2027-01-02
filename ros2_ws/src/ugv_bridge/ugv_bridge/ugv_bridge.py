#!/usr/bin/env python3
"""
UGV patrolowy — most ROS 2 <-> ESP32 (komputer pokładowy RK3588).

Subskrybuje /cmd_vel (geometry_msgs/Twist, z Nav2 albo teleop),
wysyła JSON po USB-Serial do ESP32, publikuje /odom i /battery_state
na podstawie telemetrii z płyt hoverboardowych.

Uruchomienie (ROS 2 Humble/Jazzy):
    pip install pyserial
    python3 ugv_bridge.py --ros-args -p port:=/dev/ttyACM0

Parametry do zmierzenia na pojeździe:
    wheel_radius (m), track_width (m, rozstaw kół lewo-prawo),
    max_speed (m/s przy komendzie 1.0)
ESP32 i tak ogranicza tryb AUTO do prędkości patrolowej — ten węzeł
nie jest jedynym zabezpieczeniem i nie ma nim być.
"""
import json
import math
import threading
import time
import uuid
import uuid

import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from rclpy.node import Node
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from sensor_msgs.msg import BatteryState
from std_msgs.msg import String

try:
    import serial
except ImportError:
    serial = None


# Stany maszyny ESP32 (firmware: state = ESTOP/FAULT/ARMED/DISARMED).
TELEMETRY_STATES = ("ESTOP", "FAULT", "ARMED", "DISARMED")
# Pola 0/1 wysyłane przez firmware jako int; bool/float/str = zła ramka.
TELEMETRY_FLAGS = ("armed", "auto", "rc_ok", "fault", "estop", "fs_guard",
                   "fb_f", "fb_r", "auto_ready", "mode_hold")


def valid_telemetry(tel):
    """Pełna walidacja ramki telemetrii ESP32: pola, typy, zakresy, spójność.

    Ramka niepełna albo sprzeczna (np. state=FAULT przy fault=0, albo
    armed=1 przy fault=1) jest odrzucana w całości — status nigdy nie
    pokazuje napędu jako dostępnego na podstawie takich danych.
    """
    if not isinstance(tel, dict):
        return False
    if tel.get("state") not in TELEMETRY_STATES:
        return False
    for key in TELEMETRY_FLAGS:
        v = tel.get(key)
        if isinstance(v, bool) or not isinstance(v, int) or v not in (0, 1):
            return False
    if any(k in tel for k in ("drive_v", "drive_f", "drive_r")):
        if type(tel.get("drive_v")) is not int or tel["drive_v"] != 1:
            return False
        for suffix in ("f", "r"):
            a = tel.get("drive_" + suffix)
            if type(a) is not list or len(a) != 13:
                return False
            if any(type(x) is not int or not -32768 <= x <= 32767 for x in a[:4]):
                return False
            if any(type(x) is not int or not 0 <= x <= 65535 for x in a[4:]):
                return False
            if max(a[8:10]) > 255 or a[10] > 4095 or a[12] > 16383:
                return False
            if tel["armed"] and (not tel["fb_" + suffix] or a[8] or a[9]
                                 or (a[10] & 0xF3F) != 7 or a[12]):
                return False
    if "rearm_blocked" in tel:
        flag = tel["rearm_blocked"]
        if type(flag) is not int or flag not in (0, 1) or (flag and tel["armed"]):
            return False
    for key in ("rpm_fl", "rpm_fr", "rpm_rl", "rpm_rr"):
        v = tel.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return False
        if not math.isfinite(v) or not (-32768 <= v <= 32767):
            return False
    for key in ("vbat_f", "vbat_r"):
        v = tel.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return False
        if not math.isfinite(v) or not (0 <= v <= 60):
            return False
    # Spójność ze smStep()/telemetrią firmware:
    # estop ma priorytet stanu, potem fault, potem armed.
    state = tel["state"]
    if tel["estop"]:
        if state != "ESTOP" or tel["armed"]:
            return False
    elif tel["fault"]:
        if state != "FAULT" or tel["armed"]:
            return False
    elif state in ("ESTOP", "FAULT"):
        return False  # FAULT/ESTOP bez flagi = sprzeczność
    if tel["armed"]:
        # armed = armedLatch && rc_ok; fault/estop/brak RC kasują armed.
        if state != "ARMED" or not tel["rc_ok"] or tel["fs_guard"]:
            return False
    elif state == "ARMED":
        return False
    if tel["auto"] and not tel["rc_ok"]:
        return False  # auto = rc_ok && CH4
    # Codex 09: autoReady/modeHold firmware. auto_ready=1 wymaga
    # uzbrojonego AUTO z RC (smStep kasuje je przy fault/estop/braku RC);
    # mode_hold=1 istnieje tylko przy armed (firmware kasuje po disarm).
    # Ramka starego firmware bez tych pól odpada wyżej na TELEMETRY_FLAGS.
    if tel["auto_ready"] and not (tel["armed"] and tel["auto"]
                                   and tel["rc_ok"] and not tel["fault"]
                                   and not tel["estop"]
                                   and not tel["fs_guard"]):
        return False
    if tel["mode_hold"] and not tel["armed"]:
        return False
    return True


def status_telemetry_fields(tel, fresh_valid):
    """Pola statusu z telemetrii: 4 RPM kół + prąd (Codex 12).

    Firmware nadaje rpm_fl/fr/rl/rr, ale RPM płyty bez świeżego
    feedbacku (fb_f/fb_r=0) to stara wartość — pokazujemy null, nie
    liczbę. Prądy DC i Iq kanałów v1 są osobno. Brak pomiaru całego pakietu:
    current_a=None, current_available=False (jawnie niedostępny,
    nigdy zgadywany z napięcia/RPM). Bilans Wh wymaga czujnika.
    """
    rpm = {"fl": None, "fr": None, "rl": None, "rr": None}
    boards = {side: {"voltage_v": None, "temperature_c": None}
              for side in ("front", "rear")}
    drive = {}
    blocked = None
    if fresh_valid and isinstance(tel, dict) and valid_telemetry(tel):
        if "rearm_blocked" in tel:
            blocked = bool(tel["rearm_blocked"])
        for side, suffix in (("front", "f"), ("rear", "r")):
            if tel.get("drive_v") == 1:
                a = tel["drive_" + suffix]
                # Latched reasons belong to ESP, live measurements to EFeru.
                d = drive[side] = {"trip": a[12], "fresh": bool(tel["fb_" + suffix])}
                if d["fresh"]:
                    d.update(flags=a[10], faults=a[11])
                    for i, wheel in enumerate(("left", "right")):
                        d[wheel] = {"dc_a": a[i] / 100, "iq_a": a[i+2] / 100,
                                    "cuts": a[i+4], "limits": a[i+6],
                                    "error": a[i+8]}
            if not tel["fb_" + suffix]:
                continue
            boards[side]["voltage_v"] = tel["vbat_" + suffix]
            temp = tel.get("temp_" + suffix)
            # Opcjonalne pole EFeru (int16 / 10). Bez zgadywania przy braku.
            if type(temp) in (float, int) and -3276.8 <= temp <= 3276.7:
                boards[side]["temperature_c"] = temp
        for wheel, key, fb in (("fl", "rpm_fl", "fb_f"),
                               ("fr", "rpm_fr", "fb_f"),
                               ("rl", "rpm_rl", "fb_r"),
                               ("rr", "rpm_rr", "fb_r")):
            if tel.get(fb):
                rpm[wheel] = tel[key]
    return {"wheel_rpm": rpm, "boards": boards, "rearm_blocked": blocked,
            "drive": drive,
            "current_a": None,
            "current_available": False,
            "current_source": "unavailable_no_sensor"}


# Kontrakt firmware ESP32 (ugv_hoverboard_esp32.ino): komenda SBC
# -1..1, martwa strefa 0.05, w AUTO mnozona przez PATROL_LIMIT 0.40.
# max_speed to predkosc fizyczna przy komendzie 1.0 PRZED limitem
# (TBD kalibracja RPM), wiec efektywne maksimum AUTO to
# max_speed * PATROL_LIMIT. Normalizacja przez samo max_speed
# dawalaby 40% zadanej predkosci i prog martwej strefy 0.275 m/s.
PATROL_LIMIT = 0.40
SBC_DEADBAND = 0.05


def twist_to_cmd(linear_x, angular_z, max_speed, track_width,
                 patrol_limit=PATROL_LIMIT, deadband=SBC_DEADBAND):
    """Twist -> (throttle, steer) ESP32, kinematyka differential drive.

    v_left = v - omega*track/2, v_right = v + omega*track/2;
    ESP32: speed = (L+R)/2, steer = (R-L)/2. Normalizacja przez
    efektywne maksimum AUTO (max_speed * patrol_limit), zeby zadana
    predkosc byla predkoscia rzeczywista. Skladowa ponizej martwej
    strefy firmware jest zerowana (zatrzymanie tej osi), NIGDY
    podnoszona: podbicie do deadband przekraczalo zadana predkosc
    takze po ograniczniku Nav2 i zmienialo krzywizne toru (audyt
    Codex, ustalenie 19 P0 / proba S2). Minimalna wykonalna
    predkosc AUTO to deadband * efektywne maksimum (realna wartosc
    TBD kalibracja progu ruszenia); zadanie ponizej niej jest
    niewykonalne i konczy sie postojem, nie szybsza jazda.
    Dokladne zero zostaje zerem: gotowosc AUTO i STOP wymagaja
    zerowej ramki.
    """
    if not (math.isfinite(linear_x) and math.isfinite(angular_z)):
        return None
    effective = max_speed * patrol_limit
    throttle = linear_x / effective
    steer = angular_z * track_width / (2.0 * effective)

    def shape(value):
        value = max(-1.0, min(1.0, value))
        if abs(value) < deadband:
            return 0.0
        return value

    return (shape(throttle), shape(steer))


class NavSpinRiseLimit:
    """Limit pure Nav2 rotation after arbitration, in normalized steer units."""

    def __init__(self, steer_per_second):
        self.rate = steer_per_second
        self.reset()

    def reset(self):
        self.last = 0.0
        self.stamp = None

    def apply(self, now, throttle, steer, stop, source):
        if stop or source != "nav" or throttle != 0.0 or steer == 0.0:
            self.reset()
            return steer

        # No accumulated time credit after missed cycles or source changes.
        dt = 0.0 if self.stamp is None else min(0.05, max(0.0, now - self.stamp))
        self.stamp = now
        previous = abs(self.last) if steer * self.last > 0 else 0.0
        self.last = math.copysign(min(abs(steer), previous + self.rate * dt), steer)
        # Keep the existing deadband on the output; never boost a small request.
        return self.last if abs(self.last) >= SBC_DEADBAND else 0.0


def _fresh(now, t, timeout):
    return t is not None and 0.0 <= now - t <= timeout


def arbitrate(now, teleop, teleop_t, nav, nav_t,
              teleop_timeout=0.5, cmd_timeout=0.4, teleop_stop=False):
    """Arbitraż /cmd_vel z zatrzaskiem STOP po teleopie.

    Zwraca ((throttle, steer), stop, zrodlo):
    - świeży teleop ma priorytet ("teleop");
    - teleop, który był aktywny i zniknął (jest zapamiętany, ale
      nieświeży), albo jawny STOP z teleopa (NaN, teleop_stop=True)
      zatrzaskuje STOP ("stop_teleop_latch") — NIE ma powrotu do Nav2,
      nawet gdy Nav2 nadal publikuje świeże komendy. Zatrzask zdejmuje
      dopiero jawne nowe polecenie/przejście po stronie wywołującego:
      nowa wiadomość teleop albo wyczyszczenie teleopa (None) po tym,
      jak także Nav2 przestał publikować (nowa sesja Nav2);
    - bez teleopa: świeży Nav2 ("nav"), inaczej jawny STOP ("stop").
    """
    if teleop_stop:
        return (0.0, 0.0), 1, "stop_teleop_latch"
    if teleop is not None:
        if _fresh(now, teleop_t, teleop_timeout):
            return teleop, 0, "teleop"
        return (0.0, 0.0), 1, "stop_teleop_latch"
    if nav is not None and _fresh(now, nav_t, cmd_timeout):
        return nav, 0, "nav"
    return (0.0, 0.0), 1, "stop"


def stop_reason(tel, tel_age, source):
    """Przyczyna blokady napędu do /ugv/status (None = napęd dostępny).

    Nigdy nie zwraca None dla FAULT/ESTOP ani dla niepełnej, sprzecznej
    lub nieświeżej telemetrii.
    """
    if tel is None or tel_age is None or not math.isfinite(tel_age) \
            or tel_age < 0 or tel_age > 1.0:
        return "brak telemetrii ESP32"
    if not valid_telemetry(tel):
        return "niepełna lub sprzeczna telemetria ESP32"
    if tel["estop"] or tel["state"] == "ESTOP":
        return "E-STOP"
    if tel["fault"] or tel["state"] == "FAULT":
        return "FAULT (re-arm wymagany)"
    if tel["fs_guard"]:
        return "failsafe RC (fs_guard)"
    if not tel["rc_ok"]:
        return "brak RC"
    if not tel["armed"] or tel["state"] != "ARMED":
        return "rozbrojony (CH5)"
    if tel["mode_hold"]:
        return ("zmiana trybu AUTO/MANUAL (mode_hold) - czekaj na "
                "neutralny drążek i zerową komendę SBC")
    if not tel["auto"]:
        return "tryb MANUAL (CH4) - AUTO zablokowane bramką RC"
    if not tel["auto_ready"]:
        return ("ESP32 niegotowy AUTO (auto_ready=0) - wymagana świeża "
                "zerowa ramka po żądaniu AUTO")
    if not (tel["fb_f"] and tel["fb_r"]):
        return "brak feedbacku płyty EFeru"
    if source == "stop_teleop_latch":
        return "STOP po teleopie (zatrzask; wymagane nowe polecenie)"
    if source == "stop_auto_gate":
        return "bramka bezpieczenstwa AUTO zamknieta/brak jej stanu"
    if source == "stop_permission_latch":
        return ("utrata zezwolenia AUTO (zatrzask; wymagana decyzja "
                "operatora/reset)")
    if source not in ("nav", "teleop"):
        return "brak świeżego /cmd_vel"
    return None


def auto_ready(tel, tel_age, source):
    """Gotowość AUTO: bramki mostu ORAZ auto_ready/mode_hold z telemetrii
    ESP32 (Codex 09). Most nie deklaruje gotowości lokalnie — brak pól
    (stare firmware), auto_ready=0, mode_hold=1 albo nieświeża ramka
    zamykają gotowość (fail-closed)."""
    return stop_reason(tel, tel_age, source) is None


# --- Codex 10: łączność operatora (WAN/panel) osobno od USB ESP32 ---
# Panel publikuje heartbeat tylko na podstawie rzeczywistych żądań
# przeglądarki operatora (GET /api/status co ~1 s); utrata WAN zatrzymuje
# heartbeat mimo sprawnego USB/LAN i procesu panelu na SBC. Most mierzy
# wiek heartbeat i publikuje rozróżniony link_status; misja po timeoutcie
# pauzuje AUTO (D2). Ręczne RC jest niezależne i może kontynuować.
OPERATOR_HEARTBEAT_TIMEOUT_S = 10.0


def parse_operator_heartbeat(raw):
    """Ścisła ramka /ugv/operator_heartbeat albo None.

    {"source":"operator_panel","session_id":str,"seq":int,"ts":liczba};
    wiek liczy most od odbioru (zegar panelu nie jest dowodem świeżości).
    """
    if not isinstance(raw, str):
        return None
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict) or data.get("source") != "operator_panel":
        return None
    session = data.get("session_id")
    if not isinstance(session, str) or not 8 <= len(session) <= 64 \
            or not all(c.isalnum() or c in "-_" for c in session):
        return None
    seq = data.get("seq")
    if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
        return None
    ts = data.get("ts")
    if isinstance(ts, bool) or not isinstance(ts, (int, float)) \
            or not math.isfinite(ts):
        return None
    return {"session_id": session, "seq": seq, "ts": float(ts)}


class OperatorLink:
    """Świeżość heartbeat panelu z ochroną przed replay/starą sesją.

    Ta sama sesja: seq musi rosnąć. Nowa sesja (restart panelu) jest
    przyjmowana, ale powrót do wcześniej widzianej sesji jest odrzucany —
    odtworzona stara ramka nie udaje żywego operatora.
    """

    def __init__(self, timeout_s=OPERATOR_HEARTBEAT_TIMEOUT_S):
        self.timeout_s = float(timeout_s) if isinstance(
            timeout_s, (int, float)) and not isinstance(timeout_s, bool) \
            and math.isfinite(timeout_s) and timeout_s > 0 \
            else OPERATOR_HEARTBEAT_TIMEOUT_S
        self._last_t = None
        self._session = None
        self._seq = -1
        self._seen_sessions = []

    def feed(self, raw, now):
        beat = parse_operator_heartbeat(raw)
        if beat is None:
            return False
        if beat["session_id"] == self._session:
            if beat["seq"] <= self._seq:
                return False  # replay / ramka spoza kolejności
        elif beat["session_id"] in self._seen_sessions:
            return False  # stara sesja po restarcie panelu
        else:
            self._seen_sessions.append(beat["session_id"])
            del self._seen_sessions[:-32]
            self._session = beat["session_id"]
        self._seq = beat["seq"]
        self._last_t = now
        return True

    def age_s(self, now):
        return None if self._last_t is None else max(0.0, now - self._last_t)

    def ok(self, now):
        age = self.age_s(now)
        return age is not None and age <= self.timeout_s


def link_status_payload(esp_ok, operator_ok, operator_age_s=None,
                        timeout_s=OPERATOR_HEARTBEAT_TIMEOUT_S):
    """Rozróżniony status łącza: ESP/USB vs operator/WAN (Codex 10)."""
    esp_ok, operator_ok = bool(esp_ok), bool(operator_ok)
    if esp_ok and operator_ok:
        reason = "ok"
    elif not esp_ok and not operator_ok:
        reason = "esp_and_operator_lost"
    elif not esp_ok:
        reason = "esp_lost"
    else:
        reason = "operator_lost"
    return {"ok": esp_ok and operator_ok, "esp_ok": esp_ok,
            "operator_ok": operator_ok, "reason": reason,
            "operator_heartbeat_age_s": (
                round(operator_age_s, 2)
                if isinstance(operator_age_s, (int, float))
                and math.isfinite(operator_age_s) else None),
            "operator_heartbeat_timeout_s": float(timeout_s)}


# Profile pakietu: (napięcie puste, pełne, wiarygodne min, wiarygodne max).
# 10S = obecne pakiety hoverboard, 12S = docelowy pakiet. Procent tylko
# dla znanego profilu i wiarygodnego napięcia; inaczej None (brak danych,
# nie zgadujemy). Wartości orientacyjne, bez obciążenia.
BATTERY_PROFILES = {
    "10S": (30.0, 42.0, 28.0, 42.6),
    "12S": (36.0, 50.4, 33.6, 51.0),
}


def battery_percentage(voltage, profile):
    """Procent naładowania 0..1 albo None, gdy profil nieznany albo
    napięcie nieświeże/niewiarygodne dla profilu (np. 50 V przy 10S)."""
    prof = BATTERY_PROFILES.get(str(profile).strip().upper()) \
        if profile is not None else None
    if prof is None or voltage is None:
        return None
    if isinstance(voltage, bool) or not isinstance(voltage, (int, float)):
        return None
    if not math.isfinite(voltage):
        return None
    empty, full, plausible_min, plausible_max = prof
    if not (plausible_min <= voltage <= plausible_max):
        return None
    return max(0.0, min(1.0, (voltage - empty) / (full - empty)))


STOP_SOURCES = ("panel", "mission")


def parse_stop_cmd(raw):
    """Ścisły kontrakt /ugv/stop_cmd -> (stop: bool, source) albo None.

    Tylko jawna poprawna komenda zmienia zatrzask: JSON {"stop": true|false}
    (bool, nie null/1/"true"; opcjonalnie "source": "panel"|"mission"|
    "operator_panel") albo plain-text "stop"/"reset". Ramki {}, {"stop":null},
    {"foo":1}, garbage zwracają None i NIE zwalniają zatrzasku.
    """
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if text.lower() == "stop":
        return (True, "panel")
    if text.lower() == "reset":
        return (False, "panel")
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("stop"), bool):
        return None
    source = data.get("source", "panel")
    if source == "operator_panel":
        source = "panel"
    if source not in STOP_SOURCES:
        return None
    return (data["stop"], source)


class StopLatches:
    """Zatrzaski STOP per źródło; reset zwalnia tylko własne źródło,
    a każda zmiana kasuje zapamiętane komendy (stara misja nie wraca)."""

    def __init__(self):
        self.latched = {s: False for s in STOP_SOURCES}

    @property
    def active(self):
        return any(self.latched.values())

    def apply(self, raw):
        """True gdy komenda poprawna i zastosowana; False = bez zmian."""
        parsed = parse_stop_cmd(raw)
        if parsed is None:
            return False
        stop, source = parsed
        self.latched[source] = stop
        return True


# --- Niezależna bramka wyjściowa AUTO -----------------------------------
# W trybie AUTO każda niezerowa komenda z SBC idzie przez ten most:
# /cmd_vel (Nav2, misja albo dowolny inny węzeł omijający misję) ORAZ
# /cmd_vel_teleop (panel/teleop SBC) — bramka obejmuje oba źródła, bez
# wyjątku dla teleopa. Stan bramek (geofence/lokalizacja/skan/energia)
# publikuje węzeł misji na /ugv/safety_gate; brak stanu, stan
# nieświeży/nieprawidłowy albo awaria oceny bramki = niezerowe komendy
# SBC zablokowane (fail-closed). Komenda zerowa i STOP nigdy nie są
# blokowane. RC/manual (CH4) i E-stop działają w ESP32 poza mostem
# i pozostają niezależne od tej bramki.
# Codex 05: ramka niesie też zgodę kierunkową geometrii strefy STOP
# Nav2 (clear_forward/clear_reverse/clear_rotate, liczona w
# safety_gates ze świeżego skanu) — teleop nie omija już
# collision_monitora; brak/zła zgoda = stop dla ruchu w tę stronę.
AUTO_GATE_SOURCES = ("mission_gates", "safety_gates")
AUTO_GATE_TIMEOUT_S = 2.0
CLEARANCE_KEYS = ("forward", "reverse", "rotate")


def _frame_clearance(data):
    """Zgoda kierunkowa z ramki bramki; brak/nie-bool = False
    (stary kontrakt bez geometrii nie otwiera ruchu — fail-closed)."""
    if not isinstance(data, dict):
        return {k: False for k in CLEARANCE_KEYS}
    return {k: data.get("clear_" + k) is True for k in CLEARANCE_KEYS}


def validate_auto_gate(data, now_stamp=None,
                       max_age_s=AUTO_GATE_TIMEOUT_S):
    """Ścisły kontrakt /ugv/safety_gate -> (poprawna_ramka, ok, powód).

    Wymaga: {"ok": bool, "source": "mission_gates", "stamp": <s>,
    "reason": str}. Stempel z przyszłości albo starszy niż max_age_s
    (względem zegara ROS mostu) = ramka odrzucona."""
    if not isinstance(data, dict):
        return False, False, "bramka: ramka nie jest obiektem"
    if not isinstance(data.get("ok"), bool):
        return False, False, "bramka: brak bool ok"
    if data.get("source") not in AUTO_GATE_SOURCES:
        return False, False, "bramka: nieznane zrodlo stanu"
    stamp = data.get("stamp")
    if isinstance(stamp, bool) or not isinstance(stamp, (int, float)) \
            or not math.isfinite(stamp):
        return False, False, "bramka: brak/zly stamp"
    if now_stamp is not None:
        if isinstance(now_stamp, bool) \
                or not isinstance(now_stamp, (int, float)) \
                or not math.isfinite(now_stamp):
            return False, False, "bramka: brak zegara do oceny stempla"
        age = float(now_stamp) - float(stamp)
        if age < -0.5 or age > max_age_s:
            return False, False, "bramka: stempel nieaktualny/przyszly"
    reason = data.get("reason", "")
    if not isinstance(reason, str):
        return False, False, "bramka: zly reason"
    return True, data["ok"], reason


class AutoGateState:
    """Ostatni stan bramki AUTO + świeżość odbioru (monotonic).

    Start: zamknięta. Nieprawidłowa ramka zamyka bramkę od razu;
    brak świeżych ramek dłużej niż timeout też ją zamyka."""

    def __init__(self, timeout_s=AUTO_GATE_TIMEOUT_S):
        self.timeout_s = float(timeout_s)
        self.ok = False
        self.reason = "brak stanu bramki AUTO"
        self.receipt_t = None
        self._clearance = {k: False for k in CLEARANCE_KEYS}

    def update(self, data, now, now_stamp=None):
        """True gdy ramka poprawna i przyjęta; zła ramka = zamknięta."""
        try:
            valid, ok, reason = validate_auto_gate(
                data, now_stamp=now_stamp, max_age_s=self.timeout_s)
        except Exception:
            valid, ok, reason = False, False, "bramka: blad walidacji"
        if not valid or isinstance(now, bool) \
                or not isinstance(now, (int, float)) \
                or not math.isfinite(now):
            self.ok = False
            self.reason = reason if not valid else "bramka: zly czas odbioru"
            self.receipt_t = None
            self._clearance = {k: False for k in CLEARANCE_KEYS}
            return False
        self.ok = ok
        self.reason = reason
        self.receipt_t = float(now)
        self._clearance = _frame_clearance(data)
        return True

    def clearance(self, now):
        """Świeża zgoda kierunkowa strefy STOP; nieświeża/zła ramka
        = wszystkie kierunki zamknięte (fail-closed, Codex 05)."""
        try:
            age = self.age_s(now)
            if age is None or not (0.0 <= age <= self.timeout_s):
                return {k: False for k in CLEARANCE_KEYS}
            return dict(self._clearance)
        except Exception:
            return {k: False for k in CLEARANCE_KEYS}

    def age_s(self, now):
        if self.receipt_t is None or isinstance(now, bool) \
                or not isinstance(now, (int, float)) \
                or not math.isfinite(now):
            return None
        return float(now) - self.receipt_t

    def is_ok(self, now):
        """Fail-closed: tylko jawne świeże ok=True otwiera AUTO."""
        try:
            age = self.age_s(now)
            return bool(self.ok is True and age is not None
                        and 0.0 <= age <= self.timeout_s)
        except Exception:
            return False


def _is_zero_cmd(cmd):
    """True tylko dla poprawnej komendy (throttle, steer) == (0, 0);
    komenda niezerowa, NaN/inf albo o złym kształcie = niezerowa
    (fail-closed przy zamkniętej bramce)."""
    try:
        values = tuple(cmd)
    except TypeError:
        return False
    return len(values) == 2 and all(
        not isinstance(v, bool) and isinstance(v, (int, float))
        and math.isfinite(v) and float(v) == 0.0 for v in values)


def _cmd_clear(cmd, clearance):
    """Czy zgoda kierunkowa obejmuje komendę (throttle, steer):
    throttle>0 przód, <0 tył, steer!=0 obrót (łuk wymaga obu).
    Brak zgody / zła komenda = False; zero = True."""
    if _is_zero_cmd(cmd):
        return True
    try:
        throttle, steer = cmd
    except (TypeError, ValueError):
        return False
    if not all(not isinstance(v, bool) and isinstance(v, (int, float))
               and math.isfinite(v) for v in (throttle, steer)):
        return False
    if not isinstance(clearance, dict):
        return False
    if throttle > 0 and clearance.get("forward") is not True:
        return False
    if throttle < 0 and clearance.get("reverse") is not True:
        return False
    if steer != 0 and clearance.get("rotate") is not True:
        return False
    return True


def gated_arbitrate(now, teleop, teleop_t, nav, nav_t,
                    teleop_timeout=0.5, cmd_timeout=0.4,
                    teleop_stop=False, auto_gate_ok=False, clearance=None):
    """Arbitraż z bramką AUTO na wyjściu mostu: przy zamkniętej bramce
    KAŻDA niezerowa komenda SBC — z /cmd_vel (Nav2/misja/inne źródło)
    i z /cmd_vel_teleop (panel/teleop), bez wyjątku — daje STOP
    ("stop_auto_gate"), a nie ruch. Komenda zerowa z obu źródeł zawsze
    przechodzi, a zatrzask STOP po teleopie / jawny STOP nigdy nie są
    blokowane. RC/manual i E-stop są w ESP32, poza tym arbitrażem.

    Codex 05: przy otwartej bramce AUTO niezerowa komenda wymaga też
    zgody kierunkowej strefy STOP (clearance z safety_gates, ta sama
    geometria co collision_monitor Nav2) — teleop ku bliskiej
    przeszkodzie, obrót przy przeszkodzie w strefie i brak danych
    geometrii dają STOP ("stop_collision"), nie ruch."""
    cmd, stop, source = arbitrate(now, teleop, teleop_t, nav, nav_t,
                                  teleop_timeout, cmd_timeout,
                                  teleop_stop=teleop_stop)
    if auto_gate_ok is True:
        if source in ("teleop", "nav") and not _cmd_clear(cmd, clearance):
            return (0.0, 0.0), 1, "stop_collision"
        return cmd, stop, source
    if source == "stop":
        # Luka komend przy zamkniętej bramce: przyczyną STOP jest
        # utrata zezwolenia, nie zwykła luka w ważnej misji. Bez tego
        # ZeroAfterStopGate nie obserwował utraty bramki w postoju.
        return (0.0, 0.0), 1, "stop_auto_gate"
    if source not in ("teleop", "nav"):
        return cmd, stop, source
    if _is_zero_cmd(cmd):
        return (0.0, 0.0), 0, source
    return (0.0, 0.0), 1, "stop_auto_gate"


class ZeroAfterStopGate:
    """Świeża zerowa ramka po STOP, wymagana przez kontrakt ESP32.

    Firmware/mock kasują autoReady na ramce stop=1 i odzyskują ją
    wyłącznie świeżą zerową ramką stop=0 nowszą niż STOP. Arbitraż
    mostu przechodził jednak wprost ze stop=1 (np. luka /cmd_vel
    podczas Wait/clear-costmap w recovery Nav2, dłuższa niż
    cmd_timeout) do niezerowej komendy BackUp/Spin: ESP32 odrzucał
    ją w nieskończoność, bo zerowa ramka nigdy nie nadeszła
    (recovery_reroute E2E #10: cmd_v<0, drive_v=0).

    Bramka wstawia dokładnie jeden cykl prawdziwej zerowej komendy
    stop=0 przed pierwszą niezerową komendą po stop=1 — ale TYLKO
    po zwykłej luce komend w ważnej misji (źródło "stop": brak
    świeżego /cmd_vel przy otwartej bramce, np. Wait/clear-costmap
    w recovery). Utrata zezwolenia to co innego: zamknięta/nieświeża
    bramka AUTO ("stop_auto_gate"), jawny STOP panel/mission
    ("stop_panel") i zatrzask teleopa ("stop_teleop_latch") — oraz
    każde nieznane źródło STOP (fail-closed) — zatrzaskują tu
    zezwolenie. Po powrocie bramki aktywny strumień ruchu NIE wznawia
    napędu samoczynnie (reprodukcja E2E #11: gate False->True przy
    cmd_v=0.5 dawało drive=0.5 bez operatora, zanim niezależny
    zatrzask misji zdążył dotrzeć): most trzyma stop=1
    ("stop_permission_latch") do jawnej decyzji operatora
    (operator_reset: reset /ugv/stop_cmd, czyli start/resume misji
    albo reset panelu; świeże polecenie teleopa zwalnia wyłącznie
    zatrzask teleopa). Po resecie nadal obowiązuje zerowa ramka
    przed pierwszą niezerową komendą. To realizacja kontraktu
    gotowości AUTO, nie obejście STOP ani auto-resume po alarmie.

    Kontrakt przejść (E2E #11, odbiór częściowy bc8df33): stan
    bramki jest obserwowany w KAŻDYM cyklu (apply(auto_gate_ok=...)),
    niezależnie od komendy — utrata zezwolenia po jego uzyskaniu
    zatrzaskuje także podczas postoju (komenda zerowa) i luki
    /cmd_vel, nie tylko podczas ruchu. Przed pierwszym uzyskaniem
    zezwolenia (start systemu) zamknięta bramka nie zatrzaskuje:
    pierwsze otwarcie bramki wymaga resetu operatora (D3: zatrzask restartu). Nakładające się
    przyczyny STOP zachowują silniejszy zatrzask: zatrzask teleopa
    (zwalniany świeżym teleopem) nigdy nie nadpisuje utraty bramki
    ani jawnego STOP. Reset operatora przy nadal zamkniętej bramce
    nie wystarcza — kolejny cykl utraty zatrzaskuje ponownie, więc
    skuteczny reset następuje po powrocie bramki. Zwykła luka przy
    nieprzerwanie ważnej bramce nadal umożliwia recovery/cofanie
    samą zerową ramką.
    """

    # Jedyne źródło STOP, po którym wolno wznowić ruch samą zerową
    # ramką: zwykła luka komend przy zachowanym zezwoleniu.
    GAP_SOURCE = "stop"
    # Siła zatrzasku: teleop zwalnia świeże polecenie operatora,
    # pozostałe przyczyny wyłącznie jawny reset /ugv/stop_cmd.
    _LATCH_RANK = {"stop_teleop_latch": 1}

    def __init__(self):
        # D3: świeży proces mostu startuje z zatrzaskiem zezwolenia.
        # Restart mostu kasuje zatrzaski STOP/zezwolenia poprzedniego
        # procesu, więc bez tego aktywny strumień /cmd_vel starej misji
        # ruszyłby po samej zerowej ramce. Pierwszy ruch SBC dopiero po
        # jawnej decyzji operatora (reset /ugv/stop_cmd: start/resume
        # misji albo reset panelu) i zerowej ramce. RC MANUAL w ESP32
        # działa niezależnie od mostu i nie jest tu blokowane.
        self.need_zero = True
        self.permission_latch = True
        self.latch_source = "stop_bridge_restart"
        # Czy zezwolenie bramki AUTO kiedykolwiek obowiązywało.
        # Utrata przed pierwszym uzyskaniem (start) nie zatrzaskuje.
        self.permission_granted = False

    def _latch(self, source):
        """Zatrzasknij zezwolenie; słabsza przyczyna nie nadpisuje
        silniejszej (np. teleop po utracie bramki AUTO)."""
        rank = self._LATCH_RANK.get(source, 2)
        current = self._LATCH_RANK.get(self.latch_source, 2) \
            if self.permission_latch else 0
        if rank > current:
            self.latch_source = source
        self.permission_latch = True
        self.need_zero = True

    def operator_reset(self, source=None):
        """Jawna decyzja operatora zwalnia zatrzask zezwolenia.

        source=None (reset /ugv/stop_cmd: start/resume misji albo
        reset panelu) zwalnia każdy zatrzask; source="stop_teleop_latch"
        (świeże polecenie teleopa) zwalnia wyłącznie zatrzask teleopa,
        nigdy utraty bramki AUTO ani jawnego STOP. Po resecie pierwsza
        niezerowa komenda nadal wymaga zerowej ramki. Reset nie kasuje
        historii zezwolenia: przy nadal zamkniętej bramce następny
        cykl zatrzaskuje ponownie."""
        if source is not None and self.latch_source != source:
            return False
        self.permission_latch = False
        self.latch_source = None
        self.need_zero = True
        return True

    def apply(self, cmd, stop, source, auto_gate_ok=None):
        """Jeden cykl mostu. auto_gate_ok: bieżący stan bramki AUTO
        (True/False) obserwowany niezależnie od komendy; None tylko
        dla wywołań bez informacji o bramce — wtedy źródło
        "stop_auto_gate" samo oznacza utratę zezwolenia
        (fail-closed), a źródła ruchu/luki/teleopa oznaczają bramkę
        otwartą. Most produkcyjny zawsze przekazuje bool."""
        if auto_gate_ok is True:
            self.permission_granted = True
        elif auto_gate_ok is None and source in (
                "nav", "teleop", self.GAP_SOURCE, "stop_teleop_latch"):
            self.permission_granted = True
        gate_lost = auto_gate_ok is False and self.permission_granted
        if gate_lost:
            # Utrata zezwolenia po jego uzyskaniu: zatrzask niezależnie
            # od komendy (ruch, zero, luka, zatrzask teleopa, panel).
            self._latch("stop_auto_gate")
            if stop and source != self.GAP_SOURCE:
                return (0.0, 0.0), 1, source
            return (0.0, 0.0), 1, "stop_auto_gate"
        if stop:
            self.need_zero = True
            if source == self.GAP_SOURCE:
                pass  # zwykła luka przy ważnej bramce: bez zatrzasku
            elif source == "stop_collision":
                # STOP strefy kolizji (Codex 05) jak collision_monitor
                # Nav2: bez zatrzasku zezwolenia — po zwolnieniu toru
                # albo zmianie kierunku od przeszkody ruch wraca po
                # zerowej ramce, bez resetu operatora (recovery Nav2).
                pass
            elif source == "stop_auto_gate" and auto_gate_ok is False:
                # Zamknięta bramka przed pierwszym zezwoleniem (start
                # systemu): blokada bieżąca, bez zatrzasku. Utrata po
                # uzyskaniu zezwolenia obsłużona wyżej (gate_lost).
                pass
            else:
                # Jawny STOP, zatrzask teleopa, nieznane źródło oraz
                # stop_auto_gate bez informacji o bramce (fail-closed).
                self._latch(source)
            return cmd, stop, source
        if self.permission_latch:
            return (0.0, 0.0), 1, "stop_permission_latch"
        if _is_zero_cmd(cmd):
            self.need_zero = False
            return (0.0, 0.0), 0, source
        if self.need_zero:
            self.need_zero = False
            return (0.0, 0.0), 0, "zero_after_stop"
        return cmd, stop, source


class SerialLink:
    """Właściciel portu szeregowego mostu: reconnect bez blokowania zapisu.

    Ustalenie Codex 08: wcześniej reconnect spał 1 s pod tym samym zamkiem,
    który brał zapis komendy 20 Hz — zapis blokował się dłużej niż failsafe
    SBC ESP32 (500 ms), a przy kolejnych nieudanych próbach reconnectu
    zamek mógł głodzić zapis przez kilka backoffów z rzędu.

    Zasady:
    - zamek chroni wyłącznie referencję portu i stan łącza; nigdy nie jest
      trzymany podczas sleep/backoffu, otwierania ani zamykania portu,
      a zapis pod zamkiem ogranicza write_timeout portu (0,2 s);
    - przy niedostępnym porcie zapis kończy się od razu (fail-fast)
      i ramka jest PORZUCANA — nic nie jest kolejkowane, więc po powrocie
      łącza nie wychodzi żadna stara komenda; brak świeżych ramek to STOP
      po stronie ESP32 (failsafe SBC), nie ruch z bufora;
    - reconnect robi wyłącznie wątek odczytu (jeden właściciel otwierania
      i zamykania portu); błąd zapisu/odczytu tylko oznacza łącze jako
      niedostępne i zgłasza potrzebę reconnectu;
    - `generation` rośnie przy każdej utracie i odzyskaniu łącza, żeby
      cykl komend wykrył flap także między swoimi cyklami i wymusił
      zerową ramkę przed ruchem (UgvBridge._observe_link).
    """

    def __init__(self, opener, backoff_s=1.0, sleep=None):
        # Importy lokalne: testy hostowe wykonują czystą logikę mostu
        # ze źródła w namespace bez importów modułu (bez ROS/pyserial).
        import threading
        import time as _time
        self._opener = opener
        self._backoff_s = backoff_s
        self._sleep = sleep if sleep is not None else _time.sleep
        self._lock = threading.Lock()
        self._ser = None
        self._retired = []  # porty do zamknięcia przez wątek reconnectu
        self.down = True
        self.need_reconnect = True
        self.generation = 0
        self.last_error = None

    def open_initial(self):
        """Pierwsze otwarcie przy starcie węzła; błąd = błąd startu."""
        ser = self._opener()
        with self._lock:
            self._ser = ser
            self.down = False
            self.need_reconnect = False
            self.generation += 1
        return ser

    def _mark_down_locked(self, ser, exc):
        """Oznacz łącze niedostępne (zamek trzymany). Port trafia do
        wycofanych i zamyka go wątek reconnectu — zapis nie zamyka portu
        równolegle z odczytem."""
        if self._ser is ser:
            self._ser = None
            self._retired.append(ser)
        if not self.down:
            self.down = True
            self.generation += 1
        self.need_reconnect = True
        self.last_error = exc

    def write(self, data):
        """Zapisz ramkę; True tylko gdy port ją przyjął. Niedostępny port
        albo błąd zapisu = False od razu (fail-fast), ramka porzucona."""
        with self._lock:
            ser = self._ser
            if ser is None:
                self.need_reconnect = True
                return False
            try:
                ser.write(data)
            except Exception as exc:
                self._mark_down_locked(ser, exc)
                return False
            return True

    def readline(self, size=4096):
        """Odczyt telemetrii poza zamkiem (timeout portu ogranicza czas).
        Błąd oznacza łącze niedostępne i propaguje do wątku odczytu."""
        with self._lock:
            ser = self._ser
        if ser is None:
            raise OSError("port szeregowy niedostępny")
        try:
            return ser.readline(size)
        except Exception as exc:
            with self._lock:
                self._mark_down_locked(ser, exc)
            raise

    def reconnect(self):
        """Jedna próba odzyskania portu (wyłącznie wątek odczytu).
        Zamykanie, otwieranie i backoff poza zamkiem: zapis w tym czasie
        kończy się fail-fast zamiast czekać. True = port odzyskany."""
        with self._lock:
            retired, self._retired = self._retired, []
            if self._ser is not None:
                retired.append(self._ser)
                self._ser = None
            if not self.down:
                self.down = True
                self.generation += 1
            self.need_reconnect = True
        for ser in retired:
            try:
                ser.close()
            except Exception:
                pass
        try:
            ser = self._opener()
        except Exception as exc:
            with self._lock:
                self.last_error = exc
            self._sleep(self._backoff_s)  # poza zamkiem: zapis fail-fast
            return False
        with self._lock:
            self._ser = ser
            self.down = False
            self.need_reconnect = False
            self.generation += 1
            self.last_error = None
        return True


class UgvBridge(Node):
    def __init__(self):
        super().__init__("ugv_bridge")
        self.declare_parameter("port", "/dev/ttyACM0")
        self.declare_parameter("baud", 115200)
        self.declare_parameter("wheel_radius", 0.0825)  # koło 6,5"
        self.declare_parameter("track_width", 0.52)     # ZMIERZ
        self.declare_parameter("max_speed", 5.5)        # m/s ~20 km/h
        self.declare_parameter("nav_spin_rise_rad_s2", 0.0)
        self.declare_parameter("cmd_timeout", 0.4)
        self.declare_parameter("teleop_timeout", 0.5)
        # Profil pakietu: "10S" (obecne hoverboard), "12S" (docelowy)
        # albo "unknown" = nie publikuj procentu. Bez configu bezpiecznie
        # "unknown"; bridge.yaml ustawia profil zamontowanego pakietu.
        self.declare_parameter("battery_profile", "unknown")
        # Świeżość stanu bramki AUTO (/ugv/safety_gate z węzła misji);
        # brak/nieświeży stan = niezerowe komendy SBC (/cmd_vel
        # i /cmd_vel_teleop) zablokowane; zero/STOP zawsze przechodzą.
        self.declare_parameter("auto_gate_timeout_s", AUTO_GATE_TIMEOUT_S)
        # Codex 10: brak heartbeat panelu dłużej niż ten czas = utrata
        # operatora/WAN (misja pauzuje AUTO; RC ręczne bez zmian).
        self.declare_parameter("operator_heartbeat_timeout_s",
                               OPERATOR_HEARTBEAT_TIMEOUT_S)
        for w in ("fl", "fr", "rl", "rr"):
            self.declare_parameter(f"sign_{w}", 1)  # kalibracja znaku RPM koła
        
        self.wheel_r = self.get_parameter("wheel_radius").value
        self.track = self.get_parameter("track_width").value
        self.max_speed = self.get_parameter("max_speed").value

        if serial is None:
            raise RuntimeError("Brak pyserial: pip install pyserial")
        if not all(math.isfinite(v) and v > 0
                   for v in (self.max_speed, self.track, self.wheel_r)):
            raise ValueError("max_speed/track_width/wheel_radius muszą być > 0")
        spin_rise = self.get_parameter("nav_spin_rise_rad_s2").value
        if not math.isfinite(spin_rise) or spin_rise < 0:
            raise ValueError("nav_spin_rise_rad_s2 must be finite and nonnegative")
        self.spin_rise_limit = (
            NavSpinRiseLimit(spin_rise * self.track / (2 * self.max_speed * PATROL_LIMIT))
            if spin_rise else None)
        # Port należy do SerialLink: reconnect (backoff poza zamkiem
        # zapisu) robi wątek odczytu, zapis przy awarii fail-fast.
        port = self.get_parameter("port").value
        baud = self.get_parameter("baud").value
        self.link = SerialLink(lambda: serial.Serial(
            port, baud, timeout=0.1, write_timeout=0.2))
        self.link.open_initial()
        self._link_generation_seen = self.link.generation

        self.cmd = None; self.cmd_time = 0.0
        self.teleop = None; self.teleop_time = 0.0
        self.teleop_stop = False  # jawny STOP z teleopa (np. NaN)
        self.boot_id = uuid.uuid4().hex  # D3: sesja procesu mostu
        self.stop_latches = StopLatches()  # zatrzaski /ugv/stop_cmd per źródło
        self.zero_gate = ZeroAfterStopGate()  # zerowa ramka po stop=1
        gate_timeout = self.get_parameter("auto_gate_timeout_s").value
        self.auto_gate = AutoGateState(
            gate_timeout if isinstance(gate_timeout, (int, float))
            and math.isfinite(gate_timeout) and gate_timeout > 0
            else AUTO_GATE_TIMEOUT_S)
        self.operator_link = OperatorLink(
            self.get_parameter("operator_heartbeat_timeout_s").value)
        self.last_tel = None; self.last_tel_time = 0.0
        self.source = "stop"
        self.x = self.y = self.yaw = 0.0
        self.last_odom_t = time.monotonic()

        self.create_subscription(Twist, "/cmd_vel", self.on_cmd_vel, 10)
        self.create_subscription(Twist, "/cmd_vel_teleop",
                                 self.on_teleop, 10)
        self.create_subscription(String, "/ugv/stop_cmd",
                                 self.on_stop_cmd, 10)
        self.create_subscription(String, "/ugv/safety_gate",
                                 self.on_auto_gate, 10)
        self.create_subscription(String, "/ugv/operator_heartbeat",
                                 self.on_operator_heartbeat, 10)
        self.status_pub = self.create_publisher(String, "/ugv/status", 10)
        self.link_pub = self.create_publisher(String, "/ugv/link_status", 10)
        self._link_state = None
        self.diag_pub = self.create_publisher(
            DiagnosticArray, "/diagnostics", 10)
        self.create_timer(0.5, self.publish_status)
        self.odom_pub = self.create_publisher(Odometry, "/odom", 10)
        self.bat_pub = self.create_publisher(BatteryState, "/battery_state", 10)
        self.create_timer(0.05, self.send_cmd)  # 20 Hz, failsafe ESP32 = 500 ms

        # TF odom->base_footprint publikuje WYŁĄCZNIE EKF
        # (robot_localization, ekf.yaml publish_tf=true). Most publikuje
        # tylko /odom (child base_footprint) — jeden właściciel TF.
        threading.Thread(target=self.read_telemetry, daemon=True).start()
        self.get_logger().info("UGV bridge gotowy")

    def on_cmd_vel(self, msg: Twist):
        # NaN/inf odrzucamy w całości: min/max z NaN potrafi dać 100% komendy.
        cmd = twist_to_cmd(msg.linear.x, msg.angular.z,
                           self.max_speed, self.track)
        if cmd is None:  # NaN/inf: STOP od razu, nie kontynuuj poprzedniej
            self.get_logger().warn("cmd_vel: NaN/inf, stop",
                                   throttle_duration_sec=5.0)
            self.cmd = None
            self.cmd_time = 0.0
            return
        self.cmd = cmd
        self.cmd_time = time.monotonic()

    def on_teleop(self, msg: Twist):
        cmd = twist_to_cmd(msg.linear.x, msg.angular.z,
                           self.max_speed, self.track)
        if cmd is None:
            # NaN/inf z teleopa = jawny STOP z zatrzaskiem, nie zerowa
            # komenda stop=0 i nie powrót do Nav2.
            self.get_logger().warn("cmd_vel_teleop: NaN/inf, STOP",
                                   throttle_duration_sec=5.0)
            self.teleop = (0.0, 0.0)
            self.teleop_stop = True
        else:
            self.teleop = cmd
            self.teleop_stop = False
            # Świeże polecenie operatora zwalnia wyłącznie zatrzask
            # teleopa; utrata bramki AUTO / jawny STOP nadal wymagają
            # resetu /ugv/stop_cmd (ZeroAfterStopGate.operator_reset).
            self.zero_gate.operator_reset(source="stop_teleop_latch")
        self.teleop_time = time.monotonic()

    def on_auto_gate(self, msg):
        # Stan bramki AUTO z węzła misji; zła/nieświeża ramka zamyka
        # bramkę (AutoGateState), nie zostawia poprzedniego "ok".
        try:
            data = json.loads(msg.data)
        except (ValueError, TypeError, AttributeError):
            data = None
        now_stamp = self.get_clock().now().nanoseconds / 1e9
        if not self.auto_gate.update(data, time.monotonic(),
                                     now_stamp=now_stamp):
            self.get_logger().warn(
                f"/ugv/safety_gate: odrzucona ramka ({self.auto_gate.reason})",
                throttle_duration_sec=5.0)

    @property
    def panel_stop(self):
        return self.stop_latches.active

    def on_stop_cmd(self, msg):
        # Tylko jawna poprawna komenda zmienia zatrzask (parse_stop_cmd);
        # zła ramka ({}, {"stop":null}, garbage) NIE zwalnia STOP.
        # STOP i reset kasują stare cmd/teleop: reset nie wznawia misji,
        # napęd ruszy dopiero na świeżą komendę po resecie.
        parsed = parse_stop_cmd(msg.data)
        if parsed is None or not self.stop_latches.apply(msg.data):
            self.get_logger().warn(
                f"/ugv/stop_cmd: odrzucona ramka {msg.data!r}",
                throttle_duration_sec=5.0)
            return
        if parsed[0] is False:
            # Jawny reset (start/resume misji albo reset panelu) to
            # decyzja operatora: zwalnia też zatrzask zezwolenia po
            # utracie bramki AUTO. Sam powrót bramki go nie zwalnia.
            self.zero_gate.operator_reset()
        self.cmd = None; self.cmd_time = 0.0
        self.teleop = None; self.teleop_time = 0.0
        self.teleop_stop = False

    def on_operator_heartbeat(self, msg):
        if not self.operator_link.feed(msg.data, time.monotonic()):
            self.get_logger().warn(
                "/ugv/operator_heartbeat: odrzucona ramka "
                "(zła/replay/stara sesja)", throttle_duration_sec=5.0)

    def publish_status(self):
        age = time.monotonic() - self.last_tel_time if self.last_tel else 999
        tel = self.last_tel
        fresh_valid = tel is not None and age <= 1.0 and valid_telemetry(tel)
        reason = stop_reason(tel, age, self.source)
        ready = auto_ready(tel, age, self.source)
        # Przy nieświeżej/niepełnej telemetrii nie pokazujemy starych
        # flag jako bieżących: wszystko False, stan jawnie nieznany.
        status = {
            "bridge_boot_id": self.boot_id,
            "state": tel["state"] if fresh_valid else
                     ("STALE_TELEMETRY" if tel else "NO_TELEMETRY"),
            "source": self.source, "stop_reason": reason,
            "telemetry_age_s": round(age, 2),
            "telemetry_valid": bool(fresh_valid),
            "armed": bool(fresh_valid and tel["armed"]),
            "auto": bool(fresh_valid and tel["auto"]),
            "rc_ok": bool(fresh_valid and tel["rc_ok"]),
            "fault": bool(fresh_valid and tel["fault"]),
            "estop": bool(fresh_valid and tel["estop"]),
            "fs_guard": bool(fresh_valid and tel["fs_guard"]),
            "mcu_auto_ready": bool(fresh_valid and tel["auto_ready"]),
            "mode_hold": bool(fresh_valid and tel["mode_hold"]),
            "auto_ready": bool(ready),
            "drive_available": bool(ready),
            "auto_gate_ok": bool(self.auto_gate.is_ok(time.monotonic())),
            "auto_gate_reason": self.auto_gate.reason,
            "collision_clear": self.auto_gate.clearance(time.monotonic()),
            "auto_gate_age_s": (round(self.auto_gate.age_s(
                time.monotonic()), 2)
                if self.auto_gate.age_s(time.monotonic()) is not None
                else None),
            "esp_link_ok": bool(fresh_valid),
            "operator_link_ok": bool(
                self.operator_link.ok(time.monotonic())),
            "operator_heartbeat_age_s": (
                round(self.operator_link.age_s(time.monotonic()), 2)
                if self.operator_link.age_s(time.monotonic()) is not None
                else None),
            "operator_heartbeat_timeout_s": self.operator_link.timeout_s,
            "battery_profile": str(
                self.get_parameter("battery_profile").value),
            **status_telemetry_fields(tel, fresh_valid),
        }
        # Watchdog łączności (Codex 10): ESP/USB i operator/WAN osobno.
        # Publikowany cyklicznie z publish_status (0,5 s); mission_node
        # przy ok=false (dowolna strona) anuluje cel, pauzuje AUTO
        # i zatrzaskuje STOP, z rozróżnioną przyczyną.
        payload = link_status_payload(
            fresh_valid, self.operator_link.ok(time.monotonic()),
            operator_age_s=self.operator_link.age_s(time.monotonic()),
            timeout_s=self.operator_link.timeout_s)
        status["link_ok"] = payload["ok"]
        status["link_reason"] = payload["reason"]
        self._link_state = payload["reason"]
        msg = String(); msg.data = json.dumps(status)
        self.status_pub.publish(msg)
        lmsg = String(); lmsg.data = json.dumps(payload)
        self.link_pub.publish(lmsg)
        diag = DiagnosticArray()
        diag.header.stamp = self.get_clock().now().to_msg()
        st = DiagnosticStatus()
        st.name = "ugv_bridge"
        st.level = DiagnosticStatus.OK if reason is None else DiagnosticStatus.WARN
        st.message = reason or "napęd dostępny"
        st.values = [KeyValue(key=k, value=str(v)) for k, v in status.items()]
        diag.status = [st]
        self.diag_pub.publish(diag)

    def _observe_link(self):
        """Utrata/powrót łącza szeregowego wykryta w cyklu komend:
        komendy sprzed awarii i zebrane podczas niej nie wznawiają napędu
        po reconnect, a pierwsza dostarczona ramka po powrocie to STOP/
        zero (kontrakt autoReady ESP32), nie ruch. Zatrzask STOP teleopa
        zostaje (fail-closed); brak świeżych ramek trzyma STOP failsafe
        SBC po stronie ESP32."""
        if self.link.generation == self._link_generation_seen:
            return
        self._link_generation_seen = self.link.generation
        self.cmd = None; self.cmd_time = 0.0
        self.teleop = None; self.teleop_time = 0.0
        self.zero_gate.need_zero = True

    def send_cmd(self):
        self._observe_link()
        now = time.monotonic()
        # Zatrzask STOP po teleopie zdejmuje dopiero jawne przejście:
        # nowa wiadomość teleop (on_teleop) albo koniec sesji Nav2
        # (Nav2 też przestał publikować) — następna świeża komenda Nav2
        # jest wtedy nowym poleceniem, a nie kontynuacją sprzed teleopa.
        if (self.teleop is not None or self.teleop_stop) and \
                not _fresh(now, self.cmd_time,
                           self.get_parameter("cmd_timeout").value) and \
                not _fresh(now, self.teleop_time,
                           self.get_parameter("teleop_timeout").value):
            self.teleop = None
            self.teleop_stop = False
        # Stan bramki AUTO obserwowany w każdym cyklu, także przy
        # zatrzasku panelu i podczas postoju/luki: utrata zezwolenia
        # po jego uzyskaniu zatrzaskuje niezależnie od komendy.
        try:
            gate_ok = self.auto_gate.is_ok(now)
        except Exception:
            gate_ok = False
        if self.panel_stop:
            (throttle, steer), stop, self.source = (0.0, 0.0), 1, "stop_panel"
        else:
            # Bramka wyjściowa AUTO na arbitrażu: obejmuje każde źródło
            # /cmd_vel i /cmd_vel_teleop; awaria/brak stanu bramki =
            # stop dla niezerowych komend SBC (zero/STOP przechodzą,
            # zatrzask STOP panelu powyżej ma pierwszeństwo).
            (throttle, steer), stop, self.source = gated_arbitrate(
            now, self.teleop, self.teleop_time,
            self.cmd, self.cmd_time,
            self.get_parameter("teleop_timeout").value,
            self.get_parameter("cmd_timeout").value,
            teleop_stop=self.teleop_stop, auto_gate_ok=gate_ok,
            clearance=self.auto_gate.clearance(now))
        # Kontrakt ESP32: po zwykłej luce komend pierwsza niezerowa
        # komenda musi być poprzedzona świeżą zerową ramką stop=0
        # (ZeroAfterStopGate). Utrata bramki AUTO / jawny STOP
        # zatrzaskują zezwolenie do resetu operatora — powrót bramki
        # przy aktywnym strumieniu ruchu nie wznawia napędu.
        (throttle, steer), stop, self.source = self.zero_gate.apply(
            (throttle, steer), stop, self.source, auto_gate_ok=gate_ok)
        if self.spin_rise_limit is not None:
            steer = self.spin_rise_limit.apply(now, throttle, steer, stop, self.source)
        line = json.dumps({"throttle": throttle, "steer": steer,
                           "stop": stop}, separators=(",", ":")) + "\n"
        if not self.link.write(line.encode()):
            if self.spin_rise_limit is not None:
                self.spin_rise_limit.reset()
            # Port zniknął (restart ESP32) albo reconnect w toku: ramka
            # porzucona, cykl nie czeka na backoff (Codex 08). Jeden
            # właściciel portu (wątek odczytu) reconnectuje; brak
            # świeżych ramek = STOP failsafe SBC po stronie ESP32.
            self.get_logger().warn(
                f"Serial write: port niedostępny ({self.link.last_error}), "
                "ramka porzucona", throttle_duration_sec=5.0)

    def reconnect(self):
        # ESP32 po restarcie wraca jako ten sam /dev/ttyACMx — otwórz port
        # od nowa, inaczej most jest martwy do restartu węzła. Zamykanie,
        # otwieranie i backoff 1 s poza zamkiem zapisu (SerialLink):
        # zapis komendy w tym czasie kończy się fail-fast.
        if self.link.reconnect():
            self.get_logger().info("Serial: połączono ponownie")
            return True
        self.get_logger().warn(f"Serial reconnect: {self.link.last_error}",
                               throttle_duration_sec=5.0)
        return False

    def read_telemetry(self):
        while rclpy.ok():
            if self.link.need_reconnect:
                if not self.reconnect():
                    continue  # backoff przespany poza zamkiem zapisu
            try:
                raw = self.link.readline(4096).decode(errors="ignore").strip()
                if not raw.startswith("{"):
                    continue
                tel = json.loads(raw)
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                # Błąd danych != awaria portu: nie reconnectuj, tylko zgłoś.
                self.get_logger().warn(f"Telemetria: zła ramka ({exc})",
                                       throttle_duration_sec=5.0)
                continue
            except Exception as exc:
                # Awaria portu: SerialLink oznaczył łącze niedostępne,
                # następna iteracja reconnectuje. Krótka pauza przeciw
                # ciasnej pętli 100% CPU przy porcie, który otwiera się,
                # ale od razu pada na odczycie; zapis fail-fast.
                self.get_logger().warn(f"Serial read: {exc}",
                                       throttle_duration_sec=5.0)
                time.sleep(0.05)
                continue
            if not valid_telemetry(tel):
                self.get_logger().warn("Telemetria: zły schemat/wartości",
                                       throttle_duration_sec=5.0)
                continue
            self.last_tel = tel
            self.last_tel_time = time.monotonic()
            try:
                self.publish_odom(tel)
                self.publish_battery(tel)
            except Exception as exc:  # zła telemetria nie zabija wątku
                self.get_logger().warn(f"Telemetria: {exc}",
                                       throttle_duration_sec=5.0)

    def publish_odom(self, tel):
        # Stare RPM po odpięciu płyty NIE mogą dalej całkować pozycji.
        if not (tel.get("fb_f") and tel.get("fb_r")):
            self.last_odom_t = time.monotonic()
            return
        # RPM kół -> prędkości liniowe stron (średnia przód/tył)
        def rpm_to_ms(rpm):
            return rpm * 2 * math.pi * self.wheel_r / 60.0

        s = {w: (1 if self.get_parameter(f"sign_{w}").value >= 0 else -1)
             for w in ("fl", "fr", "rl", "rr")}
        v_left = rpm_to_ms((s["fl"] * tel["rpm_fl"] + s["rl"] * tel["rpm_rl"]) / 2)
        v_right = rpm_to_ms((s["fr"] * tel["rpm_fr"] + s["rr"] * tel["rpm_rr"]) / 2)
        v = (v_left + v_right) / 2
        omega = (v_right - v_left) / self.track

        now = time.monotonic()
        dt = now - self.last_odom_t
        self.last_odom_t = now
        if 0 < dt < 1.0:
            self.yaw = math.atan2(math.sin(self.yaw + omega * dt),
                                  math.cos(self.yaw + omega * dt))
            self.x += v * math.cos(self.yaw) * dt
            self.y += v * math.sin(self.yaw) * dt

        msg = Odometry()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = "odom"
        # base_footprint = rzut na grunt; base_link jest nad nim (URDF).
        # TF odom->base_footprint należy wyłącznie do EKF.
        msg.child_frame_id = "base_footprint"
        msg.pose.pose.position.x = self.x
        msg.pose.pose.position.y = self.y
        msg.pose.pose.orientation.z = math.sin(self.yaw / 2)
        msg.pose.pose.orientation.w = math.cos(self.yaw / 2)
        msg.twist.twist.linear.x = v
        msg.twist.twist.angular.z = omega
        # Kowariancje orientacyjne do fuzji z IMU (robot_localization);
        # skid-steer ślizga się, więc yaw jest niepewny.
        msg.pose.covariance[0] = msg.pose.covariance[7] = 0.05
        msg.pose.covariance[35] = 0.2
        msg.twist.covariance[0] = 0.05
        msg.twist.covariance[35] = 0.2
        self.odom_pub.publish(msg)

    def publish_battery(self, tel):
        msg = BatteryState()
        msg.header.stamp = self.get_clock().now().to_msg()
        # Napięcie tylko ze świeżej płyty; stara wartość udawałaby stan
        # pakietu. Dwa pakiety: raportujemy niższe napięcie (ostrożnie).
        fresh = [float(tel[k]) for k, fb in
                 (("vbat_f", "fb_f"), ("vbat_r", "fb_r")) if tel.get(fb)]
        profile = self.get_parameter("battery_profile").value
        if not fresh:
            msg.voltage = float("nan")
            msg.percentage = float("nan")  # brak danych, nie 0%
            msg.present = False
        else:
            msg.voltage = min(fresh)
            pct = battery_percentage(msg.voltage, profile)
            # Nieznany profil / niewiarygodne napięcie = brak procentu.
            msg.percentage = pct if pct is not None else float("nan")
            msg.present = msg.voltage > 1.0
        msg.current = float("nan")  # brak czujnika prądu (Codex 12)
        self.bat_pub.publish(msg)

def main():
    rclpy.init()
    node = UgvBridge()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
