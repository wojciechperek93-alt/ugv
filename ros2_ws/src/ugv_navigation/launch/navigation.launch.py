"""Launch nawigacji M3: Nav2 + slam_toolbox, przełączanie sym/real.

Argumenty:
  use_sim_time  true = symulacja, false = real (domyślnie false)
  mode          mapping      — slam_toolbox mapuje (async_slam_toolbox_node)
                localization — slam_toolbox lokalizuje na zapisanej mapie
                               (localization_slam_toolbox_node, map_file)
                none         — tylko Nav2 (mapa z innego źródła, np. sim)
  map_file      ścieżka posegraph slam_toolbox (bez rozszerzenia
                .posegraph/.data), wymagana dla mode=localization
  params_file / slam_params_file / autostart — jak w nav2_bringup

Przykłady:
  symulacja:  use_sim_time:=true mode:=mapping
  real patrol: use_sim_time:=false mode:=localization map_file:=/home/ugv/mapy/teren
plan_navigation() jest czystą logiką testowaną na hoście bez ROS.
"""
from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, IncludeLaunchDescription,
                            LogInfo, OpaqueFunction)
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare

MODES = ("mapping", "localization", "none")
_SLAM_EXECUTABLE = {
    "mapping": "async_slam_toolbox_node",
    "localization": "localization_slam_toolbox_node",
}


def plan_navigation(mode="mapping", use_sim_time=False, map_file=""):
    """Czysty plan nawigacji; ValueError dla złego trybu/braku mapy."""
    mode = str(mode or "").strip().lower()
    if mode not in MODES:
        raise ValueError(f"mode musi być jednym z {MODES}, jest {mode!r}")
    if mode == "localization" and not str(map_file or "").strip():
        raise ValueError("mode=localization wymaga map_file "
                         "(posegraph slam_toolbox po zmapowaniu terenu)")
    slam = None
    if mode in _SLAM_EXECUTABLE:
        params = {"use_sim_time": bool(use_sim_time), "mode": mode}
        if mode == "localization":
            params["map_file_name"] = str(map_file)
        slam = {"package": "slam_toolbox",
                "executable": _SLAM_EXECUTABLE[mode],
                "name": "slam_toolbox", "parameters": params,
                # Panel subskrybuje /ugv/map (QoS transient_local);
                # producent slam_toolbox publikuje /map -> remap.
                "remappings": [("/map", "/ugv/map")]}
    return {
        "mode": mode,
        "use_sim_time": bool(use_sim_time),
        "nav2": {"use_sim_time": str(bool(use_sim_time)).lower()},
        "slam": slam,
    }


def _launch(context, *args, **kwargs):
    use_sim_time = LaunchConfiguration(
        "use_sim_time").perform(context).lower() == "true"
    plan = plan_navigation(
        mode=LaunchConfiguration("mode").perform(context),
        use_sim_time=use_sim_time,
        map_file=LaunchConfiguration("map_file").perform(context))
    actions = [LogInfo(msg=(
        f"Nawigacja: mode={plan['mode']} "
        f"use_sim_time={plan['use_sim_time']} "
        f"({'symulacja' if plan['use_sim_time'] else 'real'})"))]
    if plan["slam"] is not None:
        slam = plan["slam"]
        actions.append(Node(
            package=slam["package"], executable=slam["executable"],
            name=slam["name"],
            parameters=[LaunchConfiguration("slam_params_file")
                        .perform(context), slam["parameters"]],
            remappings=slam["remappings"],
            output="screen"))
    actions.append(IncludeLaunchDescription(
        PythonLaunchDescriptionSource(PathJoinSubstitution(
            [FindPackageShare("nav2_bringup"), "launch",
             "navigation_launch.py"])),
        launch_arguments={
            "params_file": LaunchConfiguration("params_file"),
            "use_sim_time": plan["nav2"]["use_sim_time"],
            "autostart": LaunchConfiguration("autostart"),
        }.items()))
    return actions


def generate_launch_description():
    share = FindPackageShare("ugv_navigation")
    return LaunchDescription([
        DeclareLaunchArgument("use_sim_time", default_value="false",
                              description="true = symulacja, false = real"),
        DeclareLaunchArgument(
            "mode", default_value="mapping",
            description="mapping|localization|none (slam_toolbox)"),
        DeclareLaunchArgument(
            "map_file", default_value="",
            description="posegraph slam_toolbox dla mode=localization"),
        DeclareLaunchArgument(
            "params_file",
            default_value=PathJoinSubstitution(
                [share, "config", "nav2_params.yaml"])),
        DeclareLaunchArgument(
            "slam_params_file",
            default_value=PathJoinSubstitution(
                [share, "config", "slam_toolbox.yaml"])),
        DeclareLaunchArgument("autostart", default_value="true"),
        OpaqueFunction(function=_launch),
    ])
