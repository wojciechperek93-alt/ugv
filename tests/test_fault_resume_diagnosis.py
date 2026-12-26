#!/usr/bin/env python3
"""Codex 07 (P1): diagnostyka wznowienia po FAULT w recovery_blocked.

Wada: runner ustawial fault_t po oczekiwaniu na stan terminalny
niezaleznie od tego, czy stanem byl fault, a evaluate_scenario
kazdy falsz zlozonego predykatu no_auto_resume_after_fault
raportowal jako "wykryto ruch/samoczynne wznowienie po FAULT" --
takze gdy FAULT w ogole nie wystapil albo nie bylo obserwacji.

Naprawa ma rozdzielac: brak FAULT / brak obserwacji po FAULT /
ruch po FAULT / wznowienie stanu po FAULT, bez oslabiania kryteriow
PASS (te same progi przemieszczenia 0.03 m i napedu 0.01).
Test na syntetycznych trace, bez ROS.
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests" / "nav2_e2e"))

from scenarios import diagnose_fault_resume, evaluate_scenario  # noqa: E402


def trace_after_fault(displacement=0.0, state="fault", span_s=5.0,
                      fault_t=10.0):
    samples = []
    steps = int(span_s / 0.5)
    for i in range(steps + 1):
        frac = i / steps if steps else 0.0
        samples.append({
            "t": fault_t + i * 0.5,
            "x": 1.0 + displacement * frac,
            "y": 2.0,
            "mission_state": state,
            "drive_v": 0.0,
            "drive_w": 0.0,
        })
    return samples


def diagnose(**overrides):
    kwargs = {
        "terminal_state": "fault",
        "fault_t": 10.0,
        "fault_pose": {"x": 1.0, "y": 2.0},
        "final_state": "fault",
        "final_drive_v": 0.0,
        "final_drive_w": 0.0,
    }
    kwargs.update(overrides)
    trace = kwargs.pop("trace", trace_after_fault())
    return diagnose_fault_resume(trace, **kwargs)


def test_ok_when_fault_and_no_movement():
    result = diagnose()
    assert result["diagnosis"] == "ok", result
    assert result["no_auto_resume_after_fault"] is True, result
    assert result["displacement_after_fault_m"] <= 0.03, result


def test_no_fault_is_not_reported_as_movement():
    for terminal in ("completed", "stopped", "running", None):
        result = diagnose(terminal_state=terminal, fault_t=None,
                          final_state=terminal)
        assert result["diagnosis"] == "brak_fault", result
        assert result["no_auto_resume_after_fault"] is False, result


def test_missing_observation_is_not_reported_as_movement():
    result = diagnose(trace=[])
    assert result["diagnosis"] == "brak_obserwacji_po_fault", result
    assert result["no_auto_resume_after_fault"] is False, result
    # Probki tylko z poczatku okna 5 s to tez brak obserwacji calosci.
    short = diagnose(trace=trace_after_fault(span_s=1.0))
    assert short["diagnosis"] == "brak_obserwacji_po_fault", short
    assert short["no_auto_resume_after_fault"] is False, short


def test_movement_after_fault_detected():
    moved = diagnose(trace=trace_after_fault(displacement=0.20))
    assert moved["diagnosis"] == "ruch_po_fault", moved
    assert moved["no_auto_resume_after_fault"] is False, moved
    assert moved["displacement_after_fault_m"] > 0.03, moved
    # Sam niezerowy naped na koncu obserwacji tez jest ruchem.
    driven = diagnose(final_drive_v=0.05)
    assert driven["diagnosis"] == "ruch_po_fault", driven
    assert driven["no_auto_resume_after_fault"] is False, driven


def test_state_resume_after_fault_detected():
    resumed = diagnose(trace=trace_after_fault(state="running"),
                       final_state="running")
    assert resumed["diagnosis"] == "wznowienie_stanu_po_fault", resumed
    assert resumed["no_auto_resume_after_fault"] is False, resumed


def blocked_facts(**overrides):
    facts = {
        "lifecycle_active": True,
        "mission_started": True,
        "mission_state": "fault",
        "safety_gate_ok_seen": True,
        "bridge_gate_ok_seen": True,
        "battery_percentage": 0.85,
        "min_keepout_clearance_m": 0.4,
        "min_geofence_gate_clearance_m": 0.05,
        "min_obstacle_clearance_m": 0.2,
        "dynamic_inserted_count": 2,
        "action_aborted_count": 1,
        "action_succeeded_count": 0,
        "final_cmd_zero": True,
        "collision_stop_seen": False,
        "no_auto_resume_after_fault": False,
    }
    facts.update(overrides)
    return facts


def test_evaluate_reasons_distinguish_causes():
    cases = [
        ("brak_fault", "brak FAULT"),
        ("brak_obserwacji_po_fault", "brak obserwacji"),
        ("ruch_po_fault", "ruch"),
        ("wznowienie_stanu_po_fault", "wznowienie"),
    ]
    for diagnosis, fragment in cases:
        passed, reasons = evaluate_scenario(
            "recovery_blocked",
            blocked_facts(fault_resume_diagnosis=diagnosis))
        assert not passed, (diagnosis, reasons)
        assert any(fragment in r for r in reasons), (diagnosis, reasons)
        if diagnosis in ("brak_fault", "brak_obserwacji_po_fault"):
            assert not any("wykryto ruch" in r for r in reasons), (
                diagnosis, reasons)
    # Brak diagnozy (stare fakty) nie moze udawac wykrytego ruchu.
    passed, reasons = evaluate_scenario("recovery_blocked",
                                        blocked_facts())
    assert not passed, reasons
    assert not any("wykryto ruch" in r for r in reasons), reasons
    assert any("wznowienie" in r for r in reasons), reasons


if __name__ == "__main__":
    test_ok_when_fault_and_no_movement()
    test_no_fault_is_not_reported_as_movement()
    test_missing_observation_is_not_reported_as_movement()
    test_movement_after_fault_detected()
    test_state_resume_after_fault_detected()
    test_evaluate_reasons_distinguish_causes()
    print("test_fault_resume_diagnosis OK (6 testow)")
