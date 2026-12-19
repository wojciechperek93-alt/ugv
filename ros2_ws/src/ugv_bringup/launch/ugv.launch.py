from launch import LaunchDescription
from launch.actions import IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare

def generate_launch_description():
    bridge_cfg = PathJoinSubstitution([FindPackageShare("ugv_bridge"),
                                       "config", "bridge.yaml"])
    desc = IncludeLaunchDescription(PythonLaunchDescriptionSource(
        PathJoinSubstitution([FindPackageShare("ugv_description"),
                              "launch", "description.launch.py"])))
    ekf_cfg = PathJoinSubstitution([FindPackageShare("ugv_bringup"),
                                    "config", "ekf.yaml"])
    return LaunchDescription([
        desc,
        Node(package="ugv_bridge", executable="ugv_bridge",
             parameters=[bridge_cfg], output="screen"),
        Node(package="robot_localization", executable="ekf_node",
             name="ekf_filter_node", parameters=[ekf_cfg],
             remappings=[("odometry/filtered", "/odom_filtered")]),
    ])
