"""Czysta logika misji patrolowej (bez ROS) — testowana na hoście.

Zasady bezpieczeństwa: brak samoczynnego wznowienia po utracie łączności,
przeszkodzie lub awarii; wznowienie tylko jawną komendą operatora.
Etap fizyczny wymaga RC i operatora (bramka ESP32 działa niezależnie).
"""
from enum import Enum

class State(Enum):
    IDLE = "idle"; RUNNING = "running"; PAUSED = "paused"
    STOPPED = "stopped"; FAULT = "fault"; COMPLETED = "completed"

class Mission:
    def __init__(self, waypoints):
        self.waypoints = list(waypoints)  # [(x, y, yaw), ...] w mapie
        self.index = 0
        self.state = State.IDLE
        self.log = []  # (zdarzenie, szczegoly) — log zdarzeń misji

    def _log(self, event, detail=""):
        self.log.append((event, detail))

    @property
    def current(self):
        return self.waypoints[self.index] if self.index < len(self.waypoints) else None

    def start(self, operator=False):
        if not operator:
            self._log("start_rejected", "wymagany operator"); return False
        if self.state not in (State.IDLE, State.STOPPED) or not self.waypoints:
            return False
        self.index = 0; self.state = State.RUNNING
        self._log("started", f"waypoints={len(self.waypoints)}"); return True

    def pause(self):
        if self.state is State.RUNNING:
            self.state = State.PAUSED; self._log("paused"); return True
        return False

    def resume(self, operator=False):
        # Tylko jawna komenda operatora; po FAULT wymagany restart misji.
        if not operator or self.state is not State.PAUSED:
            self._log("resume_rejected", self.state.value); return False
        self.state = State.RUNNING; self._log("resumed"); return True

    def stop(self):
        if self.state in (State.RUNNING, State.PAUSED):
            self.state = State.STOPPED; self._log("stopped"); return True
        return False

    def link_lost(self):
        if self.state in (State.RUNNING, State.PAUSED):
            self.state = State.PAUSED; self._log("link_lost_pause")
        return self.state

    def link_restored(self):
        self._log("link_restored_no_auto_resume")  # bez samoczynnego wznowienia
        return self.state

    def obstacle(self):
        if self.state is State.RUNNING:
            self.state = State.PAUSED; self._log("obstacle_pause")
        return self.state

    def obstacle_cleared(self):
        self._log("obstacle_cleared_no_auto_resume")
        return self.state

    def fault(self, reason=""):
        self.state = State.FAULT; self._log("fault", reason); return self.state

    def waypoint_reached(self):
        if self.state is not State.RUNNING:
            return self.state
        self._log("waypoint_reached", str(self.index))
        self.index += 1
        if self.index >= len(self.waypoints):
            self.state = State.COMPLETED; self._log("completed")
        return self.state
