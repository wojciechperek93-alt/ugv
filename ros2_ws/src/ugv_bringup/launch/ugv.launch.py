"""Bringup UGV: opis (URDF/TF statyczne), most ESP32, EKF.

Właściciele TF: robot_state_publisher = base_footprint->base_link i
czujniki; EKF (publish_tf=true) = odom->base_footprint, jedyny;
ugv_bridge nie publikuje TF, tylko /odom.

Geometria i pozycje czujników są argumentami launch i trafiają zarówno
do xacro (description.launch.py), jak i — wheel_radius/track_width oraz
battery_profile — do parametrów mostu, żeby URDF i odometria nie
rozjechały się po kalibracji. Przykład:
  ros2 launch ugv_bringup ugv.launch.py battery_profile:=12S lidar_z:=0.42
"""
from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, IncludeLaunchDescription,
                            GroupAction)
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare

# Musi odpowiadać XACRO_ARGS w ugv_description/launch/description.launch.py.
GEOMETRY_ARGS = {
    "wheel_radius": "0.0825", "track_width": "0.55", "wheelbase": "0.45",
    "lidar_x": "0.30", "lidar_y": "0.0", "lidar_z": "0.35",
    "imu_x": "0.0", "imu_y": "0.0", "imu_z": "0.10",
    "gps_x": "-0.25", "gps_y": "0.0", "gps_z": "0.35",
    "camera_x": "0.32", "camera_y": "0.0", "camera_z": "0.30",
    "radar_x": "0.33", "radar_y": "0.0", "radar_z": "0.15",
    "thermal_x": "0.32", "thermal_y": "0.10", "thermal_z": "0.30",
}


def generate_launch_description():
    bridge_cfg = PathJoinSubstitution([FindPackageShare("ugv_bridge"),
                                       "config", "bridge.yaml"])
    ekf_cfg = PathJoinSubstitution([FindPackageShare("ugv_bringup"),
                                    "config", "ekf.yaml"])
    desc = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(PathJoinSubstitution(
            [FindPackageShare("ugv_description"),
             "launch", "description.launch.py"])),
        launch_arguments={name: LaunchConfiguration(name)
                          for name in GEOMETRY_ARGS}.items())
    return LaunchDescription(
        [DeclareLaunchArgument(name, default_value=value)
         for name, value in GEOMETRY_ARGS.items()] +
        [DeclareLaunchArgument(
            "battery_profile", default_value="10S",
            description="Profil pakietu mostu: 10S, 12S albo unknown"),
         DeclareLaunchArgument("use_sim_time", default_value="false"),
         DeclareLaunchArgument("enable_sensors", default_value="false"),
         DeclareLaunchArgument("enable_navigation", default_value="false"),
         DeclareLaunchArgument("enable_missions", default_value="false"),
         DeclareLaunchArgument("enable_detection", default_value="false"),
         DeclareLaunchArgument("nav_mode", default_value="mapping")] +
        [desc,
         Node(package="ugv_bridge", executable="ugv_bridge",
              parameters=[bridge_cfg, {
                  "wheel_radius": ParameterValue(
                      LaunchConfiguration("wheel_radius"), value_type=float),
                  "track_width": ParameterValue(
                      LaunchConfiguration("track_width"), value_type=float),
                  "battery_profile": LaunchConfiguration("battery_profile"),
              }], output="screen"),
         Node(package="robot_localization", executable="ekf_node",
              name="ekf_filter_node", parameters=[ekf_cfg],
              remappings=[("odometry/filtered", "/odom_filtered")]),
         # Opcjonalne podsystemy (domyślnie wyłączone do kalibracji):
         GroupAction([IncludeLaunchDescription(
             PythonLaunchDescriptionSource(PathJoinSubstitution(
                 [FindPackageShare("ugv_bringup"), "launch",
                  "sensors.launch.py"])),
             launch_arguments={"use_sim_time":
                               LaunchConfiguration("use_sim_time")}.items())],
             condition=IfCondition(LaunchConfiguration("enable_sensors"))),
         GroupAction([IncludeLaunchDescription(
             PythonLaunchDescriptionSource(PathJoinSubstitution(
                 [FindPackageShare("ugv_navigation"), "launch",
                  "navigation.launch.py"])),
             launch_arguments={"use_sim_time":
                               LaunchConfiguration("use_sim_time"),
                               "mode": LaunchConfiguration("nav_mode")}.items())],
             condition=IfCondition(LaunchConfiguration("enable_navigation"))),
         GroupAction([IncludeLaunchDescription(
             PythonLaunchDescriptionSource(PathJoinSubstitution(
                 [FindPackageShare("ugv_missions"), "launch",
                  "missions.launch.py"])),
             launch_arguments={"use_sim_time":
                               LaunchConfiguration("use_sim_time")}.items())],
             condition=IfCondition(LaunchConfiguration("enable_missions"))),
         GroupAction([IncludeLaunchDescription(
             PythonLaunchDescriptionSource(PathJoinSubstitution(
                 [FindPackageShare("ugv_perception"), "launch",
                  "detection.launch.py"])),
             launch_arguments={"use_sim_time":
                               LaunchConfiguration("use_sim_time")}.items())],
             condition=IfCondition(LaunchConfiguration("enable_detection"))),
        ])
