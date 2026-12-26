#!/usr/bin/env python3
"""Codex 11 (P1): jeden kanoniczny alias portu ESP32 + regula udev
przyiazana do konkretnej plytki (numer seryjny), nie samego VID/PID.

Kanoniczny alias: /dev/ugv-esp32 (config/ugv.yaml = zrodlo prawdy,
nazwa pliku reguly 99-ugv-esp32.rules). Wariant z podkresleniem
(/dev/ugv_esp32) w bridge.yaml/regule powodowal, ze most otwieral
inny symlink niz ten z konfiguracji glownej.

VID/PID 303a:1001 to generyczny interfejs USB Espressif -- pasuje do
kazdej plytki ESP32-S3/C3, wiec sama regula VID/PID mogla przypisac
alias do obcego urzadzenia. Regula musi dodatkowo wymagac numeru
seryjnego konkretnej plytki UGV (placeholder TBD do wypelnienia na
SBC, patrz ros2_ws/INSTALACJA_SBC.md pkt 3); do czasu wypelnienia
symlink celowo nie powstaje (fail-closed).
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
CANONICAL = "/dev/ugv-esp32"
FILES = (
    "config/ugv.yaml",
    "ros2_ws/src/ugv_bridge/config/bridge.yaml",
    "ros2_ws/src/ugv_bringup/systemd/99-ugv-esp32.rules",
    "ros2_ws/INSTALACJA_SBC.md",
    "install.sh",
)


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_no_underscore_variant_anywhere():
    for rel in FILES:
        assert "ugv_esp32" not in read(rel), (
            f"{rel}: wariant /dev/ugv_esp32 zamiast kanonicznego "
            f"{CANONICAL}")


def test_alias_consistent_across_config_and_rule():
    ugv = re.search(r'port:\s*"(/dev/[^"]+)"', read("config/ugv.yaml"))
    assert ugv, "config/ugv.yaml: brak esp32.port"
    bridge = re.search(
        r"port:\s*(/dev/\S+)",
        read("ros2_ws/src/ugv_bridge/config/bridge.yaml"))
    assert bridge, "bridge.yaml: brak port"
    rule = read("ros2_ws/src/ugv_bringup/systemd/99-ugv-esp32.rules")
    symlink = re.search(r'SYMLINK\+="([^"]+)"', rule)
    assert symlink, "regula udev: brak SYMLINK"
    assert ugv.group(1) == CANONICAL, ugv.group(1)
    assert bridge.group(1) == CANONICAL, bridge.group(1)
    assert "/dev/" + symlink.group(1) == CANONICAL, symlink.group(1)
    assert CANONICAL in read("ros2_ws/INSTALACJA_SBC.md"), (
        "INSTALACJA_SBC.md nie dokumentuje kanonicznego aliasu")


def test_udev_rule_bound_to_specific_board():
    rule = read("ros2_ws/src/ugv_bringup/systemd/99-ugv-esp32.rules")
    active = [ln for ln in rule.splitlines()
              if ln.strip() and not ln.strip().startswith("#")]
    assert len(active) == 1, active
    line = active[0]
    assert 'ATTRS{idVendor}=="303a"' in line, line
    assert 'ATTRS{idProduct}=="1001"' in line, line
    serial = re.search(r'ATTRS\{serial\}=="([^"]+)"', line)
    assert serial and serial.group(1).strip(), (
        "regula udev tylko VID/PID: alias dostanie kazda plytka "
        "Espressif, nie tylko ESP32 UGV; wymagany ATTRS{serial}")
    if "TBD" in serial.group(1):
        # Placeholder jest dopuszczalny tylko z instrukcja odczytu
        # prawdziwego numeru; wartosci nie zgadujemy.
        docs = rule + read("ros2_ws/INSTALACJA_SBC.md")
        assert "udevadm info" in docs and "serial" in docs, (
            "placeholder numeru seryjnego bez instrukcji odczytu "
            "(udevadm info --attribute-walk)")


if __name__ == "__main__":
    test_no_underscore_variant_anywhere()
    test_alias_consistent_across_config_and_rule()
    test_udev_rule_bound_to_specific_board()
    print("test_esp32_port_alias OK (3 testy)")
