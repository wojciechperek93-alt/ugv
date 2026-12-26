#!/usr/bin/env python3
"""Regresje D1/D3/D4 (Issue #22, wydanie nadzorowane) na hoście.

D1: AUTO->MANUAL->AUTO w trakcie misji nie wznawia starego celu.
D3: restart mostu (też szybszy niż watchdog, też po STOP i po utracie
    bramki) nie wznawia ruchu bez jawnej decyzji operatora.
D4: timeout celu i brak postępu jako osobne kryteria FAULT, na jawnych
    wartościach testowych (wartości terenowe TBD przed odbiorem).

python3 tests/test_d134_supervised.py
"""
import json
import math
import pathlib
import sys

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "ros2_ws/src/ugv_missions"))
from ugv_missions.mission_logic import Mission, State  # noqa: E402

_src = (ROOT / "ros2_ws/src/ugv_bridge/ugv_bridge/ugv_bridge.py").read_text()
_ns = {"math": math, "json": json}
exec(_src[_src.index("TELEMETRY_STATES"):_src.index("class UgvBridge")], _ns)
ZeroAfterStopGate = _ns["ZeroAfterStopGate"]


def _kinds(m):
    return [a["action"] for a in m.drain_actions()]


def _running_mission():
    m = Mission([(1, 0, 0), (2, 0, 0)])
    m.bridge_session("boot-A")
    m.set_auto_mode(True)
    assert m.start(operator=True, now=100.0)
    m.drain_actions()
    return m


# --- D1 -----------------------------------------------------------------
def test_d1_manual_takeover_pauses_and_cancels_old_goal():
    m = _running_mission()
    m.set_auto_mode(False)                      # CH4: AUTO -> MANUAL
    assert m.state is State.PAUSED
    assert m.blocked_reason == "manual_takeover"
    assert _kinds(m) == ["cancel_goal", "stop", "event"]
    assert not m.goal_active                    # stary cel unieważniony


def test_d1_auto_return_does_not_resume_resume_needs_operator():
    m = _running_mission()
    m.set_auto_mode(False); m.drain_actions()
    assert not m.resume(operator=True)          # resume w MANUAL: nie
    m.set_auto_mode(True)                       # CH4 z powrotem AUTO
    assert m.state is State.PAUSED              # samo CH4 nie wznawia
    assert "send_goal" not in _kinds(m)
    assert m.resume(operator=True, now=200.0)   # jawna decyzja: tak
    assert m.state is State.RUNNING
    goals = [a for a in m.drain_actions() if a["action"] == "send_goal"]
    assert len(goals) == 1 and goals[0]["index"] == 0  # świeży cel


def test_d1_manual_outside_mission_not_blocked():
    m = Mission([(1, 0, 0)])
    m.set_auto_mode(False)
    assert m.state is State.IDLE and not m.drain_actions()


# --- D3 -----------------------------------------------------------------
def test_d3_fast_bridge_restart_pauses_mission_without_link_loss():
    # Restart szybszy niż watchdog 2 s: link_ok cały czas True,
    # a mimo to misja pauzuje i anuluje cel.
    m = _running_mission()
    m.bridge_session("boot-A")                  # ta sama sesja: nic
    assert m.state is State.RUNNING
    m.bridge_session("boot-B")                  # nowy proces mostu
    assert m.state is State.PAUSED
    assert m.blocked_reason == "bridge_restart"
    assert m.link_ok is True
    assert _kinds(m) == ["cancel_goal", "stop", "event"]
    assert m.resume(operator=True, now=300.0)   # tylko operator wznawia


def test_d3_bridge_restart_after_stop_and_gate_loss_stays_paused():
    m = _running_mission()
    m.stop(); m.drain_actions()
    m.bridge_session("boot-B")
    assert m.state is State.STOPPED             # STOP nie znika
    m2 = _running_mission()
    m2.link_lost(); m2.drain_actions()          # utrata bramki/łączności
    m2.bridge_session("boot-B")
    assert m2.state is State.PAUSED
    assert not m2.resume(operator=True)         # łączność nadal stracona
    m2.link_restored()
    assert m2.state is State.PAUSED             # brak samowznowienia


def test_d3_fresh_bridge_gate_latched_until_operator_reset():
    gate = ZeroAfterStopGate()                  # świeży/restartowany most
    assert gate.permission_latch
    assert gate.latch_source == "stop_bridge_restart"
    # Aktywny strumień starej misji + otwarta bramka AUTO: zero ruchu,
    # także po zerowej ramce.
    assert gate.apply((0.0, 0.0), 0, "nav", auto_gate_ok=True)[1] == 1
    assert gate.apply((0.5, 0.0), 0, "nav", auto_gate_ok=True) == \
        ((0.0, 0.0), 1, "stop_permission_latch")
    # Świeży teleop nie zwalnia zatrzasku restartu.
    assert not gate.operator_reset(source="stop_teleop_latch")
    assert gate.apply((0.5, 0.0), 0, "teleop", auto_gate_ok=True)[1] == 1
    # Jawna decyzja operatora (start/resume/reset panelu): zero, ruch.
    assert gate.operator_reset()
    assert gate.apply((0.5, 0.0), 0, "nav", auto_gate_ok=True)[2] == \
        "zero_after_stop"
    assert gate.apply((0.5, 0.0), 0, "nav", auto_gate_ok=True)[0] == \
        (0.5, 0.0)


def test_d3_restart_after_explicit_stop_new_gate_still_latched():
    old = ZeroAfterStopGate(); old.operator_reset()
    old.apply((0.0, 0.0), 1, "stop_panel", auto_gate_ok=True)
    assert old.permission_latch
    new = ZeroAfterStopGate()                   # proces po restarcie
    assert new.permission_latch                 # STOP nie wyparował
    assert new.apply((0.5, 0.0), 0, "nav", auto_gate_ok=True)[1] == 1


# --- D4 -----------------------------------------------------------------
def test_d4_goal_timeout_explicit_value_faults():
    m = _running_mission()                      # cel od t=100
    assert m.tick_deadlines(109.0, goal_timeout_s=10.0)
    assert not m.tick_deadlines(111.0, goal_timeout_s=10.0)
    assert m.state is State.FAULT
    assert _kinds(m) == ["cancel_goal", "stop", "event"]
    assert not m.resume(operator=True)          # FAULT: tylko restart


def test_d4_no_progress_faults_despite_feedback():
    m = _running_mission()
    m.nav_feedback(5.0, now=101.0)
    m.nav_feedback(4.99, now=105.0)             # < min_progress: nie postęp
    assert m.tick_deadlines(115.0, progress_window_s=20.0)
    assert not m.tick_deadlines(122.0, progress_window_s=20.0)
    assert m.state is State.FAULT               # zaklinowany cel: FAULT


def test_d4_progress_resets_window_circling_does_not():
    m = _running_mission()
    m.nav_feedback(5.0, now=101.0)
    m.nav_feedback(4.5, now=115.0)              # realne zbliżenie
    assert m.tick_deadlines(130.0, progress_window_s=20.0)
    # Krążenie: dystans oscyluje bez net postępu poniżej najlepszego.
    m.nav_feedback(4.9, now=131.0)
    m.nav_feedback(4.55, now=133.0)
    assert not m.tick_deadlines(136.0, progress_window_s=20.0)
    assert m.state is State.FAULT


def test_d4_disabled_criteria_do_not_fault():
    # 0 = wyłączone (wartości terenowe TBD) — mechanizm nie udaje
    # walidacji; węzeł ostrzega o tym przy starcie.
    m = _running_mission()
    assert m.tick_deadlines(10_000.0, goal_timeout_s=0.0,
                            progress_window_s=0.0)
    assert m.state is State.RUNNING


def test_d4_new_goal_resets_deadlines():
    m = _running_mission()
    m.nav_feedback(5.0, now=101.0)
    m.waypoint_reached(now=150.0)               # następny cel od t=150
    assert m.tick_deadlines(155.0, goal_timeout_s=10.0,
                            progress_window_s=20.0)
    assert not m.tick_deadlines(161.0, goal_timeout_s=10.0)
    assert m.state is State.FAULT


# --- okablowanie węzłów (kontrakt źródeł) --------------------------------
def test_node_wiring_contract():
    node = (ROOT / "ros2_ws/src/ugv_missions/ugv_missions"
            / "mission_node.py").read_text()
    assert "bridge_session" in node and "set_auto_mode" in node
    assert "tick_deadlines" in node and "progress_window_s" in node
    bridge = _src
    assert "bridge_boot_id" in bridge and "uuid" in bridge


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print(name, "OK")
