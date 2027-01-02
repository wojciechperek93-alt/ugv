# ESP32 i dwie płyty EFeru w UGV v5

[Schemat PDF](../UGV-v5.pdf) • [Karta bez napędu](../../KARTA_PIERWSZEGO_URUCHOMIENIA.md) • [Źródła EFeru](https://github.com/EFeru/hoverboard-firmware-hack-FOC/tree/4f141cbc97b297e194fd58e56444bd0322f902ac)

Wersja odniesienia to `4f141cbc97b297e194fd58e56444bd0322f902ac`.
Wgrana wersja, zgodność sprzętu i mapowanie przewodów pozostają **TBD**.
Nie wgrywaj gotowego obrazu przed identyfikacją. Protokół jest taki sam dla obu osi.
Każdy sterownik ma swój mikrokontroler i obsługuje dwa silniki z czujnikami Halla.

| Oś | PCB, MCU, BOARD_VARIANT | SWD | Złącze, GND, TX, RX, zasilanie | Plik, SHA256, kalibracja, L/R |
|---|---|---|---|---|
| Przód FL/FR | TBD | TBD | TBD | TBD |
| Tył RL/RR | TBD | TBD | TBD | TBD |

## 1. Identyfikacja

Odczytaj oznaczenia PCB i MCU z obu stron każdej płyty, porównaj schemat i wariant
pinów. [Środowisko PlatformIO](https://github.com/EFeru/hoverboard-firmware-hack-FOC/blob/4f141cbc97b297e194fd58e56444bd0322f902ac/platformio.ini#L48-L66)
zakłada genericSTM32F103RC i ST-Link. Przy innym MCU wstrzymaj zapis do
potwierdzenia pełnej zgodności. Nie wybieraj BOARD_VARIANT z samej nazwy MCU.
Wykonaj kopię oryginału, o ile odczyt jest dozwolony. Nie zdejmuj zabezpieczeń odczytu.

Ponumeruj styki od wskazanego na zdjęciu końca. Na odłączonej i rozładowanej
płycie sprawdź połączenia z dokumentacją i ciągłość. Potwierdź poziomy przed
podłączeniem ESP przy osobnym odbiorze elektrycznym. GND sygnału musi mieć
wspólne odniesienie z ESP. Czwartą żyłę zasilającą zaizoluj osobno.
Nie wolno podać 5 V ani napięcia zasilania sideboard na GPIO.

| Port na pojedynczej płycie | TX płyty → RX ESP | RX płyty ← TX ESP | Zwykle | Szablon |
|---|---|---|---|---|
| [USART2](https://github.com/EFeru/hoverboard-firmware-hack-FOC/blob/4f141cbc97b297e194fd58e56444bd0322f902ac/Src/setup.c#L124-L136) | PA2 | PA3 | lewy długi | [2](config_usart2.h.txt) |
| [USART3](https://github.com/EFeru/hoverboard-firmware-hack-FOC/blob/4f141cbc97b297e194fd58e56444bd0322f902ac/Src/setup.c#L179-L190) | PB10 | PB11 | prawy krótki | [3](config_usart3.h.txt) |

PA/PB to funkcje MCU, nie kolejność styków wtyczki. Obie płyty mogą używać
USART2, bo na ESP są to niezależne UART1 (przód) i UART0 (tył).
Użyj jednej pary TX/RX na płytę. Nie łącz jej równolegle z oryginalnym sideboardem.

## 2. Konfiguracja do kompilacji

W katalogu źródeł EFeru sprawdź `git rev-parse HEAD`. W
[Inc/config.h](https://github.com/EFeru/hoverboard-firmware-hack-FOC/blob/4f141cbc97b297e194fd58e56444bd0322f902ac/Inc/config.h#L324-L351)
edytuj istniejące definicje według jednego szablonu. Nie wklejaj całego szablonu.

- W VARIANT_USART domyślnie aktywne są `CONTROL_SERIAL_USART2 0` i
  `FEEDBACK_SERIAL_USART2` bez wartości. Dla USART3 wyłącz oba makra USART2
  i włącz odpowiedniki USART3. Wartość 0 oznacza priorytet podstawowy.
- Oba PRI_INPUT1/2 mają `3, -1000, 0, 1000, 0`. UART 115200 8N1.
  Wyłącz DUAL_INPUTS, TANK_STEERING, ENABLE_ODOMETRY i użycie tego portu
  przez debug oraz sideboard. Odometry zmienia 18 B na niezgodne 22 B.
- Punktem odniesienia są CTRL_TYP_SEL = FOC_CTRL i CTRL_MOD_REQ = VLT_MODE.
  SPD_MODE zmienia znaczenie komendy i wymaga osobnego strojenia.
  [Mikser](https://github.com/EFeru/hoverboard-firmware-hack-FOC/blob/4f141cbc97b297e194fd58e56444bd0322f902ac/Src/util.c#L1706-L1722)
  domyślnie liczy R ≈ speed − 0,5 × steer oraz L ≈ speed + 0,5 × steer
  przed nasyceniem i inwersjami. Sprawdź mapę kół, znaki RPM i skrętu
  osobno dla obu osi. INV_FRONT/REAR nie przestawia kanałów feedbacku.
- SERIAL_TIMEOUT = 160 przy nominalnej pętli 5 ms daje ok. 0,8 s.
  Sprawdź zachowanie po zaniku komend i czas do zaniku momentu.
  Nie jest to pomiar czasu ani drogi zatrzymania.
- Dobierz I_MOT_MAX, I_DC_MAX i N_MOT_MAX z pomiarów i dopuszczalnych
  parametrów napędu, obu płyt oraz pakietu. I_DC_MAX nie zabezpiecza całego
  akumulatora. BAT_CELLS = 10 tylko dla potwierdzonego 10S. Skalibruj
  BAT_CALIB_ADC, BAT_CALIB_REAL_VOLTAGE i oba punkty TEMP_CAL_LOW/HIGH
  dla każdej płyty. Sprawdź ochronę termiczną, domyślnie TEMP_WARNING_ENABLE
  i TEMP_POWEROFF_ENABLE są zerowe. Nie zakładaj ochrony silnika.

## 3. Budowa i diagnostyka

W EFeru wykonaj `pio run -e VARIANT_USART`. W UGV wykonaj `pio run -e esp32-c3`
lub `pio run -e esp32-s3`. To budowanie bez zapisu. Dla zgodnego sterownika
przewidziano SWD przez ST-Link, z potwierdzonymi SWDIO, SWCLK, GND i odniesieniem
napięciowym zgodnym z adapterem. Nie zasilaj zwrotnie płyt z programatora.
Przed zapisem odłącz trakcję i ustal bezpieczny sposób zasilania logiki.
Po osobnym dopuszczeniu programowania zachowaj konfigurację każdej osi,
sumę SHA256 jej obrazu i potwierdzenie weryfikacji zapisu.

ESP wysyła co 20 ms 8 B (start 0xABCD, steer, speed, XOR). Każda płyta
[odsyła](https://github.com/EFeru/hoverboard-firmware-hack-FOC/blob/4f141cbc97b297e194fd58e56444bd0322f902ac/Src/main.c#L520-L557)
nominalnie co 10 ms dziewięć słów 16-bit little-endian. Kolejno start, cmd1,
cmd2, RPM prawe, RPM lewe, napięcie ×100, temperatura ×10, LED i XOR.
ESP przekazuje do SBC JSON 10 Hz. Kontroluj fb_f/fb_r (okno 500 ms) oraz
świeżość USB. RPM pochodzą ze sterownika, temperatura dotyczy układu
na płycie, a nie silnika. Brak prądu w tej ramce. Dwa pomiary na wspólnej
szynie nie oznaczają dwóch niezależnych akumulatorów. Nie sumuj napięć.
