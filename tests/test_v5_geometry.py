"""Profil roboczy v5 i osobna próba obrysu w SIL. Bez ROS i napędu."""
import ast
import math
import os
from pathlib import Path
import runpy
import tempfile
from unittest.mock import patch
import xml.etree.ElementTree as ET

import yaml

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "ros2_ws/src"
SIL = ROOT / "tests/nav2_e2e"


def assignment(path, name):
    return next(ast.literal_eval(n.value) for n in ast.parse(path.read_text()).body
                if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == name)


def test_geometry():
    description = SRC / "ugv_description"
    model = ET.parse(description / "urdf/ugv.urdf.xacro")
    args = {e.attrib["name"]: e.attrib["default"]
            for e in model.findall("{http://www.ros.org/wiki/xacro}arg")}
    assert args == assignment(description / "launch/description.launch.py", "XACRO_ARGS")
    assert args == assignment(SRC / "ugv_bringup/launch/ugv.launch.py", "GEOMETRY_ARGS")
    dims = list(map(float, model.find(".//collision/geometry/box").get("size").split()))
    assert dims[:2] == [0.685, 0.580]
    assert float(args["wheelbase"]) == 0.48
    assert float(args["track_width"]) == 0.52
    wheel_width = float(model.find(".//collision/geometry/cylinder").get("length"))
    assert wheel_width + float(args["track_width"]) <= dims[1] + 1e-9
    for sensor, ground in (("lidar", .80), ("camera", .70), ("radar", .30)):
        assert math.isclose(float(args[sensor + "_z"]) + 2 * float(args["wheel_radius"]), ground)
    for path in (SRC / "ugv_bridge/config/bridge.yaml", ROOT / "config/kalibracja_kol.yaml"):
        assert yaml.safe_load(path.read_text())["ugv_bridge"]["ros__parameters"]["track_width"] == .52
    assert yaml.safe_load((ROOT / "config/ugv.yaml").read_text())["vehicle"]["track_width_m"] == .52
    config = yaml.safe_load((SRC / "ugv_navigation/config/nav2_params.yaml").read_text())
    mission = yaml.safe_load((SRC / "ugv_missions/config/mission.yaml").read_text())
    radius = mission["ugv_mission"]["ros__parameters"]["vehicle_radius_m"]
    gate_file = SRC / "ugv_missions/ugv_missions/safety_gates.py"
    assert radius == .50 == runpy.run_path(str(gate_file))["Geofence"]().vehicle_radius_m
    stop = assignment(gate_file, "STOP_POLYGON")
    monitor = config["collision_monitor"]["ros__parameters"]
    polygon = ast.literal_eval(monitor["PolygonStop"]["points"])
    assert [tuple(p) for p in polygon] == list(stop)
    assert min(abs(v) for p in stop for v in p) >= radius
    for name in ("local_costmap", "global_costmap"):
        grid = config[name][name]["ros__parameters"]
        assert grid["robot_radius"] == radius
        assert radius >= math.hypot(*dims[:2]) / 2 + grid["resolution"]
        assert grid["inflation_layer"]["inflation_radius"] >= (
            max(math.hypot(*p) for p in stop) + grid["resolution"])
    with patch.dict(os.environ, NAV2_E2E_V5="1"), tempfile.TemporaryDirectory() as tmp:
        geo = runpy.run_path(str(SIL / "scenarios.py"))
        assert geo["VEHICLE_RADIUS_M"] == radius and geo["TRACK_M"] == .52
        assert geo["STOP_POLYGON"] == stop
        folder = Path(tmp) / "behavior_trees"
        folder.mkdir()
        (folder / "navigate_to_pose_w_replanning_and_recovery.xml").write_text(
            '<root><RateController hz="1.0"><ComputePathToPose/></RateController></root>')
        prepare = runpy.run_path(str(SIL / "replan.py"))["prepare"]
        params = yaml.safe_load(Path(prepare(SIL / "nav2_params_e2e.yaml", tmp, tmp)).read_text())
        for name in ("local_costmap", "global_costmap"):
            grid = params[name][name]["ros__parameters"]
            assert grid["robot_radius"] == radius
            assert grid["inflation_layer"]["inflation_radius"] == geo["PLANNING_INFLATION_M"]
        for name, kind in (("PolygonStop", "STOP_POLYGON"), ("PolygonSlow", "SLOW_POLYGON")):
            zone = params["collision_monitor"]["ros__parameters"][name]
            assert zone["points"] == monitor[name]["points"]
            assert [tuple(p) for p in ast.literal_eval(zone["points"])] == list(geo[kind])


if __name__ == "__main__":
    test_geometry()
    print("v5 geometry OK")
