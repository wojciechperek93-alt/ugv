from launch import LaunchDescription
from launch.substitutions import PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare

def generate_launch_description():
    cfg = PathJoinSubstitution([FindPackageShare("ugv_missions"),
                                "config", "mission.yaml"])
    return LaunchDescription([Node(package="ugv_missions",
                                   executable="mission_node",
                                   parameters=[cfg], output="screen")])
