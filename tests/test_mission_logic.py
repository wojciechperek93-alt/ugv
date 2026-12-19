"""Testy logiki misji i detekcji na hoście: python3 tests/test_mission_logic.py"""
import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent /
                       "ros2_ws/src/ugv_missions"))
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent /
                       "ros2_ws/src/ugv_perception"))
from ugv_missions.mission_logic import Mission, State
from ugv_perception.detection_logic import to_event

def test_start_requires_operator():
    m = Mission([(1, 0, 0)])
    assert not m.start() and m.state is State.IDLE
    assert m.start(operator=True) and m.state is State.RUNNING

def test_link_loss_no_auto_resume():
    m = Mission([(1, 0, 0), (2, 0, 0)]); m.start(operator=True)
    m.link_lost(); assert m.state is State.PAUSED
    m.link_restored(); assert m.state is State.PAUSED
    assert not m.resume() and m.resume(operator=True)

def test_obstacle_pause_no_auto_resume():
    m = Mission([(1, 0, 0)]); m.start(operator=True)
    m.obstacle(); assert m.state is State.PAUSED
    m.obstacle_cleared(); assert m.state is State.PAUSED

def test_waypoints_complete_and_fault():
    m = Mission([(1, 0, 0), (2, 0, 0)]); m.start(operator=True)
    m.waypoint_reached(); assert m.state is State.RUNNING and m.index == 1
    m.waypoint_reached(); assert m.state is State.COMPLETED
    m2 = Mission([(1, 0, 0)]); m2.start(operator=True)
    m2.fault("test"); assert m2.state is State.FAULT
    assert not m2.resume(operator=True)

def test_detection_mapping():
    assert to_event("person", 0.9)["type"] == "osoba"
    assert to_event("car", 0.9)["type"] == "pojazd"
    assert to_event("dog", 0.9)["type"] == "zwierze"
    assert to_event("person", 0.3) is None
    assert to_event("chair", 0.99) is None

if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print(name, "OK")
