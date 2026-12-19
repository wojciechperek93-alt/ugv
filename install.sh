#!/usr/bin/env bash
# Instalator UGV (M6). Domyślnie tryb demo — bez sprzętu, od razu.
# Użycie: ./install.sh [--demo|--ros2] [--systemd]
set -euo pipefail
cd "$(dirname "$0")"
MODE=demo; SYSTEMD=0
for a in "$@"; do case "$a" in
  --demo) MODE=demo;; --ros2) MODE=ros2;; --systemd) SYSTEMD=1;;
  *) echo "Nieznana opcja: $a"; exit 2;; esac; done
command -v python3 >/dev/null || { echo "Brak python3"; exit 1; }
mkdir -p config operator
[ -f config/ugv.yaml ] || echo "Brak config/ugv.yaml — pobierz kompletne repo"; 
echo "== Testy hosta =="
for t in tests/test_*.py; do echo "-- $t"; python3 "$t"; done
if command -v g++ >/dev/null; then
  g++ -std=c++17 tests/test_control_logic.cpp -o /tmp/ugv_tcl && /tmp/ugv_tcl
fi
if [ "$MODE" = ros2 ]; then
  command -v colcon >/dev/null || { echo "Brak colcon/ROS 2 — patrz ros2_ws/INSTALACJA_SBC.md"; exit 1; }
  (cd ros2_ws && colcon build --symlink-install)
  echo "ROS 2 zbudowane. Start: source ros2_ws/install/setup.bash && ros2 launch ugv_bringup ugv.launch.py"
fi
if [ "$SYSTEMD" = 1 ]; then
  echo "Instalacja systemd/udev wymaga sudo — wykonaj świadomie:"
  echo "  sudo cp ros2_ws/src/ugv_bringup/systemd/ugv.service /etc/systemd/system/"
  echo "  sudo cp ros2_ws/src/ugv_bringup/systemd/99-ugv-esp32.rules /etc/udev/rules.d/"
  echo "  sudo systemctl daemon-reload && sudo udevadm control --reload"
fi
echo "== Gotowe ($MODE) =="
echo "Panel operatora (demo): python3 operator/server.py  ->  http://localhost:8080"
echo "UWAGA: pakiet przed testami fizycznymi — to nie jest zgoda na jazdę."
