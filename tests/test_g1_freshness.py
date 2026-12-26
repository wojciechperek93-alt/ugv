"""Regresje G1.2 i G1.3, bez sprzętu i ROS."""
from pathlib import Path
import sys
from test_operator import FakeNode, RosAdapter, odom_msg

sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
                       "ros2_ws/src/ugv_missions/ugv_missions"))
from safety_gates import SafetyGates


def test_stop_source_time():
    n = FakeNode()
    wall = [1000.]
    adapter = RosAdapter(node=n, clock=lambda: 50., wall_clock=lambda: wall[0])
    adapter.stop()
    n.send("/ugv/status", dict(state="ARMED", telemetry_valid=True,
                               source="stop_panel", armed=True, auto=True, rc_ok=True))
    wall[0] += .2
    for stamp in [999., 999.9, 999.99, 1000., 1000.3, 1000.1]:
        msg = odom_msg(0, 0, 0, 0)
        msg.header.stamp = stamp
        n.subs["/odom"](msg)
        assert adapter.status()["stop_confirmed"] == (stamp == 1000.1), stamp


def test_detection_transport():
    g = SafetyGates(require_detection=True)
    data = dict(detection="ready", last_frame_age_s=.1, capture_age_s=.2,
                inference_age_s=.1, consecutive_errors=0, status_stamp_ns=10**10,
                session_id="a", status_seq=1)
    def feed(t, **changes):
        g.update_detection_message({**data, **changes}, 100+t, round((10+t)*1e9))
        return g.detection_ok(100+t)
    assert feed(.5)
    assert not g.detection_ok(101.9)
    assert not feed(2.2)
    assert not feed(2.3, status_seq=2, status_stamp_ns=None)
    assert not feed(2.4, status_stamp_ns=12_300_000_000)
    assert feed(2.5, status_stamp_ns=12_400_000_000, session_id="b")
    assert not feed(2.6, status_stamp_ns=12_500_000_000, session_id="a", status_seq=3)
    assert not feed(2.7, status_stamp_ns=13_000_000_000, session_id="b", status_seq=2)


if __name__ == "__main__":
    test_stop_source_time()
    test_detection_transport()
    print("G1 freshness OK")
