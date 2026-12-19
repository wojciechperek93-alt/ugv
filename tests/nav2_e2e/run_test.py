#!/usr/bin/env python3
"""Klient końcowego testu Nav2 NavigateToPose (dane syntetyczne).

Kryteria PASS (wszystkie):
 1. lifecycle bt_navigator, controller_server i planner_server
    w stanie active (komplet 3 stanow, brak = niegotowe),
 2. akcja navigate_to_pose dostępna, cel (3,0) przyjęty,
 3. /cmd_vel niezerowe z dodatnią składową w stronę celu,
 4. akcja SUCCEEDED w limicie czasu i pozycja końcowa <=0.5 m od celu.
Inaczej FAIL z czytelną przyczyną. Exit code 0=PASS, 1=FAIL.
evaluate() jest czystą logiką kryteriów (testowalna bez ROS).
"""
import math
import sys
import time

GOAL = (3.0, 0.0)
TIMEOUT_S = 120.0
REQUIRED_LIFECYCLE = ("bt_navigator", "controller_server",
                      "planner_server")


def lifecycle_ready(states):
    """Gotowosc tylko przy komplecie wymaganych stanow active.

    Czesciowy slownik (np. brak bt_navigator przy aktywnych
    pozostalych) NIE jest gotowoscia: cel wyslany wtedy zostaje
    odrzucony. Brak stanu = czekaj dalej / timeout FAIL.
    """
    return all(states.get(name) == "active"
               for name in REQUIRED_LIFECYCLE)


def evaluate(facts):
    """facts: dict obserwacji -> (pass: bool, powody: list[str])."""
    reasons = []
    if not facts.get("lifecycle_active"):
        reasons.append("lifecycle Nav2 nieaktywne "
                       f"({facts.get('lifecycle_detail', 'brak danych')})")
    if not facts.get("action_available"):
        reasons.append("akcja navigate_to_pose niedostępna")
    if facts.get("action_available") and not facts.get("goal_accepted"):
        reasons.append("cel NavigateToPose odrzucony")
    if not facts.get("cmd_vel_toward_goal"):
        reasons.append("brak niezerowego /cmd_vel w stronę celu")
    if facts.get("action_status") != "SUCCEEDED":
        reasons.append("akcja nie zakończyła się SUCCEEDED "
                       f"(status={facts.get('action_status')})")
    dist = facts.get("final_distance_m")
    if dist is None or dist > 0.5:
        reasons.append(f"pozycja końcowa za daleko od celu ({dist} m)")
    return (not reasons, reasons)


def main():
    import rclpy
    from action_msgs.msg import GoalStatus
    from geometry_msgs.msg import PoseStamped, Twist
    from lifecycle_msgs.srv import GetState
    from nav2_msgs.action import NavigateToPose
    from nav_msgs.msg import Odometry
    from rclpy.action import ActionClient
    from rclpy.node import Node

    rclpy.init()
    node = Node("nav2_e2e_client")
    facts = {"lifecycle_active": False, "action_available": False,
             "goal_accepted": False, "cmd_vel_toward_goal": False,
             "action_status": None, "final_distance_m": None}
    pose = {"x": 0.0, "y": 0.0}

    def on_cmd(msg):
        if msg.linear.x > 0.05:
            facts["cmd_vel_toward_goal"] = True

    def on_odom(msg):
        pose["x"] = msg.pose.pose.position.x
        pose["y"] = msg.pose.pose.position.y

    node.create_subscription(Twist, "/cmd_vel", on_cmd, 10)
    node.create_subscription(Odometry, "/odom_filtered", on_odom, 10)

    # 1. Lifecycle aktywne (czekamy do 60 s na aktywację).
    deadline = time.monotonic() + 60
    states = {}
    while time.monotonic() < deadline:
        states = {}
        for name in REQUIRED_LIFECYCLE:
            client = node.create_client(GetState, f"/{name}/get_state")
            if client.wait_for_service(timeout_sec=2.0):
                future = client.call_async(GetState.Request())
                rclpy.spin_until_future_complete(node, future,
                                                 timeout_sec=5.0)
                if future.result() is not None:
                    states[name] = future.result().current_state.label
            node.destroy_client(client)
        if lifecycle_ready(states):
            break
        rclpy.spin_once(node, timeout_sec=1.0)
    facts["lifecycle_detail"] = str(states)
    facts["lifecycle_active"] = lifecycle_ready(states)
    print(f"[E2E] lifecycle: {states}", flush=True)

    # 2-4. Akcja NavigateToPose do celu wewnątrz geofence.
    action = ActionClient(node, NavigateToPose, "navigate_to_pose")
    facts["action_available"] = (
        facts["lifecycle_active"]
        and action.wait_for_server(timeout_sec=30.0))
    print(f"[E2E] akcja dostępna: {facts['action_available']}",
          flush=True)
    if facts["action_available"]:
        goal = NavigateToPose.Goal()
        goal.pose = PoseStamped()
        goal.pose.header.frame_id = "map"
        goal.pose.header.stamp = node.get_clock().now().to_msg()
        goal.pose.pose.position.x, goal.pose.pose.position.y = GOAL
        goal.pose.pose.orientation.w = 1.0
        send = action.send_goal_async(goal)
        rclpy.spin_until_future_complete(node, send, timeout_sec=30.0)
        handle = send.result()
        facts["goal_accepted"] = bool(handle and handle.accepted)
        print(f"[E2E] cel przyjęty: {facts['goal_accepted']}", flush=True)
        if facts["goal_accepted"]:
            result_future = handle.get_result_async()
            end = time.monotonic() + TIMEOUT_S
            while time.monotonic() < end and not result_future.done():
                rclpy.spin_once(node, timeout_sec=0.5)
            if result_future.done():
                status = result_future.result().status
                facts["action_status"] = {
                    GoalStatus.STATUS_SUCCEEDED: "SUCCEEDED",
                    GoalStatus.STATUS_ABORTED: "ABORTED",
                    GoalStatus.STATUS_CANCELED: "CANCELED",
                }.get(status, f"STATUS_{status}")
            else:
                facts["action_status"] = "TIMEOUT"
                handle.cancel_goal_async()
    facts["final_distance_m"] = round(math.hypot(
        GOAL[0] - pose["x"], GOAL[1] - pose["y"]), 3)
    print(f"[E2E] fakty: {facts}", flush=True)
    ok, reasons = evaluate(facts)
    if ok:
        print("NAV2 E2E: PASS")
    else:
        print("NAV2 E2E: FAIL — " + "; ".join(reasons))
    node.destroy_node()
    rclpy.shutdown()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
