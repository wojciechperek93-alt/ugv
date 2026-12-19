#!/usr/bin/env python3
"""Syntetyczny pojazd do testu Nav2 E2E (bez fizycznego UGV).

Publikuje TF map->odom->base_footprint->base_link, /scan (wolna
przestrzeń 5 m), /odom_filtered, /ugv/status i baterię; całkuje
/cmd_vel do ruchu wirtualnego pojazdu (start 0,0, cel testu 3,0).
"""
import math

import rclpy
from geometry_msgs.msg import TransformStamped, Twist
from nav_msgs.msg import Odometry
from rclpy.node import Node
from sensor_msgs.msg import BatteryState, LaserScan
from std_msgs.msg import String
from tf2_ros import TransformBroadcaster


class SyntheticVehicle(Node):
    def __init__(self):
        super().__init__("synthetic_vehicle")
        self.x = self.y = self.yaw = 0.0
        self.vx = self.wz = 0.0
        self.tf = TransformBroadcaster(self)
        self.scan_pub = self.create_publisher(LaserScan, "/scan", 10)
        self.odom_pub = self.create_publisher(Odometry, "/odom_filtered", 10)
        self.status_pub = self.create_publisher(String, "/ugv/status", 10)
        self.batt_pub = self.create_publisher(BatteryState, "/battery", 10)
        self.create_subscription(Twist, "/cmd_vel", self._cmd, 10)
        self.create_timer(0.05, self._tick)   # 20 Hz TF/odom
        self.create_timer(0.1, self._scan)    # 10 Hz scan
        self.create_timer(0.5, self._status)  # 2 Hz status/bateria
        self.get_logger().info("SyntheticVehicle: start (0,0), scan 5 m")

    def _cmd(self, msg):
        self.vx = float(msg.linear.x)
        self.wz = float(msg.angular.z)

    def _tick(self):
        dt = 0.05
        self.yaw += self.wz * dt
        self.x += self.vx * math.cos(self.yaw) * dt
        self.y += self.vx * math.sin(self.yaw) * dt
        now = self.get_clock().now().to_msg()
        qz, qw = math.sin(self.yaw / 2), math.cos(self.yaw / 2)
        for parent, child, x, y, z, oz, ow in (
                ("map", "odom", 0.0, 0.0, 0.0, 0.0, 1.0),
                ("odom", "base_footprint", self.x, self.y, 0.0, qz, qw),
                ("base_footprint", "base_link", 0.0, 0.0, 0.2, 0.0, 1.0)):
            t = TransformStamped()
            t.header.stamp = now
            t.header.frame_id = parent
            t.child_frame_id = child
            t.transform.translation.x = float(x)
            t.transform.translation.y = float(y)
            t.transform.translation.z = float(z)
            t.transform.rotation.z = float(oz)
            t.transform.rotation.w = float(ow)
            self.tf.sendTransform(t)
        odom = Odometry()
        odom.header.stamp = now
        odom.header.frame_id = "odom"
        odom.child_frame_id = "base_footprint"
        odom.pose.pose.position.x = self.x
        odom.pose.pose.position.y = self.y
        odom.pose.pose.orientation.z = qz
        odom.pose.pose.orientation.w = qw
        odom.twist.twist.linear.x = self.vx
        odom.twist.twist.angular.z = self.wz
        self.odom_pub.publish(odom)

    def _scan(self):
        scan = LaserScan()
        scan.header.stamp = self.get_clock().now().to_msg()
        scan.header.frame_id = "base_link"
        scan.angle_min = -math.pi
        scan.angle_max = math.pi
        scan.angle_increment = 2 * math.pi / 360
        scan.range_min = 0.1
        scan.range_max = 10.0
        scan.ranges = [5.0] * 360
        self.scan_pub.publish(scan)

    def _status(self):
        import json
        import time
        self.status_pub.publish(String(data=json.dumps({
            "state": "ARMED", "armed": True, "auto": True, "rc_ok": True,
            "auto_ready": True, "fault": False, "estop": False,
            "fs_guard": False, "timestamp": time.time()})))
        batt = BatteryState()
        batt.header.stamp = self.get_clock().now().to_msg()
        batt.percentage = 0.8
        batt.voltage = 48.0
        self.batt_pub.publish(batt)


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
