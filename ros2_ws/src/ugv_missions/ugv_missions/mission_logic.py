"""Czysta logika misji patrolowej (bez ROS) — testowana na hoście.

Zasady bezpieczeństwa:
- start/resume/restart tylko jawną komendą operatora;
- przeszkoda, detekcja osoby/zwierzęcia (Codex 04) lub utrata
  łączności => PAUSED + akcje cancel_goal i stop (węzeł anuluje cel
  Nav2 i publikuje STOP); po ustąpieniu przeszkody / powrocie
  łączności NIE ma samoczynnego wznowienia, a zatrzask detekcji
  zdejmuje tylko jawne potwierdzenie operatora, że strefa jest czysta
  (detekcja nie niesie odległości, więc każda jest traktowana jak
  w strefie ochronnej — fail-closed);
- resume odrzucone, dopóki trwa utrata łączności, przeszkoda albo
  zatrzask detekcji osoba/zwierzę;
- wynik Nav2 ABORTED/REJECTED => FAULT + stop, bez automatycznych ponowień;
  nieoczekiwany CANCELED w trakcie jazdy => PAUSED + stop;
- wyniki nieaktualnych celów (stary indeks po cancel/resume) są ignorowane;
- D1: przejęcie manualne (CH4 AUTO->MANUAL) w trakcie misji = PAUSED +
  cancel_goal + stop; powrót CH4 do AUTO NIE wznawia misji — resume tylko
  jawną komendą operatora i tylko w trybie AUTO;
- D3: zmiana sesji mostu (boot_id) w trakcie misji = PAUSED + cancel +
  stop, także gdy restart był szybszy niż watchdog łączności;
- D4: timeout celu i brak postępu (distance_remaining) to osobne,
  parametryzowane kryteria FAULT; wartości terenowe ustala się przed
  odbiorem (0 = wyłączone, nie jest to walidacja terenowa).
Etap fizyczny wymaga RC i operatora (bramka ESP32 działa niezależnie).

Węzeł ROS wykonuje akcje z drain_actions():
  {"action": "send_goal", "index": i, "waypoint": (x, y, yaw)}
  {"action": "cancel_goal", "reason": str}
  {"action": "stop", "reason": str}          # zerowy cmd_vel + zdarzenie
  {"action": "event", "kind": str, "msg": str}
"""
import json
import math
import time
from enum import Enum

try:
    from .safety_gates import SafetyGates
except ImportError:  # host tests importują plik bezpośrednio
    from safety_gates import SafetyGates


class State(Enum):
    IDLE = "idle"; RUNNING = "running"; PAUSED = "paused"
    STOPPED = "stopped"; FAULT = "fault"; COMPLETED = "completed"


class NavResult(Enum):
    """Wynik akcji Nav2 NavigateToPose (mapowanie GoalStatus w węźle)."""
    SUCCEEDED = "succeeded"; ABORTED = "aborted"
    CANCELED = "canceled"; REJECTED = "rejected"; UNKNOWN = "unknown"


def normalize_waypoint(wp):
    """(x, y) albo (x, y, yaw) -> (x, y, yaw) float; ValueError gdy złe."""
    try:
        vals = [float(v) for v in wp]
    except (TypeError, ValueError):
        raise ValueError(f"zły waypoint: {wp!r}")
    if len(vals) == 2:
        vals.append(0.0)
    if len(vals) != 3 or not all(math.isfinite(v) for v in vals):
        raise ValueError(f"zły waypoint: {wp!r}")
    return tuple(vals)


def yaw_to_quaternion(yaw):
    """Yaw [rad] -> (x, y, z, w) dla PoseStamped (obrót tylko wokół Z)."""
    return (0.0, 0.0, math.sin(yaw / 2.0), math.cos(yaw / 2.0))


# Typy zdarzeń /ugv/events z detection_logic (COCO -> osoba/zwierze)
# oraz surowe etykiety z innych źródeł. Pojazd/przeszkoda to osobne tory.
_PROTECTIVE_TYPES = {"osoba": "osoba", "person": "osoba",
                     "zwierze": "zwierze", "animal": "zwierze"}
_PROTECTIVE_LABELS = {"person": "osoba", "dog": "zwierze",
                      "cat": "zwierze", "horse": "zwierze",
                      "bird": "zwierze"}


def protective_event_kind(event):
    """Zdarzenie /ugv/events -> "osoba"/"zwierze" albo None (Codex 04).

    Rozpoznaje typ z detection_logic i surową etykietę COCO; własne
    zdarzenia misji, pojazd i obstacle nie są detekcją ochronną.
    """
    if not isinstance(event, dict):
        return None
    kind = _PROTECTIVE_TYPES.get(
        str(event.get("type") or "").strip().lower())
    if kind:
        return kind
    return _PROTECTIVE_LABELS.get(
        str(event.get("label") or "").strip().lower())
def parse_link_status(raw):
    """Ramka /ugv/link_status -> (esp_ok, operator_ok) albo None.

    Nowy kontrakt mostu (Codex 10): JSON {"esp_ok":bool,"operator_ok":bool}.
    Legacy "lost" = obie strony stracone; legacy "ok" dowodzi tylko
    ESP/USB, więc operator jest nieznany = False (fail-closed).
    """
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if text.lower() == "lost":
        return (False, False)
    if text.lower() == "ok":
        return (True, False)
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict) \
            or not isinstance(data.get("esp_ok"), bool) \
            or not isinstance(data.get("operator_ok"), bool):
        return None
    return (data["esp_ok"], data["operator_ok"])


class Mission:
    def __init__(self, waypoints, gates=None, require_gates=False,
                 require_operator_link=False):
        self.gates = gates
        self.require_gates = require_gates
        self.waypoints = [normalize_waypoint(w) for w in waypoints]
        self.index = 0
        self.state = State.IDLE
        self.log = []  # (zdarzenie, szczegoly) — log zdarzeń misji
        # Codex 10: ESP/USB i operator/WAN osobno. Węzeł misji ustawia
        # require_operator_link=True: start/resume wymagają świeżego
        # heartbeat panelu, jego utrata pauzuje AUTO. Domyślnie False
        # tylko dla czystych testów logiki bez kanału heartbeat.
        self.require_operator_link = require_operator_link
        self.esp_link_ok = True
        self.operator_link_ok = not require_operator_link
        self.obstacle_present = False
        # Zatrzask detekcji osoba/zwierzę (04): zdejmuje go tylko
        # protective_cleared() operatora, nie upływ czasu.
        self.protective_present = False
        self.protective_kind = None  # "osoba" | "zwierze"
        self.blocked_reason = None  # "link_lost" | "obstacle" | "paused" | ...
        self.goal_active = False    # cel Nav2 wysłany i bez wyniku
        self.goal_index = None      # indeks waypointu aktywnego celu
        self.last_feedback = None   # np. distance_remaining z Nav2
        self.auto_mode = None       # None=nieznany, True=AUTO, False=MANUAL
        self.bridge_boot_id = None  # sesja mostu (D3)
        self.goal_started_t = None  # monotonic startu aktywnego celu (D4)
        self._best_distance = None  # najlepszy distance_remaining celu
        self._last_progress_t = None
        self._actions = []

    def _log(self, event, detail=""):
        self.log.append((event, detail))

    def _act(self, action, **kw):
        self._actions.append({"action": action, **kw})

    def drain_actions(self):
        """Akcje dla węzła ROS od ostatniego wywołania (i wyczyść kolejkę)."""
        out, self._actions = self._actions, []
        return out

    @property
    def link_ok(self):
        return self.esp_link_ok and (self.operator_link_ok
                                      or not self.require_operator_link)

    @property
    def current(self):
        return self.waypoints[self.index] if self.index < len(self.waypoints) else None

    def _send_current_goal(self, now=None):
        self.goal_active = True
        self.goal_index = self.index
        self.goal_started_t = time.monotonic() if now is None else now
        self._best_distance = None
        self._last_progress_t = self.goal_started_t
        self.last_feedback = None
        self._act("send_goal", index=self.index, waypoint=self.current)

    def _cancel_and_stop(self, reason):
        if self.goal_active:
            self._act("cancel_goal", reason=reason)
        self.goal_active = False
        self.goal_index = None
        self._act("stop", reason=reason)

    def _gates_ok(self, now=None):
        if not self.require_gates:
            return True, ""
        if self.gates is None:
            return False, "bramki_nieskonfigurowane"
        return self.gates.check(time.monotonic() if now is None else now,
                                waypoints=self.waypoints)

    def tick_gates(self, now=None):
        """Cykliczna bramka AUTO: utrata lokalizacji/skanu/energii w trakcie
        misji = kontrolowane zakończenie (STOPPED+stop), bez auto-resume
        i bez powrotu do bazy."""
        if not self.require_gates or self.state is not State.RUNNING:
            return True
        ok, reason = self._gates_ok(now)
        if ok:
            return True
        self.state = State.STOPPED; self.blocked_reason = reason
        self._log("gate_stop", reason)
        self._cancel_and_stop(f"gate:{reason}")
        self._act("event", kind="gate_stop",
                  msg=f"AUTO zatrzymane przez bramkę: {reason}")
        return False

    def set_waypoints(self, waypoints):
        if self.state == State.RUNNING:
            raise ValueError("zmiana trasy przy running")
        self.waypoints = [normalize_waypoint(w) for w in waypoints]
        self.index = 0
        self.state = State.IDLE
        self.blocked_reason = None

    def start(self, operator=False, now=None):
        """Start (też restart po STOPPED/FAULT/COMPLETED) tylko operator."""
        if not operator:
            self._log("start_rejected", "wymagany operator"); return False
        if self.state in (State.RUNNING, State.PAUSED) or not self.waypoints:
            self._log("start_rejected", self.state.value); return False
        if not self.link_ok or self.obstacle_present \
                or self.protective_present:
            self._log("start_rejected",
                      "brak łączności/przeszkoda/detekcja"); return False
        ok, reason = self._gates_ok()
        if not ok:
            self._log("start_rejected", f"bramka:{reason}"); return False
        self.index = 0; self.state = State.RUNNING
        self.blocked_reason = None
        self._log("started", f"waypoints={len(self.waypoints)}")
        self._act("event", kind="mission_started",
                  msg=f"Patrol start: {len(self.waypoints)} waypointów")
        self._send_current_goal(now=now)
        return True

    def pause(self):
        if self.state is State.RUNNING:
            self.state = State.PAUSED; self.blocked_reason = "paused"
            self._log("paused"); self._cancel_and_stop("pause"); return True
        return False

    def resume(self, operator=False, now=None):
        # Tylko jawna komenda operatora i tylko gdy nic nie blokuje;
        # po FAULT wymagany restart misji (start), nie resume.
        if not operator or self.state is not State.PAUSED:
            self._log("resume_rejected", self.state.value); return False
        if not self.link_ok:
            self._log("resume_rejected", "brak łączności"); return False
        if self.obstacle_present:
            self._log("resume_rejected", "przeszkoda"); return False
        if self.auto_mode is False:
            # D1: resume w MANUAL nie ma sensu — najpierw CH4=AUTO,
            # potem jawna decyzja operatora (samo CH4 nie wznawia).
            self._log("resume_rejected", "tryb MANUAL (CH4)"); return False
        if self.protective_present:
            # Codex 04: zatrzask detekcji osoba/zwierzę blokuje resume.
            self._log("resume_rejected", "detekcja osoba/zwierzę")
            return False
        ok, reason = self._gates_ok()
        if not ok:
            self._log("resume_rejected", f"bramka:{reason}"); return False
        self.state = State.RUNNING; self.blocked_reason = None
        self._log("resumed"); self._send_current_goal(now=now); return True

    def stop(self):
        if self.state in (State.RUNNING, State.PAUSED):
            self.state = State.STOPPED; self.blocked_reason = None
            self._log("stopped"); self._cancel_and_stop("operator_stop")
            return True
        return False

    def link_lost(self):
        """Utrata ESP/USB (telemetria), niezależna od operatora."""
        self.esp_link_ok = False
        if self.state in (State.RUNNING, State.PAUSED):
            self.state = State.PAUSED; self.blocked_reason = "link_lost"
            self._log("link_lost_pause"); self._cancel_and_stop("link_lost")
            self._act("event", kind="link_lost",
                      msg="Utrata łączności ESP32: misja wstrzymana, "
                          "cel anulowany")
        return self.state

    def link_restored(self):
        self.esp_link_ok = True
        self._log("link_restored_no_auto_resume")  # bez samoczynnego wznowienia
        if self.state is State.PAUSED \
                and self.blocked_reason == "link_lost" \
                and not self.operator_link_ok:
            self.blocked_reason = "operator_link_lost"
        return self.state

    def operator_link_lost(self):
        """Utrata heartbeat panelu/WAN: pauza AUTO (D2), RC ręczne działa."""
        self.operator_link_ok = False
        if self.state in (State.RUNNING, State.PAUSED):
            self.state = State.PAUSED
            self.blocked_reason = "operator_link_lost"
            self._log("operator_link_lost_pause")
            self._cancel_and_stop("operator_link_lost")
            self._act("event", kind="operator_link_lost",
                      msg="Utrata panelu operatora/WAN: AUTO wstrzymane, "
                          "cel anulowany (RC ręczne bez zmian)")
        return self.state

    def operator_link_restored(self):
        self.operator_link_ok = True
        self._log("operator_link_restored_no_auto_resume")
        if self.state is State.PAUSED \
                and self.blocked_reason == "operator_link_lost" \
                and not self.esp_link_ok:
            self.blocked_reason = "link_lost"
        return self.state

    def obstacle(self):
        self.obstacle_present = True
        if self.state is State.RUNNING:
            self.state = State.PAUSED; self.blocked_reason = "obstacle"
            self._log("obstacle_pause"); self._cancel_and_stop("obstacle")
            self._act("event", kind="obstacle",
                      msg="Przeszkoda: misja wstrzymana, cel anulowany")
        elif self.state is State.PAUSED and self.blocked_reason is None:
            self.blocked_reason = "obstacle"
        return self.state

    def obstacle_cleared(self):
        self.obstacle_present = False
        self._log("obstacle_cleared_no_auto_resume")
        return self.state

    def protective_detection(self, kind):
        """Osoba/zwierzę w strefie ochronnej: jak przeszkoda (04).

        PAUSED + cancel celu + STOP, zatrzask do jawnego potwierdzenia
        operatora (protective_cleared); brak samoczynnego wznowienia.
        """
        kind = kind if kind in ("osoba", "zwierze") else "osoba"
        self.protective_present = True
        self.protective_kind = kind
        reason = f"detekcja_{kind}"
        if self.state is State.RUNNING:
            self.state = State.PAUSED; self.blocked_reason = reason
            self._log("protective_pause", kind)
            self._cancel_and_stop(reason)
            self._act("event", kind=reason,
                      msg=f"Detekcja {kind}: misja wstrzymana, "
                          "cel anulowany")
        elif self.state is State.PAUSED and self.blocked_reason is None:
            self.blocked_reason = reason
        return self.state

    def protective_cleared(self):
        """Operator potwierdził czystą strefę; bez samowznowienia."""
        self.protective_present = False
        self.protective_kind = None
        self._log("protective_cleared_no_auto_resume")
        return self.state

    def fault(self, reason=""):
        was = self.state
        self.state = State.FAULT; self.blocked_reason = None
        self._log("fault", reason)
        if was in (State.RUNNING, State.PAUSED):
            self._cancel_and_stop(f"fault: {reason}")
        self._act("event", kind="fault", msg=f"Misja FAULT: {reason}")
        return self.state

    def waypoint_reached(self, now=None):
        """Waypoint osiągnięty (też ścieżka NavResult.SUCCEEDED)."""
        if self.state is not State.RUNNING:
            return self.state
        self.goal_active = False; self.goal_index = None
        self._log("waypoint_reached", str(self.index))
        self.index += 1
        if self.index >= len(self.waypoints):
            self.state = State.COMPLETED
            self._log("completed")
            self._act("stop", reason="completed")
            self._act("event", kind="mission_done", msg="Patrol zakończony")
        else:
            self._send_current_goal(now=now)
        return self.state

    def set_auto_mode(self, auto):
        """D1: tryb z telemetrii ESP32 (CH4). Zejście AUTO->MANUAL przy
        aktywnej misji pauzuje ją i anuluje cel; powrót do AUTO niczego
        nie wznawia (resume tylko operator). Jazda MANUAL poza misją
        nie jest tu blokowana."""
        auto = bool(auto)
        was = self.auto_mode
        self.auto_mode = auto
        if was is True and not auto and self.state is State.RUNNING:
            self.state = State.PAUSED
            self.blocked_reason = "manual_takeover"
            self._log("manual_takeover_pause")
            self._cancel_and_stop("manual_takeover")
            self._act("event", kind="manual_takeover",
                      msg="Przejęcie manualne (CH4): misja wstrzymana, "
                          "cel anulowany; wznowienie tylko komendą "
                          "operatora w trybie AUTO")
        elif auto and was is False:
            self._log("auto_restored_no_auto_resume")
        return self.state

    def bridge_session(self, boot_id):
        """D3: boot_id mostu z /ugv/status. Pierwsza sesja = baza;
        zmiana w trakcie misji (restart mostu, też szybszy niż
        watchdog) pauzuje misję i anuluje cel — zatrzaski mostu
        zniknęły wraz z procesem, więc stary cel nie może jechać
        dalej na świeżym moście bez decyzji operatora."""
        if not boot_id or not isinstance(boot_id, str):
            return self.state
        if self.bridge_boot_id is None:
            self.bridge_boot_id = boot_id
            return self.state
        if boot_id == self.bridge_boot_id:
            return self.state
        self.bridge_boot_id = boot_id
        if self.state in (State.RUNNING, State.PAUSED):
            self.state = State.PAUSED
            self.blocked_reason = "bridge_restart"
            self._log("bridge_restart_pause")
            self._cancel_and_stop("bridge_restart")
            self._act("event", kind="bridge_restart",
                      msg="Restart mostu: misja wstrzymana, cel "
                          "anulowany; wznowienie tylko komendą operatora")
        return self.state

    def nav_feedback(self, distance_remaining=None, now=None,
                     min_progress_m=0.05):
        if distance_remaining is not None and math.isfinite(distance_remaining):
            dist = float(distance_remaining)
            self.last_feedback = dist
            if self.state is State.RUNNING and self.goal_active:
                if self._best_distance is None or \
                        dist <= self._best_distance - abs(min_progress_m):
                    self._best_distance = dist
                    self._last_progress_t = \
                        time.monotonic() if now is None else now
        return self.last_feedback

    def tick_deadlines(self, now, goal_timeout_s=0.0,
                       progress_window_s=0.0):
        """D4: osobno timeout celu i brak postępu. 0 = kryterium
        wyłączone (wartość terenowa TBD przed odbiorem). Zwraca True,
        gdy misja nadal może jechać."""
        if self.state is not State.RUNNING or not self.goal_active \
                or self.goal_started_t is None:
            return True
        if goal_timeout_s and goal_timeout_s > 0 and \
                now - self.goal_started_t > goal_timeout_s:
            self.fault(f"timeout celu Nav2 ({goal_timeout_s:g} s)")
            return False
        if progress_window_s and progress_window_s > 0:
            ref = self._last_progress_t
            if ref is None:
                ref = self.goal_started_t
            if now - ref > progress_window_s:
                self.fault("brak postępu celu Nav2 "
                           f"({progress_window_s:g} s bez zbliżenia)")
                return False
        return True

    def nav_result(self, result, index=None, detail=""):
        """Wynik akcji Nav2. index = indeks celu, którego dotyczy wynik;
        wynik nieaktualnego celu (po cancel/resume) jest ignorowany."""
        if isinstance(result, str):
            try:
                result = NavResult(result)
            except ValueError:
                result = NavResult.UNKNOWN
        if index is not None and self.goal_index is not None \
                and index != self.goal_index:
            self._log("nav_result_stale_ignored",
                      f"{result.value} idx={index} active={self.goal_index}")
            return self.state
        if self.state is not State.RUNNING:
            # np. CANCELED po naszym cancel przy pause/obstacle — oczekiwane.
            self._log("nav_result_ignored", f"{result.value} {self.state.value}")
            return self.state
        if result is NavResult.SUCCEEDED:
            return self.waypoint_reached()
        if result is NavResult.CANCELED:
            # Anulowanie spoza misji: stop i pauza, bez samowznowienia.
            self.state = State.PAUSED; self.blocked_reason = "nav_canceled"
            self._log("nav_canceled_pause", detail)
            self._cancel_and_stop("nav_canceled")
            return self.state
        # ABORTED / REJECTED / UNKNOWN: FAULT, bez automatycznych ponowień.
        return self.fault(f"Nav2 {result.value}" + (f": {detail}" if detail else ""))

    def nav_unavailable(self, detail="serwer akcji Nav2 niedostępny"):
        """Nav2 nie odpowiada na starcie celu (po limicie oczekiwania)."""
        if self.state is State.RUNNING:
            return self.fault(detail)
        return self.state

    def goal_timed_out(self):
        if self.state is State.RUNNING and self.goal_active:
            return self.fault("timeout celu Nav2")
        return self.state


def goal_response_action(seq, current_seq, mission_running, accepted):
    """Decyzja po odpowiedzi Nav2 na send_goal (late acceptance).

    Zwraca "accept" (bieżący cel, misja running), "cancel" (cel
    zaakceptowany, ale generacja nieaktualna albo misja już nie running
    — pauza/STOP przed handle: MUSI zostać anulowany) albo "ignore"
    (niezaakceptowany/brak handle: nic do anulowania).
    """
    if not accepted:
        return "ignore"
    if seq != current_seq or not mission_running:
        return "cancel"
    return "accept"


class LinkWatchdog:
    """Watchdog świeżości /ugv/status: brak świeżego statusu = lost.

    check(now) zwraca "lost"/"ok" tylko przy zmianie stanu, inaczej None.
    Start: łączność nieznana — pierwszy świeży status daje "ok", brak
    statusu dłużej niż timeout od startu daje "lost".
    """

    def __init__(self, timeout_s=2.0, start_t=0.0):
        self.timeout_s = timeout_s
        self.last_fresh_t = None
        self.start_t = start_t
        self.state = None  # None=nieznana, True=ok, False=lost

    def feed(self, now, valid=True):
        if valid:
            self.last_fresh_t = now

    def check(self, now):
        ref = self.last_fresh_t if self.last_fresh_t is not None \
            else self.start_t
        ok = self.last_fresh_t is not None and \
            now - self.last_fresh_t <= self.timeout_s
        if self.last_fresh_t is None and now - ref <= self.timeout_s:
            return None  # okres łaski na starcie
        if ok == self.state:
            return None
        self.state = ok
        return "ok" if ok else "lost"
