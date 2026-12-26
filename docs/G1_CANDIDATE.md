# G1 Supervised Patrol — przegląd kandydata

Zakres obejmuje wspólny kod #44 i #45–49 oraz dodatkowy test obrotu.
Ta gałąź służy do odbioru programistycznego. Nie daje zgody na jazdę.

## Decyzje o przeniesieniu zmian

- W profilu SIL pozostają mapa globalna 10 Hz, przeplanowanie 5 Hz,
  Rotation Shim z pamięcią żądania, tolerancja XY 0,18 m oraz początek
  hamowania przy podejściu 0,30 m. Ostatnia zmiana skraca odcinek
  spowolnienia. Przy prędkości regulowanej 0,2 m/s i odległości 0,18 m
  model liniowy daje 0,12 m/s zamiast 0,06 m/s przy 0,60 m.
  Próg mostu w tym profilu to 0,11 m/s. To oszacowanie, zależne od
  długości ścieżki i ograniczeń. Kolejne ograniczniki mogą zatrzymać pojazd.
- Nie przenosić automatycznie tych parametrów na sprzęt. Na RK3588
  bez napędu porównać obciążenie i opóźnienie skan → plan → komenda
  pod obciążeniem kamer, zmierzyć przerwy TF, skanu i sterowania.
  Przed skróceniem hamowania potrzebna zmierzona droga zatrzymania
  na docelowym obciążeniu i nawierzchni. Decyzja sprzętowa właściciela.
- Warunek świeżości startu jest pożądany także na pojeździe. Obecnie
  dotyczy klienta SIL. W produkcji wymaga sprawdzenia czasu sensorów,
  transformacji w chwili skanu i bramki działającej dla każdego źródła
  startu i wznowienia. Nie kopiować wspólnego stempla symulatora do
  niezależnych sensorów. Brak danych musi nadal blokować ruch.
- Test restartu sprawdza anulowanie akcji i nową misję. Nie potwierdza
  zachowania po zwolnieniu fizycznego E-STOP ani po chwilowym ograniczeniu
  przez monitor kolizji w tej samej akcji.

## Odtworzenie

Z katalogu głównego, przy zainstalowanych zależnościach hosta i Playwright

```bash
set -e
for t in tests/test_*.py; do python3 "$t"; done
g++ -std=c++17 -fsanitize=address,undefined tests/test_control_logic.cpp -o /tmp/g1-control
/tmp/g1-control
pio run -e esp32-c3 -e esp32-s3
```

Dla Jazzy użyć środowiska z .github/workflows/nav2-e2e.yml.
Uruchomić pełny zestaw w osobnym środowisku bez sprzętu.

```bash
source /opt/ros/jazzy/setup.bash
(cd ros2_ws && colcon build --symlink-install)
source ros2_ws/install/setup.bash
unset NAV2_E2E_SCENARIOS NAV2_E2E_MODE
bash tests/nav2_e2e/run_nav2_e2e.sh
```

## Ślad dowodowy

- G1.1 — host z przeglądarkami, C++ ASan/UBSan i oba środowiska PlatformIO.
- G1.2 — test_g1_freshness.py i test_stop_contracts.py. STOP panelu i STOP
  misji to różne ścieżki. Testować również brak i starszy pomiar obu osi.
- G1.3 — test_codex_p0b_detection_freshness.py oraz g1_detection_loss.
- G1.4 — test_bridge_logic.py, test_operator.py, test_codex05_teleop_collision.py,
  test_codex10_operator_link.py i test_codex_17_18_bridge_sros2.py.
  Kontrakt SROS2 nie potwierdza konfiguracji wdrożonej sieci.
- G1.5 — sześć scenariuszy Nav2, dwa zaniki danych i STOP podczas obrotu.
  Wynik 8/8 sprzed zaostrzenia kryteriów nie wystarcza do zaliczenia.
- G1.6 — wymagany niezależny przegląd zmian i rozliczenie P0/P1 w #26.
