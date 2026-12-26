#!/usr/bin/env python3
"""Klient/recorder rozszerzonych scenariuszy Nav2 E2E.

Uruchamiany przez run_nav2_e2e.sh osobno dla kazdego scenariusza na
swiezym launchu Nav2+misja+most+MockEsp32. Zapisuje trace.csv,
report.json, report.md i map.svg z rzeczywistych danych runnera.
Exit code 0 tylko przy PASS scenariusza; przygotowanie testu samo
w sobie nie jest PASS.

Tryb podsumowania: run_extended.py --summary <katalog_artefaktow>
"""
import argparse
import csv
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from scenarios import (G1_SCENARIO_ORDER, NAV2_SCENARIO_ORDER,  # noqa: E402
                       SCENARIO_ORDER, SCENARIOS, angle_diff,
                       circle_rect_clearance, diagnose_fault_resume,
                       evaluate_scenario,
                       make_svg, min_geofence_clearance,
                       min_geofence_gate_clearance, scenario_obstacles)


def restart_drive_ramp(samples, requested_at):
    """Check measured mock drive, allowing the initial deadband step."""
    prior_t = requested_at
    prior_w = 0.0
    for stamp, received, v, w in samples:
        if stamp < requested_at:
            continue
        dt = stamp - prior_t
        if not (0 < dt <= 0.20 and 0 <= received - stamp <= 0.20
                and math.isfinite(v) and math.isfinite(w)
                and abs(v) <= 0.01 and -0.81 <= w <= 0.01):
            return False
        # The 0.40 rad/s deadband allows a first step to 0.40.
        # Allow one 10 Hz publication interval to observe that step.
        if abs(prior_w) <= 0.01:
            if abs(w) > 0.501:
                return False
        elif abs(w - prior_w) > dt + 0.051:
            return False
        if w <= -0.5:
            return True
        prior_t, prior_w = stamp, w
    return False


def _jsonable(value):
    if isinstance(value, tuple):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    return value


def write_report(scenario_id, artifacts, facts, trace):
    os.makedirs(artifacts, exist_ok=True)
    passed, reasons = evaluate_scenario(scenario_id, facts)
    report = {
        "scenario": scenario_id,
        "title": SCENARIOS[scenario_id]["title"],
        "status": "PASS" if passed else "FAIL",
        "reasons": reasons,
        "synthetic_only": True,
        "driving_readiness_claim": False,
        "facts": _jsonable(facts),
    }
    with open(os.path.join(artifacts, "report.json"), "w",
              encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    fields = ["t", "nav_v", "nav_w", "nav_age", "smoothed_age", "cmd_age", "x", "y", "yaw", "cmd_v", "cmd_w",
              "cmd_smoothed_v", "cmd_smoothed_w", "collision_action",
              "mission_state", "waypoint_index", "drive_v", "drive_w",
              # Telemetria decyzji bramki/ramek/stanu mocka (diagnoza
              # recovery E2E #10: historia stop/auto_ready/bramki).
              "bridge_source", "safety_gate_ok", "auto_ready",
              "stop_latch", "last_bridge_frame",
              # G1.5: lacze operatora, pokrycie detekcji i tryby
              # syntetycznych zrodel w kazdej probce sladu.
              "operator_link_ok", "detection_coverage",
              "safety_gate_reason", "heartbeat_mode",
              "detection_mode"]
    with open(os.path.join(artifacts, "trace.csv"), "w", newline="",
              encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for sample in trace:
            writer.writerow({k: sample.get(k) for k in fields})
    with open(os.path.join(artifacts, "map.svg"), "w",
              encoding="utf-8") as fh:
        fh.write(make_svg(scenario_id, trace, facts, passed))
    lines = [
        f"# {scenario_id}: {report['status']}",
        "",
        f"Scenariusz: {report['title']} (dane wylacznie syntetyczne; "
        "wynik nie jest deklaracja gotowosci do jazdy).",
        "",
        "## Kryteria",
    ]
    if reasons:
        lines.extend(f"- FAIL: {reason}" for reason in reasons)
    else:
        lines.append("- Wszystkie kryteria scenariusza spelnione.")
    lines.extend(["", "## Miary", ""])
    for key in sorted(facts):
        if key in ("stop_pose", "lifecycle_detail"):
            continue
        lines.append(f"- `{key}`: `{facts[key]}`")
    lines.extend([
        "",
        "Dowody: `trace.csv` (x/y/yaw/cmd_vel), `map.svg` "
        "(trajektoria, przeszkody, keepout, strefy slow/stop, wykres "
        "cmd_vel), `launch.log`, `report.json`.",
        "",
    ])
    with open(os.path.join(artifacts, "report.md"), "w",
              encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    print(f"NAV2 EXTENDED {scenario_id}: {report['status']}" +
          ("" if passed else " — " + "; ".join(reasons)), flush=True)
    print(f"[E2E] fakty {scenario_id}: "
          f"{json.dumps(_jsonable(facts), ensure_ascii=False)}",
          flush=True)
    return 0 if passed else 1


def summarize(root, scenario_ids=None):
    scenario_ids = tuple(scenario_ids or SCENARIO_ORDER)
    reports = []
    for scenario_id in scenario_ids:
        path = os.path.join(root, scenario_id, "report.json")
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                reports.append(json.load(fh))
        else:
            reports.append({
                "scenario": scenario_id,
                "title": SCENARIOS[scenario_id]["title"],
                "status": "FAIL",
                "reasons": ["brak report.json (scenariusz nie zakonczyl "
                            "sie raportem)"],
                "synthetic_only": True,
                "driving_readiness_claim": False,
                "facts": {},
            })
    passed = all(r["status"] == "PASS" for r in reports)
    by_id = {r["scenario"]: r for r in reports}
    nav2_ids = [s for s in NAV2_SCENARIO_ORDER if s in by_id]
    g1_ids = [s for s in G1_SCENARIO_ORDER if s in by_id]
    nav2_passed = sum(by_id[s]["status"] == "PASS" for s in nav2_ids)
    g1_passed = sum(by_id[s]["status"] == "PASS" for s in g1_ids)
    summary = {
        "status": "PASS" if passed else "FAIL",
        # G1.5: szesc scenariuszy Nav2 i trzy G1
        # raportowane osobno; PASS calosci wymaga wszystkich
        # uruchomionych (pelny przebieg: 6/6 + 3/3).
        "nav2_scenarios": f"{nav2_passed}/{len(nav2_ids)}",
        "g1_fault_scenarios": f"{g1_passed}/{len(g1_ids)}",
        "synthetic_only": True,
        "driving_readiness_claim": False,
        "scenarios": reports,
    }
    os.makedirs(root, exist_ok=True)
    with open(os.path.join(root, "summary.json"), "w",
              encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    lines = [
        "# Rozszerzone scenariusze Nav2 — podsumowanie",
        "",
        "Dane wylacznie syntetyczne; wynik nie jest deklaracja "
        "gotowosci fizycznego pojazdu do jazdy.",
        "",
        "| Scenariusz | Status | Czas [s] | Powody FAIL |",
        "|---|---|---:|---|",
    ]
    for report in reports:
        duration = report.get("facts", {}).get("duration_s")
        lines.append(
            f"| {report['scenario']} | {report['status']} | "
            f"{duration if duration is not None else '-'} | "
            f"{'; '.join(report.get('reasons', [])) or '-'} |")
    lines.extend([
        "",
        f"Nav2 SIL: **{summary['nav2_scenarios']}**, "
        f"zanik/powrot danych G1: **{summary['g1_fault_scenarios']}**",
        "",
        f"**Wynik zbiorczy: {summary['status']}**",
        "",
    ])
    with open(os.path.join(root, "summary.md"), "w",
              encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    for report in reports:
        print(f"NAV2 EXTENDED {report['scenario']}: {report['status']}")
    print(f"NAV2 SIL {summary['nav2_scenarios']}, "
          f"G1 ZANIK/POWROT {summary['g1_fault_scenarios']}")
    print(f"NAV2 EXTENDED SUMMARY: {summary['status']}")
    return 0 if passed else 1


class Recorder:
    """Wszystkie obserwacje runnera; bez zastepowania asercji mockiem."""

    def __init__(self, scenario_id):
        import rclpy
        from action_msgs.msg import GoalStatus, GoalStatusArray
        from geometry_msgs.msg import Twist
        from lifecycle_msgs.srv import GetState
        from nav2_msgs.msg import CollisionMonitorState
        from nav_msgs.msg import Odometry
        from rclpy.node import Node
        from sensor_msgs.msg import BatteryState, LaserScan
        from std_msgs.msg import String

        self.rclpy = rclpy
        self.GoalStatus = GoalStatus
        self.GetState = GetState
        self.scenario_id = scenario_id
        self.scenario = SCENARIOS[scenario_id]
        self.node = Node(f"nav2_extended_{scenario_id}")
        self.epoch = time.monotonic()
        self.mission_start_t = None
        self.pose = None
        self.trace = []
        self._last_trace_t = -1.0
        self.cmd = (0.0, 0.0)
        self.nav = (None, None)
        self.nav_t = None
        self.nav_history = []
        self.drive_history = []
        self.cmd_t = None
        self.cmd_samples = []
        self.smoothed = (0.0, 0.0)
        self.smoothed_samples = []
        self.collision_action = None
        self.collision_polygon = None
        self.collision_samples = []
        self.mission_status = {}
        self.fault_first_seen_t = None
        self.fault_pose = None
        self.mission_index_sequence = []
        self.mission_events = []
        self.bridge_status = {}
        self.safety_gate = {}
        self.safety_gate_ok_seen = False
        self.safety_gate_failure_seen = False
        self.bridge_gate_ok_seen = False
        self.battery_percentage = None
        self.drive_state = {}
        self.drive_samples = []
        self.healthy_statuses = set()
        self.replay_received = 0
        self.scenario_events = []
        self.sudden_inserted_t = None
        self.sudden_cleared_t = None
        self.dynamic_inserted_t = None
        self.dynamic_inserted_count = 0
        self.dynamic_inserted_pose = None
        from sensor_start import StartupWindow
        self.startup = StartupWindow()
        self.scan_count = 0
        self.scan_min = None
        self.scan_nonmax = 0
        self.scan_total = 0
        self.action_statuses = {}
        # G1.5: obserwacja heartbeat/detekcji i stanu zrodel SIL.
        self.heartbeat_count = 0
        self.heartbeat_last = {}
        self.detection_count = 0
        self.detection_last = {}
        self.detection_contract_ok = False
        self.detection_sessions = []
        self.link_status = {}
        self.telemetry_state = {}
        self.operator_link_ok_seen = False
        self.operator_link_lost_seen = False

        node = self.node
        node.create_subscription(Odometry, "/odom_filtered",
                                 self._on_odom, 10)
        node.create_subscription(Twist, "/cmd_vel_nav", self._on_nav, 10)
        node.create_subscription(Twist, "/cmd_vel", self._on_cmd, 10)
        node.create_subscription(Twist, "/cmd_vel_smoothed",
                                 self._on_smoothed, 10)
        node.create_subscription(CollisionMonitorState,
                                 "/collision_monitor_state",
                                 self._on_collision, 10)
        node.create_subscription(LaserScan, "/scan", self._on_scan, 10)
        node.create_subscription(String, "/ugv/mission_status",
                                 self._on_mission_status, 10)
        node.create_subscription(String, "/ugv/events",
                                 self._on_mission_event, 10)
        node.create_subscription(String, "/ugv/status",
                                 self._on_bridge_status, 10)
        node.create_subscription(String, "/ugv/safety_gate",
                                 self._on_safety_gate, 10)
        node.create_subscription(BatteryState, "/battery_state",
                                 self._on_battery, 10)
        node.create_subscription(String, "/synthetic/drive_state",
                                 self._on_drive_state, 10)
        node.create_subscription(String, "/synthetic/scenario_event",
                                 self._on_scenario_event, 10)
        node.create_subscription(GoalStatusArray,
                                 "/navigate_to_pose/_action/status",
                                 self._on_action_status, 10)
        node.create_subscription(String, "/ugv/operator_heartbeat",
                                 self._on_heartbeat, 10)
        node.create_subscription(String, "/ugv/detection_status",
                                 self._on_detection_status, 10)
        node.create_subscription(String, "/ugv/link_status",
                                 self._on_link_status, 10)
        node.create_subscription(String, "/synthetic/telemetry_state",
                                 self._on_telemetry_state, 10)
        self.mission_cmd_pub = node.create_publisher(
            String, "/ugv/mission_cmd", 10)
        self.events_pub = node.create_publisher(String, "/ugv/events", 10)
        self.obstacle_cmd_pub = node.create_publisher(
            String, "/synthetic/obstacle_cmd", 10)
        self.telemetry_cmd_pub = node.create_publisher(
            String, "/synthetic/telemetry_cmd", 10)
        self.String = String

    def now(self):
        return time.monotonic() - self.epoch

    def spin(self, seconds=0.05):
        self.rclpy.spin_once(self.node, timeout_sec=seconds)

    def wait_until(self, predicate, timeout_s, description):
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if predicate():
                return True
            self.spin(0.05)
        print(f"[E2E] timeout: {description}", flush=True)
        return bool(predicate())

    # --- callbacki ---------------------------------------------------------
    def _observe_stamp(self, topic, msg):
        stamp = msg.header.stamp
        self.startup.observe(topic, stamp.sec * 10**9 + stamp.nanosec,
                             self.node.get_clock().now().nanoseconds)

    def _on_odom(self, msg):
        self._observe_stamp('odom', msg)
        p = msg.pose.pose
        yaw = math.atan2(
            2.0 * (p.orientation.w * p.orientation.z +
                   p.orientation.x * p.orientation.y),
            1.0 - 2.0 * (p.orientation.y ** 2 + p.orientation.z ** 2))
        self.pose = {"x": p.position.x, "y": p.position.y, "yaw": yaw}
        t = self.now()
        if t - self._last_trace_t >= 0.1:
            self._last_trace_t = t
            self.trace.append({
                "t": round(t, 3), "x": p.position.x, "y": p.position.y,
                "yaw": yaw, "cmd_v": self.cmd[0], "cmd_w": self.cmd[1],
                # Latest asynchronous samples, ages in receiver seconds.
                "nav_v": self.nav[0], "nav_w": self.nav[1],
                "nav_age": t - self.nav_t if self.nav_t is not None else None,
                "smoothed_age": (t - self.smoothed_samples[-1][0]
                                 if self.smoothed_samples else None),
                "cmd_age": t - self.cmd_t if self.cmd_t is not None else None,
                "cmd_smoothed_v": self.smoothed[0],
                "cmd_smoothed_w": self.smoothed[1],
                "collision_action": self.collision_action,
                "mission_state": self.mission_status.get("state"),
                "waypoint_index": self.mission_status.get(
                    "waypoint_index"),
                "drive_v": self.drive_state.get("v"),
                "drive_w": self.drive_state.get("omega"),
                "bridge_source": self.bridge_status.get("source"),
                "safety_gate_ok": self.safety_gate.get("ok"),
                "auto_ready": self.drive_state.get("auto_ready"),
                "stop_latch": self.drive_state.get("stop_latch"),
                "last_bridge_frame": self.drive_state.get(
                    "last_bridge_frame"),
                "operator_link_ok": self.mission_status.get(
                    "operator_link_ok"),
                "detection_coverage": self.mission_status.get(
                    "detection_coverage"),
                "safety_gate_reason": self.safety_gate.get("reason"),
                "heartbeat_mode": self.telemetry_state.get(
                    "heartbeat_mode"),
                "detection_mode": self.telemetry_state.get(
                    "detection_mode"),
            })

    def _on_nav(self, msg):
        self.nav = (float(msg.linear.x), float(msg.angular.z))
        self.nav_t = self.now()
        self.nav_history.append((time.monotonic(), *self.nav))

    def _on_cmd(self, msg):
        self.cmd = (float(msg.linear.x), float(msg.angular.z))
        self.cmd_t = self.now()
        self.cmd_samples.append((self.cmd_t, *self.cmd))

    def _on_smoothed(self, msg):
        self.smoothed = (float(msg.linear.x), float(msg.angular.z))
        self.smoothed_samples.append((self.now(), *self.smoothed))

    def _on_collision(self, msg):
        self.collision_action = int(msg.action_type)
        self.collision_polygon = str(msg.polygon_name)
        self.collision_samples.append(
            (self.now(), self.collision_action, self.collision_polygon))

    def _on_scan(self, msg):
        ranges = [float(v) for v in msg.ranges if math.isfinite(v)]
        if not ranges:
            return
        self._observe_stamp('scan', msg)
        self.scan_count += 1
        self.scan_total += len(ranges)
        self.scan_nonmax += sum(
            1 for v in ranges if v < float(msg.range_max) - 0.01)
        current_min = min(ranges)
        self.scan_min = (current_min if self.scan_min is None
                         else min(self.scan_min, current_min))

    @staticmethod
    def _json(msg):
        try:
            data = json.loads(msg.data)
        except (ValueError, TypeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _on_mission_status(self, msg):
        previous_state = self.mission_status.get("state")
        self.mission_status = self._json(msg)
        if self.mission_status.get("operator_link_ok") is True:
            self.operator_link_ok_seen = True
        if (self.mission_status.get("state") == "fault"
                and previous_state != "fault"):
            # Czas/pozycja poczatku biezacego epizodu FAULT, nie
            # koniec oczekiwania na stan terminalny: ruch miedzy
            # FAULT a koncem wait tez jest ruchem po FAULT.
            self.fault_first_seen_t = self.now()
            self.fault_pose = dict(self.pose or {})
        index = self.mission_status.get("waypoint_index")
        if isinstance(index, int) and (
                not self.mission_index_sequence or
                self.mission_index_sequence[-1] != index):
            self.mission_index_sequence.append(index)

    def _on_mission_event(self, msg):
        event = self._json(msg)
        if event:
            self.mission_events.append((self.now(), event))

    def _on_bridge_status(self, msg):
        self.bridge_status = self._json(msg)
        moving = (abs(self.cmd[0]) > 0.01 or abs(self.cmd[1]) > 0.01 or
                  abs(float(self.drive_state.get("v") or 0.0)) > 0.03)
        if moving and all(self.bridge_status.get(k) is True for k in (
                "telemetry_valid", "armed", "rc_ok", "auto",
                "auto_gate_ok")):
            self.bridge_gate_ok_seen = True

    def _on_safety_gate(self, msg):
        self.safety_gate = self._json(msg)
        if self.safety_gate.get("ok") is True:
            self.safety_gate_ok_seen = True
        elif (self.mission_start_t is not None
                and self.safety_gate.get("ok") is False):
            self.safety_gate_failure_seen = True

    def _on_battery(self, msg):
        if math.isfinite(msg.percentage):
            self.battery_percentage = float(msg.percentage)

    def _on_drive_state(self, msg):
        self.drive_state = self._json(msg)
        fields = [self.drive_state.get(k) for k in ("sample_monotonic_s", "v", "omega")]
        if all(type(value) in (float, int) for value in fields):
            stamp, v, w = fields
        else:
            stamp = v = w = math.nan
        self.drive_history.append((stamp, time.monotonic(), v, w))
        self.drive_samples.append((self.now(), self._sample_zero(self.drive_state)))
        if (self.drive_state.get("sudden_ever_inserted") and
                self.sudden_inserted_t is None):
            self.sudden_inserted_t = self.now()
        count = self.drive_state.get("dynamic_inserted_count")
        if isinstance(count, int):
            self.dynamic_inserted_count = max(
                self.dynamic_inserted_count, count)
            if count > 0 and self.dynamic_inserted_t is None:
                self.dynamic_inserted_t = self.now()

    def _on_scenario_event(self, msg):
        event = self._json(msg)
        if not event:
            return
        self.scenario_events.append((self.now(), event))
        if event.get("type") == "sudden_inserted" and \
                self.sudden_inserted_t is None:
            self.sudden_inserted_t = self.now()
        if event.get("type") == "sudden_cleared":
            self.sudden_cleared_t = self.now()
        if event.get("type") == "dynamic_inserted":
            if self.dynamic_inserted_t is None:
                self.dynamic_inserted_t = self.now()
                # Pozycja zdarzenia z syntetyka (czas/pozycja
                # wyzwolenia), nie poprzednia probka CSV: probka
                # sladu przed zdarzeniem zaniżala max_y_before
                # (E2E #11: raport 0.7147 przy zdarzeniu y=0.729).
                if isinstance(event.get("x"), (int, float)) and \
                        isinstance(event.get("y"), (int, float)):
                    self.dynamic_inserted_pose = (
                        float(event["x"]), float(event["y"]))
            index = event.get("index")
            if isinstance(index, int):
                self.dynamic_inserted_count = max(
                    self.dynamic_inserted_count, index + 1)

    def _on_action_status(self, msg):
        for status in msg.status_list:
            goal_id = bytes(status.goal_info.goal_id.uuid)
            self.action_statuses[goal_id] = int(status.status)

    def _on_heartbeat(self, msg):
        data = self._json(msg)
        if (data.get("source") == "operator_panel"
                and isinstance(data.get("session_id"), str)
                and type(data.get("seq")) is int):
            self.heartbeat_count += 1
            self.heartbeat_last = data

    def _on_detection_status(self, msg):
        data = self._json(msg)
        if not data:
            return
        self.detection_count += 1
        self.detection_last = data
        if data.get("healthy") is True and data.get("detection") == "ready":
            payload = json.dumps(data, sort_keys=True)
            if self.telemetry_state.get("detection_mode") == "replay":
                if payload in self.healthy_statuses:
                    self.replay_received += 1
            else:
                self.healthy_statuses.add(payload)
        session = data.get("session_id")
        if isinstance(session, str) and session \
                and session not in self.detection_sessions:
            self.detection_sessions.append(session)
        # Kontrakt PR #44: format ramki, nie jej swiezosc (swiezosc
        # egzekwuje bramka misji; replay ma poprawny format, a mimo
        # to nie wolno mu otworzyc bramki).
        ages_ok = all(
            isinstance(data.get(field), (int, float))
            and not isinstance(data.get(field), bool)
            and math.isfinite(data[field]) and data[field] >= 0
            for field in ("last_frame_age_s", "capture_age_s",
                          "inference_age_s"))
        if (type(data.get("status_stamp_ns")) is int
                and data["status_stamp_ns"] > 0
                and isinstance(session, str) and session
                and type(data.get("status_seq")) is int
                and data["status_seq"] >= 1
                and ages_ok
                and type(data.get("consecutive_errors")) is int
                and data["consecutive_errors"] >= 0):
            self.detection_contract_ok = True

    def _on_link_status(self, msg):
        self.link_status = self._json(msg)
        if self.link_status.get("operator_ok") is True:
            self.operator_link_ok_seen = True
        elif self.link_status.get("operator_ok") is False \
                and self.mission_start_t is not None:
            self.operator_link_lost_seen = True

    def _on_telemetry_state(self, msg):
        self.telemetry_state = self._json(msg)

    # --- sterowanie scenariuszem -------------------------------------------
    def _manager_ready(self, deadline):
        """Do not compete for node get_state services during bringup."""
        from std_srvs.srv import Trigger
        self.manager_timeouts = 0
        client = self.node.create_client(
            Trigger, "/lifecycle_manager_navigation/is_active")
        try:
            while time.monotonic() < deadline:
                if not client.wait_for_service(timeout_sec=0.5):
                    self.spin()
                    continue
                future = client.call_async(Trigger.Request())
                remaining = max(0.0, deadline - time.monotonic())
                self.rclpy.spin_until_future_complete(
                    self.node, future, timeout_sec=min(5.0, remaining))
                if not future.done():
                    client.remove_pending_request(future)
                    future.cancel()
                    self.manager_timeouts += 1
                    print("[E2E] is_active timeout, repeating read only", flush=True)
                    continue
                response = future.result()
                if response is not None and response.success:
                    return True
                next_check = self.now() + 0.5
                self.wait_until(lambda: self.now() >= next_check, 0.6,
                                "manager readiness")
            return False
        finally:
            self.node.destroy_client(client)

    def lifecycle_states(self, deadline):
        # Klienci tworzeni raz: odtwarzanie ich co iteracje obciaza
        # DDS/CPU wolnego runnera i spowalnia aktywacje lifecycle.
        if not hasattr(self, "_lifecycle_clients"):
            self._lifecycle_clients = {
                name: self.node.create_client(
                    self.GetState, f"/{name}/get_state")
                for name in ("bt_navigator", "controller_server",
                             "planner_server", "collision_monitor",
                             "velocity_smoother")}
        states = {}
        for name, client in self._lifecycle_clients.items():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            if client.wait_for_service(timeout_sec=min(1.0, remaining)):
                future = client.call_async(self.GetState.Request())
                self.rclpy.spin_until_future_complete(
                    self.node, future, timeout_sec=max(0.0, min(
                        5.0, deadline - time.monotonic())))
                if not future.done():
                    client.remove_pending_request(future)
                    future.cancel()
                    continue
                if future.result() is not None:
                    states[name] = \
                        future.result().current_state.label
        return states

    def gates_ready(self):
        return (
            self.startup.ready(self.node.get_clock().now().nanoseconds) and
            self.mission_status.get("goal_timeout_s") == 120.0 and
            self.mission_status.get("progress_window_s") == 60.0 and
            self.pose is not None and self.scan_count > 0 and
            self.mission_status.get("state") == "idle" and
            self.safety_gate.get("ok") is True and
            self.battery_percentage is not None and
            self.battery_percentage >= 0.30 and
            all(self.bridge_status.get(k) is True for k in (
                "telemetry_valid", "armed", "rc_ok", "auto")) and
            self.drive_state.get("armed") is True and
            self.drive_state.get("auto_req") is True and
            # G1.5: start tylko ze swiezym heartbeat i pokryciem
            # detekcji; brak telemetrii = bramki niegotowe.
            self.heartbeat_count > 0 and
            self.mission_status.get("operator_link_ok") is True and
            self.bridge_status.get("operator_link_ok") is True and
            self.detection_count > 0 and self.detection_contract_ok and
            self.mission_status.get("detection_coverage") == "ready")

    def publish_mission(self, payload):
        self.mission_cmd_pub.publish(
            self.String(data=json.dumps(payload)))

    def publish_telemetry(self, **modes):
        print(f"[E2E] telemetria SIL: {modes}", flush=True)
        self.telemetry_cmd_pub.publish(
            self.String(data=json.dumps(modes)))

    def _moving(self):
        return (self.pose is not None and self.pose["x"] >= 0.5 and
                abs(float(self.drive_state.get("v") or 0.0)) > 0.03)

    @staticmethod
    def _sample_zero(data):
        return all(type(data.get(k)) in (int, float)
                   and abs(data[k]) <= 0.01 for k in ("v", "omega"))

    def _drive_zero(self):
        # Synthetic drive publishes at 10 Hz. Missing data is not a stop.
        return bool(self.drive_samples and self.drive_samples[-1][1]
                    and 0 <= self.now() - self.drive_samples[-1][0] <= 0.5)

    def _stationary_window(self, start):
        previous = start
        seen = False
        for t, stopped in self.drive_samples:
            if t < start:
                continue
            if not stopped or t - previous > 0.5:
                return False
            previous = t
            seen = True
        return seen and self._drive_zero()

    def _observe_no_resume(self, seconds, expected_state):
        """Okno obserwacji: stan bez zmian, brak ruchu i napedu."""
        pose = dict(self.pose or {})
        start_t = self.now()
        self.wait_until(lambda: False, seconds,
                        "brak samoczynnego wznowienia")
        after = [s for s in self.trace if s["t"] >= start_t]
        displacement = max(
            [math.hypot(s["x"] - pose.get("x", s["x"]),
                        s["y"] - pose.get("y", s["y"]))
             for s in after] + [0.0])
        return bool(
            self.mission_status.get("state") == expected_state
            and after and displacement <= 0.03
            and self._stationary_window(start_t)), \
            round(displacement, 4)

    def run(self):
        facts = {}
        states = {}
        # Aktywacja lifecycle Nav2 na wolnym runnerze (SHM, malo CPU)
        # potrafi przekroczyc 60 s; kryterium PASS bez zmian, tylko
        # dluższe oczekiwanie na gotowosc przed startem misji.
        deadline = time.monotonic() + 120.0
        facts["manager_ready"] = self._manager_ready(deadline)
        facts["manager_read_timeouts"] = self.manager_timeouts
        while facts["manager_ready"] and time.monotonic() < deadline:
            states = self.lifecycle_states(deadline)
            if len(states) == 5 and all(
                    s == "active" for s in states.values()):
                break
            self.spin(0.5)
        facts["lifecycle_detail"] = states
        facts["lifecycle_active"] = (
            len(states) == 5 and
            all(s == "active" for s in states.values()))
        print(f"[E2E] lifecycle: {states}", flush=True)

        if not facts["lifecycle_active"]:
            return self._facts(facts)
        self.wait_until(
            lambda: self.mission_cmd_pub.get_subscription_count() > 0,
            10.0, "subskrybent /ugv/mission_cmd")
        self.startup.reset()
        gates_ok = self.wait_until(self.gates_ready, 60.0,
                                   "bramki RC/AUTO/energii/geofence")
        facts["gates_ready_before_start"] = gates_ok
        for key in ("goal_timeout_s", "progress_window_s"):
            facts[key] = self.mission_status.get(key)
        print(f"[E2E] bramki gotowe: {gates_ok}; "
              f"safety={self.safety_gate}; bridge={self.bridge_status}; "
              f"battery={self.battery_percentage}; "
              f"drive={self.drive_state}", flush=True)
        if not facts["lifecycle_active"] or not gates_ok:
            return self._facts(facts)

        waypoints = [list(wp) for wp in self.scenario["waypoints"]]
        self.mission_start_t = self.now()
        for _attempt in range(3):
            self.publish_mission(
                {"action": "start", "waypoints": waypoints})
            if self.wait_until(
                    lambda: self.mission_status.get("state") in
                    ("running", "completed", "fault"),
                    10.0, "start misji"):
                break
            if self.mission_status.get("state") != "idle":
                break
        print(f"[E2E] misja po starcie: {self.mission_status}",
              flush=True)

        if self.scenario_id == "sudden_obstacle":
            self._run_sudden(facts)
        elif self.scenario_id == "recovery_blocked":
            self._run_recovery_blocked(facts)
        elif self.scenario_id == "g1_heartbeat_loss":
            self._run_g1_heartbeat_loss(facts)
        elif self.scenario_id == "g1_monitor_release":
            self._monitor_release(facts)
        elif self.scenario_id == "g1_turn_stop":
            self._turn_stop(facts, waypoints)
        elif self.scenario_id == "g1_detection_loss":
            self._run_g1_detection_loss(facts)
        else:
            self.wait_until(
                lambda: self.mission_status.get("state") in
                ("completed", "fault", "stopped"),
                float(self.scenario["timeout_s"]),
                "zakonczenie misji")
            # Dowod zerowego napedu po completed, nie tylko status.
            self.wait_until(lambda: False, 2.0, "obserwacja stopu")
        if self.mission_status.get("state") in ("running", "paused"):
            self.publish_mission({"action": "stop"})
            self.wait_until(lambda: False, 1.0, "stop koncowy")
        return self._facts(facts)

    def _monitor_release(self, facts):
        def executing():
            return [goal for goal, status in self.action_statuses.items()
                    if status == self.GoalStatus.STATUS_EXECUTING]

        if not self.wait_until(
                lambda: len(executing()) == 1
                and self.drive_state.get("omega", 0.0) <= -0.5,
                20.0, "rotation before PolygonSlow"):
            return
        goal = executing()[0]
        facts["release_goal_uuid"] = goal.hex()
        self.obstacle_cmd_pub.publish(self.String(data="insert_turn_obstacle"))

        def slowed():
            return (self.collision_action == 2 and self.collision_polygon == "PolygonSlow"
                    and self._drive_zero() and self.smoothed[1] < -0.5
                    and -0.35 < self.cmd[1] < -0.05 and executing() == [goal])

        if not self.wait_until(slowed, 5.0, "PolygonSlow and zero drive"):
            return
        hold = self.now()
        while self.now() - hold < 0.45 and slowed():
            self.spin()
        facts["monitor_slow_held"] = self.now() - hold >= 0.45 and slowed()
        if not facts["monitor_slow_held"]:
            return
        release_requested = self.now()
        self.obstacle_cmd_pub.publish(self.String(data="clear_turn_obstacle"))
        facts["monitor_released"] = self.wait_until(
            lambda: self.collision_action == 0 and bool(self.collision_samples)
            and self.collision_samples[-1][0] >= release_requested
            and any(t >= release_requested and event.get("type") == "turn_obstacle_cleared"
                    for t, event in self.scenario_events),
            5.0, "confirmed PolygonSlow release")
        if not facts["monitor_released"]:
            return
        release_time = self.collision_samples[-1][0]
        release_stamp = self.epoch + release_time
        facts["same_goal"] = executing() == [goal] and len(self.action_statuses) == 1
        self.wait_until(lambda: abs(self.drive_state.get("omega", 0.0)) >= 0.5
                        or executing() != [goal], 5.0, "drive after PolygonSlow")
        facts["same_goal"] &= executing() == [goal] and len(self.action_statuses) == 1
        samples = [s for s in self.drive_history if s[1] >= release_stamp]
        facts["release_drive_samples"] = [
            (t - release_stamp, rx - release_stamp, v, w)
            for t, rx, v, w in samples[:30]]
        facts["fresh_release_ramp"] = restart_drive_ramp(samples, release_stamp)
        facts["release_commands"] = {
            label: [(t - release_time, v, w) for t, v, w in history
                    if 0 <= t - release_time <= 0.25]
            for label, history in (
                ("nav", [(t - self.epoch, v, w) for t, v, w in self.nav_history]),
                ("before_monitor", self.smoothed_samples),
                ("after_monitor", self.cmd_samples))}
        facts["release_channels_observed"] = all(facts["release_commands"].values())
        self.wait_until(lambda: self.mission_status.get("state") in
                        ("completed", "fault", "stopped"), 90.0, "completion")
        self.wait_until(lambda: False, 2.0, "observe stop")

    def _turn_stop(self, facts, waypoints):
        def turning():
            return (self.mission_status.get("state") == "running"
                    and self.drive_state.get("omega", 0.0) <= -0.5
                    and self.nav[1] is not None and self.nav[1] <= -0.5)

        facts["turn_interrupted"] = self.wait_until(turning, 20.0, "rotation")
        if not facts["turn_interrupted"]:
            return
        self.publish_mission({"action": "stop"})
        facts["stop_confirmed"] = self.wait_until(
            lambda: self.mission_status.get("state") == "stopped"
            and self.GoalStatus.STATUS_CANCELED in self.action_statuses.values()
            and self._drive_zero(), 10.0, "STOP and action cancellation")
        if not facts["stop_confirmed"]:
            return
        facts["held_after_stop"], _ = self._observe_no_resume(3.0, "stopped")
        if not facts["held_after_stop"]:
            return
        index = len(self.nav_history)
        drive_index = len(self.drive_history)
        requested_at = time.monotonic()
        self.publish_mission({"action": "start", "waypoints": waypoints})
        facts["turn_after_restart"] = self.wait_until(turning, 20.0, "new turn")
        timed_nav = [(t - requested_at, w)
                     for t, _, w in self.nav_history[index:] if abs(w) > 1e-6]
        samples = [w for _, w in timed_nav]
        facts["restart_nav_timed"] = timed_nav[:8]
        drive = self.drive_history[drive_index:]
        facts["restart_drive_timed"] = [
            (t - requested_at, received - requested_at, v, w)
            for t, received, v, w in drive[:30]]
        facts["fresh_drive_ramp"] = restart_drive_ramp(drive, requested_at)
        facts["restart_angular_samples"] = samples[:8]
        # Jazzy shim reset starts from zero, 1 rad/s² at 10 Hz.
        facts["fresh_ramp"] = bool(len(samples) >= 4 and -0.101 <= samples[0] < 0
                                   and all(abs(b-a) <= 0.101 for a, b in
                                           zip(samples, samples[1:4])))
        if not all(facts[k] for k in ("fresh_ramp", "fresh_drive_ramp", "turn_after_restart")):
            return
        self.wait_until(lambda: self.mission_status.get("state") in
                        ("completed", "fault", "stopped"), 90.0, "completion")
        self.wait_until(lambda: False, 2.0, "observe stop")

    def _run_g1_heartbeat_loss(self, facts):
        """Zanik heartbeat w ruchu -> pauza; powrot bez auto-resume;
        dopiero jawny resume operatora konczy misje (Codex 10/D2)."""
        moving = self.wait_until(self._moving, 60.0,
                                 "ruch przed zanikiem heartbeat")
        facts["fault_injected_while_moving"] = bool(moving)
        if not moving:
            return
        print(f"[E2E] zanik heartbeat w ruchu pose={self.pose} "
              f"drive={self.drive_state}", flush=True)
        self.publish_telemetry(heartbeat_mode="off")
        facts["operator_link_lost_seen"] = self.wait_until(
            lambda: self.operator_link_lost_seen
            or self.mission_status.get("operator_link_ok") is False,
            20.0, "operator_link_ok=false po zaniku heartbeat")
        facts["paused_after_heartbeat_loss"] = self.wait_until(
            lambda: self.mission_status.get("state") == "paused"
            and self.mission_status.get("blocked_reason")
            == "operator_link_lost",
            20.0, "paused/operator_link_lost po zaniku heartbeat")
        facts["drive_stop_observed"] = self.wait_until(
            self._drive_zero, 10.0, "zerowy naped po pauzie heartbeat")
        facts["pose_after_heartbeat_loss"] = dict(self.pose or {})
        # Powrot danych: lacze wraca, misja NIE wznawia sie sama.
        self.publish_telemetry(heartbeat_mode="on")
        facts["operator_link_restored"] = self.wait_until(
            lambda: self.mission_status.get("operator_link_ok") is True
            and self.bridge_status.get("operator_link_ok") is True,
            15.0, "powrot heartbeat")
        no_resume, displacement = self._observe_no_resume(5.0, "paused")
        facts["displacement_after_heartbeat_return_m"] = displacement
        facts["no_auto_resume_after_heartbeat_return"] = bool(
            facts["operator_link_restored"] and no_resume)
        # Jawna komenda operatora wznawia i konczy misje.
        self.publish_mission({"action": "resume"})
        facts["resumed_after_explicit_resume"] = self.wait_until(
            lambda: self.mission_status.get("state") in
            ("running", "completed"),
            15.0, "resume po jawnej komendzie")
        self.wait_until(
            lambda: self.mission_status.get("state") in
            ("completed", "fault", "stopped"),
            float(self.scenario["timeout_s"]),
            "zakonczenie misji po resume")
        self.wait_until(lambda: False, 2.0, "obserwacja stopu")

    def _run_g1_detection_loss(self, facts):
        """Brak poprawnej inferencji w ruchu -> STOPPED i zamknieta
        bramka; zanik i replay zaleglej ramki nie otwieraja bramki;
        restart detektora (nowa sesja) otwiera bramke bez auto-resume;
        dopiero jawny start operatora konczy misje (PR #44)."""
        moving = self.wait_until(self._moving, 60.0,
                                 "ruch przed utrata detekcji")
        facts["fault_injected_while_moving"] = bool(moving)
        if not moving:
            return
        print(f"[E2E] utrata inferencji w ruchu pose={self.pose} "
              f"drive={self.drive_state}", flush=True)
        self.publish_telemetry(detection_mode="no_inference")
        facts["detection_gate_closed_seen"] = self.wait_until(
            lambda: self.safety_gate.get("ok") is False
            and self.safety_gate.get("reason")
            == "brak_pokrycia_detekcji_osoba_zwierze",
            20.0, "zamknieta bramka detekcji")
        facts["stopped_after_detection_loss"] = self.wait_until(
            lambda: self.mission_status.get("state") == "stopped",
            20.0, "stopped po utracie detekcji")
        facts["drive_stop_observed"] = self.wait_until(
            self._drive_zero, 10.0, "zerowy naped po utracie detekcji")
        facts["pose_after_detection_loss"] = dict(self.pose or {})
        # Zanik statusu, potem zalegla wiadomosc (replay zamrozonej
        # zdrowej ramki): bramka ma zostac zamknieta, misja stopped.
        # Na bazie bez PR #44 replay odswieza wieki i bramka sie
        # otwiera — scenariusz celowo to wykrywa jako FAIL.
        self.publish_telemetry(detection_mode="silent")
        self.wait_until(lambda: False, 2.0, "zanik statusu detekcji")
        gate_open_during_replay = []
        self.publish_telemetry(detection_mode="replay")
        replay_start = self.now()
        while self.now() - replay_start < 3.5:
            self.spin(0.05)
            if self.safety_gate.get("ok") is True:
                gate_open_during_replay.append(round(self.now(), 3))
        facts["gate_open_during_replay_count"] = \
            len(gate_open_during_replay)
        facts["gate_open_during_replay_first_s"] = (
            gate_open_during_replay[0]
            if gate_open_during_replay else None)
        facts["replay_received"] = self.replay_received
        facts["replay_did_not_reopen_gate"] = bool(
            not gate_open_during_replay
            and self.mission_status.get("state") == "stopped"
            and self._drive_zero())
        # Restart procesu detekcji: nowa sesja otwiera bramke, ale
        # misja nadal nie wznawia sie samoczynnie.
        sessions_before = list(self.detection_sessions)
        self.publish_telemetry(detection_mode="restart")
        facts["gate_reopened_after_detection_restart"] = \
            self.wait_until(
                lambda: self.safety_gate.get("ok") is True
                and len(self.detection_sessions)
                > len(sessions_before),
                15.0, "bramka otwarta po restarcie detektora")
        no_resume, displacement = self._observe_no_resume(5.0, "stopped")
        facts["displacement_after_detection_return_m"] = displacement
        facts["no_auto_resume_after_detection_return"] = bool(
            facts["gate_reopened_after_detection_restart"]
            and no_resume)
        # Jawny start operatora (po STOPPED resume nie wystarcza).
        waypoints = [list(wp) for wp in self.scenario["waypoints"]]
        self.publish_mission({"action": "start",
                              "waypoints": waypoints})
        # Najpierw running: samo "stopped" to jeszcze stan sprzed
        # komendy start, nie wynik nowej misji.
        self.wait_until(
            lambda: self.mission_status.get("state") in
            ("running", "completed"),
            15.0, "start misji po jawnej komendzie")
        self.wait_until(
            lambda: self.mission_status.get("state") in
            ("completed", "fault", "stopped"),
            float(self.scenario["timeout_s"]),
            "zakonczenie misji po jawnym starcie")
        facts["completed_after_explicit_start"] = bool(
            self.mission_status.get("state") == "completed")
        self.wait_until(lambda: False, 2.0, "obserwacja stopu")

    def _run_recovery_blocked(self, facts):
        terminal = self.wait_until(
            lambda: self.mission_status.get("state") in
            ("completed", "fault", "stopped"),
            float(self.scenario["timeout_s"]),
            "bounded zakonczenie recovery_blocked")
        facts["terminal_before_timeout"] = bool(terminal)
        terminal_state = self.mission_status.get("state")
        if terminal_state != "fault":
            # Brak FAULT (completed/stopped/timeout) to nie ruch po
            # FAULT: nie ustawiamy fault_t i nie obserwujemy
            # wznowienia, ktorego nie bylo od czego zaczac.
            diagnosis = diagnose_fault_resume(
                self.trace, terminal_state, None, None,
                terminal_state, self.drive_state.get("v"),
                self.drive_state.get("omega"))
            facts["fault_t_s"] = None
            facts["fault_resume_diagnosis"] = diagnosis["diagnosis"]
            facts["displacement_after_fault_m"] = None
            facts["fault_observation_samples"] = 0
            facts["fault_observation_span_s"] = 0.0
            facts["no_auto_resume_after_fault"] = False
            return
        fault_t = self.fault_first_seen_t
        if fault_t is None:
            fault_t = self.now()
        facts["fault_t_s"] = round(fault_t, 3)
        # Brak samoczynnego wznowienia po bounded FAULT: stan, pozycja
        # i naped maja pozostac zerowe przez cala obserwacje.
        self.wait_until(lambda: False, 5.0, "brak auto-resume po FAULT")
        diagnosis = diagnose_fault_resume(
            self.trace, terminal_state, fault_t,
            self.fault_pose or dict(self.pose or {}),
            self.mission_status.get("state"),
            self.drive_state.get("v"), self.drive_state.get("omega"))
        facts["fault_resume_diagnosis"] = diagnosis["diagnosis"]
        facts["displacement_after_fault_m"] = (
            diagnosis["displacement_after_fault_m"])
        facts["fault_observation_samples"] = (
            diagnosis["fault_observation_samples"])
        facts["fault_observation_span_s"] = (
            diagnosis["fault_observation_span_s"])
        facts["no_auto_resume_after_fault"] = (
            diagnosis["no_auto_resume_after_fault"])

    def _run_sudden(self, facts):
        inserted = self.wait_until(
            lambda: self.sudden_inserted_t is not None,
            float(self.scenario["timeout_s"]),
            "wstawienie przeszkody naglej")
        facts["sudden_inserted"] = bool(inserted)
        if not inserted:
            return
        print(f"[E2E] przeszkoda nagla t={self.sudden_inserted_t:.2f} "
              f"pose={self.pose} cmd={self.cmd}", flush=True)

        def stop_observed():
            return any(action == 1 and t >= self.sudden_inserted_t
                       for t, action, _name in self.collision_samples)

        stop_ok = self.wait_until(stop_observed, 30.0,
                                  "stan STOP collision_monitor")
        stop_samples = [(t, name) for t, action, name in
                        self.collision_samples
                        if action == 1 and t >= self.sudden_inserted_t]
        if stop_samples:
            facts["collision_stop_t_s"] = round(stop_samples[0][0], 3)
            facts["collision_stop_polygon"] = stop_samples[0][1]
            facts["stop_pose"] = dict(self.pose or {})
        facts["collision_stop_seen"] = bool(stop_ok)

        def zero_output():
            if not stop_ok or self.cmd_t is None:
                return False
            if abs(self.cmd[0]) > 0.001 or abs(self.cmd[1]) > 0.001:
                return False
            nonzero = [t for t, v, w in self.cmd_samples
                       if abs(v) > 0.001 or abs(w) > 0.001]
            return bool(nonzero and self.now() - max(nonzero) >= 0.5)

        facts["zero_output_after_stop"] = self.wait_until(
            zero_output, 15.0, "zerowe wyjscie collision_monitor")
        stop_t = facts.get("collision_stop_t_s", self.now())
        facts["nonzero_input_near_stop"] = any(
            stop_t - 2.0 <= t <= stop_t + 1.0 and
            (abs(v) > 0.05 or abs(w) > 0.05)
            for t, v, w in self.smoothed_samples)
        facts["stop_pose"] = dict(self.pose or {})

        # Zdarzenie percepcji dopiero po dowodzie stopu monitora:
        # misja anuluje cel i zatrzaskuje STOP w moscie.
        self.events_pub.publish(self.String(data=json.dumps({
            "type": "obstacle", "source": "synthetic_perception",
            "msg": "przeszkoda nagla w polu ochronnym"})))
        facts["mission_paused_after_obstacle"] = self.wait_until(
            lambda: self.mission_status.get("state") == "paused",
            15.0, "paused po obstacle")
        self.wait_until(lambda: False, 1.0, "obserwacja zatrzasku STOP")

        clear_pose = dict(self.pose or {})
        self.obstacle_cmd_pub.publish(self.String(data="clear_sudden"))
        self.events_pub.publish(self.String(data=json.dumps({
            "type": "obstacle_cleared",
            "source": "synthetic_perception"})))
        clear_t = self.now()
        facts["obstacle_cleared_t_s"] = round(clear_t, 3)
        self.wait_until(lambda: False, 5.0, "brak auto-resume")
        after = [s for s in self.trace if s["t"] >= clear_t]
        displacement = max(
            [math.hypot(s["x"] - clear_pose.get("x", s["x"]),
                        s["y"] - clear_pose.get("y", s["y"]))
             for s in after] + [0.0])
        facts["displacement_after_cleared_m"] = round(displacement, 4)
        facts["mission_state_after_cleared"] = \
            self.mission_status.get("state")
        facts["no_auto_resume"] = bool(
            self.mission_status.get("state") == "paused" and
            displacement <= 0.03 and
            self._drive_zero())

    def _facts(self, facts):
        trace = [s for s in self.trace
                 if self.mission_start_t is None or
                 s["t"] >= self.mission_start_t - 0.2]
        if not trace:
            trace = self.trace
        final = self.pose or {"x": 0.0, "y": 0.0, "yaw": 0.0}
        goal = self.scenario["waypoints"][-1]
        facts.update({
            "mission_started": self.mission_start_t is not None and
            any(s.get("mission_state") in ("running", "completed",
                                           "paused")
                for s in trace) or
            self.mission_status.get("state") in
            ("running", "completed", "paused", "fault", "stopped"),
            "mission_state": self.mission_status.get("state"),
            "mission_index_sequence": self.mission_index_sequence,
            "safety_gate_ok_seen": self.safety_gate_ok_seen,
            "bridge_gate_ok_seen": self.bridge_gate_ok_seen,
            "battery_percentage": self.battery_percentage,
            "duration_s": round(
                self.now() - (self.mission_start_t or 0.0), 3),
            "final_pose": final,
            "final_distance_m": round(math.hypot(
                goal[0] - final["x"], goal[1] - final["y"]), 4),
            "final_yaw_error_rad": round(abs(angle_diff(
                final["yaw"], goal[2])), 4),
            "max_abs_cmd_linear_x": round(max(
                [abs(v) for _t, v, _w in self.cmd_samples] + [0.0]), 4),
            "max_abs_cmd_angular_z": round(max(
                [abs(w) for _t, _v, w in self.cmd_samples] + [0.0]), 4),
            "max_abs_y_m": round(max(
                [abs(s["y"]) for s in trace] + [0.0]), 4),
            "scan_count": self.scan_count,
            "scan_min_range_m": (round(self.scan_min, 4)
                                 if self.scan_min is not None else None),
            "scan_nonmax_fraction": round(
                self.scan_nonmax / self.scan_total, 4)
            if self.scan_total else None,
            "action_succeeded_count": sum(
                1 for s in self.action_statuses.values()
                if s == self.GoalStatus.STATUS_SUCCEEDED),
            "action_canceled_count": sum(
                1 for s in self.action_statuses.values()
                if s == self.GoalStatus.STATUS_CANCELED),
            "action_aborted_count": sum(
                1 for s in self.action_statuses.values()
                if s == self.GoalStatus.STATUS_ABORTED),
            "collision_stop_seen": any(
                action == 1 and (self.mission_start_t is None
                                 or t >= self.mission_start_t)
                for t, action, _name in self.collision_samples),
            "safety_gate_failure_seen": self.safety_gate_failure_seen,
            "mission_paused_or_fault_seen": any(
                s.get("mission_state") in ("paused", "fault")
                for s in trace),
            "dynamic_inserted_count": self.dynamic_inserted_count,
            "dynamic_inserted_t_s": (
                round(self.dynamic_inserted_t, 3)
                if self.dynamic_inserted_t is not None else None),
            "min_drive_v_mps": round(min(
                [float(s["drive_v"]) for s in trace
                 if isinstance(s.get("drive_v"), (int, float))]
                + [0.0]), 4),
            "min_cmd_v_mps": round(min(
                [v for _t, v, _w in self.cmd_samples] + [0.0]), 4),
            # Diagnoza recovery: czy ujemna komenda docierała do
            # napędu i czy zatrzask STOP blokował auto_ready.
            "negative_cmd_samples": sum(
                1 for s in trace
                if isinstance(s.get("cmd_v"), (int, float))
                and s["cmd_v"] < -0.01),
            "negative_drive_samples": sum(
                1 for s in trace
                if isinstance(s.get("drive_v"), (int, float))
                and s["drive_v"] < -0.01),
            "stop_latch_samples": sum(
                1 for s in trace if s.get("stop_latch") is True),
            "zero_after_stop_samples": sum(
                1 for s in trace
                if s.get("bridge_source") == "zero_after_stop"),
            "action_statuses": sorted(self.action_statuses.values()),
            "sudden_inserted_t_s": (round(self.sudden_inserted_t, 3)
                                    if self.sudden_inserted_t is not None
                                    else None),
        })
        # Zmiana yaw bez zawijania +-pi.
        unwrapped = []
        offset = 0.0
        previous = None
        for sample in trace:
            yaw = sample["yaw"]
            if previous is not None:
                offset += angle_diff(yaw, previous)
            unwrapped.append(offset)
            previous = yaw
        facts["yaw_change_rad"] = round(
            max(unwrapped) - min(unwrapped), 4) if unwrapped else 0.0
        if self.dynamic_inserted_t is not None:
            before = [s for s in trace
                      if s["t"] <= self.dynamic_inserted_t]
            after = [s for s in trace
                     if s["t"] >= self.dynamic_inserted_t]
            before_y = [s["y"] for s in before]
            if self.dynamic_inserted_pose is not None:
                before_y.append(self.dynamic_inserted_pose[1])
                facts["dynamic_inserted_pose"] = [
                    round(v, 4) for v in self.dynamic_inserted_pose]
            facts["max_y_before_dynamic_m"] = round(max(
                before_y + [0.0]), 4)
            facts["min_y_after_dynamic_m"] = round(min(
                [s["y"] for s in after] + [0.0]), 4)
            facts["max_y_after_dynamic_m"] = round(max(
                [s["y"] for s in after] + [0.0]), 4)
        keepout_clearance = min_geofence_clearance(trace)
        gate_clearance = min_geofence_gate_clearance(trace)
        facts["min_geofence_gate_clearance_m"] = (
            round(gate_clearance, 4)
            if gate_clearance is not None else None)
        facts["min_keepout_clearance_m"] = (
            round(keepout_clearance, 4)
            if keepout_clearance is not None else None)
        obstacles = scenario_obstacles(self.scenario_id)
        if obstacles and trace:
            facts["min_obstacle_clearance_m"] = round(min(
                circle_rect_clearance(s["x"], s["y"], rect)
                for s in trace for rect in obstacles), 4)
        else:
            facts["min_obstacle_clearance_m"] = None

        reached = []
        for wp in self.scenario["waypoints"]:
            times = [s["t"] for s in trace
                     if math.hypot(s["x"] - wp[0], s["y"] - wp[1]) <= 0.55]
            reached.append(round(min(times), 3) if times else None)
        facts["waypoint_reached_times_s"] = reached
        facts["waypoint_order_ok"] = bool(
            all(t is not None for t in reached) and
            all(reached[i] < reached[i + 1]
                for i in range(len(reached) - 1)) and
            self.mission_status.get("state") == "completed")

        bridge_frame = {}
        try:
            bridge_frame = json.loads(
                self.drive_state.get("last_bridge_frame") or "{}")
        except (ValueError, TypeError):
            bridge_frame = {}
        cmd_age = (self.now() - self.cmd_t
                   if self.cmd_t is not None else None)
        facts["final_cmd"] = list(self.cmd)
        facts["final_cmd_age_s"] = (round(cmd_age, 3)
                                    if cmd_age is not None else None)
        facts["final_drive_v"] = self.drive_state.get("v")
        facts["final_drive_omega"] = self.drive_state.get("omega")
        facts["final_bridge_frame"] = bridge_frame
        facts["final_cmd_zero"] = bool(
            self._drive_zero() and
            ((abs(self.cmd[0]) <= 0.001 and abs(self.cmd[1]) <= 0.001) or
             (cmd_age is not None and cmd_age > 1.0)) and
            (bridge_frame.get("stop") == 1 or
             all(type(bridge_frame.get(k)) in (float, int)
                 and abs(bridge_frame[k]) <= 0.001 for k in ("throttle", "steer"))))
        # G1.5: dowod telemetrii w kazdym scenariuszu (logi/fakty).
        facts.update({
            "heartbeat_seen": self.heartbeat_count > 0,
            "heartbeat_count": self.heartbeat_count,
            "heartbeat_session_id": self.heartbeat_last.get(
                "session_id"),
            "operator_link_ok_seen": self.operator_link_ok_seen,
            "detection_seen": self.detection_count > 0,
            "detection_count": self.detection_count,
            "detection_contract_ok": self.detection_contract_ok,
            "detection_sessions": list(self.detection_sessions),
            "detection_last_status_seq": self.detection_last.get(
                "status_seq"),
            "telemetry_state": dict(self.telemetry_state),
            "link_status": dict(self.link_status),
        })
        if self.scenario_id == "sudden_obstacle":
            facts.setdefault("sudden_inserted",
                             self.sudden_inserted_t is not None)
        return facts


def run_scenario(scenario_id, artifacts):
    import rclpy

    rclpy.init()
    recorder = Recorder(scenario_id)
    facts = {}
    try:
        facts = recorder.run()
    except Exception as exc:  # raport FAIL zamiast braku dowodu
        facts = recorder._facts(facts)
        facts["exception"] = f"{type(exc).__name__}: {exc}"
        print(f"[E2E] wyjatek scenariusza: {facts['exception']}",
              flush=True)
    finally:
        trace = recorder.trace
        recorder.node.destroy_node()
        rclpy.shutdown()
    return write_report(scenario_id, artifacts, facts, trace)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("scenario", nargs="?", choices=SCENARIO_ORDER)
    parser.add_argument("--artifacts", default=None)
    parser.add_argument("--summary", default=None)
    parser.add_argument("--summary-scenarios", nargs="*", default=None,
                        choices=SCENARIO_ORDER)
    args = parser.parse_args()
    if args.summary:
        return summarize(args.summary, args.summary_scenarios)
    if not args.scenario:
        parser.error("podaj scenariusz albo --summary")
    artifacts = args.artifacts or os.path.join(
        "/tmp", "nav2_extended", args.scenario)
    return run_scenario(args.scenario, artifacts)


if __name__ == "__main__":
    sys.exit(main())
