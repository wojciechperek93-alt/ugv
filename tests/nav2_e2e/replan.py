"""Generate per-run SIL inputs from the installed Jazzy BT, preserving recoveries."""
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
