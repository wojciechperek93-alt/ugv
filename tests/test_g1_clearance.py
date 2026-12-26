"""Regression for Nav2 run 51982484053. No ROS or hardware."""
import ast
import math
from pathlib import Path
import runpy

import yaml


def test_clearance():
    tests = Path(__file__).resolve().parent
    params = yaml.safe_load((tests / 'nav2_e2e/nav2_params_e2e.yaml').read_text())
    convert = runpy.run_path(str(tests / 'test_bridge_logic.py'))['twist_to_cmd']
    for v, w in [(0.102006, -1/6), (0, -0.03), (0, 0.3), (-0.045, 0)]:
        assert convert(v, w, 5.5, 0.55) == (0, 0)
    monitor = params['collision_monitor']['ros__parameters']
    speed = params['controller_server']['ros__parameters']['FollowPath']
    turn = speed['rotate_to_heading_angular_vel']
    assert convert(0, turn, 5.5, 0.55)[1] > 0
    assert convert(0, turn * monitor['PolygonSlow']['slowdown_ratio'], 5.5, 0.55)[1] == 0
    gate = tests.parent / 'ros2_ws/src/ugv_missions/ugv_missions/safety_gates.py'
    stop = next(ast.literal_eval(n.value) for n in ast.parse(gate.read_text()).body
                if isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', '') == 'STOP_POLYGON')
    slow = ast.literal_eval(monitor['PolygonSlow']['points'])
    reach = max(math.hypot(*p) for p in [*stop, *slow])
    grid = params['global_costmap']['global_costmap']['ros__parameters']
    layers = grid['plugins']
    assert layers.index('obstacle_layer') < layers.index('clearance_layer') < layers.index('keepout_layer') < layers.index('inflation_layer')
    clearance = grid['clearance_layer']['inflation_radius']
    assert clearance >= reach + grid['resolution']
    geo = runpy.run_path(str(tests / 'nav2_e2e/scenarios.py'))
    # Soft cost extends beyond the corridor. Check physical STOP feasibility separately.
    stop_radius = max(math.hypot(*p) for p in stop) + grid["resolution"]
    for name in ('static_obstacle', 'recovery_blocked', 'recovery_reroute'):
        rect = geo['SCENARIOS'][name]['static_obstacles'][0]
        bounds = geo['PLANNING_CENTER_BOUNDS']
        assert bounds[1] < rect[1] - stop_radius < rect[3] + stop_radius < bounds[3]


if __name__ == '__main__':
    test_clearance()
