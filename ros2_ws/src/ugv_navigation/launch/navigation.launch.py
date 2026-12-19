"""Launch nawigacji M3: Nav2 + slam_toolbox + keepout, przełączanie sym/real.

Argumenty:
  use_sim_time  true = symulacja, false = real (domyślnie false)
  mode          mapping      — slam_toolbox mapuje (async_slam_toolbox_node)
                localization — slam_toolbox lokalizuje na zapisanej mapie
                               (localization_slam_toolbox_node, map_file)
                none         — tylko Nav2 (mapa z innego źródła, np. sim)
  map_file      ścieżka posegraph slam_toolbox (bez rozszerzenia
                .posegraph/.data), wymagana dla mode=localization
  params_file / slam_params_file / autostart — jak w nav2_bringup
  keepout_mask_file  YAML maski keepout (domyślnie config/
                keepout_mask.yaml z pakietu; obraz maski generowany
                z polygonu granic posesji — tego samego, co
                geofence_polygon misji)
  keepout_confirmed  true TYLKO po weryfikacji operatora, że maska
                (polygon/origin/resolution) zgadza się z terenem
                i geofence. Domyślnie false.

Keepout (fail-closed AUTO): zawsze startują keepout_mask_server
(nav2_map_server/map_server, /keepout_mask) i
costmap_filter_info_server (/keepout_filter_info) pod własnym
lifecycle_manager_keepout, więc KeepoutFilter global_costmap ma
dane. Bez keepout_confirmed=true ORAZ istniejącego pliku maski
(yaml + obraz) Nav2 dostaje autostart=false: węzły lifecycle Nav2
nie aktywują się, NavigateToPose jest niedostępne, AUTO niemożliwe
(SLAM/manualny teleop działają). Potwierdzenie bez maski = błąd
launchu. SROS2: Nav2+keepout enclave /nav2, slam_toolbox /slam
(polityki config/security/sros2/policies/{nav2,slam}.xml).

Przykłady:
  symulacja:  use_sim_time:=true mode:=mapping keepout_confirmed:=true
  real patrol: use_sim_time:=false mode:=localization \
      map_file:=/var/lib/ugv/maps/teren keepout_confirmed:=true
plan_navigation() i parse_keepout_mask_yaml() są czystą logiką
testowaną na hoście bez ROS.
"""
import os
import re

from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, GroupAction,
                            IncludeLaunchDescription, LogInfo,
                            OpaqueFunction, SetEnvironmentVariable)
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare

MODES = ("mapping", "localization", "none")
_SLAM_EXECUTABLE = {
    "mapping": "async_slam_toolbox_node",
    "localization": "localization_slam_toolbox_node",
}
ENCLAVE_NAV2 = "/nav2"
ENCLAVE_SLAM = "/slam"
KEEPOUT_NODES = ("keepout_mask_server", "costmap_filter_info_server")


def parse_keepout_mask_yaml(text):
    """Minimalny parser keepout_mask.yaml (bez zależności od PyYAML).

    Zwraca {image, resolution, origin, polygon}: polygon to opcjonalna
    lista [x, y, x, y, ...] granic posesji, z której generowany jest
    obraz maski (jeśli wpisana w YAML); inaczej None.
    """
    def _scalar(key):
        match = re.search(rf"^{key}:\s*(.+?)\s*$", text, re.MULTILINE)
        return match.group(1).strip().strip("'\"") if match else None

    def _float_list(key):
        raw = _scalar(key)
        if raw is None:
            return None
        nums = re.findall(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", raw)
        return [float(n) for n in nums] or None

    resolution = _scalar("resolution")
    return {
        "image": _scalar("image"),
        "resolution": float(resolution) if resolution else None,
        "origin": _float_list("origin"),
        "polygon": _float_list("polygon"),
    }


def keepout_mask_exists(mask_file):
    """True tylko gdy YAML maski i wskazany w nim obraz istnieją."""
    if not mask_file or not os.path.isfile(mask_file):
        return False
    try:
        with open(mask_file, encoding="utf-8") as fh:
            meta = parse_keepout_mask_yaml(fh.read())
    except OSError:
        return False
    if not meta["image"]:
        return False
    image = meta["image"]
    if not os.path.isabs(image):
        image = os.path.join(os.path.dirname(os.path.abspath(mask_file)),
                             image)
    return os.path.isfile(image)


def plan_navigation(mode="mapping", use_sim_time=False, map_file="",
                    keepout_confirmed=False, keepout_mask_file="",
                    keepout_mask_present=None, autostart=True):
    """Czysty plan nawigacji; ValueError dla złego trybu/braku mapy.

    keepout_mask_present: None = nie sprawdzano dysku (plan czysty),
    True/False = wynik keepout_mask_exists() z launchu. AUTO
    (autostart Nav2) tylko przy keepout_confirmed i masce obecnej
    (albo niesprawdzonej w planie czystym — launch zawsze sprawdza).
    """
    mode = str(mode or "").strip().lower()
    if mode not in MODES:
        raise ValueError(f"mode musi być jednym z {MODES}, jest {mode!r}")
    if mode == "localization" and not str(map_file or "").strip():
        raise ValueError("mode=localization wymaga map_file "
                         "(posegraph slam_toolbox po zmapowaniu terenu)")
    keepout_confirmed = bool(keepout_confirmed)
    if keepout_confirmed and keepout_mask_present is False:
        raise ValueError(
            "keepout_confirmed=true, ale brak maski keepout "
            f"({keepout_mask_file or 'keepout_mask.yaml'} + obraz) "
            "— potwierdzenie bez maski odrzucone (fail-closed)")
    auto_allowed = keepout_confirmed and keepout_mask_present is not False
    slam = None
    if mode in _SLAM_EXECUTABLE:
        params = {"use_sim_time": bool(use_sim_time), "mode": mode}
        if mode == "localization":
            params["map_file_name"] = str(map_file)
        slam = {"package": "slam_toolbox",
                "executable": _SLAM_EXECUTABLE[mode],
                "name": "slam_toolbox", "parameters": params,
                "enclave": ENCLAVE_SLAM,
                # Standardowy /map: producent slam_toolbox, Nav2
                # static_layer i panel (QoS transient_local) zgodne.
                "remappings": []}
    return {
        "mode": mode,
        "use_sim_time": bool(use_sim_time),
        "nav2": {"use_sim_time": str(bool(use_sim_time)).lower(),
                 "enclave": ENCLAVE_NAV2,
                 # Brak potwierdzenia maski = brak AUTO: Nav2 bez
                 # autostartu, NavigateToPose niedostępne.
                 "autostart": str(bool(autostart) and auto_allowed).lower()},
        "slam": slam,
        "keepout": {
            "mask_file": str(keepout_mask_file or ""),
            "confirmed": keepout_confirmed,
            "mask_present": keepout_mask_present,
            "auto_allowed": auto_allowed,
            "mask_server": {
                "package": "nav2_map_server", "executable": "map_server",
                "name": "keepout_mask_server", "enclave": ENCLAVE_NAV2,
                "parameters": {
                    "use_sim_time": bool(use_sim_time),
                    "yaml_filename": str(keepout_mask_file or ""),
                    "topic_name": "/keepout_mask",
                    "frame_id": "map",
                }},
            "filter_info_server": {
                "package": "nav2_map_server",
                "executable": "costmap_filter_info_server",
                "name": "costmap_filter_info_server",
                "enclave": ENCLAVE_NAV2,
                "parameters": {"use_sim_time": bool(use_sim_time)}},
            "lifecycle_manager": {
                "package": "nav2_lifecycle_manager",
                "executable": "lifecycle_manager",
                "name": "lifecycle_manager_keepout",
                "enclave": ENCLAVE_NAV2,
                "parameters": {
                    "use_sim_time": bool(use_sim_time),
                    "autostart": True,
                    "node_names": list(KEEPOUT_NODES),
                }},
        },
    }


def _launch(context, *args, **kwargs):
    use_sim_time = LaunchConfiguration(
        "use_sim_time").perform(context).lower() == "true"
    mask_file = LaunchConfiguration("keepout_mask_file").perform(context)
    mask_present = keepout_mask_exists(mask_file)
    plan = plan_navigation(
        mode=LaunchConfiguration("mode").perform(context),
        use_sim_time=use_sim_time,
        map_file=LaunchConfiguration("map_file").perform(context),
        keepout_confirmed=LaunchConfiguration(
            "keepout_confirmed").perform(context).lower() == "true",
        keepout_mask_file=mask_file,
        keepout_mask_present=mask_present,
        autostart=LaunchConfiguration(
            "autostart").perform(context).lower() == "true")
    keepout = plan["keepout"]
    actions = [LogInfo(msg=(
        f"Nawigacja: mode={plan['mode']} "
        f"use_sim_time={plan['use_sim_time']} "
        f"({'symulacja' if plan['use_sim_time'] else 'real'})"))]
    if keepout["auto_allowed"]:
        actions.append(LogInfo(msg=(
            f"Keepout: maska {mask_file} potwierdzona — AUTO dozwolone")))
    else:
        actions.append(LogInfo(msg=(
            "Keepout: BRAK potwierdzenia maski "
            f"(keepout_confirmed={keepout['confirmed']}, "
            f"maska obecna={mask_present}, plik={mask_file}) — "
            "Nav2 autostart=false, AUTO niedostępne (fail-closed)")))
    if plan["slam"] is not None:
        slam = plan["slam"]
        actions.append(Node(
            package=slam["package"], executable=slam["executable"],
            name=slam["name"],
            parameters=[LaunchConfiguration("slam_params_file")
                        .perform(context), slam["parameters"]],
            remappings=slam["remappings"],
            output="screen",
            additional_env={
                "ROS_SECURITY_ENCLAVE_OVERRIDE": slam["enclave"]}))
    # Keepout mask/info: zawsze (costmap filter ma mieć dane także
    # przy mapowaniu); parametry filter_info z nav2_params.yaml
    # (sekcja costmap_filter_info_server: /keepout_filter_info,
    # /keepout_mask) — jedno źródło z KeepoutFilter global_costmap.
    for key in ("mask_server", "filter_info_server",
                "lifecycle_manager"):
        node = keepout[key]
        params = [node["parameters"]]
        if key == "filter_info_server":
            params = [LaunchConfiguration("params_file").perform(context),
                      node["parameters"]]
        actions.append(Node(
            package=node["package"], executable=node["executable"],
            name=node["name"], parameters=params, output="screen",
            additional_env={
                "ROS_SECURITY_ENCLAVE_OVERRIDE": node["enclave"]}))
    actions.append(GroupAction([
        SetEnvironmentVariable("ROS_SECURITY_ENCLAVE_OVERRIDE",
                               ENCLAVE_NAV2),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(PathJoinSubstitution(
                [FindPackageShare("nav2_bringup"), "launch",
                 "navigation_launch.py"])),
            launch_arguments={
                "params_file": LaunchConfiguration("params_file"),
                "use_sim_time": plan["nav2"]["use_sim_time"],
                "autostart": plan["nav2"]["autostart"],
            }.items()),
    ]))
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
        DeclareLaunchArgument(
            "keepout_mask_file",
            default_value=PathJoinSubstitution(
                [share, "config", "keepout_mask.yaml"]),
            description="YAML maski keepout (obraz z polygonu posesji)"),
        DeclareLaunchArgument(
            "keepout_confirmed", default_value="false",
            description="true tylko po weryfikacji maski/polygonu; "
                        "false = brak AUTO (Nav2 bez autostartu)"),
        OpaqueFunction(function=_launch),
    ])
