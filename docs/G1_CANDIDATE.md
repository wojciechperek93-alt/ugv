# G1 Supervised Patrol — przegląd kandydata

Zakres obejmuje kod z #44, wspólne testy #45–50, test kamery z #51 oraz ogranicznik obrotu w moście ROS.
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
- Test restartu sprawdza anulowanie akcji i nową misję. Osobny test
  g1_monitor_release potwierdza w SIL powrót obrotu po PolygonSlow
  w tej samej akcji Nav2. Sprzętowy E-STOP pozostaje poza tym dowodem.
- **Przed jazdą autonomiczną** właściciel musi zatwierdzić i zweryfikować
  profil ogranicznika obrotu. Parametr nav_spin_rise_rad_s2 domyślnie
  wynosi 0 (wyłączony). W SIL wynosi 1 rad/s². Konfiguracja wdrożona
  z wartością 0 pozostawia zidentyfikowany skok po zwolnieniu monitora.
- Ogranicznik obejmuje obrót Nav2 w miejscu. W ruchu z jednoczesną
  komendą jazdy i skrętu pozostaje ryzyko skoku prędkości kątowej
  po zwolnieniu monitora. Rozliczenie tego ryzyka należy do oceny
  profilu przed jazdą. SIL nie sprawdza tej kombinacji.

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
- G1.5 — 10/10 w SIL na migawce 4427aa8, w tym STOP podczas obrotu
  i zwolnienie PolygonSlow w tej samej akcji. Kod wykonawczy zgodny
  z 53bfcbe, który dodatkowo uzupełnia atrapę w teście reconnect.
  Śliwka sprawdziła kod i przeliczyła komplet próbek. Dostęp Śliwki do
  surowych artefaktów Actions pozostaje otwarty.
  [Jazzy](https://github.com/wojciechperek93-alt/ugv/actions/runs/52022235637)
  · [CI 53bfcbe](https://github.com/wojciechperek93-alt/ugv/actions/runs/52022568413)
- G1.6 — wymagany niezależny przegląd zmian i rozliczenie P0/P1 w #26.

## Powiązanie z rejestrem #26

| ID | Dowód i granica weryfikacji |
|---|---|
| 01, 02, 20 | test_g1_freshness, test_codex02_stop_panelu, test_stop_contracts. Sprzętowy STOP wymaga pomiaru. |
| 04, 05, 10 | test_codex04_osoba_zwierze, test_codex05_teleop_collision, test_codex10_operator_link, SIL. Brak oceny modelu w nocy. |
| 06 | test_d134_supervised sprawdza FAULT przy terminie i braku postępu. SIL wymaga potwierdzenia konfiguracji przez status węzła przed startem. |
| 07, 08, 09, 11 | test_fault_resume_diagnosis, test_codex08_reconnect_lock, test_codex09_mcu_ready, test_esp32_port_alias. Port i numer seryjny do sprawdzenia na SBC. |
| 12, 14, 15, 16 | test_codex12_rpm_current_trip, test_freshness_wrap.cpp, test_safety_gates, test_codex16_ci_hygiene. Prądy i QoS rzeczywistego skanera pozostają do pomiaru. |
| 17, 18, 19, 21, W1 | test_codex_17_18_bridge_sros2, test_codex19_no_amplification, test_codex21_eferu_templates, test_control_logic.cpp. Wymagany test z rzeczywistym watchdogiem i firmware płyt. |
| 03, 13, 22–24 | G2+ ze sprzętem. Znaki miksera, RC hold-last, transport POWER, mapa posesji, hamowanie i czujniki pozostają niepotwierdzone. |

Limity dla krótkich tras SIL wynoszą 120 s na cel oraz 60 s bez
zbliżenia do celu. Mają wykryć długi postój przed końcem limitu scenariusza
i umożliwić normalne przeplanowanie przy dwóch blokadach. Są to założenia
testowe. Wartości produkcyjne domyślnie wynoszą zero. Przed jazdą trzeba
dobrać je do długości odcinków i terenu oraz potwierdzić na starcie.
Sprawdzić zawinięcie czasu także poza standardowym krokiem CI.

```bash
g++ -std=c++17 -fsanitize=address,undefined -no-pie tests/test_freshness_wrap.cpp -o /tmp/g1-wrap
/tmp/g1-wrap
```
