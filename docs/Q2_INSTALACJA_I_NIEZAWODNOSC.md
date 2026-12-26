# Q2 — instalacja, niezawodność, prywatność

## Instalacja użytkownika (bez testów deweloperskich)
- `./install.sh --check` — jawne sprawdzenie: python3, walidacja `config/ugv.yaml`, miejsce na dysku; nie uruchamia testów ani sprzętu.
- `./install.sh` — demo; `./install.sh --ros2` — budowa ROS 2 (wymaga colcon; w środowisku deweloperskim ROS2 runtime **NIEWYKONANO**: `cd ros2_ws && colcon build --symlink-install && source install/setup.bash && ros2 launch ugv_bringup ugv.launch.py`).
- `./install.sh --dev-tests` — testy deweloperskie osobno (nie wymagane do obsługi; przeglądarkowe pomijane bez Playwright).
- `./install.sh --version` — wersja z pliku `VERSION`.
- Backup/rollback: `./install.sh --backup DIR`, `./install.sh --rollback DIR` (konfiguracja + dane panelu + zdarzenia); po rollback panel startuje z zatrzaskiem STOP.
- Błąd/brak miejsca: instalator kończy się czytelnym komunikatem PL i kodem != 0.
- Usługi: `./install.sh --systemd` instaluje unit+udev przez jawne sudo; autostart `systemctl enable --now ugv.service`; restart usługi/panelu/SBC nie powoduje ruchu (zatrzask STOP, bramki RC/ESP32).

## Dostęp i prywatność
- Poza loopback tylko LAN/VPN, bez publicznych portów i domyślnych haseł; sekrety wyłącznie env.
- Role: `UGV_OPERATOR_TOKEN` = sterowanie (POST), `UGV_VIEWER_TOKEN` = podgląd (tylko GET). Strumienie kamer i dowody zdarzeń prywatne: retencja i uprawnienia 0600 (Q1), dostęp przez panel z tokenem, nie publikować URL-i kamer.
- Rotacja logów: `docs/logrotate-ugv.conf` (skopiować do /etc/logrotate.d/ugv) + retencja zdarzeń `UGV_EVENTS_RETENTION_DAYS`.

## CI
Workflow `.github/workflows/ci.yml` jest aktywny i działa na push/PR
(testy hosta + C++ + PlatformIO C3/S3). `docs/ci-workflow.yml` to jego
kopia źródłowa: integracja GitHub nie ma uprawnienia workflows, więc
zmianę workflow wgrywa właściciel w UI repo, kopiując ten plik 1:1 do
`.github/workflows/ci.yml`. Job `browser` (Playwright/Chromium, testy
`tests/test_*browser*.py`) i kontrola czystego drzewa po testach są
przygotowane w kopii źródłowej (ustalenie 16) i zaczną działać po tym
ręcznym wgraniu; do tego czasu testy przeglądarkowe są w CI pomijane
(SKIP != PASS). Zrzuty testów UI idą domyślnie do katalogu
tymczasowego; odświeżenie `docs/ui/` tylko jawnie przez
`UGV_SCREENSHOT_DIR=docs/ui`. Manualnie bez CI: `./install.sh --dev-tests`.

## Scenariusze awarii (status odzyskiwania, bramki wznowienia)
| Awaria | Zachowanie | Wznowienie |
|---|---|---|
| Łączność/UART ESP32 | most: STOP zatrzask, status niedostępny | jawny reset + świeży status + RC |
| Restart SBC/panelu/routera | start z STOP, brak auto-ruchu/misji | operator: reset, nowa misja |
| Czujnik/kamera | diagnostyka „brak danych", nie zielony | po powrocie świeżych danych |
| Nieaktualna telemetria | wygaszenie baterii/odom, blokada planowania | świeży ważny status |
| Dysk/powiadomienia | komunikat błędu, kolejka retransmisji bez duplikatów | po zwolnieniu miejsca/kanale |
Dowody: `tests/test_q2_install_failure.py`, `tests/test_stop_contracts.py`, `tests/test_e2e.py`, `tests/test_q1_ux.py`.
