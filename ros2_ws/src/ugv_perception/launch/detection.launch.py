"""Launch detekcji. Argumenty: use_sim_time, config, image_topic,
detector_mode (auto|onnx|rknn|yolo|mock|off), model_path,
source_mode (ros|rtsp|usb). camera_url tylko z configu SBC. Puste image_topic/
model_path = wartości z configu. Bez modelu węzeł raportuje
unavailable i nie udaje detekcji."""
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare


def _node(context, *args, **kwargs):
    params = [LaunchConfiguration("config").perform(context),
              {"use_sim_time": LaunchConfiguration(
                  "use_sim_time").perform(context).lower() == "true"}]
    overrides = {}
    for name in ("image_topic", "detector_mode", "model_path", "source_mode"):
        value = LaunchConfiguration(name).perform(context)
        if value:
            overrides[name] = value
    if overrides:
        params.append(overrides)
    return [Node(package="ugv_perception", executable="detection_node",
                 name="ugv_detection", parameters=params, output="screen")]


def generate_launch_description():
    default_cfg = PathJoinSubstitution(
        [FindPackageShare("ugv_perception"), "config", "detection.yaml"])
    return LaunchDescription([
        DeclareLaunchArgument("use_sim_time", default_value="false",
                              description="true = symulacja, false = real"),
        DeclareLaunchArgument("config", default_value=default_cfg),
        DeclareLaunchArgument("image_topic", default_value="",
                              description="nadpisuje config, np. /camera/image_raw"),
        DeclareLaunchArgument("detector_mode", default_value="",
                              description="auto|onnx|rknn|yolo|mock|off"),
        DeclareLaunchArgument("model_path", default_value="",
                              description="ścieżka wag YOLO na SBC"),
        DeclareLaunchArgument("source_mode", default_value="",
                              description="ros|rtsp|usb"),
        OpaqueFunction(function=_node),
    ])
