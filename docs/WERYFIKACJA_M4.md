# Weryfikacja M4 — wykonano / NIEWYKONANO

Wykonano na hoście (2026-12-19):
- `python3 tests/test_bridge_logic.py` OK
- `python3 tests/test_mission_logic.py` OK
- `python3 tests/test_sim_scenarios.py` OK (mock protokołu: misja,
  przeszkoda/STOP, utrata komunikacji, limit/deadband, ścisłe ramki)
- `g++ -std=c++17 -fsanitize=address,undefined tests/test_control_logic.cpp` OK
- walidacja YAML/XML OK
- PlatformIO ESP32-C3 i ESP32-S3: patrz raport PR (kompilacja lokalna)
- CI: `docs/ci-workflow.yml` — integracja GitHub odrzuciła push do
  `.github/workflows/` (403, brak uprawnienia workflows); Wojtek może
  przenieść plik do `.github/workflows/ci.yml` w UI repo. Do tego czasu
  CI na GitHubie: NIEWYKONANO.

NIEWYKONANO (brak środowiska/sprzętu; polecenia docelowe):
- Gazebo/ROS 2 runtime: `colcon build && ros2 launch ugv_bringup ugv.launch.py`
- Testy fizyczne: karta uruchomienia + `docs/TESTY_STANOWISKOWE_I_AKCEPTACYJNE.md`
- Pomiary TBD: `hardware/PYTANIA_I_POMIARY_TBD.md`
Powtarzalne uruchomienie testów hosta: polecenia powyżej z katalogu repo.
