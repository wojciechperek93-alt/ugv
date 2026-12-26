#!/usr/bin/env python3
"""Regresja Codex 17+18 (P0): jeden most wdrożeniowy + SROS2 safety_gate.

17: jedyny most z bramkami to pakiet ros2_ws/src/ugv_bridge; stara
    ścieżka ros2/ugv_bridge.py (bez /ugv/safety_gate i zero_gate) ma być
    jawnie zablokowana fail-closed, a README/instalacja mają wskazywać
    pakiet — nie starą implementację.
18: polityki SROS2 mają obejmować /ugv/safety_gate dokładnie dla ról,
    które go używają: ugv_missions publikuje, ugv_bridge subskrybuje.
    Żadna inna polityka ani kierunek odwrotny (najmniejsze uprawnienia),
    inaczej przy Enforce AUTO jest zablokowane albo zgoda jest za szeroka.

Test hostowy (bez ROS): python3 tests/test_codex_17_18_bridge_sros2.py
Pełny graf SROS2 Enforce to osobny test integracyjny na SBC z ROS 2.
"""
import pathlib
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
OLD = "ros2/ugv_bridge.py"
PKG = "ros2_ws/src/ugv_bridge/ugv_bridge/ugv_bridge.py"
TOPIC = "/ugv/safety_gate"


def read(rel):
    return (ROOT / rel).read_text()


def policy_topics(name):
    """(publish, subscribe) z polityki SROS2; XML musi być poprawny."""
    tree = ET.parse(ROOT / f"config/security/sros2/policies/{name}.xml")
    out = {}
    for topics in tree.getroot().iter("topics"):
        for direction in ("publish", "subscribe"):
            if topics.get(direction) == "ALLOW":
                out.setdefault(direction, set()).update(
                    t.text.strip() for t in topics.findall("topic"))
    return out.get("publish", set()), out.get("subscribe", set())


def main():
    readme = read("README.md")
    install = read("install.sh")

    # --- 17: README/instalacja wskazują most pakietowy z bramkami ---
    assert PKG in readme, "README nie wskazuje mostu pakietowego"
    for line in readme.splitlines():
        if OLD in line:
            assert any(w in line for w in ("WYCOFANA", "ZABLOKOWANA")), \
                f"README wskazuje starą ścieżkę bez blokady: {line!r}"
    assert OLD not in install, "install.sh odwołuje się do starego mostu"
    assert "colcon build" in install and "ros2_ws" in install
    assert "ugv_bringup" in install, "instalacja nie prowadzi do launch pakietowego"

    # Most pakietowy faktycznie ma obie bramki.
    pkg = read(PKG)
    assert f'create_subscription(String, "{TOPIC}"' in pkg, \
        "most pakietowy nie subskrybuje /ugv/safety_gate"
    assert "zero_gate" in pkg, "most pakietowy bez zero_gate"
    mission = read("ros2_ws/src/ugv_missions/ugv_missions/mission_node.py")
    assert f'create_publisher(\n            String, "{TOPIC}"' in mission \
        or f'String, "{TOPIC}"' in mission, "misja nie publikuje safety_gate"

    # Stara ścieżka: fail-closed stub, nie druga implementacja.
    old_src = read(OLD)
    for token in ("class UgvBridge", "create_subscription", "rclpy",
                  "def arbitrate"):
        assert token not in old_src, f"stara implementacja nadal żyje: {token}"
    r = subprocess.run([sys.executable, str(ROOT / OLD)],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode != 0, "stary most uruchamia się zamiast fail-closed"
    assert PKG in (r.stdout + r.stderr), \
        "komunikat blokady nie wskazuje mostu pakietowego"

    # --- 18: /ugv/safety_gate tylko mission(publish) -> bridge(subscribe) ---
    m_pub, m_sub = policy_topics("ugv_missions")
    b_pub, b_sub = policy_topics("ugv_bridge")
    assert TOPIC in m_pub, "ugv_missions.xml: brak publish /ugv/safety_gate"
    assert TOPIC in b_sub, "ugv_bridge.xml: brak subscribe /ugv/safety_gate"
    assert TOPIC not in m_sub, "misja nie potrzebuje subskrypcji safety_gate"
    assert TOPIC not in b_pub, "most nie może publikować zgody safety_gate"
    for pol in (ROOT / "config/security/sros2/policies").glob("*.xml"):
        if pol.name in ("ugv_missions.xml", "ugv_bridge.xml"):
            continue
        assert TOPIC not in pol.read_text(), \
            f"{pol.name}: zbędne uprawnienie do {TOPIC}"

    print("test_codex_17_18_bridge_sros2 OK")


if __name__ == "__main__":
    main()
