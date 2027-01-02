"""robot_state_publisher z URDF; geometria i pozycje czujników jako
argumenty launch przekazywane do xacro (te same wheel_radius/track_width
co ugv_bridge — jedno źródło prawdy ustawiane w ugv.launch.py)."""
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import Command, LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare

# Nazwa argumentu -> domyślna wartość (zgodna z ugv.urdf.xacro / bridge.yaml).
XACRO_ARGS = {
    "wheel_radius": "0.0825", "track_width": "0.52", "wheelbase": "0.48",
    "lidar_x": "0.30", "lidar_y": "0.0", "lidar_z": "0.635",
    "imu_x": "0.0", "imu_y": "0.0", "imu_z": "0.10",
    "gps_x": "-0.25", "gps_y": "0.0", "gps_z": "0.35",
    "camera_x": "0.32", "camera_y": "0.0", "camera_z": "0.535",
    "radar_x": "0.33", "radar_y": "0.0", "radar_z": "0.135",
    "thermal_x": "0.32", "thermal_y": "0.10", "thermal_z": "0.30",
}


def generate_launch_description():
    urdf = PathJoinSubstitution([FindPackageShare("ugv_description"),
                                 "urdf", "ugv.urdf.xacro"])
    command = ["xacro ", urdf]
    for name in XACRO_ARGS:
        command += [f" {name}:=", LaunchConfiguration(name)]
    return LaunchDescription(
        [DeclareLaunchArgument(name, default_value=value)
         for name, value in XACRO_ARGS.items()] +
        [Node(package="robot_state_publisher",
              executable="robot_state_publisher",
              parameters=[{"robot_description": ParameterValue(
                  Command(command), value_type=str)}])])
