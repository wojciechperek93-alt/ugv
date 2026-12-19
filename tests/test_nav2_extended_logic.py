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
from scenarios import (SCENARIOS, circle_rect_clearance,  # noqa: E402
                       STOP_POLYGON, evaluate_scenario, geofence_clearance,
                       make_svg, min_geofence_clearance,
                       raycast_ranges)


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
    assert geofence_clearance(0.0, 1.9) < 0.0


def test_evaluate_all_scenarios():
    for scenario_id in SCENARIOS:
        passed, reasons = evaluate_scenario(scenario_id, base_facts())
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
    assert "{name}:='{json.dumps(value)}'" in launch
    # Most startuje po gotowosci PTY, nie po samym opoznieniu.
    assert "TimerAction" not in launch
    assert "[ -e {pty_link} ]" in launch
    shell = (ROOT / "tests" / "nav2_e2e" /
             "run_nav2_e2e.sh").read_text(encoding="utf-8")
    assert "FAIL SETUP" in shell


if __name__ == "__main__":
    test_lifecycle_ready_requires_complete_set()
    test_raycast_matches_static_geometry()
    test_clearances()
    test_evaluate_all_scenarios()
    test_svg_uses_trace()
    test_serial_pty_roundtrip()
    test_launch_json_params_are_yaml_strings()
    print("test_nav2_extended_logic OK")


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
    # Regresja E2E #8 static_obstacle: inflation 0.35 m < zasieg
    # naroznika PolygonStop 0.64 m, wiec planowany tor wprowadzal
    # skan przeszkody w strefe STOP i pojazd zakleszczal sie bez
    # kolizji. Margines planowania ma przekraczac ten zasieg, a
    # przejazd miedzy przeszkoda a keepout ma pozostac przejezdny.
    import re
    params = (ROOT / "tests" / "nav2_e2e" /
              "nav2_params_e2e.yaml").read_text(encoding="utf-8")
    infl = [float(v) for v in
            re.findall(r"inflation_radius:\s*([0-9.]+)", params)]
    assert len(infl) == 2, infl  # local + global costmap
    corner = max(math.hypot(px, py) for px, py in STOP_POLYGON)
    assert abs(corner - math.hypot(0.5, 0.4)) < 1e-9
    rect = SCENARIOS["static_obstacle"]["static_obstacles"][0]
    for radius in infl:
        assert radius > corner, (radius, corner)
        # Tor srodka w odleglosci radius od krawedzi przeszkody
        # miesci sie przed keepout z zapasem co najmniej radius.
        centre_y = rect[3] + radius
        assert centre_y + radius <= 2.0, centre_y
        # Na takim torze zaden punkt przeszkody nie moze wejsc do
        # PolygonStop niezaleznie od yaw (odleglosc > naroznik).
        assert circle_rect_clearance(2.0, centre_y, rect) + 0.3 > corner
