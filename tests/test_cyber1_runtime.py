#!/usr/bin/env python3
"""CYBER-1 runtime (A1): unity systemd, launch/enclave, polityki SROS2,
bramka check_sros2_profile.sh (fail-closed), keepout/AUTO.

Parsowanie konfiguracji instalacji na hoście bez ROS/systemd:
python3 tests/test_cyber1_runtime.py
"""
import importlib.util
import os
import pathlib
import subprocess
import sys
import tempfile
import types
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
SYSTEMD = ROOT / "ros2_ws/src/ugv_bringup/systemd"
POLICIES = ROOT / "config/security/sros2/policies"
ENCLAVES = ("ugv_bridge", "ugv_missions", "ugv_perception", "nav2",
            "slam", "ekf", "sensors", "description",
            "operator_panel", "vizanti")


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def parse_unit(name):
    """Unit -> {sekcja: {klucz: [wartości]}} (duplikaty Environment=)."""
    sections, current = {}, None
    for line in (SYSTEMD / name).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = sections.setdefault(line[1:-1], {})
        elif "=" in line and current is not None:
            key, value = line.split("=", 1)
            current.setdefault(key.strip(), []).append(value.strip())
    return sections


def unit_env(unit):
    env = {}
    for item in unit["Service"].get("Environment", []):
        key, _, value = item.partition("=")
        env[key] = value
    return env


def writable_prefixes(unit):
    svc = unit["Service"]
    paths = []
    for key, base in (("StateDirectory", "/var/lib"),
                      ("LogsDirectory", "/var/log")):
        for value in svc.get(key, []):
            paths += [f"{base}/{p}" for p in value.split()]
    for value in svc.get("ReadWritePaths", []):
        paths += value.split()
    return paths


def assert_writable(unit, path, what):
    assert any(path == p or path.startswith(p + "/")
               for p in writable_prefixes(unit)), (what, path)


def load_launch(relpath):
    """Import launch file bez ROS: stuby launch/launch_ros."""
    class Dummy:
        def __init__(self, *a, **kw):
            pass
    for name in ("launch", "launch.actions", "launch.conditions",
                 "launch.substitutions",
                 "launch.launch_description_sources", "launch_ros",
                 "launch_ros.actions", "launch_ros.substitutions",
                 "launch_ros.parameter_descriptions"):
        mod = types.ModuleType(name)
        mod.__getattr__ = lambda attr, _d=Dummy: _d
        sys.modules.setdefault(name, mod)
    spec = importlib.util.spec_from_file_location(
        "launch_a1_" + pathlib.Path(relpath).stem.replace(".", "_"),
        ROOT / relpath)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_units_sros2_and_paths():
    for name, enclaves in (("ugv.service", None),
                           ("ugv-panel.service", "/operator_panel"),
                           ("ugv-vizanti.service", "/vizanti")):
        unit = parse_unit(name)
        svc, env = unit["Service"], unit_env(unit)
        assert svc["ProtectSystem"] == ["strict"], name
        # Bramka fail-closed przed startem węzłów.
        pre = svc.get("ExecStartPre", [])
        assert any("check_sros2_profile.sh" in p for p in pre), (name, pre)
        if enclaves:
            assert any(p.rstrip().endswith(enclaves) for p in pre), name
            assert env["ROS_SECURITY_ENCLAVE_OVERRIDE"] == enclaves, name
        # Env profilu chronionego kompletne i spójne.
        assert env["UGV_PROTECTED_PROFILE"] == "1", name
        assert env["ROS_SECURITY_ENABLE"] == "true", name
        assert env["ROS_SECURITY_STRATEGY"] == "Enforce", name
        assert env["ROS_SECURITY_KEYSTORE"] == "/etc/ugv/sros2_keystore", name
        # Jawne katalogi danych/logów zgodne z ProtectSystem=strict:
        # wszystko, do czego usługa pisze, leży pod State/Logs/RWPaths.
        assert svc.get("StateDirectory") and svc.get("LogsDirectory"), name
        assert svc.get("ReadWritePaths"), name
        assert_writable(unit, env["ROS_LOG_DIR"], f"{name} ROS_LOG_DIR")
    ugv = parse_unit("ugv.service")
    env = unit_env(ugv)
    assert_writable(ugv, env["UGV_STATE_DIR"], "ugv state")
    assert_writable(ugv, env["UGV_LOG_DIR"], "ugv log")
    # Flaga potwierdzenia maski z /etc/ugv/ugv.env, domyślnie brak AUTO.
    start = ugv["Service"]["ExecStart"][0]
    assert "keepout_confirmed:=${UGV_KEEPOUT_CONFIRMED:-false}" in start
    panel = parse_unit("ugv-panel.service")
    env = unit_env(panel)
    for key in ("UGV_OPERATOR_DATA", "UGV_OPERATOR_EVENTS_DB",
                "UGV_EVIDENCE_DIR"):
        assert_writable(panel, env[key], f"panel {key}")
        assert not env[key].startswith("/home/"), (key, env[key])


def run_check(env, *args):
    full = {k: v for k, v in os.environ.items()
            if not k.startswith(("ROS_SECURITY", "UGV_PROTECTED"))}
    return subprocess.run(
        ["sh", "scripts/check_sros2_profile.sh", *args],
        cwd=ROOT, env={**full, **env}, capture_output=True, text=True)


def make_keystore(base, enclaves):
    ks = pathlib.Path(base) / "keystore"
    (ks / "public").mkdir(parents=True)
    (ks / "public/ca.cert.pem").write_text("x")
    (ks / "public/governance.p7s").write_text("x")
    for enc in enclaves:
        d = ks / "enclaves" / enc
        d.mkdir(parents=True)
        for f in ("cert.pem", "key.pem", "permissions.p7s"):
            (d / f).write_text("x")
    return ks


def test_check_sros2_fail_closed():
    protected = {"UGV_PROTECTED_PROFILE": "1",
                 "ROS_SECURITY_ENABLE": "true",
                 "ROS_SECURITY_STRATEGY": "Enforce"}
    with tempfile.TemporaryDirectory() as tmp:
        ks = make_keystore(tmp, ENCLAVES[:8])
        ok = run_check({**protected, "ROS_SECURITY_KEYSTORE": str(ks)})
        assert ok.returncode == 0, ok.stderr
        # Brak jednej enclave / artefaktu = brak sterowania.
        (ks / "enclaves/nav2/permissions.p7s").unlink()
        bad = run_check({**protected, "ROS_SECURITY_KEYSTORE": str(ks)})
        assert bad.returncode != 0 and "FAIL-CLOSED" in bad.stderr
        # Enclave spoza domyślnej listy sprawdzana na żądanie (panel).
        bad = run_check({**protected, "ROS_SECURITY_KEYSTORE": str(ks)},
                        "/operator_panel")
        assert bad.returncode != 0
    # Brak keystore / Permissive / wyłączone security przy profilu
    # chronionym: wszystko fail-closed.
    for env in ({**protected, "ROS_SECURITY_KEYSTORE": "/nonexistent-ugv"},
                {**protected, "ROS_SECURITY_STRATEGY": "Permissive",
                 "ROS_SECURITY_KEYSTORE": "/nonexistent-ugv"},
                {"UGV_PROTECTED_PROFILE": "1"}):
        assert run_check(env).returncode != 0, env
    # Dev/sym bez profilu chronionego: ostrzeżenie, nie blokada hosta.
    dev = run_check({})
    assert dev.returncode == 0 and "niechroniony" in dev.stderr


def parse_policy(name):
    root = ET.parse(POLICIES / f"{name}.xml").getroot()
    enclave = root.find("./enclaves/enclave")
    assert enclave is not None and enclave.get("path") == f"/{name}", name
    profiles = {}
    for prof in enclave.findall("./profiles/profile"):
        data = {"publish": set(), "subscribe": set(),
                "svc_reply": set(), "svc_request": set(),
                "act_reply": set(), "act_request": set()}
        for topics in prof.findall("topics"):
            kind = "publish" if topics.get("publish") else "subscribe"
            assert topics.get(kind) == "ALLOW", (name, prof.get("node"))
            data[kind] = {t.text for t in topics.findall("topic")}
        for tag, kind in (("services", "svc"), ("actions", "act")):
            for el in prof.findall(tag):
                for direction in ("reply", "request"):
                    if el.get(direction):
                        items = {c.text for c in el}
                        if el.get(direction) == "DENY":
                            assert not items, (name, prof.get("node"))
                        data[f"{kind}_{direction}"] = items
        profiles[prof.get("node")] = data
    return profiles


def test_policies_complete():
    pol = {name: parse_policy(name) for name in ENCLAVES}
    # NavigateToPose: missions request, Nav2 (bt_navigator) reply.
    assert "/navigate_to_pose" in \
        pol["ugv_missions"]["ugv_mission"]["act_request"]
    assert "/navigate_to_pose" in pol["nav2"]["bt_navigator"]["act_reply"]
    # Keepout w enclave nav2: mask/info publikują swoje tematy.
    assert "/keepout_mask" in pol["nav2"]["keepout_mask_server"]["publish"]
    assert "/keepout_filter_info" in \
        pol["nav2"]["costmap_filter_info_server"]["publish"]
    assert "/keepout_mask" in \
        pol["nav2"]["planner_server"]["subscribe"]
    # TF: producenci publikują, konsumenci subskrybują /tf i /tf_static.
    for enc, node in (("slam", "slam_toolbox"),
                      ("ekf", "ekf_filter_node"),
                      ("description", "robot_state_publisher")):
        assert {"/tf", "/tf_static"} <= pol[enc][node]["publish"], enc
    for enc in ENCLAVES:
        for node, data in pol[enc].items():
            if node == "robot_state_publisher":
                continue
            assert {"/tf", "/tf_static"} <= data["subscribe"], (enc, node)
    assert "/map" in pol["slam"]["slam_toolbox"]["publish"]
    assert "/odom_filtered" in pol["ekf"]["ekf_filter_node"]["publish"]
    assert "/scan" in pol["sensors"]["lidar_driver"]["publish"]
    # /cmd_vel publikują tylko misje (stop) i Nav2; panel teleop,
    # vizanti/percepcja/sensory zero komend ruchu.
    cmd_vel_pub = {(enc, node) for enc in ENCLAVES
                   for node, d in pol[enc].items()
                   if "/cmd_vel" in d["publish"]}
    assert cmd_vel_pub == {("ugv_missions", "ugv_mission"),
                           ("nav2", "behavior_server"),
                           ("nav2", "velocity_smoother")}, cmd_vel_pub
    assert "/cmd_vel_teleop" in \
        pol["operator_panel"]["operator_panel"]["publish"]
    for enc in ("vizanti", "ugv_perception", "sensors"):
        for node, d in pol[enc].items():
            assert not {"/cmd_vel", "/cmd_vel_teleop"} & d["publish"], \
                (enc, node)
    assert "/cmd_vel" in pol["ugv_bridge"]["ugv_bridge"]["subscribe"]


def test_launch_enclaves_and_gate():
    ugv = load_launch("ros2_ws/src/ugv_bringup/launch/ugv.launch.py")
    assert ugv.ENCLAVES == {
        "ugv_bridge": "/ugv_bridge", "missions": "/ugv_missions",
        "perception": "/ugv_perception", "nav2": "/nav2",
        "slam": "/slam", "ekf": "/ekf", "sensors": "/sensors",
        "description": "/description"}
    assert ugv.enclave_env("ekf") == \
        {"ROS_SECURITY_ENCLAVE_OVERRIDE": "/ekf"}
    src = read("ros2_ws/src/ugv_bringup/launch/ugv.launch.py")
    assert "additional_env=enclave_env(\"ugv_bridge\")" in src
    assert "additional_env=enclave_env(\"ekf\")" in src
    assert "SetEnvironmentVariable" in src  # include'y per enclave
    assert "keepout_confirmed" in src
    # Bramka launchu: profil chroniony bez kompletu = RuntimeError.
    assert ugv.check_sros2_env({}) is False
    with tempfile.TemporaryDirectory() as tmp:
        good = {"UGV_PROTECTED_PROFILE": "1",
                "ROS_SECURITY_ENABLE": "true",
                "ROS_SECURITY_STRATEGY": "Enforce",
                "ROS_SECURITY_KEYSTORE": tmp}
        assert ugv.check_sros2_env(good) is True
        for broken in ({**good, "ROS_SECURITY_ENABLE": "false"},
                       {**good, "ROS_SECURITY_STRATEGY": "Permissive"},
                       {**good, "ROS_SECURITY_KEYSTORE": "/nonexistent"}):
            try:
                ugv.check_sros2_env(broken)
                assert False, broken
            except RuntimeError:
                pass
    sensors = load_launch(
        "ros2_ws/src/ugv_bringup/launch/sensors.launch.py")
    plan = sensors.plan_sensors(
        {"sensors": {"lidar": {"enabled": True, "model": "STL-27L"}}},
        env={})
    lidar = next(e for e in plan if e["sensor"] == "lidar")
    assert lidar["node"]["enclave"] == "/sensors"
    assert "ROS_SECURITY_ENCLAVE_OVERRIDE" in read(
        "ros2_ws/src/ugv_bringup/launch/sensors.launch.py")


def test_navigation_keepout_gate():
    nav = load_launch(
        "ros2_ws/src/ugv_navigation/launch/navigation.launch.py")
    # Domyślnie: brak potwierdzenia = brak AUTO (autostart=false),
    # ale mask/info servery są w planie i w enclave /nav2.
    plan = nav.plan_navigation("mapping", use_sim_time=True)
    assert plan["keepout"]["auto_allowed"] is False
    assert plan["nav2"]["autostart"] == "false"
    assert plan["nav2"]["enclave"] == "/nav2"
    assert plan["slam"]["enclave"] == "/slam"
    mask = plan["keepout"]["mask_server"]
    assert mask["name"] == "keepout_mask_server"
    assert mask["parameters"]["topic_name"] == "/keepout_mask"
    info = plan["keepout"]["filter_info_server"]
    assert info["name"] == "costmap_filter_info_server"
    assert plan["keepout"]["lifecycle_manager"]["parameters"][
        "node_names"] == ["keepout_mask_server",
                          "costmap_filter_info_server"]
    # Potwierdzona + obecna maska = AUTO dozwolone.
    plan = nav.plan_navigation(
        "localization", map_file="/var/lib/ugv/maps/teren",
        keepout_confirmed=True, keepout_mask_file="/x/keepout_mask.yaml",
        keepout_mask_present=True)
    assert plan["keepout"]["auto_allowed"] is True
    assert plan["nav2"]["autostart"] == "true"
    assert plan["keepout"]["mask_server"]["parameters"][
        "yaml_filename"] == "/x/keepout_mask.yaml"
    # Potwierdzenie bez maski odrzucone; autostart=false operatora
    # respektowany nawet przy potwierdzonej masce.
    try:
        nav.plan_navigation(keepout_confirmed=True,
                            keepout_mask_present=False)
        assert False
    except ValueError:
        pass
    plan = nav.plan_navigation(keepout_confirmed=True,
                               keepout_mask_present=True,
                               autostart=False)
    assert plan["nav2"]["autostart"] == "false"
    # Parser YAML maski + wykrywanie obrazu (polygon z YAML).
    meta = nav.parse_keepout_mask_yaml(read(
        "ros2_ws/src/ugv_navigation/config/keepout_mask.yaml"))
    assert meta["image"] == "keepout_mask.pgm"
    assert meta["resolution"] == 0.05 and meta["origin"] == [0.0, 0.0, 0.0]
    with tempfile.TemporaryDirectory() as tmp:
        yaml_path = pathlib.Path(tmp) / "keepout_mask.yaml"
        yaml_path.write_text(
            "image: mask.pgm\nresolution: 0.05\n"
            "origin: [0.0, 0.0, 0.0]\n"
            "polygon: [0.0, 0.0, 10.0, 0.0, 10.0, 5.0, 0.0, 5.0]\n")
        assert nav.keepout_mask_exists(str(yaml_path)) is False
        (pathlib.Path(tmp) / "mask.pgm").write_bytes(b"P5")
        assert nav.keepout_mask_exists(str(yaml_path)) is True
        meta = nav.parse_keepout_mask_yaml(yaml_path.read_text())
        assert len(meta["polygon"]) == 8
    src = read("ros2_ws/src/ugv_navigation/launch/navigation.launch.py")
    for needle in ("keepout_confirmed", "keepout_mask_file",
                   "ROS_SECURITY_ENCLAVE_OVERRIDE"):
        assert needle in src, needle


def test_install_systemd_fragment():
    install = read("install.sh")
    systemd = install.split("  systemd)", 1)[1].split(";;", 1)[0]
    for needle in ("ugv.service", "ugv-panel.service",
                   "ugv-vizanti.service", "check_sros2_profile.sh",
                   "/etc/ugv/sros2_keystore", "create_enclave",
                   "generate_artifacts", "UGV_KEEPOUT_CONFIRMED"):
        assert needle in systemd, needle
    for enc in ENCLAVES:
        assert enc in systemd, enc


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(name, "OK")
    print("test_cyber1_runtime OK")
