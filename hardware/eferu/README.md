# Konfiguracja EFeru — szablony per rewizja (M1)

Obie płyty: ta sama wersja EFeru hoverboard-firmware-hack-FOC (zapisać
commit/tag: TBD), identyczne ustawienia poza kierunkiem silników.

## Wybór szablonu

1. Zidentyfikuj rewizję płyty (oznaczenia PCB, foto) — TBD, patrz tabela pytań.
2. Wybierz kabel sideboard: lewy długi = USART2, prawy krótki = USART3.
3. Użyj `config_usart2.h.txt` albo `config_usart3.h.txt` jako listy
   ustawień do przeniesienia do `config.h` EFeru (to szablon parametrów,
   nie gotowy plik do kompilacji bez weryfikacji z wersją upstream).

## Zasady niezmienne (kontrakt z ESP32)

- Protokół SerialCommand/SerialFeedback 115200, ramka feedbacku **18 B**:
  `ENABLE_ODOMETRY` wyłączone (22 B psuje parser ESP32).
- Timeout komunikacji UART 0,5–1 s: płyta sama zatrzymuje silniki po
  zaniku komend (reset/zawieszenie ESP32).
- Limity: prąd silnika i baterii dobrane do pakietu/okablowania (TBD),
  limit RPM ~1000 programowo (realnie ~620 przy 42 V bez obciążenia).
- Tryb regulacji: SPD_MODE rozważyć; zmienia skalowanie komendy —
  zweryfikować RPM przy komendzie 0,4 na klockach (limit AUTO to limit
  komendy, nie gwarantowane 8 km/h).
- Hamowanie/rekuperacja: świadomie, z zapasem napięciowym pakietu.
- 10S→12S: kalibracja pomiaru napięcia, progi low-battery, limity prądu
  przeliczone; **nie podłączać 12S przed weryfikacją kondensatorów szyny**.
