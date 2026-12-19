#!/usr/bin/env bash
# Końcowy test Nav2 NavigateToPose na danych syntetycznych.
# Wymaga: ROS 2 Jazzy + Nav2 zainstalowane, workspace zbudowany
# (colcon build) i załadowany (source install/setup.bash) albo
# skrypt buduje go sam, gdy brak ros2_ws/install.
# Exit code: 0 = PASS, 1 = FAIL (przyczyna w logu i na końcu).
set -u
cd "$(dirname "$0")/../.." || exit 1
ROOT="$PWD"
MAPS="${NAV2_E2E_MAPS:-/tmp/nav2_e2e_maps}"
LOG="${NAV2_E2E_LOG:-/tmp/nav2_e2e_launch.log}"

# Skrypty setup ROS/workspace odwołują się do nieustawionych zmiennych
# (np. AMENT_TRACE_SETUP_FILES), więc na czas source wyłączamy set -u.
set +u
# shellcheck disable=SC1091
source /opt/ros/jazzy/setup.bash
RC=$?
set -u
[ "$RC" -eq 0 ] || { echo "FAIL: brak /opt/ros/jazzy"; exit 1; }
if [ ! -f ros2_ws/install/setup.bash ]; then
  (cd ros2_ws && colcon build --symlink-install) || { echo "FAIL: colcon build"; exit 1; }
fi
set +u
# shellcheck disable=SC1091
source ros2_ws/install/setup.bash
RC=$?
set -u
[ "$RC" -eq 0 ] || { echo "FAIL: source ros2_ws/install/setup.bash"; exit 1; }

python3 tests/nav2_e2e/generate_maps.py "$MAPS" || exit 1

ros2 launch "$ROOT/tests/nav2_e2e/launch/nav2_e2e.launch.py" \
  maps_dir:="$MAPS" > "$LOG" 2>&1 &
LAUNCH_PID=$!
cleanup() { kill "$LAUNCH_PID" 2>/dev/null; sleep 2; kill -9 "$LAUNCH_PID" 2>/dev/null; }
trap cleanup EXIT

python3 tests/nav2_e2e/run_test.py
CODE=$?
echo "--- ostatnie linie logu launch ($LOG) ---"
tail -n 40 "$LOG" || true
exit "$CODE"
