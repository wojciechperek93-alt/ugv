# UGV — raport skonsolidowanego RC (przed testami fizycznymi)

Data: 2026-12-19. Wersja: `1.0.0-rc2` (plik `VERSION`).

## Skład tego RC (jeden spójny SHA, bez scalania do main)

Gałąź `rc-final` = baza `cyber-1-5` @ `0faed7a` (CYBER — ZAKOŃCZONY
PROGRAMOWO, komentarz PR #8 7869833093; zawiera PR #7 / development
`7f76666`) + zestaw POWER z PR #10 @ `82d9773` (POWER — ZAKOŃCZONY
PROGRAMOWO, komentarz PR #10 7869833269; baza PR #10 była starsza:
`ef4a14d`). Zestawy plików PR #8 (poprawki 2: 4 pliki) i PR #10
(10 plików) są rozłączne; konsolidacja nie zmienia logiki żadnego
z nich i nie dodaje funkcji.

Kolejność ewentualnego scalania (decyzja Wojtka, nie wykonywać
automatycznie): ten PR zastępuje #7/#8/#10 jako jeden nośnik RC.

## Dowody testów na skonsolidowanym stanie (2026-12-19, host)

- Wszystkie `tests/test_*.py`: PASS (20 plików), w tym
  `test_power.py` 18/18, `test_cyber1_config`, `test_cyber1_runtime`,
  `test_cyber2_api` (z rzeczywistym testem JS), `test_cyber4_integrity`,
  `test_safety_gates`, `test_stop_contracts`, `test_evidence_contract`,
  `test_demo_camera`, `test_e2e`, `test_q_closure`.
- `test_browser_panel.py` i `test_q1_browser.py`: SKIP — brak
  Playwright/Chromium w środowisku (nie PASS).
- C++ `tests/test_control_logic.cpp` (g++, ASan/UBSan): OK.
- PlatformIO ESP32-C3/S3: NIEWYKONANO w tym przebiegu (brak pio
  w środowisku); firmware niezmieniony względem przebiegów, w których
  C3+S3 kompilowały się SUCCESS (PR #8/#10).
- ROS 2/Nav2/SROS2/nftables runtime: NIEWYKONANO (brak środowiska);
  CI GitHub Actions: 0 uruchomień, aktywacja TBD.

## Ograniczenia i TBD (bez deklaracji gotowości do jazdy)

- REAL POWER nieaktywny bez sprzętu/konfiguracji: fizyczny feedback,
  tor standby/DC/DC, interfejs RUT901 lub alternatywy, pobór/rezerwa,
  lokalne OFF, pomiary stanowiskowe (TBD sekcja P).
- CYBER: rzeczywista konfiguracja routera/segmentacji/kamer,
  SROS2/ROS 2 runtime na SBC, aktywacja CI, klucz podpisu wydania.
- M3/Q3 fizyczne: granice/maska posesji i marginesy, kalibracja SOC
  i próg rezerwy, parametry czujników, sprzętowy E-stop/RC,
  droga hamowania, masa/stabilność — procedury w
  `docs/TESTY_STANOWISKOWE_I_AKCEPTACYJNE.md`, wyniki NIEWYKONANE.
- Instrukcje: `docs/DOKUMENTACJA.md` (indeks),
  `docs/PRZEWODNIK_PL.md`, `docs/DOKUMENTACJA_DO_DRUKU.html`,
  `power/README.md`, `hardware/BOM.csv`,
  `hardware/PYTANIA_I_POMIARY_TBD.md` (jedna tabela TBD).

Pakiet programowy przed testami fizycznymi nie jest zgodą na jazdę:
pozostają montaż, konfiguracja/kalibracja sprzętowa i kontrolowane
testy odbiorcze.
