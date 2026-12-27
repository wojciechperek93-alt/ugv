#!/usr/bin/env python3
"""Testy hosta harnessu rozszerzonych scenariuszy Nav2.

Nie zastepuja runnera ROS2/Jazzy: sprawdzaja geometrie raycastu,
kryteria PASS/FAIL, generowanie dowodow i transport PTY mostu.
"""
import math
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "tests" / "nav2_e2e"))
sys.path.insert(0, str(ROOT / "tests" / "nav2_e2e" / "testdeps"))

from run_test import lifecycle_ready  # noqa: E402
from scenarios import (ALLOWED_CENTER_BOUNDS, GEOFENCE,  # noqa: E402
                       GEOFENCE_MARGIN_M, KEEPOUT_FREE_BOUNDS,
                       PLANNING_CENTER_BOUNDS, PLANNING_INFLATION_M,
                       SCENARIOS, TRACKING_RESERVE_M,
                       STOP_POLYGON, VEHICLE_RADIUS_M,
                       circle_rect_clearance, evaluate_scenario,
                       geofence_clearance, geofence_gate_clearance,
                       make_svg, min_geofence_clearance,
                       min_geofence_gate_clearance, raycast_ranges,
                       scenario_obstacles)


def base_facts(**overrides):
    facts = {
        "lifecycle_active": True,
        "lifecycle_detail": {"bt_navigator": "active"},
        "mission_started": True,
        "mission_state": "completed",
        "safety_gate_ok_seen": True,
        "bridge_gate_ok_seen": True,
        "battery_percentage": 0.85,
        "min_keepout_clearance_m": 0.4,
        "min_geofence_gate_clearance_m": 0.05,
        "dynamic_inserted_count": 2,
        "max_y_before_dynamic_m": 0.9,
        "min_y_after_dynamic_m": -1.1,
        "collision_stop_seen": True,
        "safety_gate_failure_seen": False,
        "mission_paused_or_fault_seen": False,
        "action_aborted_count": 1,
        "no_auto_resume_after_fault": True,
        "min_obstacle_clearance_m": 0.2,
        "action_succeeded_count": 3,
        "final_distance_m": 0.2,
        "final_cmd_zero": True,
        "max_abs_cmd_angular_z": 0.8,
        "yaw_change_rad": math.pi / 2,
        "final_yaw_error_rad": 0.1,
        "max_abs_y_m": 1.1,
        "scan_min_range_m": 0.7,
        "scan_nonmax_fraction": 0.08,
        "sudden_inserted": True,
        "collision_stop_seen": True,
        "zero_output_after_stop": True,
        "nonzero_input_near_stop": True,
        "mission_paused_after_obstacle": True,
        "no_auto_resume": True,
        "waypoint_order_ok": True,
        "waypoint_reached_times_s": [10.0, 25.0, 40.0],
        "mission_index_sequence": [0, 1, 2, 3],
        # G1.5: telemetria heartbeat/detekcji wymagana w kazdym SIL.
        "heartbeat_seen": True,
        "operator_link_ok_seen": True,
        "detection_seen": True,
        "detection_contract_ok": True,
        "drive_stop_observed": True, "replay_received": 1,
        "fault_injected_while_moving": True,
        "operator_link_lost_seen": True,
        "paused_after_heartbeat_loss": True,
        "no_auto_resume_after_heartbeat_return": True,
        "resumed_after_explicit_resume": True,
        "detection_gate_closed_seen": True,
        "stopped_after_detection_loss": True,
        "replay_did_not_reopen_gate": True,
        "gate_reopened_after_detection_restart": True,
        "no_auto_resume_after_detection_return": True,
        "completed_after_explicit_start": True,
    }
    facts.update(overrides)
    return facts


def test_lifecycle_ready_requires_complete_set():
    # Regresja P1: czesciowy slownik (brak bt_navigator) przeszedl
    # jako gotowosc i cel zostal odrzucony.
    assert not lifecycle_ready({})
    assert not lifecycle_ready({"controller_server": "active",
                                "planner_server": "active"})
    assert not lifecycle_ready({"bt_navigator": "active",
                                "controller_server": "active"})
    assert not lifecycle_ready({"bt_navigator": "inactive",
                                "controller_server": "active",
                                "planner_server": "active"})
    assert lifecycle_ready({"bt_navigator": "active",
                            "controller_server": "active",
                            "planner_server": "active"})


def test_raycast_matches_static_geometry():
    rect = SCENARIOS["static_obstacle"]["static_obstacles"][0]
    ranges = raycast_ranges(0.0, 0.0, 0.0, [rect])
    assert len(ranges) == 720
    # Promien dokladnie na wschod: indeks 360 przy kacie -pi..pi.
    assert abs(ranges[360] - 1.8) < 1e-9
    # Promien na polnoc nie trafia przeszkody.
    assert ranges[540] == 5.0
    assert min(ranges) <= 1.8
    assert 0.0 < sum(v < 5.0 for v in ranges) / len(ranges) < 0.2


def test_clearances():
    rect = (1.8, -0.45, 2.2, 0.45)
    assert circle_rect_clearance(2.0, 1.1, rect) > 0.3
    assert circle_rect_clearance(2.0, 0.7, rect) < 0.0
    assert geofence_clearance(0.0, 0.0) > 0.6
    assert geofence_clearance(0.0, 2.2) < 0.0


def test_evaluate_all_scenarios():
    for scenario_id in SCENARIOS:
        overrides = {}
        if scenario_id == "g1_monitor_release":
            overrides.update(monitor_slow_held=True, monitor_released=True,
                             same_goal=True, fresh_release_ramp=True,
                             release_channels_observed=True,
                             collision_stop_seen=False)
            for key in overrides:
                bad = dict(overrides, **{key: not overrides[key]})
                assert not evaluate_scenario(scenario_id, base_facts(**bad))[0]
        if scenario_id == "g1_turn_stop":
            overrides.update(turn_interrupted=True, stop_confirmed=True,
                             held_after_stop=True, fresh_ramp=True, fresh_drive_ramp=True,
                             turn_after_restart=True, action_canceled_count=1)
            for key in overrides:
                bad = dict(overrides, **{key: False})
                assert not evaluate_scenario(scenario_id, base_facts(**bad))[0]
        if scenario_id == "recovery_reroute":
            overrides["collision_stop_seen"] = False
            assert not evaluate_scenario(scenario_id, base_facts(
                collision_stop_seen=False, final_distance_m=0.201))[0]
        if scenario_id == "recovery_blocked":
            overrides.update({
                "mission_state": "fault",
                "action_succeeded_count": 0,
                "collision_stop_seen": False,
            })
        passed, reasons = evaluate_scenario(
            scenario_id, base_facts(**overrides))
        assert passed, (scenario_id, reasons)
    passed, reasons = evaluate_scenario(
        "turn90", base_facts(yaw_change_rad=0.2))
    assert not passed and any("yaw" in r for r in reasons)
    passed, reasons = evaluate_scenario(
        "static_obstacle", base_facts(min_obstacle_clearance_m=-0.1))
    assert not passed and any("przeszkode" in r for r in reasons)
    passed, reasons = evaluate_scenario(
        "sudden_obstacle", base_facts(no_auto_resume=False))
    assert not passed and any("wznowienie" in r for r in reasons)
    passed, reasons = evaluate_scenario(
        "patrol", base_facts(action_succeeded_count=2))
    assert not passed and any("SUCCEEDED" in r for r in reasons)
    passed, reasons = evaluate_scenario(
        "recovery_reroute",
        base_facts(collision_stop_seen=False,
                   min_y_after_dynamic_m=-0.2))
    assert not passed and any("zmiany strony" in r for r in reasons)
    passed, reasons = evaluate_scenario(
        "recovery_blocked",
        base_facts(mission_state="fault", action_succeeded_count=0,
                   collision_stop_seen=False,
                   no_auto_resume_after_fault=False))
    assert not passed and any("wznowienie" in r for r in reasons)
    passed, reasons = evaluate_scenario(
        "static_obstacle",
        base_facts(min_geofence_gate_clearance_m=-0.01))
    assert not passed and any("margines bramki" in r for r in reasons)


def test_svg_uses_trace():
    trace = [
        {"t": 0.0, "x": 0.0, "y": 0.0, "yaw": 0.0,
         "cmd_v": 0.2, "cmd_w": 0.0},
        {"t": 5.0, "x": 1.0, "y": 0.0, "yaw": 0.0,
         "cmd_v": 0.0, "cmd_w": 0.0},
    ]
    svg = make_svg("sudden_obstacle", trace, {
        "sudden_inserted_t_s": 4.0,
        "collision_stop_t_s": 4.5,
        "stop_pose": trace[-1],
    }, True)
    assert "<svg" in svg and "polyline" in svg
    assert "PASS" in svg and "cmd_vel" in svg


def test_serial_pty_roundtrip():
    import pty
    import tty

    import serial

    master, slave = pty.openpty()
    tty.setraw(slave)
    link = f"/tmp/nav2_extended_serial_test_{os.getpid()}"
    try:
        os.unlink(link)
    except FileNotFoundError:
        pass
    os.symlink(os.ttyname(slave), link)
    port = serial.Serial(link, 115200, timeout=1.0, write_timeout=1.0)
    try:
        assert port.write(b'{"throttle":0,"steer":0,"stop":1}\n') > 0
        assert os.read(master, 4096).startswith(b'{"throttle"')
        os.write(master, b'{"state":"ARMED"}\n')
        assert port.readline(4096) == b'{"state":"ARMED"}\n'
    finally:
        port.close()
        os.unlink(link)
        os.close(master)
        os.close(slave)


def test_launch_json_params_are_yaml_strings():
    # Regresja E2E #6: JSON w CLI bez cytowania byl typem YAML,
    # nie STRING, i syntetyk ginial przed utworzeniem PTY.
    launch = (ROOT / "tests" / "nav2_e2e" / "launch" /
              "nav2_e2e.launch.py").read_text(encoding="utf-8")
    assert "json_param(\"static_obstacles_json\"" in launch
    assert "json_param(\"sudden_obstacle_json\"" in launch
    assert "json_param(\"dynamic_obstacles_json\"" in launch
    assert "{name}:='{json.dumps(value)}'" in launch
    # Most startuje po gotowosci PTY, nie po samym opoznieniu.
    assert "TimerAction" not in launch
    assert "[ -e {pty_link} ]" in launch
    shell = (ROOT / "tests" / "nav2_e2e" /
             "run_nav2_e2e.sh").read_text(encoding="utf-8")
    assert "FAIL SETUP" in shell




def test_min_geofence_clearance_aggregation():
    # Regresja E2E #7: min([...] + [0.0]) wymuszalo FAIL kazdego biegu.
    assert min_geofence_clearance([]) is None
    trace = [{"x": 0.0, "y": 0.0}, {"x": 3.0, "y": 0.0},
             {"x": 5.5, "y": 1.0}]
    value = min_geofence_clearance(trace)
    assert value is not None and value > 0.0
    assert abs(value - 0.7) < 1e-9  # y=1.0, granica 2.0, obrys 0.3
    bad = [{"x": 6.9, "y": 0.0}]
    assert min_geofence_clearance(bad) <= 0.0


def test_sudden_geometry_inside_stop_polygon():
    # Czolo przeszkody po triggerze ma byc wewnatrz PolygonStop
    # (dowod STOP monitora), ale poza obrysem r=0.3 (bezkolizyjnie).
    sc = SCENARIOS["sudden_obstacle"]
    rect = sc["sudden_obstacle"]
    x = sc["sudden_trigger_x"]
    ranges = raycast_ranges(x, 0.0, 0.0, [rect])
    front = STOP_POLYGON[0][0]
    assert 0.3 < min(ranges) < front, min(ranges)
    from scenarios import circle_rect_clearance
    assert circle_rect_clearance(x, 0.0, rect) > 0.0
    # Nawet przy przeskoku triggera o krok 20 Hz przy 0.5 m/s.
    assert circle_rect_clearance(x + 0.025, 0.0, rect) > 0.0


def test_planning_margin_covers_stop_polygon():
    # Spojny model syntetyczny po E2E #11: promien 0.30 wspolny dla
    # bramki, kosztmap i oceny calego sladu; margin 0.5 przy
    # geofence y=+-2.4 daje bramke |y|<=1.60. Maska keepout
    # odsunieta o margin+zapas sledzenia w y daje twarda granice
    # planowania |y|<=1.40 wewnatrz bramki, a inflation 0.70
    # nominalny tor y=+-1.15 z zapasem sledzenia.
    import re
    assert VEHICLE_RADIUS_M == 0.3
    assert GEOFENCE_MARGIN_M == 0.5
    assert all(abs(a-b)<1e-9 for a,b in zip(ALLOWED_CENTER_BOUNDS, (-0.2, -1.6, 6.2, 1.6)))
    assert TRACKING_RESERVE_M == 0.2
    assert all(abs(a-b)<1e-9 for a,b in zip(KEEPOUT_FREE_BOUNDS, (-0.5, -1.7, 6.5, 1.7)))
    assert all(abs(a-b)<1e-9 for a,b in zip(PLANNING_CENTER_BOUNDS, (-0.2, -1.4, 6.2, 1.4)))
    # Granica planowania wewnatrz bramki o zapas sledzenia w y,
    # obrys liczony raz (maska: margin+zapas, kosztmapa: radius).
    assert abs((ALLOWED_CENTER_BOUNDS[3] - PLANNING_CENTER_BOUNDS[3])
               - TRACKING_RESERVE_M) < 1e-9
    assert abs((GEOFENCE[3] - KEEPOUT_FREE_BOUNDS[3])
               - (GEOFENCE_MARGIN_M + TRACKING_RESERVE_M)) < 1e-9
    params = (ROOT / "tests" / "nav2_e2e" /
              "nav2_params_e2e.yaml").read_text(encoding="utf-8")
    infl = [float(v) for v in
            re.findall(r"inflation_radius:\s*([0-9.]+)", params)]
    radii = [float(v) for v in
             re.findall(r"robot_radius:\s*([0-9.]+)", params)]
    assert infl == [PLANNING_INFLATION_M, 1.10, PLANNING_INFLATION_M]
    assert radii == [VEHICLE_RADIUS_M, VEHICLE_RADIUS_M]
    launch = (ROOT / "tests" / "nav2_e2e" / "launch" /
              "nav2_e2e.launch.py").read_text(encoding="utf-8")
    assert '"vehicle_radius_m": VEHICLE_RADIUS_M' in launch
    assert '"geofence_margin_m": GEOFENCE_MARGIN_M' in launch
    corner = max(math.hypot(px, py) for px, py in STOP_POLYGON)
    assert PLANNING_INFLATION_M > corner
    rect = SCENARIOS["static_obstacle"]["static_obstacles"][0]
    for sign in (1, -1):
        centre_y = sign * (rect[3] + PLANNING_INFLATION_M)
        assert abs(centre_y) == 1.15
        assert PLANNING_CENTER_BOUNDS[1] < centre_y < \
            PLANNING_CENTER_BOUNDS[3]
        # Zapas nominalnego toru: 0.25 m do granicy planowania,
        # 0.45 m do bramki -- wiecej niz przestrzelenie sledzenia
        # 0.1416 m zaobserwowane w E2E #11 (tor -1.15 -> -1.2916).
        assert abs(abs(PLANNING_CENTER_BOUNDS[1]) - abs(centre_y)
                   - 0.25) < 1e-9
        assert abs(geofence_gate_clearance(2.0, centre_y) - 0.45) < 1e-9
        assert geofence_gate_clearance(2.0, centre_y) > 0.1416
        # Odleglosc srodka od przeszkody na nominalnym torze przekracza
        # zasieg naroznika STOP, wiec skan nie wchodzi w PolygonStop.
        assert circle_rect_clearance(2.0, centre_y, rect) + \
            VEHICLE_RADIUS_M > corner
    trace = [{"x": 0.0, "y": 0.35}, {"x": 2.0, "y": 1.15},
             {"x": 2.0, "y": -1.15}, {"x": 4.0, "y": 0.35}]
    # Minimum calego sladu wyznacza start x=0 (zapas bramki 0.20 m).
    assert abs(min_geofence_gate_clearance(trace) - 0.20) < 1e-9
    assert min_geofence_gate_clearance([{"x": 2.0, "y": 1.61}]) < 0


def test_recovery_geometry_and_gate():
    # Obliczeniowe sprawdzenie przejezdnosci wzgledem faktycznej
    # bramki przed runtime: gorny korytarz zamkniety blokada do
    # geofence, dolny nominalny tor y=-1.15 wewnatrz granicy
    # planowania |y|<=1.4 i bramki |y|<=1.6, z zapasem sledzenia.
    central = SCENARIOS["recovery_reroute"]["static_obstacles"][0]
    top = SCENARIOS["recovery_reroute"]["dynamic_obstacles"][0]
    rect = top["rect"]
    assert rect[3] == GEOFENCE[3]
    # Szczelina miedzy centralna przeszkoda a blokada jest mniejsza
    # od srednicy pojazdu, wiec gorny korytarz jest niedostepny.
    assert rect[1] - central[3] < 2 * VEHICLE_RADIUS_M
    # Trigger przed strefa STOP: nawet przy x=trigger_x odleglosc do
    # blokady przekracza zasieg naroznika PolygonStop.
    corner = max(math.hypot(px, py) for px, py in STOP_POLYGON)
    trigger_clearance = circle_rect_clearance(
        top["trigger_x"], top["trigger_y"], rect) + VEHICLE_RADIUS_M
    assert trigger_clearance > corner
    bottom_y = -(central[3] + PLANNING_INFLATION_M)
    assert bottom_y == -1.15
    assert PLANNING_CENTER_BOUNDS[1] < bottom_y
    assert abs(geofence_gate_clearance(2.0, bottom_y) - 0.45) < 1e-9
    assert circle_rect_clearance(2.0, bottom_y, central) > 0
    assert circle_rect_clearance(2.0, bottom_y, rect) > 0
    blocked = SCENARIOS["recovery_blocked"]["dynamic_obstacles"]
    assert len(blocked) == 2
    bottom_blocker = blocked[1]["rect"]
    assert bottom_blocker[1] == GEOFENCE[1]
    assert central[1] - bottom_blocker[3] < 2 * VEHICLE_RADIUS_M
    assert len(scenario_obstacles("recovery_blocked")) == 3

def test_keepout_mask_and_trigger_pose():
    # Maska generowana z KEEPOUT_FREE_BOUNDS, nie z granicy
    # fizycznej geofence; probka wyzwolenia z pozycji zdarzenia.
    gen = (ROOT / "tests" / "nav2_e2e" /
           "generate_maps.py").read_text(encoding="utf-8")
    assert "KEEPOUT_FREE_BOUNDS" in gen
    assert "xmin, ymin, xmax, ymax = GEOFENCE" not in gen
    runner = (ROOT / "tests" / "nav2_e2e" /
              "run_extended.py").read_text(encoding="utf-8")
    assert "dynamic_inserted_pose" in runner
    assert "before_y.append(self.dynamic_inserted_pose[1])" in runner


def test_restart_drive_ramp():
    from run_extended import restart_drive_ramp
    ramp = [(0.05, 0.06, 0., 0.), (0.15, 0.16, 0., -0.4),
            (0.25, 0.26, 0., -0.5)]
    assert restart_drive_ramp(ramp, 0.)
    assert not restart_drive_ramp(ramp[:1] + [(0.15, 0.16, 0., -0.8)], 0.)
    assert not restart_drive_ramp(ramp[:2], 0.)
    assert not restart_drive_ramp(ramp[:1] + [(0.38, 0.39, 0., -0.5)], 0.)
    assert not restart_drive_ramp(ramp[:1] + [(0.15, 0.45, 0., -0.5)], 0.)
    assert not restart_drive_ramp(ramp[:1] + [(0.15, 0.16, 0.2, -0.5)], 0.)


if __name__ == "__main__":
    test_restart_drive_ramp()
    test_lifecycle_ready_requires_complete_set()
    test_raycast_matches_static_geometry()
    test_clearances()
    test_evaluate_all_scenarios()
    test_svg_uses_trace()
    test_serial_pty_roundtrip()
    test_launch_json_params_are_yaml_strings()
    test_min_geofence_clearance_aggregation()
    test_sudden_geometry_inside_stop_polygon()
    test_planning_margin_covers_stop_polygon()
    test_recovery_geometry_and_gate()
    test_keepout_mask_and_trigger_pose()
    print("test_nav2_extended_logic OK")
