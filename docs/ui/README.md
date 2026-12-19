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
