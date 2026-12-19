"""Testy logiki mostu ROS 2 bez ROS-a: python3 -m pytest tests/ albo wprost."""
import math, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "ros2_ws/src/ugv_bridge/ugv_bridge"))
# ugv_bridge importuje rclpy; wycinamy czystą funkcję ze źródła
src = (pathlib.Path(__file__).parent.parent / "ros2_ws/src/ugv_bridge/ugv_bridge/ugv_bridge.py").read_text()
ns = {"math": math}
exec(src[src.index("def valid_telemetry"):src.index("class UgvBridge")], ns)
arbitrate = ns["arbitrate"]
stop_reason = ns["stop_reason"]
twist_to_cmd = ns["twist_to_cmd"]
valid_telemetry = ns["valid_telemetry"]

def test_forward():
    assert twist_to_cmd(5.5, 0.0, 5.5, 0.55) == (1.0, 0.0)
def test_turn_in_place():
    t, s = twist_to_cmd(0.0, 1.0, 5.5, 0.55)
    assert t == 0.0 and abs(s - 0.05) < 1e-9
def test_nan_rejected():
    assert twist_to_cmd(float("nan"), 0.0, 5.5, 0.55) is None
    assert twist_to_cmd(0.0, float("inf"), 5.5, 0.55) is None
def test_clamp():
    assert twist_to_cmd(99.0, 99.0, 5.5, 0.55) == (1.0, 1.0)

def test_valid_telemetry():
    good = {"rpm_fl": 0, "rpm_fr": 1.5, "rpm_rl": 0, "rpm_rr": 0,
            "vbat_f": 42.0, "vbat_r": 42.0, "fb_f": 1, "fb_r": 1}
    assert valid_telemetry(good)
    assert not valid_telemetry({**good, "rpm_fl": "x"})
    assert not valid_telemetry({**good, "rpm_fl": None})
    assert not valid_telemetry({**good, "vbat_f": float("nan")})
    assert not valid_telemetry("nie-dict")

def test_arbitrate():
    assert arbitrate(10.0, (0.5, 0), 9.8, (0.2, 0), 9.9)[2] == "teleop"
    assert arbitrate(10.0, (0.5, 0), 9.0, (0.2, 0), 9.9)[2] == "nav"
    cmd, stop, src = arbitrate(10.0, None, 0, None, 0)
    assert stop == 1 and cmd == (0.0, 0.0) and src == "stop"
def test_stop_reason():
    ok = {"estop":0,"fault":0,"rc_ok":1,"armed":1,"auto":1,"fb_f":1,"fb_r":1}
    assert stop_reason(ok, 0.1, "nav") is None
    assert stop_reason({**ok, "auto":0}, 0.1, "nav") is not None
    assert stop_reason(None, 999, "nav") is not None
    assert stop_reason({**ok, "estop":1}, 0.1, "nav") == "E-STOP"

if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print(name, "OK")
