"""Bringup UGV: opis (URDF/TF statyczne), most ESP32, EKF.

Właściciele TF: robot_state_publisher = base_footprint->base_link i
czujniki; EKF (publish_tf=true) = odom->base_footprint, jedyny;
ugv_bridge nie publikuje TF, tylko /odom.

Geometria i pozycje czujników są argumentami launch i trafiają zarówno
do xacro (description.launch.py), jak i — wheel_radius/track_width oraz
battery_profile — do parametrów mostu, żeby URDF i odometria nie
rozjechały się po kalibracji. Przykład:
  ros2 launch ugv_bringup ugv.launch.py battery_profile:=12S lidar_z:=0.42

SROS2 (CYBER-1): każdy węzeł dostaje własną enclave przez
ROS_SECURITY_ENCLAVE_OVERRIDE (additional_env dla Node w tym pliku,
scoped SetEnvironmentVariable dla include'ów; navigation.launch.py
ustawia /nav2 i /slam sama, sensors.launch.py /sensors per Node).
Polityki: config/security/sros2/policies/. Profil chroniony
(UGV_PROTECTED_PROFILE=1, tak startuje ugv.service) bez kompletu
ROS_SECURITY_ENABLE=true + STRATEGY=Enforce + istniejącego keystore
= launch odmawia startu (fail-closed, brak sterowania). Tę samą
bramkę wcześniej wykonuje ExecStartPre scripts/check_sros2_profile.sh.
"""
import os

from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, IncludeLaunchDescription,
                            GroupAction, SetEnvironmentVariable)
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare

# Musi odpowiadać XACRO_ARGS w ugv_description/launch/description.launch.py.
GEOMETRY_ARGS = {
    "wheel_radius": "0.0825", "track_width": "0.52", "wheelbase": "0.48",
    "lidar_x": "0.30", "lidar_y": "0.0", "lidar_z": "0.635",
    "imu_x": "0.0", "imu_y": "0.0", "imu_z": "0.10",
    "gps_x": "-0.25", "gps_y": "0.0", "gps_z": "0.35",
    "camera_x": "0.32", "camera_y": "0.0", "camera_z": "0.535",
    "radar_x": "0.33", "radar_y": "0.0", "radar_z": "0.135",
    "thermal_x": "0.32", "thermal_y": "0.10", "thermal_z": "0.30",
}

# Podsystem -> enclave SROS2 (polityka config/security/sros2/policies/
# <nazwa>.xml, artefakty w keystore/enclaves/<enclave>).
ENCLAVES = {
    "ugv_bridge": "/ugv_bridge",
    "missions": "/ugv_missions",
    "perception": "/ugv_perception",
    "nav2": "/nav2",
    "slam": "/slam",
    "ekf": "/ekf",
    "sensors": "/sensors",
    "description": "/description",
}


def enclave_env(subsystem):
    """additional_env Node z enclave podsystemu (SROS2 per-node)."""
    return {"ROS_SECURITY_ENCLAVE_OVERRIDE": ENCLAVES[subsystem]}


def check_sros2_env(env=None):
    """Fail-closed profilu chronionego; RuntimeError = brak startu.

    Zwraca True gdy profil chroniony aktywny i kompletny, False gdy
    dev/sym bez SROS2 (wtedy sterowanie zdalne niedozwolone — pilnuje
    tego profil usługi/panelu, nie ten launch). Czysta logika hosta.
    """
    env = os.environ if env is None else env
    protected = env.get("UGV_PROTECTED_PROFILE") == "1"
    enabled = env.get("ROS_SECURITY_ENABLE") == "true"
    if not protected and not enabled:
        return False
    if not enabled:
        raise RuntimeError(
            "UGV_PROTECTED_PROFILE=1, ale ROS_SECURITY_ENABLE != true "
            "— fail-closed, brak sterowania")
    if env.get("ROS_SECURITY_STRATEGY") != "Enforce":
        raise RuntimeError(
            "ROS_SECURITY_STRATEGY != Enforce — fail-closed, "
            "brak sterowania")
    keystore = env.get("ROS_SECURITY_KEYSTORE") or ""
    if not keystore or not os.path.isdir(keystore):
        raise RuntimeError(
            f"brak keystore SROS2 ({keystore or 'nieustawiony'}) "
            "— fail-closed, brak sterowania")
    return True


def _include(package, launch_file, subsystem, arguments=None, condition=None):
    """IncludeLaunchDescription z enclave podsystemu (scoped env)."""
    actions = [SetEnvironmentVariable(
        "ROS_SECURITY_ENCLAVE_OVERRIDE", ENCLAVES[subsystem])]
    actions.append(IncludeLaunchDescription(
        PythonLaunchDescriptionSource(PathJoinSubstitution(
            [FindPackageShare(package), "launch", launch_file])),
        launch_arguments=(arguments or {}).items()))
    return GroupAction(actions, condition=condition)


def generate_launch_description():
    check_sros2_env()
    bridge_cfg = PathJoinSubstitution([FindPackageShare("ugv_bridge"),
                                       "config", "bridge.yaml"])
    ekf_cfg = PathJoinSubstitution([FindPackageShare("ugv_bringup"),
                                    "config", "ekf.yaml"])
    desc = _include(
        "ugv_description", "description.launch.py", "description",
        arguments={name: LaunchConfiguration(name)
                   for name in GEOMETRY_ARGS})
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
         DeclareLaunchArgument("nav_mode", default_value="mapping"),
         DeclareLaunchArgument(
             "keepout_confirmed", default_value="false",
             description="true tylko po weryfikacji maski keepout "
                         "(polygon zgodny z geofence); false = brak AUTO")] +
        [desc,
         Node(package="ugv_bridge", executable="ugv_bridge",
              name="ugv_bridge",
              parameters=[bridge_cfg, {
                  "wheel_radius": ParameterValue(
                      LaunchConfiguration("wheel_radius"), value_type=float),
                  "track_width": ParameterValue(
                      LaunchConfiguration("track_width"), value_type=float),
                  "battery_profile": LaunchConfiguration("battery_profile"),
              }], output="screen",
              additional_env=enclave_env("ugv_bridge")),
         Node(package="robot_localization", executable="ekf_node",
              name="ekf_filter_node", parameters=[ekf_cfg],
              remappings=[("odometry/filtered", "/odom_filtered")],
              output="screen",
              additional_env=enclave_env("ekf")),
         # Opcjonalne podsystemy (domyślnie wyłączone do kalibracji).
         # sensors/navigation ustawiają enclave same (per Node/grupa);
         # missions/perception dostają ją tutaj przez scoped env.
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
             launch_arguments={
                 "use_sim_time": LaunchConfiguration("use_sim_time"),
                 "mode": LaunchConfiguration("nav_mode"),
                 "keepout_confirmed":
                     LaunchConfiguration("keepout_confirmed")}.items())],
             condition=IfCondition(
                 LaunchConfiguration("enable_navigation"))),
         _include("ugv_missions", "missions.launch.py", "missions",
                  arguments={"use_sim_time":
                             LaunchConfiguration("use_sim_time")},
                  condition=IfCondition(
                      LaunchConfiguration("enable_missions"))),
         _include("ugv_perception", "detection.launch.py", "perception",
                  arguments={"use_sim_time":
                             LaunchConfiguration("use_sim_time")},
                  condition=IfCondition(
                      LaunchConfiguration("enable_detection"))),
        ])
