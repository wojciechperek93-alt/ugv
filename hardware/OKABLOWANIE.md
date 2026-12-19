# UGV — okablowanie i złącza (M1)

## Sygnały sterujące

| Połączenie | ESP32-S3 | ESP32-C3 | Uwagi |
|---|---|---|---|
| RC CH1..CH6 (PWM) | GPIO 4,5,6,7,15,16 | GPIO 0..5 | sprawdzić amplitudę PWM; dzielnik 10k/20k jeśli ~5 V; C3: CH3 na GPIO2 (strapping) |
| UART płyta przednia | RX17/TX18 | RX20/TX21 | TX↔RX skrzyżowane, wspólna masa, 115200 |
| UART płyta tylna | RX8/TX9 | RX6/TX7 | jw.; USB CDC On Boot wymagane |
| E-stop styk 1 | GPIO10 | GPIO10 | NC do masy, INPUT_PULLUP |
| E-stop styk 2 | obwód cewki stycznika | — | niezależny tor, walidacja fizyczna |
| USB SBC | natywne USB | GPIO18/19 | JSON komendy/telemetria |

Kable sideboard hoverboarda: lewy (długi)=USART2, prawy (krótki)=USART3 —
musi zgadzać się z konfiguracją EFeru. **Uwaga: na części płyt czarny
przewód to 15 V, nie GND — zmierzyć multimetrem przed podłączeniem.
Czerwone 15 V nigdy do ESP32.**

## Moc

| Trasa | Przekrój | Złącze | Uwagi |
|---|---|---|---|
| Pakiet → bezpiecznik → stycznik → szyna | TBD (start 6 mm²) | XT90/oczka TBD | jak najkrócej, bezpiecznik przy pakiecie |
| Szyna → płyta EFeru (x2) | TBD (start 4 mm²) | wg płyty | osobne gałęzie, nie szeregowo |
| Szyna → DC/DC 5 V / SBC / sieć | 0,5–1 mm² | JST/XT30 TBD | bezpiecznik na każdą gałąź |
| Ładowanie → BMS | wg ładowarki TBD | TBD | polaryzacja zabezpieczona mechanicznie |
| Masy | gwiazda od pakietu | listwa masowa | masa sygnałowa osobno do ESP32 |

Przekroje i złącza do potwierdzenia po pomiarze prądów szczytowych (TBD).
