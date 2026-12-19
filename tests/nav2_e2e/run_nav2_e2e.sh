#!/usr/bin/env bash
# Testy Nav2 NavigateToPose na danych syntetycznych.
# Domyslnie cztery rozszerzone scenariusze (skret, przeszkoda statyczna,
# przeszkoda nagla, patrol) — kazdy na swiezym launchu, osobny PASS/FAIL.
# NAV2_E2E_MODE=straight odtwarza historyczny pojedynczy przejazd Q2.
# Wymaga: ROS 2 Jazzy + Nav2 zainstalowane, workspace zbudowany
# (colcon build) i zaladowany albo skrypt buduje go sam.
# Exit code: 0 = PASS, 1 = FAIL (przyczyny w logu i artefaktach).
set -u
cd "$(dirname "$0")/../.." || exit 1
ROOT="$PWD"
MAPS="${NAV2_E2E_MAPS:-/tmp/nav2_e2e_maps}"
LOG="${NAV2_E2E_LOG:-/tmp/nav2_e2e_launch.log}"
MODE="${NAV2_E2E_MODE:-extended}"
# Istniejacy workflow zbiera artefakt z ros2_ws/log/ i $LOG, wiec
# dowody rozszerzone trafiaja tam bez modyfikacji pliku workflow.
ARTIFACTS="${NAV2_E2E_ARTIFACTS:-$ROOT/ros2_ws/log/nav2_extended}"

# Skrypty setup ROS/workspace odwolują się do nieustawionych zmiennych
# (np. AMENT_TRACE_SETUP_FILES), wiec na czas source wylaczamy set -u.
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

run_launch() {
  # $1 = scenario_id, $2 = plik logu launch, $3 = katalog map
  local scenario="$1" launch_log="$2" maps="$3"
  local pty_link="/tmp/nav2_e2e_esp32_${scenario}"
  rm -f "$pty_link"
  setsid ros2 launch "$ROOT/tests/nav2_e2e/launch/nav2_e2e.launch.py" \
    maps_dir:="$maps" scenario_id:="$scenario" pty_link:="$pty_link" \
    > "$launch_log" 2>&1 &
  LAUNCH_PID=$!
}

stop_launch() {
  if [ -n "${LAUNCH_PID:-}" ]; then
    kill -TERM "-$LAUNCH_PID" 2>/dev/null || kill "$LAUNCH_PID" 2>/dev/null
    sleep 3
    kill -KILL "-$LAUNCH_PID" 2>/dev/null || kill -9 "$LAUNCH_PID" 2>/dev/null
    wait "$LAUNCH_PID" 2>/dev/null
    LAUNCH_PID=""
  fi
}
trap stop_launch EXIT

if [ "$MODE" = "straight" ]; then
  python3 tests/nav2_e2e/generate_maps.py "$MAPS" || exit 1
  run_launch straight "$LOG" "$MAPS"
  python3 tests/nav2_e2e/run_test.py
  CODE=$?
  echo "--- ostatnie linie logu launch ($LOG) ---"
  tail -n 40 "$LOG" || true
  exit "$CODE"
fi

if [ "$MODE" != "extended" ]; then
  echo "FAIL: nieznany NAV2_E2E_MODE=$MODE (extended|straight)"
  exit 1
fi

rm -rf "$ARTIFACTS"
mkdir -p "$ARTIFACTS"
: > "$LOG"
OVERALL=0
INDEX=0
for SCENARIO in turn90 static_obstacle sudden_obstacle patrol; do
  INDEX=$((INDEX + 1))
  # Osobna domena DDS na scenariusz: stale wezly poprzedniego launchu
  # nie moga udawac biezacych.
  export ROS_DOMAIN_ID=$((70 + INDEX))
  SCENARIO_ARTIFACTS="$ARTIFACTS/$SCENARIO"
  SCENARIO_MAPS="/tmp/nav2_e2e_maps_${SCENARIO}"
  mkdir -p "$SCENARIO_ARTIFACTS"
  echo "=== NAV2 EXTENDED $SCENARIO (ROS_DOMAIN_ID=$ROS_DOMAIN_ID) ==="
  python3 tests/nav2_e2e/generate_maps.py "$SCENARIO_MAPS" "$SCENARIO" \
    || OVERALL=1
  run_launch "$SCENARIO" "$SCENARIO_ARTIFACTS/launch.log" "$SCENARIO_MAPS"
  timeout 300 python3 tests/nav2_e2e/run_extended.py "$SCENARIO" \
    --artifacts "$SCENARIO_ARTIFACTS"
  CODE=$?
  if [ "$CODE" -ne 0 ]; then
    OVERALL=1
    echo "NAV2 EXTENDED $SCENARIO: FAIL (exit=$CODE)"
  fi
  stop_launch
  {
    echo "===== launch $SCENARIO ====="
    cat "$SCENARIO_ARTIFACTS/launch.log" 2>/dev/null
    echo "===== report $SCENARIO ====="
    cat "$SCENARIO_ARTIFACTS/report.md" 2>/dev/null
  } >> "$LOG"
  echo "--- ostatnie linie logu launch $SCENARIO ---"
  tail -n 30 "$SCENARIO_ARTIFACTS/launch.log" || true
  sleep 2
done

python3 tests/nav2_e2e/run_extended.py --summary "$ARTIFACTS"
SUMMARY_CODE=$?
cat "$ARTIFACTS/summary.md" >> "$LOG" 2>/dev/null || true
if [ "$OVERALL" -ne 0 ] || [ "$SUMMARY_CODE" -ne 0 ]; then
  exit 1
fi
exit 0
