"""Scenariusze M4 na mocku protokołu ESP32 (bez sprzętu)."""
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "sim"))
from mock_esp32 import MockEsp32, parse_frame

def frame(t, s, stop=0):
    return json.dumps({"throttle": t, "steer": s, "stop": stop},
                      separators=(",", ":"))

def ready_mock():
    m = MockEsp32(); m.arm(); m.set_auto(True, 0.0)
    assert m.feed(frame(0, 0), 0.0) and m.auto_ready
    return m

def test_strict_frames():
    assert parse_frame('{"throttle":0.2,"steer":0,}') is None
    assert parse_frame('{"throttle":0x1p-1,"steer":0}') is None
    assert parse_frame('{"x":{"throttle":0,"steer":0}}') is None
    assert parse_frame(frame(0.5, -0.5)) == (0.5, -0.5, False)

def test_no_drive_before_fresh_zero():
    m = MockEsp32(); m.arm(); m.set_auto(True, 0.0)
    m.feed(frame(1, 0), 0.0)  # pierwsza komenda niezerowa
    assert m.step(0.0, 0.1) == (0.0, 0.0) and not m.auto_ready

def test_mission_waypoint():
    m = ready_mock(); t = 0.0
    for i in range(100):  # 10 s jazdy prosto z odświeżaniem ramek
        t = i * 0.1
        m.feed(frame(0.5, 0), t); m.step(t, 0.1)
    assert m.x > 5 and abs(m.y) < 0.01  # dotarł w okolice waypointu (5,0)

def test_obstacle_stop_frame():
    m = ready_mock()
    m.feed(frame(0.5, 0), 0.1); m.step(0.1, 0.1)
    m.feed(frame(0, 0, stop=1), 0.2)  # przeszkoda -> STOP z mostu
    assert m.step(0.2, 0.1) == (0.0, 0.0)
    m.feed(frame(0.5, 0), 0.3)  # sama komenda nie wznawia
    assert m.step(0.3, 0.1) == (0.0, 0.0)
    m.feed(frame(0, 0), 0.4)  # świeże zero odblokowuje
    m.feed(frame(0.5, 0), 0.5)
    assert m.step(0.5, 0.1)[0] > 0

def test_comm_loss_fault():
    m = ready_mock()
    m.feed(frame(0.5, 0), 0.1)
    assert m.step(0.7, 0.1) == (0.0, 0.0) and m.fault and not m.armed

def test_patrol_limit_and_deadband():
    m = ready_mock()
    m.feed(frame(0.04, 0), 0.1)
    assert m.step(0.1, 0.1) == (0.0, 0.0)
    m.feed(frame(1, 0), 0.2)
    v, _ = m.step(0.2, 0.1)
    assert abs(v - 0.4 * 5.5) < 1e-9

if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print(name, "OK")
