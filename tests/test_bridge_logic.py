"""Testy logiki mostu ROS 2 bez ROS-a: python3 -m pytest tests/ albo wprost."""
import math, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "ros2"))
# ugv_bridge importuje rclpy; wycinamy czystą funkcję ze źródła
src = (pathlib.Path(__file__).parent.parent / "ros2/ugv_bridge.py").read_text()
ns = {"math": math}
exec(src[src.index("def valid_telemetry"):src.index("class UgvBridge")], ns)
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

if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print(name, "OK")
