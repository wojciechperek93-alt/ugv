"""Verify the SIL changes only replan cadence and keeps collision/recovery logic."""
import sys
import tempfile
from pathlib import Path
import xml.etree.ElementTree as ET

import yaml

HERE = Path(__file__).resolve().parent / 'nav2_e2e'
sys.path.insert(0, str(HERE))
from replan import prepare


def test_replan():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / 'behavior_trees'
        folder.mkdir()
        source = folder / 'navigate_to_pose_w_replanning_and_recovery.xml'
        xml = '<root><RateController hz="1.0"><ComputePathToPose/></RateController><FollowPath/><BackUp/></root>'
        source.write_text(xml)
        params = HERE / 'nav2_params_e2e.yaml'
        output = yaml.safe_load(Path(prepare(params, tmp, tmp)).read_text())
        bt = output['bt_navigator']['ros__parameters'].pop('default_nav_to_pose_bt_xml')
        assert output == yaml.safe_load(params.read_text())
        assert output['global_costmap']['global_costmap']['ros__parameters']['update_frequency'] == 10.0
        assert ET.canonicalize(from_file=bt) == ET.canonicalize(xml.replace('1.0', '5.0'))
        assert source.read_text() == xml
        source.write_text(xml.replace('ComputePathToPose', 'Other'))
        try:
            prepare(params, tmp, tmp)
        except ValueError:
            return
        raise AssertionError('unexpected behavior tree accepted')


if __name__ == '__main__':
    test_replan()
