"""Węzeł misji patrolowej: waypointy -> Nav2 NavigateToPose.

Komendy operatora: /ugv/mission_cmd (std_msgs/String: start|pause|resume|stop).
Status: /ugv/mission_status (JSON), zdarzenia: /ugv/events (JSON).
Bez samoczynnego wznowienia po utracie łączności/przeszkodzie/awarii.
Wymaga RC+operatora na etapie fizycznym (bramka ESP32 niezależna).
"""
import json
import rclpy
from rclpy.node import Node
from std_msgs.msg import String
from .mission_logic import Mission, State

class MissionNode(Node):
    def __init__(self):
        super().__init__("ugv_mission")
        self.declare_parameter("waypoints", [0.0, 0.0, 0.0])  # płaska lista x,y,yaw
        self.declare_parameter("use_sim_time", False)
        flat = list(self.get_parameter("waypoints").value)
        wps = [tuple(flat[i:i + 3]) for i in range(0, len(flat) - 2, 3)]
        self.mission = Mission(wps)
        self.create_subscription(String, "/ugv/mission_cmd", self.on_cmd, 10)
        self.create_subscription(String, "/ugv/link_status", self.on_link, 10)
        self.pub_status = self.create_publisher(String, "/ugv/mission_status", 10)
        self.pub_events = self.create_publisher(String, "/ugv/events", 10)
        self.create_timer(1.0, self.publish_status)
        self.get_logger().info(f"Misja: {len(wps)} waypointów, stan idle")

    def on_cmd(self, msg):
        cmd = msg.data.strip().lower()
        m = self.mission
        if cmd == "start":
            m.start(operator=True)
        elif cmd == "pause":
            m.pause()
        elif cmd == "resume":
            m.resume(operator=True)
        elif cmd == "stop":
            m.stop()
        elif cmd == "obstacle":
            m.obstacle()
        elif cmd == "obstacle_cleared":
            m.obstacle_cleared()
        self.publish_status()

    def on_link(self, msg):
        if msg.data.strip() == "lost":
            self.mission.link_lost()
        elif msg.data.strip() == "ok":
            self.mission.link_restored()  # bez auto-resume
        self.publish_status()

    def publish_status(self):
        m = self.mission
        self.pub_status.publish(String(data=json.dumps({
            "state": m.state.value, "waypoint_index": m.index,
            "waypoints_total": len(m.waypoints),
            "current": m.current, "log_tail": m.log[-5:]})))

def main():
    rclpy.init()
    node = MissionNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
