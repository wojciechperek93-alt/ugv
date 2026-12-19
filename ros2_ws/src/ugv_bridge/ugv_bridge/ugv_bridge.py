#!/usr/bin/env python3
"""
UGV patrolowy — most ROS 2 <-> ESP32 (komputer pokładowy RK3588).

Subskrybuje /cmd_vel (geometry_msgs/Twist, z Nav2 albo teleop),
wysyła JSON po USB-Serial do ESP32, publikuje /odom i /battery_state
na podstawie telemetrii z płyt hoverboardowych.

Uruchomienie (ROS 2 Humble/Jazzy):
    pip install pyserial
    python3 ugv_bridge.py --ros-args -p port:=/dev/ttyACM0

Parametry do zmierzenia na pojeździe:
    wheel_radius (m), track_width (m, rozstaw kół lewo-prawo),
    max_speed (m/s przy komendzie 1.0)
ESP32 i tak ogranicza tryb AUTO do prędkości patrolowej — ten węzeł
nie jest jedynym zabezpieczeniem i nie ma nim być.
"""
import json
import math
import threading
import time

import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from rclpy.node import Node
from geometry_msgs.msg import TransformStamped
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from sensor_msgs.msg import BatteryState
from std_msgs.msg import String
from tf2_ros import TransformBroadcaster

try:
    import serial
except ImportError:
    serial = None


def valid_telemetry(tel):
    if not isinstance(tel, dict):
        return False
    for key in ("rpm_fl", "rpm_fr", "rpm_rl", "rpm_rr"):
        v = tel.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return False
        if not (-32768 <= v <= 32767):  # int16; też odrzuca 10**400
            return False
    for key in ("vbat_f", "vbat_r"):
        v = tel.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return False
        if not (0 <= v <= 60):
            return False
    return tel.get("fb_f") in (0, 1) and tel.get("fb_r") in (0, 1)


def twist_to_cmd(linear_x, angular_z, max_speed, track_width):
    """Twist -> (throttle, steer) ESP32, kinematyka differential drive.

    v_left = v - omega*track/2, v_right = v + omega*track/2;
    ESP32: speed = (L+R)/2, steer = (R-L)/2, normalizacja przez max_speed.
    ESP32 dodatkowo ogranicza AUTO do PATROL_LIMIT komendy.
    """
    if not (math.isfinite(linear_x) and math.isfinite(angular_z)):
        return None
    throttle = linear_x / max_speed
    steer = angular_z * track_width / (2.0 * max_speed)
    return (max(-1.0, min(1.0, throttle)), max(-1.0, min(1.0, steer)))


def arbitrate(now, teleop, teleop_t, nav, nav_t,
              teleop_timeout=0.5, cmd_timeout=0.4):
    """Arbitraż /cmd_vel: teleop ma priorytet, potem Nav2, potem STOP.

    Zwraca ((throttle, steer), stop, zrodlo). Brak świeżego źródła =
    jawny stop=1 (kontrakt ESP32: kasuje gotowość AUTO).
    """
    if teleop is not None and now - teleop_t <= teleop_timeout:
        return teleop, 0, "teleop"
    if nav is not None and now - nav_t <= cmd_timeout:
        return nav, 0, "nav"
    return (0.0, 0.0), 1, "stop"


def stop_reason(tel, tel_age, source):
    """Przyczyna blokady napędu do /ugv/status (None = napęd dostępny)."""
    if tel is None or tel_age > 1.0:
        return "brak telemetrii ESP32"
    if tel.get("estop"):
        return "E-STOP"
    if tel.get("fault"):
        return "FAULT (re-arm wymagany)"
    if not tel.get("rc_ok"):
        return "brak RC"
    if not tel.get("armed"):
        return "rozbrojony (CH5)"
    if not tel.get("auto"):
        return "tryb MANUAL (CH4) - AUTO zablokowane bramką RC"
    if not (tel.get("fb_f") and tel.get("fb_r")):
        return "brak feedbacku płyty EFeru"
    if source == "stop":
        return "brak świeżego /cmd_vel"
    return None


class UgvBridge(Node):
    def __init__(self):
        super().__init__("ugv_bridge")
        self.declare_parameter("port", "/dev/ttyACM0")
        self.declare_parameter("baud", 115200)
        self.declare_parameter("wheel_radius", 0.0825)  # koło 6,5"
        self.declare_parameter("track_width", 0.55)     # ZMIERZ
        self.declare_parameter("max_speed", 5.5)        # m/s ~20 km/h
        self.declare_parameter("cmd_timeout", 0.4)
        self.declare_parameter("teleop_timeout", 0.5)
        for w in ("fl", "fr", "rl", "rr"):
            self.declare_parameter(f"sign_{w}", 1)  # kalibracja znaku RPM koła
        
        self.wheel_r = self.get_parameter("wheel_radius").value
        self.track = self.get_parameter("track_width").value
        self.max_speed = self.get_parameter("max_speed").value

        if serial is None:
            raise RuntimeError("Brak pyserial: pip install pyserial")
        if not all(math.isfinite(v) and v > 0
                   for v in (self.max_speed, self.track, self.wheel_r)):
            raise ValueError("max_speed/track_width/wheel_radius muszą być > 0")
        self.ser = serial.Serial(
            self.get_parameter("port").value,
            self.get_parameter("baud").value,
            timeout=0.1, write_timeout=0.2,
        )

        self.cmd = None; self.cmd_time = 0.0
        self.teleop = None; self.teleop_time = 0.0
        self.last_tel = None; self.last_tel_time = 0.0
        self.source = "stop"
        self.x = self.y = self.yaw = 0.0
        self.last_odom_t = time.monotonic()

        self.create_subscription(Twist, "/cmd_vel", self.on_cmd_vel, 10)
        self.create_subscription(Twist, "/cmd_vel_teleop",
                                 self.on_teleop, 10)
        self.status_pub = self.create_publisher(String, "/ugv/status", 10)
        self.diag_pub = self.create_publisher(
            DiagnosticArray, "/diagnostics", 10)
        self.create_timer(0.5, self.publish_status)
        self.odom_pub = self.create_publisher(Odometry, "/odom", 10)
        self.bat_pub = self.create_publisher(BatteryState, "/battery_state", 10)
        self.create_timer(0.05, self.send_cmd)  # 20 Hz, failsafe ESP32 = 500 ms

        self.ser_lock = threading.Lock()
        self.tf_broadcaster = TransformBroadcaster(self)
        threading.Thread(target=self.read_telemetry, daemon=True).start()
        self.get_logger().info("UGV bridge gotowy")

    def on_cmd_vel(self, msg: Twist):
        # NaN/inf odrzucamy w całości: min/max z NaN potrafi dać 100% komendy.
        cmd = twist_to_cmd(msg.linear.x, msg.angular.z,
                           self.max_speed, self.track)
        if cmd is None:  # NaN/inf: STOP od razu, nie kontynuuj poprzedniej
            self.get_logger().warn("cmd_vel: NaN/inf, stop",
                                   throttle_duration_sec=5.0)
            self.cmd = None
            self.cmd_time = 0.0
            return
        self.cmd = cmd
        self.cmd_time = time.monotonic()

    def on_teleop(self, msg: Twist):
        cmd = twist_to_cmd(msg.linear.x, msg.angular.z,
                           self.max_speed, self.track)
        if cmd is None:
            self.teleop = (0.0, 0.0)
        else:
            self.teleop = cmd
        self.teleop_time = time.monotonic()

    def publish_status(self):
        age = time.monotonic() - self.last_tel_time if self.last_tel else 999
        reason = stop_reason(self.last_tel, age, self.source)
        status = {"state": (self.last_tel or {}).get("state", "NO_TELEMETRY"),
                  "source": self.source, "stop_reason": reason,
                  "telemetry_age_s": round(age, 2),
                  "armed": bool((self.last_tel or {}).get("armed")),
                  "auto": bool((self.last_tel or {}).get("auto"))}
        msg = String(); msg.data = json.dumps(status)
        self.status_pub.publish(msg)
        diag = DiagnosticArray()
        diag.header.stamp = self.get_clock().now().to_msg()
        st = DiagnosticStatus()
        st.name = "ugv_bridge"
        st.level = DiagnosticStatus.OK if reason is None else DiagnosticStatus.WARN
        st.message = reason or "napęd dostępny"
        st.values = [KeyValue(key=k, value=str(v)) for k, v in status.items()]
        diag.status = [st]
        self.diag_pub.publish(diag)

    def send_cmd(self):
        # brak świeżego /cmd_vel przez 0,4 s -> wyślij stop
        (throttle, steer), stop, self.source = arbitrate(
            time.monotonic(), self.teleop, self.teleop_time,
            self.cmd, self.cmd_time,
            self.get_parameter("teleop_timeout").value,
            self.get_parameter("cmd_timeout").value)
        line = json.dumps({"throttle": throttle, "steer": steer,
                           "stop": stop}, separators=(",", ":")) + "\n"
        try:
            with self.ser_lock:
                self.ser.write(line.encode())
        except Exception as exc:  # port zniknął (restart ESP32)
            # Jeden właściciel portu (wątek odczytu): zapis tylko zgłasza
            # potrzebę reconnectu, nie zamyka portu równolegle z read.
            self.get_logger().warn(f"Serial write: {exc}", throttle_duration_sec=5.0)
            self.need_reconnect = True

    def reconnect(self):
        # ESP32 po restarcie wraca jako ten sam /dev/ttyACMx — otwórz port
        # od nowa, inaczej most jest martwy do restartu węzła.
        with self.ser_lock:
            self._reconnect_locked()

    def _reconnect_locked(self):
        try:
            self.ser.close()
        except Exception:
            pass
        try:
            self.ser = serial.Serial(
                self.get_parameter("port").value,
                self.get_parameter("baud").value, timeout=0.1,
                write_timeout=0.2)
            self.get_logger().info("Serial: połączono ponownie")
        except Exception as exc:
            self.get_logger().warn(f"Serial reconnect: {exc}",
                                   throttle_duration_sec=5.0)
            time.sleep(1.0)

    def read_telemetry(self):
        while rclpy.ok():
            if getattr(self, "need_reconnect", False):
                self.need_reconnect = False
                self.reconnect()
            try:
                raw = self.ser.readline(4096).decode(errors="ignore").strip()
                if not raw.startswith("{"):
                    continue
                tel = json.loads(raw)
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                # Błąd danych != awaria portu: nie reconnectuj, tylko zgłoś.
                self.get_logger().warn(f"Telemetria: zła ramka ({exc})",
                                       throttle_duration_sec=5.0)
                continue
            except Exception:
                self.reconnect()  # bez tego: ciasna pętla 100% CPU na martwym porcie
                continue
            if not valid_telemetry(tel):
                self.get_logger().warn("Telemetria: zły schemat/wartości",
                                       throttle_duration_sec=5.0)
                continue
            self.last_tel = tel
            self.last_tel_time = time.monotonic()
            try:
                self.publish_odom(tel)
                self.publish_battery(tel)
            except Exception as exc:  # zła telemetria nie zabija wątku
                self.get_logger().warn(f"Telemetria: {exc}",
                                       throttle_duration_sec=5.0)

    def publish_odom(self, tel):
        # Stare RPM po odpięciu płyty NIE mogą dalej całkować pozycji.
        if not (tel.get("fb_f") and tel.get("fb_r")):
            self.last_odom_t = time.monotonic()
            return
        # RPM kół -> prędkości liniowe stron (średnia przód/tył)
        def rpm_to_ms(rpm):
            return rpm * 2 * math.pi * self.wheel_r / 60.0

        s = {w: (1 if self.get_parameter(f"sign_{w}").value >= 0 else -1)
             for w in ("fl", "fr", "rl", "rr")}
        v_left = rpm_to_ms((s["fl"] * tel["rpm_fl"] + s["rl"] * tel["rpm_rl"]) / 2)
        v_right = rpm_to_ms((s["fr"] * tel["rpm_fr"] + s["rr"] * tel["rpm_rr"]) / 2)
        v = (v_left + v_right) / 2
        omega = (v_right - v_left) / self.track

        now = time.monotonic()
        dt = now - self.last_odom_t
        self.last_odom_t = now
        if 0 < dt < 1.0:
            self.yaw = math.atan2(math.sin(self.yaw + omega * dt),
                                  math.cos(self.yaw + omega * dt))
            self.x += v * math.cos(self.yaw) * dt
            self.y += v * math.sin(self.yaw) * dt

        msg = Odometry()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = "odom"
        msg.child_frame_id = "base_link"
        msg.pose.pose.position.x = self.x
        msg.pose.pose.position.y = self.y
        msg.pose.pose.orientation.z = math.sin(self.yaw / 2)
        msg.pose.pose.orientation.w = math.cos(self.yaw / 2)
        msg.twist.twist.linear.x = v
        msg.twist.twist.angular.z = omega
        # Kowariancje orientacyjne do fuzji z IMU (robot_localization);
        # skid-steer ślizga się, więc yaw jest niepewny.
        msg.pose.covariance[0] = msg.pose.covariance[7] = 0.05
        msg.pose.covariance[35] = 0.2
        msg.twist.covariance[0] = 0.05
        msg.twist.covariance[35] = 0.2
        self.odom_pub.publish(msg)
        tf = TransformStamped()
        tf.header = msg.header
        tf.child_frame_id = "base_link"
        tf.transform.translation.x = self.x
        tf.transform.translation.y = self.y
        tf.transform.rotation.z = msg.pose.pose.orientation.z
        tf.transform.rotation.w = msg.pose.pose.orientation.w
        self.tf_broadcaster.sendTransform(tf)

    def publish_battery(self, tel):
        msg = BatteryState()
        msg.header.stamp = self.get_clock().now().to_msg()
        # Napięcie tylko ze świeżej płyty; stara wartość udawałaby stan pakietu.
        if tel.get("fb_f"):
            msg.voltage = float(tel.get("vbat_f", 0.0))
        elif tel.get("fb_r"):
            msg.voltage = float(tel.get("vbat_r", 0.0))
        else:
            msg.voltage = 0.0
        # 12S: 36 V = pusto, 50,4 V = pełno (orientacyjnie, bez obciążenia)
        msg.percentage = max(0.0, min(1.0, (msg.voltage - 36.0) / 14.4))
        msg.present = msg.voltage > 1.0
        self.bat_pub.publish(msg)


def main():
    rclpy.init()
    node = UgvBridge()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
