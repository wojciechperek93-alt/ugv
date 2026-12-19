"""Launch misji patrolowej. Argumenty: use_sim_time (sym/real),
config (ścieżka mission.yaml). Start misji tylko komendą operatora
na /ugv/mission_cmd — launch sam nie rusza pojazdu."""
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare


def generate_launch_description():
    default_cfg = PathJoinSubstitution(
        [FindPackageShare("ugv_missions"), "config", "mission.yaml"])
    return LaunchDescription([
        DeclareLaunchArgument("use_sim_time", default_value="false",
                              description="true = symulacja, false = real"),
        DeclareLaunchArgument("config", default_value=default_cfg,
                              description="plik parametrów misji (YAML)"),
        Node(package="ugv_missions", executable="mission_node",
             name="ugv_mission",
             parameters=[LaunchConfiguration("config"),
                         {"use_sim_time": ParameterValue(
                             LaunchConfiguration("use_sim_time"),
                             value_type=bool)}],
             output="screen"),
    ])
