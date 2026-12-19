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
