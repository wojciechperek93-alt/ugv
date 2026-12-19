#!/usr/bin/env bash
# Instalator UGV — instalacja użytkownika oddzielona od testów deweloperskich.
#   ./install.sh [--demo|--ros2]        instalacja/sprawdzenie podstawowe (bez testów)
#   ./install.sh --check                jawny tryb sprawdzenia użytkownika
#   ./install.sh --dev-tests            testy deweloperskie (osobno, opcjonalnie)
#   ./install.sh --backup DIR           kopia konfiguracji i danych panelu
#   ./install.sh --rollback DIR         przywrócenie kopii
#   ./install.sh --systemd              instalacja usług (sudo, jawnie)
#   ./install.sh --version
set -euo pipefail
cd "$(dirname "$0")"
MODE=demo; ACTION=install; ARG=""
for a in "$@"; do case "$a" in
  --demo) MODE=demo;; --ros2) MODE=ros2;;
  --check) ACTION=check;; --dev-tests) ACTION=dev-tests;;
  --systemd) ACTION=systemd;; --version) ACTION=version;;
  --backup) ACTION=backup;; --rollback) ACTION=rollback;;
  -*) echo "Nieznana opcja: $a" >&2; exit 2;;
  *) ARG="$a";; esac; done
[ "$ACTION" = version ] && { echo "UGV $(cat VERSION 2>/dev/null || echo dev)"; exit 0; }
command -v python3 >/dev/null || { echo "BŁĄD: brak python3 — zainstaluj Python 3.10+." >&2; exit 1; }
# Miejsce na dysku: jasny komunikat zamiast cichej awarii
FREE_KB=$(df -Pk . | awk 'NR==2{print $4}')
if [ "${FREE_KB:-0}" -lt 102400 ]; then
  echo "BŁĄD: mało miejsca na dysku ($((FREE_KB/1024)) MB wolne, potrzeba min. 100 MB). Zwolnij miejsce i spróbuj ponownie." >&2; exit 1; fi
[ -f config/ugv.yaml ] || { echo "BŁĄD: brak config/ugv.yaml — pobierz kompletne repozytorium." >&2; exit 1; }
python3 - << 'PY'
import sys; sys.path.insert(0,'config')
import ugv_config as c
cfg=c.load(); errs=c.validate(cfg)
if errs:
    print("BŁĄD konfiguracji config/ugv.yaml:"); [print(" -",e) for e in errs]; sys.exit(1)
print("Konfiguracja OK:", c.get(cfg,'vehicle.name'), "port panelu", c.get(cfg,'operator.port'))
PY
case "$ACTION" in
  check)
    echo "Sprawdzenie użytkownika: python3 OK, konfiguracja OK, miejsce na dysku OK."
    echo "Start panelu demo: python3 operator/server.py -> http://localhost:8080"
    echo "To sprawdzenie nie uruchamia testów deweloperskich ani sprzętu.";;
  dev-tests)
    echo "== Testy deweloperskie (nie wymagane do obsługi) =="
    for t in tests/test_*.py; do case "$t" in *browser*) echo "-- $t (przeglądarkowy, pomijam bez Playwright)"; continue;; esac
      echo "-- $t"; python3 "$t"; done
    if command -v g++ >/dev/null; then g++ -std=c++17 tests/test_control_logic.cpp -o /tmp/ugv_tcl && /tmp/ugv_tcl; fi;;
  backup)
    [ -n "$ARG" ] || { echo "Podaj katalog kopii: --backup DIR" >&2; exit 2; }
    # Rzeczywiste ścieżki App: operator/data.json (UGV_OPERATOR_DATA),
    # zdarzenia operator/events.db (UGV_OPERATOR_EVENTS_DB).
    DATA_FILE="${UGV_OPERATOR_DATA:-operator/data.json}"
    EVENTS_FILE="${UGV_OPERATOR_EVENTS_DB:-operator/events.db}"
    mkdir -p "$ARG" || { echo "BŁĄD: nie mogę utworzyć $ARG" >&2; exit 1; }
    cp config/ugv.yaml "$ARG/" || { echo "BŁĄD: kopia config/ugv.yaml" >&2; exit 1; }
    [ -f "$DATA_FILE" ] || { echo "BŁĄD: brak danych panelu $DATA_FILE — kopia byłaby pusta" >&2; exit 1; }
    cp "$DATA_FILE" "$ARG/data.json" || { echo "BŁĄD: kopia $DATA_FILE" >&2; exit 1; }
    if [ -f "$EVENTS_FILE" ]; then
      cp "$EVENTS_FILE" "$ARG/events.db" || { echo "BŁĄD: kopia $EVENTS_FILE" >&2; exit 1; }
    else echo "UWAGA: brak $EVENTS_FILE (zdarzenia nie skopiowane)" >&2; fi
    echo "$(cat VERSION)" > "$ARG/VERSION"; echo "Kopia zapisana w $ARG";;
  rollback)
    [ -n "$ARG" ] && [ -d "$ARG" ] || { echo "Podaj istniejący katalog kopii: --rollback DIR" >&2; exit 2; }
    DATA_FILE="${UGV_OPERATOR_DATA:-operator/data.json}"
    EVENTS_FILE="${UGV_OPERATOR_EVENTS_DB:-operator/events.db}"
    [ -f "$ARG/data.json" ] || { echo "BŁĄD: w kopii brak data.json — nie odtwarzam pustej kopii" >&2; exit 1; }
    cp "$ARG/ugv.yaml" config/ || { echo "BŁĄD: odtworzenie ugv.yaml" >&2; exit 1; }
    mkdir -p "$(dirname "$DATA_FILE")" "$(dirname "$EVENTS_FILE")"
    cp "$ARG/data.json" "$DATA_FILE" || { echo "BŁĄD: odtworzenie $DATA_FILE" >&2; exit 1; }
    if [ -f "$ARG/events.db" ]; then
      cp "$ARG/events.db" "$EVENTS_FILE" || { echo "BŁĄD: odtworzenie $EVENTS_FILE" >&2; exit 1; }
    fi
    echo "Przywrócono kopię z $ARG. Panel startuje z zatrzaskiem STOP — ruch wymaga jawnego resetu i RC.";;
  systemd)
    echo "Instalacja usług systemd/udev (wymaga sudo, wykonujesz świadomie):"
    sudo cp ros2_ws/src/ugv_bringup/systemd/ugv.service /etc/systemd/system/
    sudo cp ros2_ws/src/ugv_bringup/systemd/ugv-panel.service /etc/systemd/system/
    sudo cp ros2_ws/src/ugv_bringup/systemd/ugv-vizanti.service /etc/systemd/system/
    sudo cp ros2_ws/src/ugv_bringup/systemd/99-ugv-esp32.rules /etc/udev/rules.d/
    sudo install -d -m 750 -o ugv -g ugv /etc/ugv
    chmod +x scripts/check_sros2_profile.sh
    sudo systemctl daemon-reload && sudo udevadm control --reload
    # SROS2 fail-closed: unity mają ExecStartPre=check_sros2_profile.sh
    # i ROS_SECURITY_*=Enforce; bez keystore usługi NIE wystartują
    # (brak kluczy = brak sterowania). Provisioning POZA repo, raz:
    if [ ! -d /etc/ugv/sros2_keystore ]; then
      echo "UWAGA: brak /etc/ugv/sros2_keystore — usługi nie wystartują (fail-closed)."
      echo "Provisioning SROS2 (na SBC, jako użytkownik ugv):"
      echo "  ros2 security create_keystore /etc/ugv/sros2_keystore"
      for enc in ugv_bridge ugv_missions ugv_perception nav2 slam ekf sensors description operator_panel vizanti; do
        echo "  ros2 security create_enclave /etc/ugv/sros2_keystore /$enc"
        echo "  ros2 security generate_artifacts -k /etc/ugv/sros2_keystore -e /$enc -p config/security/sros2/policies/$enc.xml"
      done
      echo "  chmod 700 /etc/ugv/sros2_keystore"
    else
      echo "Keystore SROS2 obecny: /etc/ugv/sros2_keystore (artefakty sprawdzi ExecStartPre)."
    fi
    echo "Dane/logi usług: StateDirectory/LogsDirectory (/var/lib/ugv*, /var/log/ugv*) — zgodne z ProtectSystem=strict."
    echo "Włącz autostart: sudo systemctl enable --now ugv.service ugv-panel.service"
    echo "Panel REAL: sekrety/bind w /etc/ugv/panel.env (EnvironmentFile, chmod 600), nie w repo."
    echo "Opcje bringupu/AUTO: /etc/ugv/ugv.env (UGV_ENABLE_*, UGV_KEEPOUT_CONFIRMED — bez potwierdzenia maski brak AUTO)."
    echo "Restart usługi nie powoduje ruchu: panel/most startują z zatrzaskiem STOP.";;
  install)
    if [ "$MODE" = ros2 ]; then
      command -v colcon >/dev/null || { echo "BŁĄD: brak colcon/ROS 2 — patrz ros2_ws/INSTALACJA_SBC.md (ROS2 runtime NIEWYKONANO w środowisku deweloperskim)." >&2; exit 1; }
      (cd ros2_ws && colcon build --symlink-install)
      echo "Start: source ros2_ws/install/setup.bash && ros2 launch ugv_bringup ugv.launch.py"
    fi
    echo "== Gotowe ($MODE), wersja $(cat VERSION) =="
    echo "Panel demo: python3 operator/server.py -> http://localhost:8080"
    echo "Dostęp poza localhost tylko LAN/VPN z UGV_OPERATOR_TOKEN (sterowanie) / UGV_VIEWER_TOKEN (podgląd). Bez publicznych portów."
    echo "UWAGA: pakiet przed testami fizycznymi — to nie jest zgoda na jazdę.";;
esac
