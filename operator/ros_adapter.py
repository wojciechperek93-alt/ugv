"""Adapter real: ROS 2 /ugv/status -> status panelu, teleop -> /cmd_vel_teleop.
Bez rclpy/ROS 2 zwraca available=False — panel pokazuje unavailable,
nie udaje danych pojazdu."""
import json, time
try:
    import rclpy
    from std_msgs.msg import String
    from geometry_msgs.msg import Twist
    HAS_ROS = True
except Exception:
    HAS_ROS = False


class RosAdapter:
    def __init__(self):
        self.last, self.last_t = None, 0.0
        self.node = None
        if not HAS_ROS:
            return
        rclpy.init(args=None)
        self.node = rclpy.create_node("ugv_operator_panel")
        self.pub = self.node.create_publisher(Twist, "/cmd_vel_teleop", 10)
        self.node.create_subscription(String, "/ugv/status", self._on_status, 10)
        import threading
        threading.Thread(target=rclpy.spin, args=(self.node,), daemon=True).start()

    def _on_status(self, msg):
        try:
            self.last, self.last_t = json.loads(msg.data), time.monotonic()
        except Exception:
            pass

    def status(self):
        if not HAS_ROS:
            return {"available": False, "demo": False,
                    "stop_reason": "ROS 2 niedostępne na tym komputerze"}
        if self.last is None or time.monotonic() - self.last_t > 2.0:
            return {"available": False, "demo": False,
                    "stop_reason": "brak /ugv/status (most ROS 2 nie działa)"}
        st = dict(self.last); st.update(available=True, demo=False)
        return st

    def teleop(self, throttle, steer):
        if self.node:
            m = Twist(); m.linear.x = throttle * 2.0; m.angular.z = steer
            self.pub.publish(m)

    def stop(self):
        self.teleop(0.0, 0.0)
