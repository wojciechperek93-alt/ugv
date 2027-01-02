"""Launch testu Nav2 E2E na danych syntetycznych (bez pojazdu).

Sklada: map_server (/map) + wezel syntetyczny (TF/scan/odom) +
produkcyjny navigation.launch.py pakietu ugv_navigation w trybie
mode=none z potwierdzona maska keepout wygenerowana przez
generate_maps.py.

Scenariusz rozszerzony (scenario_id != straight) doklada prawdziwy
tor misji: ugv_missions (bramki geofence/skan/energia, require_gates)
oraz ugv_bridge polaczony przez PTY z MockEsp32 w wezle syntetycznym
(bramka AUTO mostu, zatrzask STOP, armed/RC/AUTO, PATROL_LIMIT).
Bez scenariusza zachowanie historycznego testu prostego jest bez zmian.
"""
import json
import os
import sys

from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, ExecuteProcess,
                            IncludeLaunchDescription, OpaqueFunction)
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from scenarios import (GEOFENCE, GEOFENCE_MARGIN_M, SCENARIOS,
                       TRACK_M, VEHICLE_RADIUS_M)  # noqa: E402


def _launch(context, *args, **kwargs):
    maps_dir = LaunchConfiguration("maps_dir").perform(context)
    params = LaunchConfiguration("params_file").perform(context)
    synthetic = LaunchConfiguration("synthetic_node").perform(context)
    scenario_id = LaunchConfiguration("scenario_id").perform(context)
    pty_link = LaunchConfiguration("pty_link").perform(context)
    nav_share = FindPackageShare("ugv_navigation").perform(context)
    extended = scenario_id != "straight"
    if extended and scenario_id not in SCENARIOS:
        raise ValueError(f"nieznany scenario_id={scenario_id!r}")
    if extended:
        from replan import prepare
        params = prepare(params, FindPackageShare("nav2_bt_navigator").perform(context), maps_dir)
    scenario = SCENARIOS.get(scenario_id)
    start = scenario["start"] if scenario else (0.0, 0.0, 0.0)
    static_obstacles = scenario["static_obstacles"] if scenario else []
    sudden = scenario["sudden_obstacle"] if scenario else None
    trigger = scenario["sudden_trigger_x"] if scenario else None
    dynamic_obstacles = scenario["dynamic_obstacles"] if scenario else []

    # JSON w CLI musi byc cytowany jako string YAML (pojedyncze
    # cudzyslowy), inaczej rclpy interpretuje []/[...] jako typ YAML
    # (DOUBLE_ARRAY / niezainicjalizowany), a nie STRING.
    def json_param(name, value):
        return f"{name}:='{json.dumps(value)}'"

    synthetic_cmd = [
        "python3", synthetic, "--ros-args",
        "-p", f"start_x:={start[0]}",
        "-p", f"start_y:={start[1]}",
        "-p", f"start_yaw:={start[2]}",
        "-p", json_param("static_obstacles_json", static_obstacles),
        "-p", json_param("sudden_obstacle_json",
                         sudden if sudden else []),
        "-p", f"sudden_trigger_x:={trigger if trigger is not None else 1.0e9}",
        "-p", json_param("dynamic_obstacles_json", dynamic_obstacles),
        "-p", f"drive_mode:={'esp32_pty' if extended else 'direct'}",
        "-p", f"pty_link:={pty_link}",
        "-p", f"publish_status:={'false' if extended else 'true'}",
    ]
    actions = [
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
        ExecuteProcess(cmd=synthetic_cmd, output="screen"),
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
    if extended:
        xmin, ymin, xmax, ymax = GEOFENCE
        actions.append(Node(
            package="ugv_missions", executable="mission_node",
            name="ugv_mission", output="screen",
            parameters=[{
                "use_sim_time": False,
                "waypoints": [0.0, 0.0, 0.0],
                "nav_action_name": "/navigate_to_pose",
                "frame_id": "map",
                "stop_topic": "/cmd_vel",
                "nav_server_wait_s": 60.0,
                "goal_timeout_s": 120.0,
                "progress_window_s": 60.0,
                # Bramki niewylaczalne w REAL; tu jawnie wlaczane.
                "require_gates": True,
                # G1.5: heartbeat operatora (Codex 10) i pokrycie
                # detekcji (Codex 04) jawnie wymagane; syntetyczne
                # zrodla publikuje synthetic_node, zanik/powrot
                # steruje runner (/synthetic/telemetry_cmd).
                "require_operator_link": True,
                "require_detection_coverage": True,
                "scan_frame_id": "base_link",
                "geofence_polygon": [xmin, ymin, xmax, ymin,
                                     xmax, ymax, xmin, ymax],
                "geofence_margin_m": GEOFENCE_MARGIN_M,
                "vehicle_radius_m": VEHICLE_RADIUS_M,
                "energy_reserve_pct": 30.0,
                "scan_topic": "/scan",
            }]))
        # Most startuje dopiero po gotowosci PTY (symlink utworzony
        # przez wezel syntetyczny), nie po samym opoznieniu; brak PTY
        # w limicie to jawny blad setup, nie FileNotFoundError mostu.
        # PYTHONPATH: testowy transport tty (brak pyserial w workflow)
        # przed sciezkami workspace; logika mostu jest produkcyjna.
        pythonpath = os.path.join(HERE, "testdeps")
        if os.environ.get("PYTHONPATH"):
            pythonpath += os.pathsep + os.environ["PYTHONPATH"]
        bridge_cmd = (
            "for i in $(seq 1 300); do "
            f"[ -e {pty_link} ] && break; sleep 0.1; done; "
            f"if [ ! -e {pty_link} ]; then "
            "echo 'BLAD SETUP: PTY mocka ESP32 nie powstalo w 30 s "
            "(wezel syntetyczny nie wystartowal?)' >&2; exit 1; fi; "
            "exec ros2 run ugv_bridge ugv_bridge --ros-args "
            "-p use_sim_time:=false "
            f"-p port:='{pty_link}' "
            "-p baud:=115200 -p wheel_radius:=0.0825 "
            f"-p track_width:={TRACK_M} -p max_speed:=5.5 "
            "-p nav_spin_rise_rad_s2:=1.0 "
            "-p cmd_timeout:=0.4 -p teleop_timeout:=0.5 "
            # G1.5: timeout heartbeat 3 s zamiast produkcyjnych 10 s,
            # zeby zanik byl ograniczony czasowo w scenariuszu;
            # zaostrzenie bramki, nie oslabienie (heartbeat co 0,5 s).
            "-p operator_heartbeat_timeout_s:=3.0 "
            "-p battery_profile:='10S'")
        actions.append(ExecuteProcess(
            cmd=["bash", "-c", bridge_cmd], output="screen",
            additional_env={"PYTHONPATH": pythonpath}))
    return actions


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("maps_dir",
                              default_value="/tmp/nav2_e2e_maps"),
        DeclareLaunchArgument(
            "params_file",
            default_value=os.path.join(HERE, "nav2_params_e2e.yaml")),
        DeclareLaunchArgument(
            "synthetic_node",
            default_value=os.path.join(HERE, "synthetic_node.py")),
        DeclareLaunchArgument(
            "scenario_id", default_value="straight",
            description="straight albo scenariusz z scenarios.py"),
        DeclareLaunchArgument(
            "pty_link", default_value="/tmp/nav2_e2e_esp32",
            description="symlink PTY mocka ESP32 (scenariusze rozszerzone)"),
        OpaqueFunction(function=_launch),
    ])
