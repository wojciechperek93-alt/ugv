#!/usr/bin/env python3
"""WYCOFANA ścieżka mostu — ZABLOKOWANA fail-closed (Codex 17, P0).

Tu była druga, stara implementacja mostu ROS 2 <-> ESP32, bez bramki
zgody AUTO (/ugv/safety_gate) i bez bramki zerowej ramki po STOP
(zero_gate). Dwie implementacje o różnym arbitrażu to ryzyko wdrożenia
tej bez bramek, dlatego plik zostaje wyłącznie jako ślad w dokumentacji:
uruchomienie ani import nie startują żadnego węzła ani nie otwierają
portu do ESP32.

Jedyny artefakt wdrożeniowy mostu:
    ros2_ws/src/ugv_bridge/ugv_bridge/ugv_bridge.py
(entry point `ugv_bridge`, start: ./install.sh --ros2, potem
ros2 launch ugv_bringup ugv.launch.py).
"""
import sys

_MSG = (
    "BŁĄD: ros2/ugv_bridge.py jest WYCOFANA i ZABLOKOWANA (fail-closed, "
    "Codex 17) — stara implementacja bez bramek safety_gate/zero_gate. "
    "Jedyny most wdrożeniowy: "
    "ros2_ws/src/ugv_bridge/ugv_bridge/ugv_bridge.py "
    "(./install.sh --ros2 && ros2 launch ugv_bringup ugv.launch.py). "
    "Nic nie uruchomiono, napęd bez komend z tej ścieżki."
)


def main():
    print(_MSG, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
