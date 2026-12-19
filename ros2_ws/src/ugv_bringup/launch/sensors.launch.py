"""Launch czujników M3: warunkowe Node sterowników z sensors.yaml.

Dla wspieranych modeli (rejestr SUPPORTED poniżej) tworzy prawdziwy
Node z parametrami z YAML; czujnik wyłączony / nieznany model / brak
wymaganego env = brak Node i jasny status w logu launchu (nie udajemy
sterownika). Dowolny sterownik można też wskazać jawnie w YAML:
driver: {package, executable, parameters, remappings}.

Argumenty: use_sim_time, sensors_config, <czujnik>_enabled (true/false,
puste = wartość z YAML), np. lidar_enabled:=true.
plan_sensors() jest czystą logiką testowaną na hoście bez ROS.
"""
import os
import re

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, LogInfo, OpaqueFunction
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare

SENSOR_NAMES = ("lidar", "imu", "gps", "camera", "mmwave", "thermal")


def _ldlidar(product, default_baud):
    def build(cfg, env):
        return {
            "package": "ldlidar_stl_ros2",
            "executable": "ldlidar_stl_ros2_node",
            "name": "lidar_driver",
            "parameters": {
                # product_name zweryfikować z README sterownika na SBC
                "product_name": product,
                "topic_name": str(cfg.get("topic", "/scan")).lstrip("/"),
                "frame_id": cfg.get("frame_id", "lidar_link"),
                "port_name": cfg.get("port", "/dev/ttyUSB0"),
                "port_baudrate": int(cfg.get("baud", default_baud)),
                "laser_scan_dir": True,
                "enable_angle_crop_func": False,
            },
            "remappings": [],
        }
    return build


def _rplidar(cfg, env):
    return {
        "package": "rplidar_ros", "executable": "rplidar_node",
        "name": "lidar_driver",
        "parameters": {
            "serial_port": cfg.get("port", "/dev/ttyUSB0"),
            "serial_baudrate": int(cfg.get("baud", 115200)),
            "frame_id": cfg.get("frame_id", "lidar_link"),
            "inverted": False, "angle_compensate": True,
        },
        "remappings": [("scan", cfg.get("topic", "/scan"))],
    }


def _gps_nmea(cfg, env):
    return {
        "package": "nmea_navsat_driver", "executable": "nmea_serial_driver",
        "name": "gps_driver",
        "parameters": {
            "port": cfg.get("port", "/dev/ttyACM0"),
            "baud": int(cfg.get("baud", 9600)),
            "frame_id": cfg.get("frame_id", "gps_link"),
        },
        "remappings": [("fix", cfg.get("topic", "/gps/fix"))],
    }


def _gps_ublox(cfg, env):
    return {
        "package": "ublox_gps", "executable": "ublox_gps_node",
        "name": "gps_driver",
        "parameters": {
            "device": cfg.get("port", "/dev/ttyACM0"),
            "frame_id": cfg.get("frame_id", "gps_link"),
        },
        "remappings": [("fix", cfg.get("topic", "/gps/fix"))],
    }


def _camera_rtsp(cfg, env):
    # URL z hasłem wyłącznie z env; plan_sensors sprawdza obecność.
    url = env.get("UGV_CAMERA_RTSP_URL", "")
    return {
        "package": "gscam", "executable": "gscam_node",
        "name": "camera_driver",
        "parameters": {
            "gscam_config": (
                f"rtspsrc location={url} latency=100 ! decodebin "
                "! videoconvert"),
            "camera_name": "ugv_camera",
            "frame_id": cfg.get("frame_id", "camera_link"),
            "sync_sink": False,
        },
        "remappings": [("ugv_camera/image_raw",
                        cfg.get("topic", "/camera/image_raw"))],
    }


def _camera_usb(cfg, env):
    return {
        "package": "v4l2_camera", "executable": "v4l2_camera_node",
        "name": "camera_driver",
        "parameters": {
            "video_device": cfg.get("device", "/dev/video0"),
            "camera_frame_id": cfg.get("frame_id", "camera_link"),
            "output_encoding": "rgb8",
        },
        "remappings": [("image_raw", cfg.get("topic", "/camera/image_raw"))],
    }


# sensor -> znormalizowany model -> (builder, wymagane env albo None)
SUPPORTED = {
    "lidar": {
        "STL27L": (_ldlidar("LDLiDAR_STL27L", 921600), None),
        "LD19": (_ldlidar("LDLiDAR_LD19", 230400), None),
        "RPLIDAR": (_rplidar, None),
    },
    "imu": {},       # MPU6050: sterownik do wyboru (driver: w YAML)
    "gps": {
        "NEOM8N": (_gps_nmea, None),
        "UBLOX": (_gps_ublox, None),
    },
    "camera": {
        "TAPOC530WS": (_camera_rtsp, "UGV_CAMERA_RTSP_URL"),
        "RTSP": (_camera_rtsp, "UGV_CAMERA_RTSP_URL"),
        "USB": (_camera_usb, None),
    },
    "mmwave": {},    # model TBD: driver: w YAML po potwierdzeniu
    "thermal": {},   # AMG8833: driver: w YAML po wyborze sterownika
}


def _normalize_model(model):
    return re.sub(r"[^A-Z0-9]", "", str(model or "").upper())


def plan_sensors(config, env=None, overrides=None, use_sim_time=False):
    """Czysty plan: lista {sensor, model, status, reason, node|None}.

    status: enabled | disabled | unsupported | missing_env | invalid.
    Node powstaje tylko dla status=enabled.
    """
    env = os.environ if env is None else env
    overrides = overrides or {}
    sensors = (config or {}).get("sensors") or {}
    plan = []
    for name in SENSOR_NAMES:
        cfg = sensors.get(name) or {}
        model = str(cfg.get("model") or "")
        enabled = overrides.get(name, bool(cfg.get("enabled", False)))
        supported = SUPPORTED.get(name, {})
        entry = {"sensor": name, "model": model, "node": None}
        if not enabled:
            entry.update(status="disabled",
                         reason="enabled=false (sensors.yaml/argument)")
            plan.append(entry)
            continue
        driver = cfg.get("driver") or {}
        if driver:
            if not driver.get("package") or not driver.get("executable"):
                entry.update(status="invalid",
                             reason="driver: wymagane package i executable")
                plan.append(entry)
                continue
            node = {
                "package": driver["package"],
                "executable": driver["executable"],
                "name": driver.get("name", f"{name}_driver"),
                "parameters": dict(driver.get("parameters") or {}),
                "remappings": [tuple(r) for r in
                               (driver.get("remappings") or [])],
            }
            reason = "sterownik jawnie wskazany w sensors.yaml (driver:)"
        elif _normalize_model(model) in supported:
            builder, required_env = supported[_normalize_model(model)]
            if required_env and not env.get(required_env):
                entry.update(
                    status="missing_env",
                    reason=f"brak env {required_env} (sekret poza repo) "
                           "— czujnik wyłączony")
                plan.append(entry)
                continue
            node = builder(cfg, env)
            reason = f"wspierany model {model}"
        else:
            known = ", ".join(sorted(supported)) or "brak (driver: w YAML)"
            entry.update(
                status="unsupported",
                reason=f"model {model or 'TBD'!r} bez sterownika w rejestrze; "
                       f"wspierane: {known} — czujnik wyłączony")
            plan.append(entry)
            continue
        node["parameters"].update(cfg.get("driver_params") or {})
        node["parameters"]["use_sim_time"] = bool(use_sim_time)
        # SROS2: wszystkie sterowniki w enclave /sensors (polityka
        # config/security/sros2/policies/sensors.xml, profil per
        # nazwa węzła *_driver).
        node["enclave"] = "/sensors"
        entry.update(status="enabled", reason=reason, node=node)
        plan.append(entry)
    return plan


def _launch(context, *args, **kwargs):
    config_path = LaunchConfiguration("sensors_config").perform(context)
    use_sim_time = LaunchConfiguration(
        "use_sim_time").perform(context).lower() == "true"
    overrides = {}
    for name in SENSOR_NAMES:
        value = LaunchConfiguration(f"{name}_enabled").perform(context)
        if value:
            overrides[name] = value.lower() == "true"
    try:
        import yaml
    except ImportError as exc:
        raise RuntimeError(
            "sensors.launch.py wymaga PyYAML (python3-yaml) na SBC") from exc
    with open(config_path, encoding="utf-8") as fh:
        config = yaml.safe_load(fh) or {}
    actions = []
    for entry in plan_sensors(config, overrides=overrides,
                              use_sim_time=use_sim_time):
        actions.append(LogInfo(msg=(
            f"Czujnik {entry['sensor']} ({entry['model'] or 'TBD'}): "
            f"{entry['status']} — {entry['reason']}")))
        node = entry["node"]
        if node is not None:
            actions.append(Node(
                package=node["package"], executable=node["executable"],
                name=node["name"], parameters=[node["parameters"]],
                remappings=node["remappings"], output="screen",
                additional_env={
                    "ROS_SECURITY_ENCLAVE_OVERRIDE": node["enclave"]}))
    return actions


def generate_launch_description():
    default_cfg = PathJoinSubstitution(
        [FindPackageShare("ugv_bringup"), "config", "sensors.yaml"])
    args = [
        DeclareLaunchArgument("use_sim_time", default_value="false",
                              description="true = symulacja, false = real"),
        DeclareLaunchArgument("sensors_config", default_value=default_cfg),
    ]
    args += [DeclareLaunchArgument(
        f"{name}_enabled", default_value="",
        description=f"true/false nadpisuje sensors.yaml dla {name}")
        for name in SENSOR_NAMES]
    return LaunchDescription(args + [OpaqueFunction(function=_launch)])
