"""Launch testu Nav2 E2E na danych syntetycznych (bez pojazdu).

Składa: map_server (/map) + węzeł syntetyczny (TF/scan/odom) +
produkcyjny navigation.launch.py pakietu ugv_navigation w trybie
mode=none z potwierdzoną maską keepout wygenerowaną przez
generate_maps.py. Argumenty: maps_dir, params_file, synthetic_node.
"""
import os

from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, ExecuteProcess,
                            IncludeLaunchDescription, OpaqueFunction)
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare


def _launch(context, *args, **kwargs):
    maps_dir = LaunchConfiguration("maps_dir").perform(context)
    params = LaunchConfiguration("params_file").perform(context)
    synthetic = LaunchConfiguration("synthetic_node").perform(context)
    nav_share = FindPackageShare("ugv_navigation").perform(context)
    return [
        Node(package="nav2_map_server", executable="map_server",
             name="map_server", output="screen",
             parameters=[{"use_sim_time": False,
                          "yaml_filename": os.path.join(maps_dir,
                                                        "map.yaml"),
                          "topic_name": "/map", "frame_id": "map"}]),
        Node(package="nav2_lifecycle_manager",
             executable="lifecycle_manager",
             name="lifecycle_manager_map", output="screen",
             parameters=[{"use_sim_time": False, "autostart": True,
                          "node_names": ["map_server"]}]),
        ExecuteProcess(cmd=["python3", synthetic], output="screen"),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(
                nav_share, "launch", "navigation.launch.py")),
            launch_arguments={
                "use_sim_time": "false",
                "mode": "none",
                "params_file": params,
                "keepout_mask_file": os.path.join(
                    maps_dir, "keepout_mask.yaml"),
                "keepout_confirmed": "true",
                "autostart": "true",
            }.items()),
    ]


def generate_launch_description():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return LaunchDescription([
        DeclareLaunchArgument("maps_dir",
                              default_value="/tmp/nav2_e2e_maps"),
        DeclareLaunchArgument(
            "params_file",
            default_value=os.path.join(here, "nav2_params_e2e.yaml")),
        DeclareLaunchArgument(
            "synthetic_node",
            default_value=os.path.join(here, "synthetic_node.py")),
        OpaqueFunction(function=_launch),
    ])
