# ESP32 i dwie płyty EFeru w UGV v5

[Schemat PDF](../UGV-v5.pdf) • [Karta bez napędu](../../KARTA_PIERWSZEGO_URUCHOMIENIA.md) • [Źródła EFeru](https://github.com/EFeru/hoverboard-firmware-hack-FOC/tree/4f141cbc97b297e194fd58e56444bd0322f902ac)

**Wariant próbny DriveFrame v1, bez dopuszczenia do ruchu.** Ten ESP32 wymaga
rozszerzenia na obu sterownikach. Przy powrocie do wersji standardowej
przywróć zgodny komplet obu płyt i ESP32 przy odłączonej trakcji.
Nie mieszaj wersji. Przewody i format poleceń pozostają te same.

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
  przez debug oraz sideboard. Generator blokuje ENABLE_ODOMETRY.
- Wymagane są CTRL_TYP_SEL = FOC_CTRL i CTRL_MOD_REQ = VLT_MODE, oba silniki
  i DIAG_ENA. Nie wybieraj SPD_MODE w tym wariancie.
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

Z katalogu UGV przygotuj osobne drzewo robocze z czystego checkoutu EFeru
o powyższym SHA. Zweryfikuj także zgodność nagłówków i narzędzi. Generator
sprawdza sumy czterech kluczowych plików C. Nie nadpisuje źródeł.

```sh
git -C ../EFeru rev-parse HEAD
python3 hardware/eferu/prepare.py ../EFeru ../EFeru-UGV-front
# Po kontroli Inc/config.h w nowym katalogu
pio run -d ../EFeru-UGV-front -e VARIANT_USART
```

Powtórz dla osobnego katalogu tylnej płyty. Zachowaj źródła odpowiednie
dla każdego binarium i licencję EFeru GPL-3.0-or-later.
W UGV wykonaj `pio run -e esp32-c3`
lub `pio run -e esp32-s3`. To budowanie bez zapisu. Dla zgodnego sterownika
przewidziano SWD przez ST-Link, z potwierdzonymi SWDIO, SWCLK, GND i odniesieniem
napięciowym zgodnym z adapterem. Nie zasilaj zwrotnie płyt z programatora.
Przed zapisem odłącz trakcję i ustal bezpieczny sposób zasilania logiki.
Po osobnym dopuszczeniu programowania zachowaj konfigurację każdej osi,
sumę SHA256 jej obrazu i potwierdzenie weryfikacji zapisu.

## 4. Jak rozpoznać odcięcie

ESP nadal wysyła co 20 ms 8 B (0xABCD, steer, speed, XOR). W drugą stronę
nominalnie co 10 ms płynie 38 B. Kod w `firmware/drive_wire.h` definiuje
układ little-endian i CRC-16/CCITT-FALSE pierwszych 36 B. CRC wykrywa
uszkodzenia transmisji. Nie zapewnia uwierzytelnienia.

| Bajty | Znaczenie |
|---|---|
| 0–5 | 0xD65A, wersja 1, długość 38, sekwencja uint16 |
| 6–13 | RPM L/P, napięcie ×100, temperatura płytki ×10 |
| 14–21 | DC L/P i Iq L/P ze znakiem w 0,01 A |
| 22–29 | Liczniki odcięć L/P i ograniczeń L/P, uint16 |
| 30–31 | Bieżące z_errCode L/P |
| 32–37 | Flagi, licznik błędów lub zaniku enable, CRC |

Flagi od bitu 0 kolejno MOE lewy/prawy, enableFin, timeout wejścia,
odcięcie PWM L/P, ograniczenie Iq L/P, wyłączenie termiczne, niskie napięcie,
bezczynność i przycisk. MOE i enableFin opisują elektronikę sterownika,
nie potwierdzają momentu ani fizycznego postoju. Przy wciśnięciu przycisku
wariant UGV ustawia enable=0 przed blokującym oczekiwaniem EFeru.
Powód kontrolowanego wyłączenia jest wysyłany bez czekania na UART podczas
istniejącej sekwencji wyłączenia. Nagły zanik napięcia, odcięcie przez BMS
lub uszkodzenie UART mogą zostawić wyłącznie dowód utraty danych.

- Prąd kanału DC ma znak jak w Src/main.c:497–498. Iq jest filtrowaną składową
  momentotwórczą FOC, w kodzie ze skalą A2BIT_CONV × 16
  (Src/BLDC_controller.c:1271, 1635, 3178). Nie jest to RMS faz ani prąd pakietu.
  Skalę i znaki trzeba potwierdzić pomiarem. Odczyty są próbkami, nie maksimami.
- Ograniczenie Iq to obserwacja wewnętrznego limitu napięcia VLT_MODE
  (Switch2_a < Abs1 przy aktywnym trybie, Src/BLDC_controller.c:2484).
  To ostrzeżenie. Licznik zlicza zbocza, nie czas ani liczbę uszkodzeń.
  Obserwacja może pokryć się z działaniem ogranicznika obrotów.
- Przekroczenie I_DC_MAX w przerwaniu (Src/bldc.c:136–148) wyłącza PWM danego
  kanału. Licznik rejestruje też epizody między ramkami. Przy zmianie stanu
  licznika ESP zatrzaskuje FAULT, rozbraja obie osie i wysyła komendy zerowe
  bez rampy w cyklu wysyłki. Wymaga później MANUAL, neutralnych drążków,
  sprawnych płyt oraz procedury CH5 z karty. Pojedynczy impuls może zatrzymać
  pojazd również w czasie normalnego manewru. Wymaga oceny na stanowisku.
- Podobnie działają błąd silnika, brak zezwolenia, wyjście wyłączone,
  timeout wejścia oraz brak postępu danych przy uzbrojeniu przez 150 ms.
  Duplikat sekwencji nie odświeża czasu. Nie jest to gwarancja drogi hamowania.
  Zerowy rozkaz nie zastępuje niezależnego sprzętowego zatrzymania.
- Wykrywanie braku obrotów jest eksperymentalne. Warunek to przynajmniej
  1 s z |RPM| ≤ 2 i |gaz| ≥ 0,10 przy |skręt| ≤ 0,03 na komendzie po rampie.
  Działa na kolejnych pomiarach. Nie rozpoznaje przyczyny ani poślizgu.
  Progi są hipotezą do pomiaru, nie parametrami pojazdu.
- ESP wysyła JSON 10 Hz. drive_f i drive_r zawierają kolejno DC L/P, Iq L/P
  w setnych A, liczniki odcięć L/P, ograniczeń L/P, błędy L/P, flagi, licznik
  błędów i zatrzaśniętą maskę przyczyn (DriveReason, bity wyłączenia przesunięte
  o 2). Stare liczby ignoruj po utracie fb_f/fb_r. Liczniki są modulo 65536
  i zerują się po restarcie płyt. Maska jest w RAM ESP. Po restarcie ESP
  można stracić informację sprzed zaniku. Zmiana licznika po restarcie może
  wywołać ostrożnościową blokadę. Stare ramki USB w SIL nie mają tych pól.

## 5. Próby bez napędu i granice weryfikacji

Polecenia do wykonania w katalogu UGV

```sh
g++ -std=c++17 -fsanitize=address,undefined -no-pie tests/test_control_logic.cpp -o /tmp/drive-control
/tmp/drive-control
python3 tests/test_drive_diag.py
python3 tests/test_v5_drive_log.py
python3 tests/test_ux_v3_browser.py
pio run -e esp32-c3 -e esp32-s3
```

Testy hosta obejmują krótkie odcięcie między ramkami, CRC, brak postępu,
przepełnienie licznika, szum, powrót danych, blokadę RC oraz kod C → parser
ESP → most → atrapę ROS → panel i dziennik. Symulator Nav2 używa dotychczasowej
telemetrii USB. Nie testuje przerwania STM32 ani UART.

Przed dopuszczeniem potrzebne są pomiary HIL na obu rewizjach PCB. Zmierz
budżet przerwania przy 16 kHz, czas maskowania przerwań przy kopiowaniu próbki,
obciążenie DMA i USB, potwierdź kalibrację, typ płyty, L/P, znaki Iq/DC,
czas i następstwa odcięcia, fałszywe alarmy oraz pełną sekwencję powrotu.
Sprawdź też jednostronne przerwanie każdego UART, przycisk zasilania,
zasilanie SBC i niezależny tor awaryjny. Nie podnoś progów zabezpieczeń
dla zaliczenia próby. Bez tych pomiarów nie dopuszczaj pojazdu do jazdy.
