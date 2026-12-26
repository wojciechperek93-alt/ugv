#!/usr/bin/env python3
"""Regresja Codex P0-B: bramka detekcji fail-closed na nieaktualny obraz,
bledy dekodowania/modelu i opozniona odometrie.

Trzy czasy niezaleznie: wykonanie zdjecia (capture), odbior klatki
(receive), ostatnia poprawna inferencja. Kazdy musi byc swiezy; bledy
pod rzad zamykaja bramke; powrot sprawnosci nie wznawia jazdy sam.
"""
import pathlib
import sys
import time
from types import SimpleNamespace as NS

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "ros2_ws/src/ugv_missions"))
sys.path.insert(0, str(ROOT / "ros2_ws/src/ugv_perception"))
sys.path.insert(0, str(ROOT / "operator"))
from ugv_missions.mission_logic import Mission, State  # noqa: E402
from ugv_missions.safety_gates import Geofence, SafetyGates  # noqa: E402
from ugv_perception.detection_logic import DetectionHealth  # noqa: E402
from ros_adapter import RosAdapter  # noqa: E402


def scan():
    return {"ranges": [2.0] * 11, "angle_min": -0.5, "angle_max": 0.5,
            "angle_increment": 0.1, "range_min": 0.1, "range_max": 12.0,
            "frame_id": "laser"}


def gates(now):
    g = SafetyGates(Geofence([(0, 0), (20, 0), (20, 20), (0, 20)],
                             margin_m=0.5, vehicle_radius_m=0.45),
                    require_detection=True)
    for t in (now,):
        g.update_tf(5, 5, t, t); g.update_scan(scan(), t, stamp=t)
        g.update_energy(0.8, t, stamp=t)
    return g


def feed(g, now, **over):
    kw = dict(last_frame_age_s=0.1, capture_age_s=0.2,
              inference_age_s=0.1, consecutive_errors=0)
    kw.update(over)
    return g.update_detection_coverage("ready", now, **kw)


def test_health_trzy_czasy_i_bledy():
    h = DetectionHealth()
    # brak danych = zamknieta
    assert h.snapshot(100.0)["healthy"] is False
    # prawidlowy, aktualny obraz
    h.record_frame(capture_stamp=1000.0, capture_age_s=0.2, receive_t=100.0)
    h.record_inference_success(100.05)
    s = h.snapshot(100.1)
    assert s["healthy"] is True, s
    # obraz starszy o 60 s (capture) przy swiezym odbiorze = zamknieta
    h.record_frame(capture_stamp=941.0, capture_age_s=60.0, receive_t=101.0)
    assert h.snapshot(101.0)["healthy"] is False
    # 10 bledow dekodowania pod rzad
    h2 = DetectionHealth()
    h2.record_frame(1000.0, 0.1, 100.0); h2.record_inference_success(100.0)
    for i in range(10):
        h2.record_error("decode", 100.1 + i * 0.1)
    assert h2.snapshot(101.1)["healthy"] is False
    assert h2.snapshot(101.1)["consecutive_errors"] == 10
    # 10 wyjatkow modelu pod rzad
    h3 = DetectionHealth()
    h3.record_frame(1000.0, 0.1, 100.0); h3.record_inference_success(100.0)
    for i in range(10):
        h3.record_error("model", 100.1 + i * 0.1)
    assert h3.snapshot(101.1)["healthy"] is False
    # zamrozenie obrazu: ten sam stamp, czas plynie
    h4 = DetectionHealth()
    h4.record_frame(1000.0, 0.1, 100.0); h4.record_inference_success(100.0)
    h4.record_frame(1000.0, 3.1, 103.0)  # stamp nie postepuje
    assert h4.snapshot(103.0)["healthy"] is False
    # zatrzymanie detektora: klatki ida, inferencja stoi
    h5 = DetectionHealth()
    h5.record_frame(1000.0, 0.1, 100.0); h5.record_inference_success(100.0)
    h5.record_frame(1003.0, 0.1, 103.0)
    assert h5.snapshot(103.0)["healthy"] is False
    # brak stempla zdjecia = zamknieta (fail-closed)
    h6 = DetectionHealth()
    h6.record_frame(None, None, 100.0); h6.record_inference_success(100.0)
    assert h6.snapshot(100.0)["healthy"] is False


def test_bramka_wymaga_wszystkich_czasow():
    now = time.monotonic()
    g = gates(now)
    assert feed(g, now) is True and g.check(now)[0] is True
    # kazdy czas osobno nieaktualny/brakujacy zamyka
    for over in (dict(capture_age_s=60.0), dict(capture_age_s=None),
                 dict(inference_age_s=60.0), dict(inference_age_s=None),
                 dict(last_frame_age_s=60.0), dict(consecutive_errors=10),
                 dict(consecutive_errors=None), dict(capture_age_s=-5.0)):
        g2 = gates(now)
        assert feed(g2, now, **over) is False, over
        assert g2.check(now)[0] is False, over
    # starzenie miedzy statusami zamyka
    g3 = gates(now); feed(g3, now)
    assert g3.detection_ok(now + 10) is False


def test_powrot_sprawnosci_nie_wznawia_jazdy():
    now = time.monotonic()
    g = gates(now); feed(g, now)
    m = Mission([(10, 10, 0)], gates=g, require_gates=True)
    assert m.start(operator=True, now=now) is True
    m.drain_actions()
    # kamera pada (obraz 60 s) w trakcie jazdy
    feed(g, now + 1, capture_age_s=60.0)
    g.update_tf(5, 5, now + 1, now + 1)
    g.update_scan(scan(), now + 1, stamp=now + 1)
    g.update_energy(0.8, now + 1, stamp=now + 1)
    assert m.tick_gates(now + 1) is False
    assert m.state is State.STOPPED
    # restart kamery / powrot sprawnosci nie wznawia sam
    feed(g, now + 2)
    assert m.state is State.STOPPED
    assert m.resume(operator=True, now=now + 2) is False


class FakePub:
    def publish(self, msg): pass


class FakeNode:
    def __init__(self):
        self.subs = {}
    def create_publisher(self, *a, **k): return FakePub()
    def create_subscription(self, _t, topic, cb, _q):
        self.subs[topic] = cb
    def create_timer(self, *a, **k): pass


def odom_msg(stamp, vx=0.0, wz=0.0):
    return NS(header=NS(frame_id="odom", stamp=stamp),
              pose=NS(pose=NS(position=NS(x=1.0, y=2.0),
                              orientation=NS(x=0, y=0, z=0, w=1.0))),
              twist=NS(twist=NS(linear=NS(x=vx), angular=NS(z=wz))))


def test_opozniona_odometria_nie_potwierdza_stop():
    # zegar adaptera = czas ROS (epoch), stamp 5 s w przeszlosci
    clock = [10000.0]
    node = FakeNode()
    ad = RosAdapter(node=node, clock=lambda: clock[0], wall_clock=lambda: clock[0])
    import json
    node.subs["/ugv/status"](NS(data=json.dumps(
        {"state": "ARMED", "telemetry_valid": True, "source": "rc"})))
    ad.stop()
    node.subs["/ugv/status"](NS(data=json.dumps(
        {"state": "ESTOP", "telemetry_valid": True, "source": "stop"})))
    # odometria wykonana 5 s temu, odebrana teraz, predkosci zero
    node.subs["/odom"](odom_msg(9995.0))
    assert ad.status()["stop_confirmed"] is False
    # Równoczesna próbka nie dowodzi postoju po STOP.
    node.subs["/odom"](odom_msg(10000.0))
    assert ad.status()["stop_confirmed"] is False
    clock[0] += 0.01
    # swieza odometria potwierdza
    node.subs["/odom"](odom_msg(clock[0]))
    assert ad.status()["stop_confirmed"] is True
    # brak stempla nie potwierdza
    clock[0] += 0.1
    ad2_node = FakeNode()
    ad2 = RosAdapter(node=ad2_node, clock=lambda: clock[0], wall_clock=lambda: clock[0])
    ad2_node.subs["/ugv/status"](NS(data=json.dumps(
        {"state": "ARMED", "telemetry_valid": True, "source": "rc"})))
    ad2.stop()
    ad2_node.subs["/ugv/status"](NS(data=json.dumps(
        {"state": "ESTOP", "telemetry_valid": True, "source": "stop"})))
    ad2_node.subs["/odom"](odom_msg(None))
    assert ad2.status()["stop_confirmed"] is False


if __name__ == "__main__":
    test_health_trzy_czasy_i_bledy(); print("health: OK")
    test_bramka_wymaga_wszystkich_czasow(); print("bramka: OK")
    test_powrot_sprawnosci_nie_wznawia_jazdy(); print("bez auto-resume: OK")
    test_opozniona_odometria_nie_potwierdza_stop(); print("odometria: OK")
    print("PASS")
