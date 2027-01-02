# UGV patrolowy 4×4 — pakiet przed testami fizycznymi (M1-M6)

Kompletny projekt: napęd ESP32/EFeru, elektryka/BOM, ROS 2, percepcja
i autonomia w symulacji, panel operatora, monitoring, testy E2E.
**Start:** `./install.sh` (demo panelu od razu) · Dokumentacja:
[docs/DOKUMENTACJA.md](docs/DOKUMENTACJA.md) · TBD sprzętowe:
[hardware/PYTANIA_I_POMIARY_TBD.md](hardware/PYTANIA_I_POMIARY_TBD.md).
To nie jest zgoda na jazdę — zostają kalibracja i testy odbiorcze.

---
# UGV patrolowy 4×4 — projekt v3 (wg założeń Wojtka, 2026-12-16)

To jest wersja pod **Twoje** założenia, zastępuje mój wcześniejszy projekt
UGV-W1 (silniki DC + BTS7960 — tamten wyrzuć). Baza: dwa hoverboardy,
4× BLDC 350 W, płyty z EFeru FOC, RC HOTRC, ESP32 jako kontroler niskiego
poziomu, docelowo RK3588 + ROS 2 + LiDAR + YOLO, patrol ~3000 m²
(kostka/asfalt), dzień i noc, niski koszt, modułowo.

## 1. Architektura (ustalona)

```
HOTRC CT-6A ──2,4 GHz──► F-06A (PWM 6CH) ──┐
                                            ▼
RK3588 (ROS2/Nav2/SLAM/YOLO) ──USB JSON──► ESP32 ──UART──► płyta EFeru PRZEDNIA (FL+FR)
   ▲  LiDAR STL-27L, IMU, GPS, kamery        │     └──UART──► płyta EFeru TYLNA (RL+RR)
   │                                          └── failsafe, ALC, arm, E-stop, telemetria
Router LTE/Wi-Fi (RUT901?) ── Ethernet ── kamery IP, SBC; VPN WireGuard
```

Zasada nadrzędna z Twoich założeń, zachowana w kodzie: **ESP32 pilnuje
napędu niezależnie od SBC**. Awaria ROS 2, routera albo LTE nie zostawia
pojazdu bez nadzoru — RC i failsafe działają zawsze.

## 2. Napęd i mechanika

- 2 kompletne hoverboardy, stalowa rama z kątowników, kosz EURO 600×400,
  koła 6,5", skid-steer, bez zawieszenia, podwozie ~150 zł.
- 4× BLDC 350 W z Hallami, ~620 obr/min przy 42 V bez obciążenia.
  Kontrola: koło 6,5" = 0,165 m → v = π·0,165·620/60 ≈ 5,4 m/s ≈ **19 km/h**,
  czyli Twoje ~20 km/h się zgadza. Patrol 5–8 km/h = 25–40% komendy.
- Rama z kątowników jest sprężysta — przy skid-steer na kostce to wręcz
  pomaga (koła nie walczą tak mocno), ale sprawdź, czy płyty i pakiety nie
  pracują na mocowaniach. Docelowo: poprzeczka usztywniająca na środku.
- Hamowanie: FOC daje hamowanie elektryczne (regen/„electric brake"
  w EFeru). Hamulec mechaniczny parkingowy — najprościej: klin/blokada
  koła albo zacisk rowerowy na jednym kole, tylko postojowy.

## 3. Sterowanie — co jest w kodzie

`firmware/ugv_hoverboard_esp32.ino` (ESP32, Arduino/PlatformIO):

- Odczyt 6 kanałów PWM z F-06A przerwaniami, mapowanie wg fizycznych
  kontrolek CT-6A (v3.3): CH1 skręt, CH2 gaz, CH3 przycisk stopu
  programowego (zatrzask), CH4 przycisk trybu AUTO, CH5 pokrętło arm,
  CH6 pokrętło limitu prędkości. Szczegóły w karcie uruchomienia.
- UART 115200 do obu płyt EFeru (protokół SerialCommand 0xABCD +
  XOR). Ta gałąź wymaga [DriveFrame v1](hardware/eferu/README.md) na obu
  płytach. Zwrot 38 B z CRC zawiera m.in. RPM, DC, Iq, kody i liczniki obu kanałów.
  Standardowe ramki EFeru 18 B nie pozwolą uzbroić tego ESP32.
- **Failsafe:** utrata RC > 300 ms = stop; w AUTO brak komend z SBC
  > 500 ms = stop; napęd tylko po uzbrojeniu CH5; grzybek na GPIO i wymagany osobny tor awaryjny.
- **ALC (propozycja algorytmu, do strojenia):** różnica prędkości stron
  ograniczana tym mocniej, im szybciej jedziesz (przy pełnej prędkości
  zostaje 55% skrętu) + rampa komendy 1,6/s. To usuwa szarpanie i
  większość poślizgu na kostce, a w miejscu nadal skręcasz pełną mocą.
  Parametry `ALC_STEER_AT_SPEED` i `RAMP_PER_S` w kodzie.
- Limit w ESP dotyczy komendy. Prędkość rzeczywista wymaga pomiaru.
- Telemetria JSON 10 Hz po USB do SBC.

Most ROS 2 ↔ ESP32 (RK3588) to wyłącznie pakiet
`ros2_ws/src/ugv_bridge/ugv_bridge/ugv_bridge.py` (entry point
`ugv_bridge`, start przez `ros2 launch ugv_bringup ugv.launch.py` po
`./install.sh --ros2`): `/cmd_vel` → JSON do ESP32, telemetria →
`/odom` (z RPM kół) i `/battery_state`, a ruch AUTO tylko przy zgodzie
`/ugv/safety_gate` z węzła misji i bramce zerowej ramki po STOP
(`zero_gate`). Do zmierzenia: rozstaw kół.
Stara ścieżka `ros2/ugv_bridge.py` jest WYCOFANA i ZABLOKOWANA
(fail-closed, Codex 17): nie miała bramek `safety_gate`/`zero_gate`,
więc jej uruchomienie kończy się błędem wskazującym most pakietowy —
nie uruchamiać, nie kopiować z historii jako wdrożenia.

⚠️ **ESP32-C3 Super Mini to wąskie gardło:** mało GPIO, 2 UART-y.
Sketch mieści się (RC 6 pinów + 2 UART-y + E-stop, SBC po natywnym USB),
ale na czujniki przy ESP32 miejsca już nie ma. IMU/GPS/radar/termowizja
i tak powinny iść do SBC. Jeśli chcesz zapas — ESP32-S3 docelowo, C3 na
prototyp. **Uwaga (poprawka 2026-12-17): zestawy pinów C3 i S3 różnią
się** — na S3 GPIO20 to USB D+, a GPIO0/GPIO3 to piny strapping, więc
okablowanie C3 na S3 zabiłoby telemetrię USB i mogłoby blokować start.
Firmware przełącza piny sam per target; tabele okablowania i kolejność
testów: `KARTA_PIERWSZEGO_URUCHOMIENIA.md`.

⚠️ Kierunki kół i miksowanie EFeru (`speedL = speed − steer`) zweryfikuj
**na podniesionych kołach**; odwrotne strony poprawiasz flagami `INV_*`
w kodzie, nie przekładaniem przewodów silników.

⚠️ **USB CDC:** `Serial` w tym sketchu to natywne USB do SBC. Przy kompilacji
włącz „USB CDC On Boot" (Arduino IDE: Tools → USB CDC On Boot → Enabled;
PlatformIO: gotowy `platformio.ini` w pakiecie ma to ustawione dla C3 i S3).
Bez tego `Serial` ląduje na UART0 i gryzie się z UART-em tylnej płyty.
Firmware skompilowany w PlatformIO 2026-12-16: ESP32-C3 (flash 24,1%,
RAM 4,7%) i ESP32-S3 (flash 9,7%, RAM 7,3%) — nadal nietestowany na sprzęcie.

## 4. Zasilanie — 12S2P na ogniwach pryzmatycznych

Docelowy pakiet: **12S2P na ogniwach pryzmatycznych** (nie cylindrycznych
21700 — stąd pojemność rzędu kilku kWh; dokładny model ogniwa, Ah i masa
do wpisania, gdy będzie wybrany). Przy 44,4 V nominalnie 6,85 kWh oznacza
~154 Ah, czyli ogniwa ~77 Ah w układzie 2P — rząd wielkości się zgadza
dla dużych pryzmatyków EV.

**50 V na płytach hoverboardowych:** wg opracowań społeczności EFeru
płyty znoszą 12S (50,4 V maks.) — Wojtek potwierdził 2026-12-16, że
idziemy w tę stronę. Do ustawienia w konfiguracji EFeru przy przejściu
na 12S: kalibracja pomiaru napięcia, progi low-battery i limity prądu.
Do dobrania: BMS 12S, ładowarka 50,4 V, mocowanie pakietu (masa pryzmatyków
robi za balast nisko w ramie — dobrze dla stabilności skid-steer).

Przebieg 500 km/mies. przy patrolu 6 km/h to ~83 h jazdy miesięcznie.
Pomiar Wh całego pojazdu wymaga osobnego pomiaru na pakiecie. Szacunkowo
licz 60–120 Wh/km w terenie zabudowanym → 30–60 kWh/mies. z gniazdka.

## 5. Percepcja i komputery (kandydaci z założeń)

- **SBC:** CHERRY JAGUAR RK3588 — dobry pod ROS 2 + YOLO (NPU 6 TOPS),
  zakup niepotwierdzony. Tańsza alternatywa: Orange Pi 5 (ten sam RK3588S).
- **LiDAR:** STL-27L (DTOF, UART) — sensowny do SLAM na 3000 m²; tańsze
  2D (LD19/LD06) mają mniejszy zasięg, na otwartym placu to boli.
- **IMU MPU6050 + GPS NEO-M8N:** do SBC, fuzja z odometrią kół w
  `robot_localization`. Sam GPS na 3000 m² nie wystarczy do patrolu —
  SLAM z LiDAR-a jest główną lokalizacją, GPS tylko pomocniczy.
- **Radar mmWave (masz) + AMG8833 8×8:** czujniki pomocnicze nocne,
  do SBC po UART/I2C. AMG8833 nie zastąpi kamery termowizyjnej, ale
  wykryje ciepły kształt człowieka z kilku metrów.
- **Kamery:** Tapo C530WS ma RTSP lokalnie (działa bez chmury, ale
  konfiguracja przez aplikację TP-Link). Do YOLO lepsza kamera IP
  z RTSP po Ethernet/PoE albo USB/MIPI do SBC. Model do ustalenia.

## 6. Łączność

RUT901 spełnia wymagania (LTE, failover, WireGuard, Ethernet), ale jest
drogi. Tańsze opcje z OpenWrt i modemem LTE (np. GL.iNet) dają to samo
programowo, słabiej z temperaturą i watchdogiem sprzętowym. Sieć lokalna
pojazdu musi działać bez internetu — tak jest w tej architekturze.
Panel: Vizanti + ROS 2.

## 7. Etapy (2/8 zrobione wg założeń)

1. ✅ Podwozie — dwa hoverboardy na wspólnej ramie
2. ✅ Podstawowy napęd — 4 silniki + EFeru FOC
3. ⬜ Sterowanie RC — HOTRC (CT-6A preferowana, DS-600 alternatywa)
4. ⬜ ESP32 — kod w tym pakiecie: RC, ALC, telemetria, failsafe
5. ⬜ Łączność — router, VPN, kamery
6. ⬜ Komputer pokładowy — Linux, ROS 2, Vizanti (most w pakiecie)
7. ⬜ Nawigacja — LiDAR, IMU, odometria, SLAM, Nav2
8. ⬜ Patrol inteligentny — YOLO, misje automatyczne

Budżet: podwozie 150 zł, kompletny prototyp autonomiczny szac. 3 950–5 700 zł
(bez dużego pakietu docelowego i transmisji danych).

## 8. Do ustalenia (Twoja lista, bez zmian)

Aparatura RC ostatecznie · komunikacja ESP32↔płyty (tu: UART EFeru) ·
algorytm ALC (tu: propozycja) · model LiDAR-a · zakup SBC · router ·
kamery · akumulator i ładowarka (patrz pkt 4) · hamowanie ·
masa, udźwig i rzeczywisty zasięg (do zmierzenia).

## 9. Pierwsze testy v5

[Schemat połączeń](hardware/UGV-v5.pdf) · [Konfiguracja EFeru](hardware/eferu/README.md) · [Karta stanowiskowa](KARTA_PIERWSZEGO_URUCHOMIENIA.md)

Przy odłączonej trakcji sprawdź każdy kanał, utratę i powrót RF oraz STOP.
Z jednym sterownikiem uzbrojenie jest zabronione przez firmware. Neutral
gazu nie dowodzi utraty RF. Szczegóły blokady CH5 po starcie i po STOP
opisuje karta. Próby ruchowe wymagają odrębnej decyzji właściciela.
