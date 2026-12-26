#!/usr/bin/env python3
"""Codex 05 (P0): teleop omijał collision_monitor — bramka badała tylko
świeżość skanu, nie geometrię toru. Teleop (i każda komenda SBC) ma
przechodzić przez tę samą strefę STOP co Nav2 (PolygonStop
[[0.65,0.55],[0.65,-0.55],[-0.55,-0.55],[-0.55,0.55]], min_points=4),
kierunkowo: przód/tył/obrót; brak danych geometrii = stop."""
import inspect
import math
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ros2_ws/src/ugv_missions/ugv_missions"))
from safety_gates import SafetyGates  # noqa: E402

_src = (ROOT / "ros2_ws/src/ugv_bridge/ugv_bridge/ugv_bridge.py").read_text()
_ns = {"math": math}
exec(_src[_src.index("TELEMETRY_STATES"):_src.index("class UgvBridge")], _ns)
gated = _ns["gated_arbitrate"]
AutoGateState = _ns["AutoGateState"]


def scan(obstacles=(), angle_min=-math.pi, angle_max=math.pi, inc=0.01):
    """Pełny skan 360°; obstacles = [(kąt_rad, zasięg_m)] wstawiane
    w najbliższe próbki (klaster >=4 punktów jak min_points Nav2)."""
    n = int(round((angle_max - angle_min) / inc)) + 1
    ranges = [5.0] * n
    for ang, rng in obstacles:
        i = int(round((ang - angle_min) / inc))
        for j in range(i - 3, i + 4):
            if 0 <= j < n:
                ranges[j] = rng
    return {"ranges": ranges, "angle_min": angle_min,
            "angle_max": angle_max, "angle_increment": inc,
            "range_min": 0.05, "range_max": 12.0, "frame_id": "laser"}


def gates_with(obstacles=(), now=100.0, offset=(0.0, 0.0, 0.0), **scan_kw):
    g = SafetyGates()
    kw = {}
    if "scan_offset" in inspect.signature(g.update_scan).parameters:
        kw["scan_offset"] = offset
    assert g.update_scan(scan(obstacles, **scan_kw), now, stamp=now, **kw)
    return g


def clearance(g, now=100.0):
    fn = getattr(g, "clearance", None)
    return fn(now) if fn else None  # main: brak geometrii w bramce


def teleop(cmd, clear, now=100.0):
    kw = {"auto_gate_ok": True}
    if "clearance" in inspect.signature(gated).parameters:
        kw["clearance"] = clear
    return gated(now, cmd, now - 0.1, None, 0.0, **kw)


def test_teleop_forward_into_close_obstacle_stopped():
    # przeszkoda 0,5 m przed pojazdem: w strefie STOP Nav2 (x<=0,65)
    g = gates_with([(0.0, 0.5)])
    cmd, stop, src = teleop((0.3, 0.0), clearance(g))
    assert cmd == (0.0, 0.0) and stop == 1, (cmd, stop, src)


def test_teleop_reverse_into_close_obstacle_stopped():
    g = gates_with([(math.pi, 0.4)])
    cmd, stop, src = teleop((-0.3, 0.0), clearance(g))
    assert cmd == (0.0, 0.0) and stop == 1, (cmd, stop, src)


def test_teleop_rotation_with_obstacle_in_stop_zone_stopped():
    g = gates_with([(math.pi / 2, 0.4)])  # bok, w obrysie obrotu
    cmd, stop, src = teleop((0.0, 0.3), clearance(g))
    assert cmd == (0.0, 0.0) and stop == 1, (cmd, stop, src)


def test_free_path_passes_and_escape_direction_passes():
    g = gates_with()  # wolny tor
    cmd, stop, src = teleop((0.3, 0.0), clearance(g))
    assert cmd == (0.3, 0.0) and stop == 0 and src == "teleop"
    # przeszkoda z przodu nie więzi pojazdu: cofanie od niej przechodzi
    g = gates_with([(0.0, 0.5)])
    cmd, stop, src = teleop((-0.3, 0.0), clearance(g))
    assert cmd == (-0.3, 0.0) and stop == 0, (cmd, stop, src)


def test_no_scan_geometry_is_stop():
    g = SafetyGates()  # brak skanu w ogóle
    cmd, stop, src = teleop((0.3, 0.0), clearance(g))
    assert cmd == (0.0, 0.0) and stop == 1, (cmd, stop, src)
    # brak zgody w ramce bramki (stary kontrakt / brak danych) = stop
    cmd, stop, src = teleop((0.3, 0.0), None)
    assert cmd == (0.0, 0.0) and stop == 1, (cmd, stop, src)
    # zero zawsze przechodzi (STOP nie jest blokowany)
    cmd, stop, src = teleop((0.0, 0.0), None)
    assert cmd == (0.0, 0.0) and stop == 0, (cmd, stop, src)


def test_stale_scan_and_missing_coverage_are_stop():
    g = gates_with(now=100.0)
    cmd, stop, src = teleop((0.3, 0.0), clearance(g, now=105.0))
    assert stop == 1, (cmd, stop, src)  # skan przeterminowany
    # skan tylko do przodu nie dowodzi wolnego tyłu ani obrotu
    g = gates_with(angle_min=-0.8, angle_max=0.8)
    assert teleop((-0.3, 0.0), clearance(g))[1] == 1
    assert teleop((0.0, 0.3), clearance(g))[1] == 1


def test_gate_frame_carries_clearance_fail_closed():
    gate = AutoGateState(timeout_s=2.0)
    frame = {"ok": True, "source": "mission_gates", "stamp": 100.0,
             "reason": "", "clear_forward": False,
             "clear_reverse": True, "clear_rotate": False}
    assert gate.update(frame, 100.0, now_stamp=100.0) is True
    clear = gate.clearance(100.0) if hasattr(gate, "clearance") else None
    assert teleop((0.3, 0.0), clear)[1] == 1
    assert teleop((-0.3, 0.0), clear)[1] == 0
    # nieświeża ramka: zgoda geometrii też wygasa
    clear = gate.clearance(105.0) if hasattr(gate, "clearance") else None
    assert teleop((-0.3, 0.0), clear)[1] == 1


def test_inf_no_return_scan_is_free_not_blocked():
    # Integracja Codex 15 + 05: +Inf = brak odbicia (wolne daleko),
    # poprawny skan; geometria strefy STOP nie może zamienić go
    # w punkt inf/NaN blokujący każdy ruch.
    sc = scan()
    sc["ranges"] = [math.inf] * len(sc["ranges"])
    g = SafetyGates()
    assert g.update_scan(sc, 100.0, stamp=100.0,
                         scan_offset=(0.0, 0.0, 0.0))
    cmd, stop, src = teleop((0.3, 0.0), clearance(g))
    assert cmd == (0.3, 0.0) and stop == 0, (cmd, stop, src)
    # przeszkoda wśród +Inf nadal blokuje przód
    sc2 = scan([(0.0, 0.5)])
    sc2["ranges"] = [r if r < 1.0 else math.inf for r in sc2["ranges"]]
    g2 = SafetyGates()
    assert g2.update_scan(sc2, 100.0, stamp=100.0,
                          scan_offset=(0.0, 0.0, 0.0))
    assert teleop((0.3, 0.0), clearance(g2))[1] == 1


def main():
    tests = [(k, v) for k, v in sorted(globals().items())
             if k.startswith("test_") and callable(v)]
    failed = 0
    for name, fn in tests:
        try:
            fn(); print(f"PASS {name}")
        except Exception as exc:
            failed += 1; print(f"FAIL {name}: {exc!r}")
    print(f"{len(tests) - failed}/{len(tests)} PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
