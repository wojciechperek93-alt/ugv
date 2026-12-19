"""Testy logiki misji/detekcji/launchów M3 na hoście (bez ROS):
python3 tests/test_mission_logic.py"""
import importlib.util, pathlib, sys, types
ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "ros2_ws/src/ugv_missions"))
sys.path.insert(0, str(ROOT / "ros2_ws/src/ugv_perception"))
from ugv_missions.mission_logic import (Mission, NavResult, State,  # noqa: E402
                                        normalize_waypoint, yaw_to_quaternion)
from ugv_perception.detection_logic import (  # noqa: E402
    EventThrottler, MockDetector, YoloDetector, decode_image_buffer,
    detections_to_events, to_event)


def _actions(m, kind):
    return [a for a in m.drain_actions() if a["action"] == kind]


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


def test_nav2_goal_flow_and_completion():
    m = Mission([(1, 0, 0), (2, 0, 1.57)])
    assert m.start(operator=True)
    goals = _actions(m, "send_goal")
    assert len(goals) == 1 and goals[0]["index"] == 0
    m.nav_result(NavResult.SUCCEEDED, index=0)
    assert m.state is State.RUNNING and m.index == 1
    assert _actions(m, "send_goal")[0]["waypoint"] == (2.0, 0.0, 1.57)
    m.nav_result("succeeded", index=1)
    assert m.state is State.COMPLETED
    acts = m.drain_actions()
    assert any(a["action"] == "stop" for a in acts)
    assert any(a.get("kind") == "mission_done" for a in acts)


def test_obstacle_cancels_goal_and_stop_no_resume_until_cleared():
    m = Mission([(1, 0, 0), (2, 0, 0)]); m.start(operator=True)
    m.drain_actions()
    m.obstacle()
    acts = m.drain_actions()
    assert [a["action"] for a in acts if a["action"] in
            ("cancel_goal", "stop")] == ["cancel_goal", "stop"]
    assert m.state is State.PAUSED and m.blocked_reason == "obstacle"
    assert not m.resume(operator=True)          # przeszkoda nadal obecna
    m.obstacle_cleared()
    assert m.state is State.PAUSED              # brak samowznowienia
    assert m.resume(operator=True)
    assert _actions(m, "send_goal")[0]["index"] == 0  # ten sam waypoint
    # wynik anulowanego celu nie rusza misji
    m.nav_result(NavResult.CANCELED, index=99)
    assert m.state is State.RUNNING and m.index == 0


def test_link_loss_cancels_and_blocks_resume():
    m = Mission([(1, 0, 0)]); m.start(operator=True); m.drain_actions()
    m.link_lost()
    acts = m.drain_actions()
    assert any(a["action"] == "cancel_goal" for a in acts)
    assert any(a["action"] == "stop" for a in acts)
    assert not m.resume(operator=True)          # brak łączności
    m.link_restored()
    assert m.state is State.PAUSED              # brak samowznowienia
    assert m.resume(operator=True)


def test_nav2_abort_reject_fault_no_auto_retry():
    for result in (NavResult.ABORTED, NavResult.REJECTED, "unknown"):
        m = Mission([(1, 0, 0)]); m.start(operator=True); m.drain_actions()
        m.nav_result(result, index=0)
        assert m.state is State.FAULT, result
        acts = m.drain_actions()
        assert any(a["action"] == "stop" for a in acts)
        assert not any(a["action"] == "send_goal" for a in acts)
        assert not m.resume(operator=True)      # tylko restart operatora
        assert m.start(operator=True) and m.index == 0


def test_nav2_external_cancel_pauses():
    m = Mission([(1, 0, 0)]); m.start(operator=True); m.drain_actions()
    m.nav_result(NavResult.CANCELED, index=0)
    assert m.state is State.PAUSED and m.blocked_reason == "nav_canceled"
    assert m.resume(operator=True)


def test_pause_cancels_resume_resends_and_timeouts():
    m = Mission([(1, 0, 0)]); m.start(operator=True); m.drain_actions()
    assert m.pause()
    assert any(a["action"] == "cancel_goal" for a in m.drain_actions())
    assert m.resume(operator=True)
    assert len(_actions(m, "send_goal")) == 1
    m.goal_timed_out(); assert m.state is State.FAULT
    m2 = Mission([(1, 0, 0)]); m2.start(operator=True)
    m2.nav_unavailable(); assert m2.state is State.FAULT


def test_waypoint_normalization_and_quaternion():
    assert normalize_waypoint((1, 2)) == (1.0, 2.0, 0.0)
    for bad in [(1,), (1, 2, 3, 4), (float("nan"), 0), ("x", 0)]:
        try:
            normalize_waypoint(bad); assert False, bad
        except ValueError:
            pass
    assert yaw_to_quaternion(0.0) == (0.0, 0.0, 0.0, 1.0)
    x, y, z, w = yaw_to_quaternion(3.141592653589793)
    assert abs(z - 1.0) < 1e-9 and abs(w) < 1e-9


def test_detection_mapping():
    assert to_event("person", 0.9)["type"] == "osoba"
    assert to_event("car", 0.9)["type"] == "pojazd"
    assert to_event("dog", 0.9)["type"] == "zwierze"
    assert to_event("person", 0.3) is None
    assert to_event("chair", 0.99) is None
    ev = to_event("person", 0.9, bbox=[1, 2, 30, 40], source="yolo")
    assert ev["bbox"] == [1.0, 2.0, 30.0, 40.0] and ev["source"] == "yolo"
    assert to_event("person", float("nan")) is None


def test_mock_and_yolo_detectors():
    mock = MockDetector([("person", 0.9), ("chair", 0.99)])
    evs = detections_to_events(mock.detect(None), 0.5, source=mock.source)
    assert len(evs) == 1 and evs[0]["source"] == "mock"
    assert mock.detect({"detections": [("car", 0.8)]}) == [("car", 0.8)]

    class FakeModel:  # kształt wyników ultralytics (duck-typing)
        def predict(self, frame, verbose=False):
            boxes = types.SimpleNamespace(
                cls=[0, 2], conf=[0.91, 0.4],
                xyxy=[[0, 0, 10, 20], [5, 5, 9, 9]])
            return [types.SimpleNamespace(
                boxes=boxes, names={0: "person", 2: "car"})]
    yolo = YoloDetector(FakeModel())
    evs = detections_to_events(yolo.detect(object()), 0.5, source="yolo")
    assert len(evs) == 1 and evs[0]["type"] == "osoba"
    assert evs[0]["bbox"] == [0.0, 0.0, 10.0, 20.0]
    dicts = YoloDetector(lambda f: [{"label": "dog", "confidence": 0.7}])
    assert dicts.detect(None) == [("dog", 0.7, None)]


def test_event_throttler_and_image_decode():
    th = EventThrottler(2.0)
    assert th.allow("osoba", 100.0) and not th.allow("osoba", 101.0)
    assert th.allow("pojazd", 101.0) and th.allow("osoba", 102.0)
    try:
        import numpy as np  # noqa: F401
    except ImportError:
        return
    # rgb8 2x1 -> BGR; mono8 -> 3 kanały; step z paddingiem
    img = decode_image_buffer(bytes([255, 0, 0, 0, 0, 255]), 2, 1, "rgb8")
    assert img.shape == (1, 2, 3) and list(img[0, 0]) == [0, 0, 255]
    img = decode_image_buffer(bytes([7, 9]), 2, 1, "mono8")
    assert list(img[0, 1]) == [9, 9, 9]
    img = decode_image_buffer(bytes([1, 2, 3, 99, 99]), 1, 1, "bgr8", step=5)
    assert list(img[0, 0]) == [1, 2, 3]
    for args in [(b"\x00", 1, 1, "yuv422"), (b"\x00", 4, 4, "rgb8")]:
        try:
            decode_image_buffer(*args); assert False, args
        except ValueError:
            pass


def _load_launch_module(relpath):
    """Import launch file bez ROS: stuby launch/launch_ros."""
    class Dummy:
        def __init__(self, *a, **kw): pass
    for name in ("launch", "launch.actions", "launch.substitutions",
                 "launch.launch_description_sources", "launch_ros",
                 "launch_ros.actions", "launch_ros.substitutions",
                 "launch_ros.parameter_descriptions"):
        mod = types.ModuleType(name)
        mod.__getattr__ = lambda attr, _d=Dummy: _d
        sys.modules.setdefault(name, mod)
    spec = importlib.util.spec_from_file_location(
        "launch_under_test_" + pathlib.Path(relpath).stem, ROOT / relpath)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_sensors_plan():
    launch = _load_launch_module(
        "ros2_ws/src/ugv_bringup/launch/sensors.launch.py")
    plan = launch.plan_sensors({"sensors": {}}, env={})
    assert all(e["status"] == "disabled" and e["node"] is None
               for e in plan)
    cfg = {"sensors": {
        "lidar": {"enabled": True, "model": "STL-27L", "port": "/dev/ttyUSB9",
                  "baud": 921600, "topic": "/scan", "frame_id": "lidar_link"},
        "imu": {"enabled": True, "model": "MPU6050"},
        "camera": {"enabled": True, "model": "Tapo C530WS"},
        "gps": {"enabled": True, "model": "NEO-M8N", "port": "/dev/ttyACM1"},
        "thermal": {"enabled": True, "model": "AMG8833",
                    "driver": {"package": "amg8833_ros",
                               "executable": "amg8833_node",
                               "parameters": {"i2c_bus": 1}}},
    }}
    by = {e["sensor"]: e for e in launch.plan_sensors(cfg, env={})}
    lidar = by["lidar"]
    assert lidar["status"] == "enabled"
    assert lidar["node"]["package"] == "ldlidar_stl_ros2"
    assert lidar["node"]["parameters"]["port_name"] == "/dev/ttyUSB9"
    assert lidar["node"]["parameters"]["topic_name"] == "scan"
    assert by["imu"]["status"] == "unsupported" and by["imu"]["node"] is None
    assert by["camera"]["status"] == "missing_env"  # brak URL RTSP w env
    assert by["gps"]["node"]["package"] == "nmea_navsat_driver"
    assert by["gps"]["node"]["remappings"] == [("fix", "/gps/fix")]
    assert by["thermal"]["status"] == "enabled"     # jawny driver: z YAML
    env = {"UGV_CAMERA_RTSP_URL": "rtsp://cam.invalid/stream"}
    by = {e["sensor"]: e for e in launch.plan_sensors(
        cfg, env=env, overrides={"lidar": False}, use_sim_time=True)}
    assert by["lidar"]["status"] == "disabled"      # argument launchu
    assert by["camera"]["node"]["package"] == "gscam"
    assert "rtsp://cam.invalid/stream" in \
        by["camera"]["node"]["parameters"]["gscam_config"]
    assert by["camera"]["node"]["parameters"]["use_sim_time"] is True
    # domyślny sensors.yaml z repo: wszystko wyłączone
    try:
        import yaml
    except ImportError:
        return
    real = yaml.safe_load((ROOT / "ros2_ws/src/ugv_bringup/config"
                           "/sensors.yaml").read_text())
    assert all(e["status"] == "disabled"
               for e in launch.plan_sensors(real, env={}))


def test_navigation_plan():
    launch = _load_launch_module(
        "ros2_ws/src/ugv_navigation/launch/navigation.launch.py")
    sim = launch.plan_navigation("mapping", use_sim_time=True)
    assert sim["nav2"]["use_sim_time"] == "true"
    assert sim["slam"]["executable"] == "async_slam_toolbox_node"
    assert sim["slam"]["parameters"]["mode"] == "mapping"
    real = launch.plan_navigation("localization", use_sim_time=False,
                                  map_file="/home/ugv/mapy/teren")
    assert real["slam"]["executable"] == "localization_slam_toolbox_node"
    assert real["slam"]["parameters"]["map_file_name"] == "/home/ugv/mapy/teren"
    assert launch.plan_navigation("none")["slam"] is None
    for kwargs in ({"mode": "localization"}, {"mode": "bogus"}):
        try:
            launch.plan_navigation(**kwargs); assert False, kwargs
        except ValueError:
            pass


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print(name, "OK")
