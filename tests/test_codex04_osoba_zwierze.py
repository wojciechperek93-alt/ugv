#!/usr/bin/env python3
"""Regresja Codex 04 (P0): alarm osoba/zwierze zatrzymuje misje AUTO,
a brak modelu/pokrycia detekcji zamyka zgode na ruch (fail-closed).

Czysta logika hosta (bez ROS): mission_logic + safety_gates +
detection_logic; okablowanie wezla ROS sprawdzane zrodlowo, bo rclpy
nie ma na hoscie. Uruchom: python3 tests/test_codex04_osoba_zwierze.py
"""
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "ros2_ws/src/ugv_missions"))
sys.path.insert(0, str(ROOT / "ros2_ws/src/ugv_perception"))
from ugv_missions.mission_logic import (  # noqa: E402
    Mission, State, protective_event_kind)
from ugv_missions.safety_gates import (  # noqa: E402
    Geofence, SafetyGates, effective_require_detection_coverage)
from ugv_perception.detection_logic import to_event  # noqa: E402


def scan():
    return {"ranges": [2.0] * 11, "angle_min": -0.5, "angle_max": 0.5,
            "angle_increment": 0.1, "range_min": 0.1, "range_max": 12.0,
            "frame_id": "laser"}


def gates(now, **kw):
    g = SafetyGates(
        Geofence([(0, 0), (20, 0), (20, 20), (0, 20)],
                 margin_m=0.5, vehicle_radius_m=0.45), **kw)
    g.update_tf(5, 5, now, now)
    g.update_scan(scan(), now, stamp=now)
    g.update_energy(0.8, now, stamp=now)
    return g


def refresh(g, now):
    g.update_tf(5, 5, now, now)
    g.update_scan(scan(), now, stamp=now)
    g.update_energy(0.8, now, stamp=now)


def test_klasyfikacja_zdarzen_ochronnych():
    # typy z detection_logic (COCO -> osoba/zwierze) i surowe etykiety
    assert protective_event_kind(to_event("person", 0.9)) == "osoba"
    assert protective_event_kind(to_event("dog", 0.9)) == "zwierze"
    assert protective_event_kind({"type": "osoba"}) == "osoba"
    assert protective_event_kind({"type": "zwierze"}) == "zwierze"
    assert protective_event_kind({"type": "person"}) == "osoba"
    assert protective_event_kind({"type": "animal"}) == "zwierze"
    assert protective_event_kind({"label": "cat"}) == "zwierze"
    # pojazd/przeszkoda/wlasne zdarzenia misji to nie ten tor
    assert protective_event_kind(to_event("car", 0.9)) is None
    assert protective_event_kind({"type": "obstacle"}) is None
    assert protective_event_kind({"type": "mission_started"}) is None
    assert protective_event_kind(None) is None
    assert protective_event_kind("osoba") is None


def test_osoba_i_zwierze_pauzuja_misje_jak_obstacle():
    for kind in ("osoba", "zwierze"):
        m = Mission([(1, 0, 0), (2, 0, 0)])
        assert m.start(operator=True)
        m.drain_actions()
        m.protective_detection(kind)
        acts = m.drain_actions()
        assert [a["action"] for a in acts
                if a["action"] in ("cancel_goal", "stop")] == \
            ["cancel_goal", "stop"], (kind, acts)
        assert m.state is State.PAUSED
        assert m.protective_present and m.protective_kind == kind
        assert m.blocked_reason == f"detekcja_{kind}"
        # zatrzask: resume odrzucone, dopoki operator nie potwierdzi
        # czystej strefy; samo potwierdzenie nie wznawia misji
        assert not m.resume(operator=True)
        m.protective_cleared()
        assert m.state is State.PAUSED and not m.protective_present
        assert m.resume(operator=True)


def test_detekcja_przed_startem_blokuje_start():
    m = Mission([(1, 0, 0)])
    m.protective_detection("osoba")
    assert not m.start(operator=True) and m.state is State.IDLE
    m.protective_cleared()
    assert m.start(operator=True)


def test_brak_pokrycia_detekcji_zamyka_bramke_auto():
    now = time.monotonic()
    # brak statusu detekcji w ogole (np. wezel nie dziala)
    g = gates(now, require_detection=True)
    ok, reason = g.check(now)
    assert not ok and "detekcji" in reason, reason
    # pusty model_path -> detection_node raportuje unavailable
    g.update_detection_coverage("unavailable", now, last_frame_age_s=0.1)
    assert g.check(now)[0] is False
    # mock nie jest pokryciem w REAL
    g.update_detection_coverage("mock", now, last_frame_age_s=0.1)
    assert g.check(now)[0] is False
    # ready bez swiezej klatki (brak obrazu / stara klatka) tez zamyka
    g.update_detection_coverage("ready", now, last_frame_age_s=None)
    assert g.check(now)[0] is False
    g.update_detection_coverage("ready", now, last_frame_age_s=99.0)
    assert g.check(now)[0] is False
    for bad in (float("nan"), -1.0, "0.1", True):
        g.update_detection_coverage("ready", now, last_frame_age_s=bad)
        assert g.check(now)[0] is False, bad
    # ready + swieza klatka otwiera (pozostale bramki tez ok)
    g.update_detection_coverage("ready", now, last_frame_age_s=0.2, capture_age_s=0.2, inference_age_s=0.1, consecutive_errors=0)
    assert g.check(now) == (True, "")
    # utrata swiezosci statusu/klatki w trakcie zamyka ponownie
    refresh(g, now + 30)
    assert g.check(now + 30)[0] is False
    # mock dopuszczalny tylko jawnie (symulacja)
    g2 = gates(now, require_detection=True, allow_mock_detection=True)
    g2.update_detection_coverage("mock", now, last_frame_age_s=0.1, capture_age_s=0.1, inference_age_s=0.1, consecutive_errors=0)
    assert g2.check(now)[0] is True


def test_pokrycie_niewylaczalne_w_real():
    assert effective_require_detection_coverage(
        False, use_sim_time=False) is True
    assert effective_require_detection_coverage(
        True, use_sim_time=False) is True
    assert effective_require_detection_coverage(
        False, use_sim_time=True) is False


def test_misja_nie_startuje_bez_modelu_i_staje_po_utracie_pokrycia():
    now = time.monotonic()
    g = gates(now, require_detection=True)
    m = Mission([(10, 10, 0)], gates=g, require_gates=True)
    assert m.start(operator=True) is False       # brak modelu/pokrycia
    g.update_detection_coverage("unavailable", now, last_frame_age_s=0.1)
    assert m.start(operator=True) is False       # pusty model_path
    g.update_detection_coverage("ready", now, last_frame_age_s=0.1, capture_age_s=0.1, inference_age_s=0.1, consecutive_errors=0)
    assert m.start(operator=True) is True
    m.drain_actions()
    # model/kamera padaja w trakcie jazdy -> STOPPED + cancel/stop
    g.update_detection_coverage("unavailable", now + 1,
                                last_frame_age_s=None)
    refresh(g, now + 1)
    assert m.tick_gates(now + 1) is False
    assert m.state is State.STOPPED
    acts = m.drain_actions()
    assert any(a["action"] == "cancel_goal" for a in acts)
    assert any(a["action"] == "stop" for a in acts)
    # powrot pokrycia nie wznawia sam
    g.update_detection_coverage("ready", now + 2, last_frame_age_s=0.1, capture_age_s=0.1, inference_age_s=0.1, consecutive_errors=0)
    refresh(g, now + 2)
    assert m.state is State.STOPPED


def test_okablowanie_wezla_i_konfiguracji():
    node = (ROOT / "ros2_ws/src/ugv_missions/ugv_missions"
            "/mission_node.py").read_text()
    # zdarzenia osoba/zwierze steruja misja, nie tylko obstacle
    assert "protective_event_kind" in node
    assert "protective_detection" in node
    assert "protective_cleared" in node
    # pokrycie detekcji zasilane statusem wezla detekcji
    assert "/ugv/detection_status" in node
    assert "self.gates.update_detection_message(" in node
    assert "def update_detection_coverage(" in (ROOT / "ros2_ws/src/ugv_missions/ugv_missions/safety_gates.py").read_text()
    assert "effective_require_detection_coverage" in node
    yaml = (ROOT / "ros2_ws/src/ugv_missions/config"
            "/mission.yaml").read_text()
    assert "require_detection_coverage: true" in yaml
    policy = (ROOT / "config/security/sros2/policies"
              "/ugv_missions.xml").read_text()
    assert "<topic>/ugv/detection_status</topic>" in policy


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(name, "OK")
    print("test_codex04_osoba_zwierze OK")
