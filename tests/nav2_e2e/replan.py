"""Generate per-run SIL inputs from the installed Jazzy BT, preserving recoveries."""
import os
from pathlib import Path
import xml.etree.ElementTree as ET

import yaml


def prepare(params, share, output):
    source = Path(share) / 'behavior_trees/navigate_to_pose_w_replanning_and_recovery.xml'
    tree = ET.parse(source)
    rates = tree.findall('.//RateController')
    if (len(rates) != 1 or rates[0].find('.//ComputePathToPose') is None
            or float(rates[0].get('hz', '0')) != 1.0):
        raise ValueError('Unexpected Nav2 replanning tree')
    config = yaml.safe_load(Path(params).read_text())
    if os.environ.get("NAV2_E2E_V5") == "1":
        # Parametry geometryczne dokładnie z V5. Kontroler, mapa,
        # geofence, cele, timeouty i kryteria pozostają jak w SIL G1.
        path = Path(__file__).resolve().parents[2] / "ros2_ws/src/ugv_navigation/config/nav2_params.yaml"
        v5 = yaml.safe_load(path.read_text())
        for name in ("local_costmap", "global_costmap"):
            grid = config[name][name]["ros__parameters"]
            ref = v5[name][name]["ros__parameters"]
            grid["robot_radius"] = ref["robot_radius"]
            grid["inflation_layer"]["inflation_radius"] = ref["inflation_layer"]["inflation_radius"]
        for name in ("PolygonStop", "PolygonSlow"):
            config["collision_monitor"]["ros__parameters"][name]["points"] = (
                v5["collision_monitor"]["ros__parameters"][name]["points"])
    navigator = config['bt_navigator']['ros__parameters']
    if 'default_nav_to_pose_bt_xml' in navigator:
        raise ValueError('Refusing to replace custom behavior tree')
    rates[0].set('hz', '5.0')
    bt = Path(output).resolve() / 'replan.xml'
    tree.write(bt, encoding='utf-8')
    navigator['default_nav_to_pose_bt_xml'] = str(bt)
    dest = bt.with_name('replan.yaml')
    dest.write_text(yaml.safe_dump(config, sort_keys=False))
    return str(dest)
