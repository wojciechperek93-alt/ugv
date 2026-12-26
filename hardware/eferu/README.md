# Konfiguracja EFeru — szablony per rewizja (M1)

Obie płyty: ta sama wersja EFeru hoverboard-firmware-hack-FOC,
identyczne ustawienia poza kierunkiem silników.

**Przypięta rewizja szablonów:** EFeru/hoverboard-firmware-hack-FOC
commit `4f141cbc97b297e194fd58e56444bd0322f902ac` (skrót `4f141cb`).
Szablony `config_usart2.h.txt` / `config_usart3.h.txt` zweryfikowano
wobec `Inc/config.h` tej rewizji (sekcja `VARIANT_USART`):
`CONTROL_SERIAL_USART2/3` wymaga wartości `0` (priorytet wejścia;
puste makro nie kompiluje się), `FEEDBACK_SERIAL_USART2/3` jest
flagą bez wartości, `SPD_MODE` jest stałą trybu wybieraną przez
`CTRL_MOD_REQ`, a timeout to istniejąca linia `SERIAL_TIMEOUT`
(upstream 160 ≈ 0,8 s). Budowa z innej rewizji wymaga ponownego
porównania szablonów z jej `config.h`. To przypięcie dotyczy
szablonów — wersja faktycznie wgrana na płyty, rewizja PCB,
`BOARD_VARIANT` i przypisanie przewodów/pinów nadal: TBD,
do zapisania po identyfikacji egzemplarzy.

## Wybór szablonu

1. Zidentyfikuj rewizję płyty (oznaczenia PCB, foto) — TBD, patrz tabela pytań.
2. Wybierz kabel sideboard: lewy długi = USART2, prawy krótki = USART3.
3. Użyj `config_usart2.h.txt` albo `config_usart3.h.txt` jako listy
   ustawień do edycji istniejącego `Inc/config.h` z przypiętej
   rewizji (to szablon parametrów, nie plik do wklejenia ani
   `#include`; nie dopisuj drugich `#define` o tej samej nazwie).
   Walidacja szablonów: `tests/test_codex21_eferu_templates.py`.

## Zasady niezmienne (kontrakt z ESP32)

- Protokół SerialCommand/SerialFeedback 115200, ramka feedbacku **18 B**:
  `ENABLE_ODOMETRY` wyłączone (22 B psuje parser ESP32).
- Timeout komunikacji UART 0,5–1 s: płyta sama zatrzymuje silniki po
  zaniku komend (reset/zawieszenie ESP32).
- Limity: prąd silnika i baterii dobrane do pakietu/okablowania (TBD),
  limit RPM ~1000 programowo (realnie ~620 przy 42 V bez obciążenia).
- Tryb regulacji: `CTRL_MOD_REQ` ustawiony na `SPD_MODE` rozważyć
  (edycja istniejącej linii; `SPD_MODE` to stała, nie flaga);
  zmienia skalowanie komendy —
  zweryfikować RPM przy komendzie 0,4 na klockach (limit AUTO to limit
  komendy, nie gwarantowane 8 km/h).
- Hamowanie/rekuperacja: świadomie, z zapasem napięciowym pakietu.
- 10S→12S: kalibracja pomiaru napięcia, progi low-battery, limity prądu
  przeliczone; **nie podłączać 12S przed weryfikacją kondensatorów szyny**.
