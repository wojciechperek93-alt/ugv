"""Testy logiki mostu ROS 2 bez ROS-a: python3 -m pytest tests/ albo wprost."""
import math, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "ros2"))
# ugv_bridge importuje rclpy; wycinamy czystą funkcję ze źródła
src = (pathlib.Path(__file__).parent.parent / "ros2/ugv_bridge.py").read_text()
ns = {"math": math}
exec(src[src.index("def twist_to_cmd"):src.index("class UgvBridge")], ns)
twist_to_cmd = ns["twist_to_cmd"]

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
if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print(name, "OK")
