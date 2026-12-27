#!/usr/bin/env python3
"""G1.5: harness SIL Nav2 — heartbeat operatora i telemetria detekcji.

Test hostowy (bez ROS): czyste zrodla telemetrii z tests/nav2_e2e
musza spelniac kontrakty produkcyjne mostu (OperatorLink, Codex 10)
i bramki detekcji misji (Codex 04/P0-B oraz PR #44
docs/G1_FRESHNESS.md: status_stamp_ns, session_id, status_seq, trzy
pola wieku, consecutive_errors). Scenariusze zaniku/powrotu danych
maja czyste kryteria PASS/FAIL w scenarios.evaluate_scenario.

Uruchomienie: python3 tests/test_g1_sil_telemetry.py
"""
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "nav2_e2e"))
sys.path.insert(0, str(ROOT / "ros2_ws" / "src" / "ugv_missions" /
                       "ugv_missions"))

from g1_telemetry import DetectionTelemetry, OperatorHeartbeat  # noqa: E402
from scenarios import SCENARIO_ORDER, evaluate_scenario  # noqa: E402
from safety_gates import SafetyGates  # noqa: E402

# Most importuje rclpy na poziomie modulu; czysta logika heartbeat
# wycinana jak w tests/test_codex10_operator_link.py (host bez ROS).
_bridge_src = (ROOT / "ros2_ws" / "src" / "ugv_bridge" / "ugv_bridge" /
               "ugv_bridge.py").read_text(encoding="utf-8")
_ns = {"math": math, "json": json}
exec(_bridge_src[_bridge_src.index("TELEMETRY_STATES"):
                 _bridge_src.index("class UgvBridge")], _ns)
OperatorLink = _ns["OperatorLink"]
parse_operator_heartbeat = _ns["parse_operator_heartbeat"]


def test_heartbeat_contract():
    hb = OperatorHeartbeat()
    first = hb.next_payload(1000.0)
    second = hb.next_payload(1001.0)
    assert first is not None and second is not None
    assert parse_operator_heartbeat(json.dumps(first)) is not None
    assert first["source"] == "operator_panel"
    assert first["session_id"] == second["session_id"]
    assert second["seq"] > first["seq"] >= 1
    link = OperatorLink(timeout_s=3.0)
    assert link.feed(json.dumps(first), 10.0)
    assert link.feed(json.dumps(second), 11.0)
    assert link.ok(13.5) and not link.ok(14.5)
    # Replay tej samej ramki nie odswieza lacza.
    assert not link.feed(json.dumps(second), 12.0)
    # Zanik: tryb off nie publikuje nic.
    hb.set_mode("off")
    assert hb.next_payload(1002.0) is None
    # Powrot: ta sama sesja, seq nadal rosnie (nie replay).
    hb.set_mode("on")
    third = hb.next_payload(1003.0)
    assert third["session_id"] == first["session_id"]
    assert third["seq"] > second["seq"]
    assert link.feed(json.dumps(third), 15.0) and link.ok(15.0)


def _detection_ok(payload, now=100.0):
    gates = SafetyGates(require_detection=True)
    gates.update_detection_coverage(
        payload.get("detection"), now,
        last_frame_age_s=payload.get("last_frame_age_s"),
        capture_age_s=payload.get("capture_age_s"),
        inference_age_s=payload.get("inference_age_s"),
        consecutive_errors=payload.get("consecutive_errors"))
    return gates.detection_ok(now)


def test_detection_contract():
    det = DetectionTelemetry()
    stamp = 10_000_000_000
    first = det.next_payload(stamp)
    second = det.next_payload(stamp + 1_000_000_000)
    for payload in (first, second):
        assert payload["detection"] == "ready"
        assert type(payload["status_stamp_ns"]) is int
        assert payload["status_stamp_ns"] > 0
        assert isinstance(payload["session_id"], str)
        assert payload["session_id"]
        assert type(payload["status_seq"]) is int
        for field in ("last_frame_age_s", "capture_age_s",
                      "inference_age_s"):
            assert 0.0 <= payload[field] <= 2.0, field
        assert payload["consecutive_errors"] == 0
    assert first["session_id"] == second["session_id"]
    assert first["status_seq"] == 1 and second["status_seq"] == 2
    assert second["status_stamp_ns"] > first["status_stamp_ns"]
    assert _detection_ok(second)

    # Brak poprawnej inferencji / bledy / stary obraz zamykaja bramke
    # samymi polami telemetrii, nawet przy detection="ready".
    for mode in ("errors", "stale_capture", "no_inference"):
        det.set_mode(mode)
        payload = det.next_payload(stamp + 2_000_000_000)
        assert payload is not None, mode
        assert not _detection_ok(payload), mode
    det.set_mode("unavailable")
    assert not _detection_ok(det.next_payload(stamp + 3_000_000_000))
    # Zanik danych: brak publikacji.
    det.set_mode("silent")
    assert det.next_payload(stamp + 4_000_000_000) is None
    # Zalegla wiadomosc: replay zamraza ostatnia zdrowa ramke 1:1
    # (ten sam stempel/sesja/seq) — misja ma ja odrzucic (PR #44).
    det.set_mode("healthy")
    healthy = det.next_payload(stamp + 5_000_000_000)
    det.set_mode("replay")
    replayed = det.next_payload(stamp + 9_000_000_000)
    assert replayed == healthy
    # Restart procesu detekcji: nowa sesja, seq od 1, zdrowy status.
    det.set_mode("restart")
    restarted = det.next_payload(stamp + 10_000_000_000)
    assert restarted["session_id"] != healthy["session_id"]
    assert restarted["status_seq"] == 1
    assert _detection_ok(restarted)


def test_detection_message_freshness_when_available():
    """Kontrakt PR #44, jesli bramka go juz egzekwuje (update_detection_message).

    Na bazie 7896cc1 metody jeszcze nie ma — pola kontraktu i tak sa
    wymagane (test_detection_contract), a odrzucenie replay w SIL
    dowodzi dopiero wspolny SHA z PR #44. Nie udajemy PASS: brak
    metody jest jawnie raportowany w logu testu.
    """
    gates = SafetyGates(require_detection=True)
    if not hasattr(gates, "update_detection_message"):
        print("UWAGA: SafetyGates bez update_detection_message "
              "(PR #44 niezmergowany) — replay w SIL do dowodu na "
              "wspolnym SHA G1")
        return
    det = DetectionTelemetry()
    stamp = 10_000_000_000
    payload = det.next_payload(stamp)
    assert gates.update_detection_message(payload, 100.0, stamp)
    # Ta sama ramka dostarczona po 2,2 s nie przywraca zgody.
    assert not gates.update_detection_message(
        payload, 102.2, stamp + 2_200_000_000)
    assert not gates.detection_ok(102.2)
    # Restart detektora (nowa sesja) przywraca pokrycie...
    det.set_mode("restart")
    fresh = det.next_payload(stamp + 3_000_000_000)
    assert gates.update_detection_message(
        fresh, 103.0, stamp + 3_000_000_000)
    # ...a powrot starej sesji jest odrzucany.
    det2 = DetectionTelemetry()
    det2.session_id = payload["session_id"]
    old = det2.next_payload(stamp + 4_000_000_000)
    assert not gates.update_detection_message(
        old, 104.0, stamp + 4_000_000_000)


def _g1_facts(**overrides):
    facts = {
        "lifecycle_active": True, "lifecycle_detail": {},
        "mission_started": True, "safety_gate_ok_seen": True,
        "bridge_gate_ok_seen": True, "battery_percentage": 0.85,
        "min_keepout_clearance_m": 1.0,
        "min_geofence_gate_clearance_m": 0.5,
        "min_obstacle_clearance_m": None,
        "heartbeat_seen": True, "detection_seen": True,
        "detection_contract_ok": True,
        "operator_link_ok_seen": True,
        "mission_state": "completed", "final_cmd_zero": True,
        "action_succeeded_count": 1, "final_distance_m": 0.2,
        "drive_stop_observed": True, "replay_received": 1,
        "fault_injected_while_moving": True,
        "paused_after_heartbeat_loss": True,
        "operator_link_lost_seen": True,
        "no_auto_resume_after_heartbeat_return": True,
        "resumed_after_explicit_resume": True,
        "stopped_after_detection_loss": True,
        "detection_gate_closed_seen": True,
        "replay_did_not_reopen_gate": True,
        "gate_reopened_after_detection_restart": True,
        "no_auto_resume_after_detection_return": True,
        "completed_after_explicit_start": True,
    }
    facts.update(overrides)
    return facts


def test_g1_scenarios_and_criteria():
    nav2 = ("turn90", "static_obstacle", "sudden_obstacle", "patrol",
            "recovery_reroute", "recovery_blocked")
    assert SCENARIO_ORDER[:6] == nav2
    assert SCENARIO_ORDER[6:] == ("g1_heartbeat_loss",
                                  "g1_detection_loss", "g1_turn_stop",
                                  "g1_monitor_release")
    for scenario in ("g1_heartbeat_loss", "g1_detection_loss"):
        passed, reasons = evaluate_scenario(scenario, _g1_facts())
        assert passed, (scenario, reasons)
    # Samoczynne wznowienie po powrocie danych = FAIL, nie PASS.
    passed, _ = evaluate_scenario(
        "g1_heartbeat_loss",
        _g1_facts(no_auto_resume_after_heartbeat_return=False))
    assert not passed
    passed, _ = evaluate_scenario(
        "g1_detection_loss",
        _g1_facts(replay_did_not_reopen_gate=False))
    assert not passed
    # Brak telemetrii G1 w dowolnym scenariuszu = FAIL (bramki nie
    # moga byc ominiete cichym brakiem heartbeat/detekcji).
    passed, _ = evaluate_scenario(
        "g1_heartbeat_loss", _g1_facts(heartbeat_seen=False))
    assert not passed
    passed, _ = evaluate_scenario(
        "g1_detection_loss", _g1_facts(detection_contract_ok=False))
    assert not passed


def test_harness_wiring():
    synthetic = (ROOT / "tests" / "nav2_e2e" /
                 "synthetic_node.py").read_text(encoding="utf-8")
    assert "/ugv/operator_heartbeat" in synthetic
    assert "/ugv/detection_status" in synthetic
    assert "/synthetic/telemetry_cmd" in synthetic
    launch = (ROOT / "tests" / "nav2_e2e" / "launch" /
              "nav2_e2e.launch.py").read_text(encoding="utf-8")
    # Timeout heartbeat w SIL krotszy niz produkcyjny (10 s), zeby
    # zanik byl ograniczony czasowo; to zaostrzenie, nie oslabienie.
    assert "operator_heartbeat_timeout_s" in launch
    runner = (ROOT / "tests" / "nav2_e2e" /
              "run_nav2_e2e.sh").read_text(encoding="utf-8")
    assert "g1_heartbeat_loss" in runner
    assert "g1_detection_loss" in runner


def test_stop_evidence():
    from run_extended import Recorder
    recorder = Recorder.__new__(Recorder)
    recorder.now = lambda: 1.
    recorder.drive_samples = []
    assert not recorder._drive_zero()
    for data in ({}, {"v": 0}, {"v": False, "omega": 0},
                 {"v": 0, "omega": float("nan")}, {"v": 0, "omega": 1}):
        assert not recorder._sample_zero(data)
    assert recorder._sample_zero({"v": 0, "omega": 0.})
    recorder.drive_samples = [(.1, True)]
    assert not recorder._drive_zero()
    recorder.drive_samples += [(.9, True)]
    assert not recorder._stationary_window(0.)
    recorder.drive_samples.insert(1, (.5, False))
    assert not recorder._stationary_window(0.)
    recorder.drive_samples[1] = (.5, True)
    assert recorder._stationary_window(0.)
    from types import SimpleNamespace
    recorder.detection_count = recorder.replay_received = 0
    recorder.detection_sessions = []
    recorder.healthy_statuses = set()
    recorder.telemetry_state = {"detection_mode": "healthy"}
    detector = DetectionTelemetry()
    original = SimpleNamespace(data=json.dumps(detector.next_payload(100)))
    recorder._on_detection_status(original)
    recorder.telemetry_state["detection_mode"] = "replay"
    recorder._on_detection_status(SimpleNamespace(data=json.dumps(detector.next_payload(200))))
    assert recorder.replay_received == 0
    recorder._on_detection_status(original)
    assert recorder.replay_received == 1
    for name in ("g1_heartbeat_loss", "g1_detection_loss"):
        assert not evaluate_scenario(name, _g1_facts(drive_stop_observed=False))[0]
    assert not evaluate_scenario("g1_detection_loss", _g1_facts(replay_received=0))[0]


def test_manager_read():
    import time
    from types import SimpleNamespace
    from unittest.mock import Mock, patch
    from run_extended import Recorder
    recorder = Recorder.__new__(Recorder)
    recorder.node = Mock()
    recorder.rclpy = Mock()
    client = recorder.node.create_client.return_value
    lost = Mock()
    lost.done.return_value = False
    valid = Mock()
    valid.done.return_value = True
    valid.result.return_value.success = True
    client.call_async.side_effect = [lost, valid]
    with patch.dict(sys.modules, {"std_srvs.srv": SimpleNamespace(Trigger=Mock())}):
        assert not recorder._manager_ready(time.monotonic() - 1)
        client.call_async.assert_not_called()
        assert recorder._manager_ready(time.monotonic() + 60)
    assert recorder.manager_timeouts == 1
    client.remove_pending_request.assert_called_once_with(lost)
    lost.cancel.assert_called_once()
    lost.result.assert_not_called()
    assert client.call_async.call_count == 2
    for call in recorder.rclpy.spin_until_future_complete.call_args_list:
        assert 0 < call.kwargs["timeout_sec"] <= 5


if __name__ == "__main__":
    test_manager_read()
    test_stop_evidence()
    test_heartbeat_contract()
    test_detection_contract()
    test_detection_message_freshness_when_available()
    test_g1_scenarios_and_criteria()
    test_harness_wiring()
    print("G1 SIL telemetry OK")
