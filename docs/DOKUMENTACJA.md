# UGV patrolowy 4×4 — dokumentacja kompletna (M6)

Pakiet przed testami fizycznymi. **To nie jest zgoda na jazdę** — zostają
kalibracja i testy odbiorcze na sprzęcie (docs/TESTY_STANOWISKOWE_I_AKCEPTACYJNE.md).

## 1. Montaż
Rama z kątowników + dwa hoverboardy (4× BLDC 350 W, płyty EFeru FOC),
kosz EURO 600×400, koła 6,5", skid-steer. Elektryka: hardware/SCHEMAT_ELEKTRYCZNY.md,
BOM: hardware/BOM.csv, okablowanie: hardware/OKABLOWANIE.md, konfiguracja
EFeru: hardware/eferu/. Stanowisko na pakietach 10S; 12S2P dopiero po
weryfikacji kondensatorów szyny i BMS (hardware/PYTANIA_I_POMIARY_TBD.md).

## 2. Instalacja
`./install.sh` — testy hosta + tryb demo panelu od razu.
`./install.sh --ros2` — budowa workspace ROS 2 (wymaga ROS 2 + colcon,
instrukcja: ros2_ws/INSTALACJA_SBC.md). `--systemd` wypisuje komendy
instalacji usługi i reguły udev (sudo świadomie, ręcznie).
Firmware ESP32: PlatformIO, środowiska esp32-c3 / esp32-s3 (`pio run`),
USB CDC On Boot. Konfiguracja domyślna: config/ugv.yaml; kalibracja kół:
config/kalibracja_kol.yaml. Sekrety (webhook/ntfy/Telegram/WireGuard)
wyłącznie ze zmiennych środowiskowych, nigdy w repo.

## 3. Użytkowanie
Panel operatora: `python3 operator/server.py` → http://localhost:8080
(telefon/PC/panel ścienny, demo bez sprzętu). RC HOTRC: CH1 skręt,
CH2 gaz, CH3 stop programowy, CH4 AUTO, CH5 arm (zbocze, neutralne
drążki, obie płyty), CH6 limit prędkości. AUTO wymaga świeżej zerowej
komendy SBC; utrata łączności = STOP bez samowznowienia. Misje patrolowe,
harmonogramy, historia zdarzeń i powiadomienia: operator/MONITORING.md.
Sieć/Vizanti: ros2_ws/SIEC_I_VIZANTI.md. Percepcja/autonomia:
ros2_ws/PERCEPCJA_I_AUTONOMIA.md (symulacja ≠ real; fizycznie RC+operator).

## 4. Serwis
Objawy i przyczyny: brak arm (płyty/CH3/neutral), FAULT (utrata płyty,
fs_guard, CH3, SBC w AUTO), ESTOP (grzybek/CH3 — kasuje sekwencja re-arm),
brak telemetrii (UART, ENABLE_ODOMETRY zakazane), panel offline.
Logi: historia zdarzeń SQLite panelu, /ugv/status, /diagnostics.
Części i alternatywy: hardware/BOM.csv.

## 5. Testy
Host: `for t in tests/test_*.py; do python3 $t; done`, C++:
`g++ -std=c++17 tests/test_control_logic.cpp -o /tmp/t && /tmp/t`,
firmware: `pio run -e esp32-c3 -e esp32-s3`, E2E: tests/test_e2e.py.
Stanowiskowe i akceptacyjne: docs/TESTY_STANOWISKOWE_I_AKCEPTACYJNE.md,
karta pierwszego uruchomienia: KARTA_PIERWSZEGO_URUCHOMIENIA.md.
NIEWYKONANO bez sprzętu/ROS 2 oznaczane wprost, bez deklaracji sukcesu.

## 6. TBD przed jazdą
Pełna lista: hardware/PYTANIA_I_POMIARY_TBD.md (rewizja płyt, kondensatory,
failsafe HOTRC, kierunki/znaki RPM, promień/rozstaw, ogniwa 12S2P, masa,
modele czujników/routera/kamery, wagi YOLO, waypointy po mapowaniu).


## Backup i rollback

- Backup przed aktualizacją: `tar czf ugv-backup-$(date +%F).tgz config operator/data.json hardware/PYTANIA_I_POMIARY_TBD.md`
  oraz kopia firmware ESP32/EFeru i konfiguracji routera (poza repo).
- Dane zdarzeń/harmonogramów: plik SQLite panelu kopiować przy zatrzymanym
  serwerze; sekrety (tokeny) tylko w zmiennych środowiskowych, nie w backupie repo.
- Rollback: przywróć katalog z backupu albo `git checkout <poprzedni SHA>`
  na gałęzi roboczej; firmware ESP32 wgraj poprzednią wersję PlatformIO
  (`pio run -e esp32-s3 -t upload`) przy kołach uniesionych.
- Po rollbacku: testy hosta (`./install.sh --demo`) i karta pierwszego
  uruchomienia od nowa. Rollback nie cofa zmian sprzętowych (okablowanie,
  konfiguracja EFeru) — te zapisuj w dzienniku warsztatu.
