"""Węzeł detekcji zdarzeń (interfejs YOLO).

Wejście: obraz z parametru image_topic. Wyjście: /ugv/events (JSON:
osoba/pojazd/zwierze). Bez modelu/biblioteki węzeł raportuje
status 'unavailable' i NIE udaje detekcji. Bez uzbrojenia/konfrontacji.
"""
import json
import os
import rclpy
from rclpy.node import Node
from std_msgs.msg import String
from .detection_logic import to_event

class DetectionNode(Node):
    def __init__(self):
        super().__init__("ugv_detection")
        self.declare_parameter("image_topic", "/camera/image_raw")
        self.declare_parameter("model_path", "")       # TBD: wagi YOLO na SBC
        self.declare_parameter("min_confidence", 0.5)
        self.pub_events = self.create_publisher(String, "/ugv/events", 10)
        self.pub_status = self.create_publisher(String, "/ugv/detection_status", 10)
        self.model = None
        model_path = self.get_parameter("model_path").value
        if model_path and os.path.exists(model_path):
            try:
                from ultralytics import YOLO
                self.model = YOLO(model_path)
            except Exception as exc:
                self.get_logger().warn(f"YOLO niedostępne: {exc}")
        if self.model is None:
            self.get_logger().warn(
                "Detekcja niedostępna (brak modelu/biblioteki) — status unavailable")
        self.create_timer(5.0, self.publish_status)

    def publish_status(self):
        self.pub_status.publish(String(data=json.dumps(
            {"detection": "ready" if self.model else "unavailable"})))

    def emit(self, label, confidence):
        event = to_event(label, confidence,
                         float(self.get_parameter("min_confidence").value))
        if event:
            self.pub_events.publish(String(data=json.dumps(event)))

def main():
    rclpy.init()
    node = DetectionNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
