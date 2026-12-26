#!/usr/bin/env bash
# Testy Nav2 NavigateToPose na danych syntetycznych.
# Domyslnie szesc rozszerzonych scenariuszy Nav2 (skret, przeszkoda
# statyczna, przeszkoda nagla, patrol, recovery reroute i recovery
# negatywny) oraz cztery scenariusze G1.5
# (heartbeat operatora, detekcja z replay i restartem, STOP podczas obrotu) — kazdy na
# swiezym launchu, osobny PASS/FAIL; podsumowanie raportuje 6/6 Nav2
# i 4/4 G1 osobno, PASS calosci wymaga wszystkich. Wszystkie
# scenariusze jada na produkcyjnych bramkach heartbeat + detekcji
# (syntetyczne zrodla w synthetic_node.py, kontrakt PR #44).
# NAV2_E2E_MODE=straight odtwarza historyczny pojedynczy przejazd Q2.
# NAV2_E2E_SCENARIOS="turn90 ..." ogranicza liste (np. pojedynczy
# scenariusz lokalnie); domyslnie pelna lista.
# ROS_SETUP nadpisuje sciezke setup.bash (domyslnie
# /opt/ros/jazzy/setup.bash; lokalny prefix Jazzy poza /opt).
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
ROS_SETUP="${ROS_SETUP:-/opt/ros/jazzy/setup.bash}"
set +u
# shellcheck disable=SC1091
source "$ROS_SETUP"
RC=$?
set -u
[ "$RC" -eq 0 ] || { echo "FAIL: brak ROS Jazzy ($ROS_SETUP)"; exit 1; }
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
  # Transport SHM (srodowiska bez UDP): martwe segmenty FastDDS po
  # kazdym launchu spowalniaja discovery kolejnych scenariuszy
  # (setki plikow /dev/shm, lifecycle nie aktywuje sie w limicie).
  # Sprzatamy dopiero po zabiciu procesow launchu.
  if [ "${FASTDDS_BUILTIN_TRANSPORTS:-}" = "SHM" ]; then
    rm -f /dev/shm/fastrtps_* 2>/dev/null || true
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
SCENARIOS="${NAV2_E2E_SCENARIOS:-turn90 static_obstacle sudden_obstacle patrol recovery_reroute recovery_blocked g1_heartbeat_loss g1_detection_loss g1_turn_stop g1_monitor_release}"
for SCENARIO in $SCENARIOS; do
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
  # Awaria wezla syntetycznego = od razu blad setup, bez czekania
  # na timeout scenariusza: PTY mocka ESP32 musi powstac w 30 s.
  PTY_LINK="/tmp/nav2_e2e_esp32_${SCENARIO}"
  SETUP_OK=0
  for _ in $(seq 1 300); do
    if [ -e "$PTY_LINK" ]; then SETUP_OK=1; break; fi
    if grep -qE "ParameterUninitializedException|InvalidParameterTypeException|Traceback" \
        "$SCENARIO_ARTIFACTS/launch.log" 2>/dev/null; then break; fi
    sleep 0.1
  done
  if [ "$SETUP_OK" -ne 1 ]; then
    echo "NAV2 EXTENDED $SCENARIO: FAIL SETUP — wezel syntetyczny" \
      "nie utworzyl PTY $PTY_LINK (patrz launch.log)"
    python3 - "$SCENARIO" "$SCENARIO_ARTIFACTS" <<'PYEOF'
import json, os, sys
scenario, artifacts = sys.argv[1], sys.argv[2]
report = {"scenario": scenario, "status": "FAIL",
          "reasons": ["blad setup: wezel syntetyczny nie utworzyl PTY "
                      "mocka ESP32 (awaria przed startem scenariusza)"],
          "synthetic_only": True, "driving_readiness_claim": False,
          "facts": {"setup_error": True}}
with open(os.path.join(artifacts, "report.json"), "w",
          encoding="utf-8") as fh:
    json.dump(report, fh, ensure_ascii=False, indent=2)
with open(os.path.join(artifacts, "report.md"), "w",
          encoding="utf-8") as fh:
    fh.write(f"# {scenario}: FAIL\n\nBlad setup: wezel syntetyczny "
             "nie utworzyl PTY mocka ESP32; szczegoly w launch.log.\n")
PYEOF
    CODE=1
  else
    timeout 300 python3 tests/nav2_e2e/run_extended.py "$SCENARIO" \
      --artifacts "$SCENARIO_ARTIFACTS"
    CODE=$?
  fi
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

# shellcheck disable=SC2086
python3 tests/nav2_e2e/run_extended.py --summary "$ARTIFACTS" \
  --summary-scenarios $SCENARIOS
SUMMARY_CODE=$?
cat "$ARTIFACTS/summary.md" >> "$LOG" 2>/dev/null || true
if [ "$OVERALL" -ne 0 ] || [ "$SUMMARY_CODE" -ne 0 ]; then
  exit 1
fi
exit 0
