"""Czysta logika misji patrolowej (bez ROS) — testowana na hoście.

Zasady bezpieczeństwa:
- start/resume/restart tylko jawną komendą operatora;
- przeszkoda lub utrata łączności => PAUSED + akcje cancel_goal i stop
  (węzeł anuluje cel Nav2 i publikuje STOP); po ustąpieniu przeszkody /
  powrocie łączności NIE ma samoczynnego wznowienia;
- resume odrzucone, dopóki trwa utrata łączności albo przeszkoda;
- wynik Nav2 ABORTED/REJECTED => FAULT + stop, bez automatycznych ponowień;
  nieoczekiwany CANCELED w trakcie jazdy => PAUSED + stop;
- wyniki nieaktualnych celów (stary indeks po cancel/resume) są ignorowane.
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
        self.blocked_reason = None  # "link_lost" | "obstacle" | "paused" | ...
        self.goal_active = False    # cel Nav2 wysłany i bez wyniku
        self.goal_index = None      # indeks waypointu aktywnego celu
        self.last_feedback = None   # np. distance_remaining z Nav2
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

    def _send_current_goal(self):
        self.goal_active = True
        self.goal_index = self.index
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

    def start(self, operator=False):
        """Start (też restart po STOPPED/FAULT/COMPLETED) tylko operator."""
        if not operator:
            self._log("start_rejected", "wymagany operator"); return False
        if self.state in (State.RUNNING, State.PAUSED) or not self.waypoints:
            self._log("start_rejected", self.state.value); return False
        if not self.link_ok or self.obstacle_present:
            self._log("start_rejected", "brak łączności/przeszkoda"); return False
        ok, reason = self._gates_ok()
        if not ok:
            self._log("start_rejected", f"bramka:{reason}"); return False
        self.index = 0; self.state = State.RUNNING
        self.blocked_reason = None
        self._log("started", f"waypoints={len(self.waypoints)}")
        self._act("event", kind="mission_started",
                  msg=f"Patrol start: {len(self.waypoints)} waypointów")
        self._send_current_goal()
        return True

    def pause(self):
        if self.state is State.RUNNING:
            self.state = State.PAUSED; self.blocked_reason = "paused"
            self._log("paused"); self._cancel_and_stop("pause"); return True
        return False

    def resume(self, operator=False):
        # Tylko jawna komenda operatora i tylko gdy nic nie blokuje;
        # po FAULT wymagany restart misji (start), nie resume.
        if not operator or self.state is not State.PAUSED:
            self._log("resume_rejected", self.state.value); return False
        if not self.link_ok:
            self._log("resume_rejected", "brak łączności"); return False
        if self.obstacle_present:
            self._log("resume_rejected", "przeszkoda"); return False
        ok, reason = self._gates_ok()
        if not ok:
            self._log("resume_rejected", f"bramka:{reason}"); return False
        self.state = State.RUNNING; self.blocked_reason = None
        self._log("resumed"); self._send_current_goal(); return True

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

    def fault(self, reason=""):
        was = self.state
        self.state = State.FAULT; self.blocked_reason = None
        self._log("fault", reason)
        if was in (State.RUNNING, State.PAUSED):
            self._cancel_and_stop(f"fault: {reason}")
        self._act("event", kind="fault", msg=f"Misja FAULT: {reason}")
        return self.state

    def waypoint_reached(self):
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
            self._send_current_goal()
        return self.state

    def nav_feedback(self, distance_remaining=None):
        if distance_remaining is not None and math.isfinite(distance_remaining):
            self.last_feedback = float(distance_remaining)
        return self.last_feedback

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
