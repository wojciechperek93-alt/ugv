# Zrzuty panelu operatorskiego (tryb DEMO)

Autentyczne zrzuty aktualnego panelu demo z działającego serwera
(`python3 operator/server.py`), wykonane Chromium headless przez
`tests/test_browser_panel.py` (Playwright). Tryb demo jest oznaczony
w nagłówku panelu („DEMO · ARMED") — to nie jest obraz z pojazdu.

- `panel-desktop.png` — widok Status, 1600×900 (ekran ścienny/PC)
- `panel-sterowanie.png` — zakładka Sterowanie (deadman), 1600×900
- `panel-telefon.png` — widok Status, 390×844 (telefon)

Ten sam skrypt testuje w przeglądarce: zwolnienie deadman,
przełączenie zakładki podczas trzymania i utratę połączenia
(offline) — każde zatrzymuje pojazd demo.

## Q1 (autentyczne zrzuty DEMO, `tests/test_q1_browser.py`)
- `q1-pulpit-desktop.png` — pulpit ścienny 1600×900: kamery
  (niedostępne), mapa occupancy demo, telemetria, misja, alert.
- `q1-alert.png` — globalny baner „Wykryto osobę" na zakładce Status,
  STOP widoczny.
- `q1-diagnostyka.png` — diagnostyka podzespołów („brak danych").
- `q1-telefon.png` — telefon 390×844, duży przyklejony STOP.

Binarny push PNG bywa niedostępny w integracji GitHub, dlatego każdy
`q1-*.png` ma jawny odpowiednik `q1-*.png.base64`. Odtworzenie:
`base64 -d q1-pulpit-desktop.png.base64 > q1-pulpit-desktop.png`
(analogicznie pozostałe). Zrzuty pulpit/telefon odświeżone 2026-12-19
Chromium headless z działającego panelu demo.

## Odświeżanie zrzutów (ustalenie 16)

Testy przeglądarkowe (`tests/test_*browser*.py`) zapisują zrzuty
domyślnie do katalogu tymczasowego i nie zmieniają repo. Zrzuty w tym
katalogu odświeża się wyłącznie jawnie, np.:
`UGV_SCREENSHOT_DIR=docs/ui python3 tests/test_browser_panel.py`
(analogicznie pozostałe testy), a wynik przegląda przed commitem.
