#!/usr/bin/env python3
"""Syntetyczny pojazd do testow Nav2 E2E (bez fizycznego UGV).

Tryby napedu:
- direct: calkuje /cmd_vel (historyczny test prosty Q2);
- esp32_pty: prawdziwy ugv_bridge laczy sie przez PTY z istniejacym
  MockEsp32 (sim/mock_esp32.py). Most egzekwuje bramke AUTO i zatrzask
  STOP, mock egzekwuje armed/RC/AUTO, PATROL_LIMIT i timeout SBC.
  Pozycja pojazdu pochodzi z kinematyki mocka, telemetria RPM/vbat
  wraca do mostu, wiec /ugv/status i /battery_state publikuje most.

/scan jest raycastem tej samej geometrii prostokatow, ktora trafia
do mapy statycznej. Przeszkoda nagla jest wstawiana dopiero po
przekroczeniu triggera w ruchu i moze zostac usunieta komenda
/synthetic/obstacle_cmd="clear_sudden" (dowod braku auto-resume).

G1.5 (tryb esp32_pty): syntetyczny panel operatora publikuje
heartbeat /ugv/operator_heartbeat (Codex 10), a syntetyczny detektor
status /ugv/detection_status wg kontraktu PR #44
(docs/G1_FRESHNESS.md). Bez nich bramki produkcyjne misji/mostu sa
zamkniete i SIL nie startuje — to zamierzone fail-closed, nie blad
harnessu. Tryby awarii (zanik/powrot danych) ustawia runner komenda
/synthetic/telemetry_cmd JSON {"heartbeat_mode": "on|off",
"detection_mode": "healthy|silent|stale_capture|no_inference|
errors|unavailable|replay|restart"}; biezacy stan zrodel publikuje
/synthetic/telemetry_state do logow/faktow runnera.
"""
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
for _path in (HERE, os.path.join(ROOT, "sim")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import rclpy  # noqa: E402
from geometry_msgs.msg import TransformStamped, Twist  # noqa: E402
from nav_msgs.msg import Odometry  # noqa: E402
from rclpy.node import Node  # noqa: E402
from sensor_msgs.msg import BatteryState, LaserScan  # noqa: E402
from std_msgs.msg import String  # noqa: E402
from tf2_ros import TransformBroadcaster  # noqa: E402

from g1_telemetry import DetectionTelemetry, OperatorHeartbeat  # noqa: E402
from scenarios import TRACK_M, SCAN_BEAMS, SCAN_RANGE_MAX_M, raycast_ranges  # noqa: E402


class SyntheticVehicle(Node):
    def __init__(self):
        super().__init__("synthetic_vehicle")
        self.declare_parameter("start_x", 0.0)
        self.declare_parameter("start_y", 0.0)
        self.declare_parameter("start_yaw", 0.0)
        self.declare_parameter("static_obstacles_json", "[]")
        self.declare_parameter("sudden_obstacle_json", "")
        self.declare_parameter("sudden_trigger_x", 1.0e9)
        self.declare_parameter("dynamic_obstacles_json", "[]")
        self.declare_parameter("drive_mode", "direct")
        self.declare_parameter("pty_link", "/tmp/nav2_e2e_esp32")
        self.declare_parameter("publish_status", True)

        self.x = float(self.get_parameter("start_x").value)
        self.y = float(self.get_parameter("start_y").value)
        self.yaw = float(self.get_parameter("start_yaw").value)
        self.vx = self.wz = 0.0
        self.static_obstacles = [
            tuple(float(v) for v in rect)
            for rect in json.loads(
                self.get_parameter("static_obstacles_json").value or "[]")]
        sudden_raw = self.get_parameter("sudden_obstacle_json").value
        self.sudden_obstacle = (
            tuple(float(v) for v in json.loads(sudden_raw))
            if sudden_raw and sudden_raw != "[]" else None)
        self.sudden_trigger_x = float(
            self.get_parameter("sudden_trigger_x").value)
        self.turn_obstacle = None
        self.sudden_inserted = False
        self.sudden_inserted_at = None
        self.dynamic_obstacles = []
        for item in json.loads(
                self.get_parameter("dynamic_obstacles_json").value or "[]"):
            self.dynamic_obstacles.append({
                "rect": tuple(float(v) for v in item["rect"]),
                "trigger_x": float(item.get("trigger_x", -1.0e9)),
                "trigger_y": float(item.get("trigger_y", -1.0e9)),
                "inserted": False,
            })
        self.drive_mode = str(self.get_parameter("drive_mode").value)
        self.publish_status = bool(
            self.get_parameter("publish_status").value)
        self._last_tick = time.monotonic()
        self._last_telemetry = 0.0
        self._pty_master = None
        self._pty_slave = None
        self._pty_buffer = b""
        self.mock = None
        self.last_bridge_frame = None

        self.tf = TransformBroadcaster(self)
        self.scan_pub = self.create_publisher(LaserScan, "/scan", 10)
        self.odom_pub = self.create_publisher(
            Odometry, "/odom_filtered", 10)
        self.status_pub = self.create_publisher(String, "/ugv/status", 10)
        self.batt_pub = self.create_publisher(
            BatteryState, "/battery", 10)
        self.batt_state_pub = self.create_publisher(
            BatteryState, "/battery_state", 10)
        self.event_pub = self.create_publisher(
            String, "/synthetic/scenario_event", 10)
        self.drive_pub = self.create_publisher(
            String, "/synthetic/drive_state", 10)
        self.create_subscription(Twist, "/cmd_vel", self._cmd, 10)
        self.create_subscription(
            String, "/synthetic/obstacle_cmd", self._obstacle_cmd, 10)
        # G1.5: zrodla telemetrii panelu/detektora (tylko tor misji;
        # historyczny test prosty direct zostaje bez zmian).
        self.heartbeat = OperatorHeartbeat()
        self.detection = DetectionTelemetry()
        self.heartbeat_pub = self.create_publisher(
            String, "/ugv/operator_heartbeat", 10)
        self.detection_pub = self.create_publisher(
            String, "/ugv/detection_status", 10)
        self.telemetry_state_pub = self.create_publisher(
            String, "/synthetic/telemetry_state", 10)
        self.create_subscription(
            String, "/synthetic/telemetry_cmd", self._telemetry_cmd, 10)

        if self.drive_mode == "esp32_pty":
            self._setup_esp32_pty()
        elif self.drive_mode != "direct":
            raise ValueError(f"nieznany drive_mode={self.drive_mode!r}")

        self.create_timer(0.05, self._tick)    # 20 Hz TF/odom/naped
        self._scan_due = True  # 10 Hz, same pose and stamp as TF
        self.drive_sample_monotonic_s = None
        self.create_timer(0.1, self._drive_state)
        self.create_timer(0.5, self._status)   # tylko tryb direct
        if self.drive_mode == "esp32_pty":
            # Panel ~1 Hz aktywnosci operatora; 0,5 s daje zapas
            # wobec timeoutu SIL mostu (3 s, launch). Detektor
            # produkcyjny publikuje status co 1,0 s.
            self.create_timer(0.5, self._publish_heartbeat)
            self.create_timer(1.0, self._publish_detection)
            self._publish_heartbeat()
            self._publish_detection()
        self.get_logger().info(
            f"SyntheticVehicle: start=({self.x:.2f},{self.y:.2f},"
            f"{self.yaw:.2f}) drive={self.drive_mode} "
            f"static_obstacles={self.static_obstacles} "
            f"sudden={self.sudden_obstacle}@{self.sudden_trigger_x}")

    # --- ESP32 przez PTY -------------------------------------------------
    def _setup_esp32_pty(self):
        import pty
        import tty
        from mock_esp32 import MockEsp32

        self.mock = MockEsp32(max_speed=5.5, track=TRACK_M)
        self.mock.x, self.mock.y, self.mock.yaw = self.x, self.y, self.yaw
        self.mock.arm()
        self.mock.set_auto(True, time.monotonic())
        self._pty_master, self._pty_slave = pty.openpty()
        tty.setraw(self._pty_slave)
        os.set_blocking(self._pty_master, False)
        link = str(self.get_parameter("pty_link").value)
        try:
            os.unlink(link)
        except FileNotFoundError:
            pass
        os.symlink(os.ttyname(self._pty_slave), link)
        self.get_logger().info(
            f"MockEsp32 PTY: {link} -> {os.ttyname(self._pty_slave)} "
            "(armed, rc_ok, AUTO zadane; ready po swiezej zerowej ramce)")

    def _poll_bridge_frames(self, now):
        if self._pty_master is None:
            return
        try:
            while True:
                chunk = os.read(self._pty_master, 4096)
                if not chunk:
                    break
                self._pty_buffer += chunk
        except BlockingIOError:
            pass
        except OSError as exc:
            self.get_logger().warn(f"PTY read: {exc}")
            return
        while b"\n" in self._pty_buffer:
            line, self._pty_buffer = self._pty_buffer.split(b"\n", 1)
            text = line.decode(errors="ignore").strip()
            if text:
                self.last_bridge_frame = text
                self.mock.feed(text, now)

    def _send_telemetry(self, now):
        if self._pty_master is None or now - self._last_telemetry < 0.1:
            return
        self._last_telemetry = now
        wheel_radius = 0.0825
        track = TRACK_M
        v_left = self.vx - self.wz * track / 2.0
        v_right = self.vx + self.wz * track / 2.0

        def rpm(speed):
            return speed / (2.0 * math.pi * wheel_radius) * 60.0

        tel = self.mock.telemetry()
        tel.update({
            "rpm_fl": rpm(v_left), "rpm_rl": rpm(v_left),
            "rpm_fr": rpm(v_right), "rpm_rr": rpm(v_right),
            # 10S: 40.2 V = 85% wg profilu mostu, powyzej rezerwy 30%.
            "vbat_f": 40.2, "vbat_r": 40.2,
            "x": self.x, "y": self.y, "yaw": self.yaw,
        })
        try:
            os.write(self._pty_master,
                     (json.dumps(tel) + "\n").encode())
        except OSError as exc:
            self.get_logger().warn(f"PTY telemetry write: {exc}")

    # --- wejscia ----------------------------------------------------------
    def _cmd(self, msg):
        if self.drive_mode == "direct":
            self.vx = float(msg.linear.x)
            self.wz = float(msg.angular.z)

    def _obstacle_cmd(self, msg):
        if msg.data == "insert_turn_obstacle" and self.turn_obstacle is None:
            # World-fixed reflector outside the footprint and PolygonStop.
            x = self.x - 0.62 * math.cos(self.yaw)
            y = self.y - 0.62 * math.sin(self.yaw)
            self.turn_obstacle = (x - 0.045, y - 0.045, x + 0.045, y + 0.045)
            self._publish_event("turn_obstacle_inserted", rect=self.turn_obstacle)
        elif msg.data == "clear_turn_obstacle" and self.turn_obstacle is not None:
            self.turn_obstacle = None
            self._publish_event("turn_obstacle_cleared")
        if msg.data.strip() == "clear_sudden" and self.sudden_inserted:
            self.sudden_inserted = False
            self._publish_event("sudden_cleared")
            self.get_logger().info("Przeszkoda nagla usunieta ze skanu")

    # --- telemetria G1.5: heartbeat + detekcja -------------------------
    def _telemetry_cmd(self, msg):
        try:
            cmd = json.loads(msg.data)
        except (ValueError, TypeError):
            cmd = None
        if not isinstance(cmd, dict):
            self.get_logger().warn(
                f"/synthetic/telemetry_cmd: odrzucona ramka {msg.data!r}")
            return
        try:
            if "heartbeat_mode" in cmd:
                self.heartbeat.set_mode(str(cmd["heartbeat_mode"]))
            if "detection_mode" in cmd:
                self.detection.set_mode(str(cmd["detection_mode"]))
        except ValueError as exc:
            self.get_logger().warn(f"/synthetic/telemetry_cmd: {exc}")
            return
        self.get_logger().warn(
            "Telemetria SIL: heartbeat_mode="
            f"{self.heartbeat.mode} detection_mode={self.detection.mode} "
            f"detection_session={self.detection.session_id[:8]}")
        # Natychmiastowa publikacja po zmianie trybu: powrot danych
        # i bledy maja byc widoczne bez czekania na kolejny cykl.
        self._publish_heartbeat()
        self._publish_detection()
        self._publish_telemetry_state()

    def _publish_heartbeat(self):
        payload = self.heartbeat.next_payload(time.time())
        if payload is not None:
            self.heartbeat_pub.publish(
                String(data=json.dumps(payload)))
        self._publish_telemetry_state()

    def _publish_detection(self):
        # status_stamp_ns: czas ROS przed publikacja (kontrakt PR #44).
        stamp_ns = self.get_clock().now().nanoseconds
        payload = self.detection.next_payload(stamp_ns)
        if payload is not None:
            self.detection_pub.publish(
                String(data=json.dumps(payload)))
        self._publish_telemetry_state()

    def _publish_telemetry_state(self):
        self.telemetry_state_pub.publish(String(data=json.dumps({
            "heartbeat_mode": self.heartbeat.mode,
            "heartbeat_session_id": self.heartbeat.session_id,
            "heartbeat_seq": self.heartbeat.seq,
            "detection_mode": self.detection.mode,
            "detection_session_id": self.detection.session_id,
            "detection_seq": self.detection.seq,
        })))

    def _publish_event(self, kind, **extra):
        payload = {
            "type": kind, "x": self.x, "y": self.y, "yaw": self.yaw,
            "v": self.vx, "omega": self.wz,
            "obstacle": self.sudden_obstacle,
            "stamp": time.time(),
        }
        payload.update(extra)
        self.event_pub.publish(String(data=json.dumps(payload)))

    def active_obstacles(self):
        obstacles = list(self.static_obstacles)
        if self.turn_obstacle is not None:
            obstacles.append(self.turn_obstacle)
        if self.sudden_inserted and self.sudden_obstacle:
            obstacles.append(self.sudden_obstacle)
        obstacles.extend(item["rect"] for item in self.dynamic_obstacles
                         if item["inserted"])
        return obstacles

    # --- cykliczne --------------------------------------------------------
    def _tick(self):
        now = time.monotonic()
        dt = min(0.1, max(0.0, now - self._last_tick))
        self._last_tick = now
        self.drive_sample_monotonic_s = now
        if self.drive_mode == "esp32_pty":
            self._poll_bridge_frames(now)
            self.vx, self.wz = self.mock.step(now, dt)
            self.x, self.y, self.yaw = self.mock.x, self.mock.y, self.mock.yaw
            self._send_telemetry(now)
        else:
            self.yaw += self.wz * dt
            self.x += self.vx * math.cos(self.yaw) * dt
            self.y += self.vx * math.sin(self.yaw) * dt

        if (self.sudden_obstacle and not self.sudden_inserted
                and self.sudden_inserted_at is None
                and self.x >= self.sudden_trigger_x
                and abs(self.vx) > 0.03):
            self.sudden_inserted = True
            self.sudden_inserted_at = now
            self._publish_event("sudden_inserted")
            self.get_logger().warn(
                f"Przeszkoda nagla wstawiona przy x={self.x:.3f} "
                f"v={self.vx:.3f}: {self.sudden_obstacle}")

        for index, item in enumerate(self.dynamic_obstacles):
            if (not item["inserted"] and self.x >= item["trigger_x"]
                    and self.y >= item["trigger_y"]
                    and abs(self.vx) > 0.03):
                item["inserted"] = True
                self._publish_event(
                    "dynamic_inserted", index=index,
                    obstacle=item["rect"])
                self.get_logger().warn(
                    f"Blokada dynamiczna {index} wstawiona przy "
                    f"x={self.x:.3f} y={self.y:.3f} v={self.vx:.3f}: "
                    f"{item['rect']}")

        stamp = self.get_clock().now().to_msg()
        qz, qw = math.sin(self.yaw / 2), math.cos(self.yaw / 2)
        for parent, child, x, y, z, oz, ow in (
                ("map", "odom", 0.0, 0.0, 0.0, 0.0, 1.0),
                ("odom", "base_footprint", self.x, self.y, 0.0, qz, qw),
                ("base_footprint", "base_link", 0.0, 0.0, 0.2, 0.0, 1.0)):
            t = TransformStamped()
            t.header.stamp = stamp
            t.header.frame_id = parent
            t.child_frame_id = child
            t.transform.translation.x = float(x)
            t.transform.translation.y = float(y)
            t.transform.translation.z = float(z)
            t.transform.rotation.z = float(oz)
            t.transform.rotation.w = float(ow)
            self.tf.sendTransform(t)
        odom = Odometry()
        odom.header.stamp = stamp
        odom.header.frame_id = "odom"
        odom.child_frame_id = "base_footprint"
        odom.pose.pose.position.x = self.x
        odom.pose.pose.position.y = self.y
        odom.pose.pose.orientation.z = qz
        odom.pose.pose.orientation.w = qw
        odom.twist.twist.linear.x = self.vx
        odom.twist.twist.angular.z = self.wz
        self.odom_pub.publish(odom)

        if self._scan_due:
            self._scan(stamp)
        self._scan_due = not self._scan_due

    def _scan(self, stamp):
        scan = LaserScan()
        scan.header.stamp = stamp
        scan.header.frame_id = "base_link"
        scan.angle_min = -math.pi
        scan.angle_max = math.pi
        scan.angle_increment = 2 * math.pi / SCAN_BEAMS
        scan.range_min = 0.1
        scan.range_max = SCAN_RANGE_MAX_M
        scan.ranges = raycast_ranges(
            self.x, self.y, self.yaw, self.active_obstacles())
        scan.time_increment = 0.0
        scan.scan_time = 0.1
        self.scan_pub.publish(scan)

    def _drive_state(self):
        state = {
            "sample_monotonic_s": self.drive_sample_monotonic_s,
            "drive_mode": self.drive_mode,
            "x": self.x, "y": self.y, "yaw": self.yaw,
            "v": self.vx, "omega": self.wz,
            "sudden_inserted": self.sudden_inserted,
            "sudden_ever_inserted": self.sudden_inserted_at is not None,
            "dynamic_inserted_count": sum(
                1 for item in self.dynamic_obstacles if item["inserted"]),
            "last_bridge_frame": self.last_bridge_frame,
        }
        if self.mock is not None:
            state.update({
                "armed": self.mock.armed,
                "rc_ok": True,
                "auto_req": self.mock.auto_req,
                "auto_ready": self.mock.auto_ready,
                "fault": self.mock.fault,
                "stop_latch": self.mock.stop_latch,
                "cmd": self.mock.cmd,
            })
        self.drive_pub.publish(String(data=json.dumps(state)))

    def _status(self):
        if not self.publish_status:
            return
        self.status_pub.publish(String(data=json.dumps({
            "state": "ARMED", "armed": True, "auto": True,
            "rc_ok": True, "auto_ready": True,
            "telemetry_valid": True, "auto_gate_ok": True,
            "fault": False, "estop": False, "fs_guard": False,
            "timestamp": time.time()})))
        batt = BatteryState()
        batt.header.stamp = self.get_clock().now().to_msg()
        batt.percentage = 0.8
        batt.voltage = 40.2
        batt.present = True
        self.batt_pub.publish(batt)
        self.batt_state_pub.publish(batt)

    def destroy_node(self):
        if self.drive_mode == "esp32_pty":
            link = str(self.get_parameter("pty_link").value)
            try:
                os.unlink(link)
            except OSError:
                pass
        return super().destroy_node()


def main():
    rclpy.init()
    node = SyntheticVehicle()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
