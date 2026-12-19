# UGV — schemat elektryczny (M1, projekt przed testami fizycznymi)

Status: **projekt parametryczny**. Wartości oznaczone TBD nie są zweryfikowane
na sprzęcie Wojtka i nie wolno ich traktować jako pewnych. Schemat opisuje
dwie konfiguracje: **10S stanowisko** (obecna, do testów RC+ESP32) oraz
**12S2P docelowa** (nie podłączać bez weryfikacji z tabeli TBD).

## Schemat blokowy

```mermaid
flowchart LR
  subgraph PAKIET["Pakiet (10S teraz / 12S2P docelowo)"]
    CELL[Ogniwa] --> BMS[BMS]
  end
  BMS --> FUSE[Bezpiecznik główny przy pakiecie]
  FUSE --> PRE[Precharge: rezystor + stycznik DC]
  PRE --> BUS[Szyna DC napędu]
  BUS --> BF[Płyta EFeru przednia] --> MF[Silniki FL+FR 2x350W]
  BUS --> BR[Płyta EFeru tylna] --> MR[Silniki RL+RR 2x350W]
  BUS --> SHUNT[Pomiar prądu całego pojazdu TBD]
  BUS --> DCDC[DC/DC pomocnicze]
  DCDC --> V5[5V: odbiornik RC + ESP32]
  DCDC --> VSBC[Zasilanie SBC TBD]
  DCDC --> VNET[Router/kamery TBD]
  ESTOP[Grzybek E-stop 2xNC] -->|styk 1: GPIO ESP32| ESP[ESP32]
  ESTOP -->|styk 2: cewka stycznika| PRE
  RC[Odbiornik HOTRC F-06A] -->|CH1..CH6 PWM| ESP
  ESP -->|UART 115200| BF
  ESP -->|UART 115200| BR
  SBC[SBC Linux/ROS2 TBD] -->|USB JSON| ESP
  CHG[Ładowarka + złącze ładowania] --> BMS
```

## Szyny i obwody

| Szyna | Źródło | Odbiorniki | Uwagi |
|---|---|---|---|
| DC napęd | pakiet przez BMS, bezpiecznik, stycznik | 2 płyty EFeru | napięcie maks: 10S=42,0 V; 12S=50,4 V + rekuperacja |
| 5 V | DC/DC z szyny (osobny bezpiecznik) | F-06A (4–9 V), ESP32 (przez VIN/USB TBD) | amplitudę PWM sprawdzić przed GPIO (ESP32 nie jest 5 V tolerant) |
| SBC | DC/DC TBD (napięcie wg modelu) | komputer pokładowy | model TBD: kandydat CHERRY JAGUAR RK3588 |
| Sieć/wizja | DC/DC lub PoE TBD | router, kamery | kandydaci: Teltonika RUT901, Tapo C530WS |

Masy: wspólna masa sygnałowa ESP32–płyty–odbiornik obowiązkowa; masa mocy
prowadzona gwiaździście od pakietu, bez pętli przez przewody sygnałowe.
Izolacja: brak izolacji galwanicznej w projekcie bazowym — TBD do decyzji
przy pomiarze prądu i interfejsach zewnętrznych.

## Obliczenia (orientacyjne, do potwierdzenia pomiarami)

- Moc znamionowa napędu: 4 × 350 W = **1400 W**. Prąd przy 36 V ≈ 39 A,
  przy 42 V ≈ 33 A, przy 50,4 V ≈ 28 A (sam napęd, bez strat i szczytów).
- Szczyty prądu przy ruszaniu/skręcie skid-steer: **TBD** (pomiar na
  stanowisku); bezpiecznik główny i BMS dobierać do szczytu, nie do średniej,
  z charakterystyką zwłoczną i napięciem znamionowym > napięcie maks. szyny
  z rekuperacją (nie 32 V automotive!).
- Rekuperacja: hamowanie elektryczne podnosi napięcie szyny; przy pełnym
  pakiecie BMS może odciąć ładowanie i napięcie skoczy. Zapas: kondensatory
  płyt, limity EFeru i progi BMS muszą to wytrzymać — wartości TBD.
  **12S: 50,4 V już przekracza ewentualne kondensatory 50 V** — sprawdzić
  oznaczenia na płytach przed podłączeniem (patrz tabela TBD).
- Precharge: R dobrany tak, by prąd początkowy U/R był bezpieczny dla
  złącz/stycznika; czas ~5·R·C, C = pojemność szyny TBD. Przykład metody:
  dla U=50 V i R=50 Ω prąd startowy 1 A; moc rezystora impulsowa TBD.
- Przewody napędu: przekrój wg prądu szczytowego i długości (spadek
  napięcia + nagrzewanie), minimum praktyczne 4–6 mm² do płyt — TBD po
  pomiarze szczytów i długości tras.

## Zabezpieczenia i E-stop

- Bezpiecznik główny tuż przy pakiecie + bezpieczniki gałęzi pomocniczych.
- Stycznik DC dobrany na napięcie/prąd szyny (nie przekaźnik AC).
- E-stop: grzybek 2×NC — styk 1 do GPIO ESP32 (stop programowy, zatrzask),
  styk 2 w obwodzie cewki stycznika (niezależny tor sprzętowy).
  Uwaga: odcięcie pakietu w ruchu kasuje hamowanie elektryczne i przy
  rekuperacji może podnieść napięcie szyny — tor wymaga walidacji fizycznej,
  nie jest deklarowany jako gotowy.
- Ładowanie: przez BMS, złącze i ładowarka dobrane do chemii/napięcia
  pakietu (10S: 42 V; 12S: 50,4 V) — parametry TBD.

## Pomiar prądu i telemetria energii

Kandydat: bocznik/Hall na szynie głównej + ADC/I2C do ESP32 lub SBC (TBD).
Dziś telemetria ma vbat/RPM z płyt EFeru; prąd całego pojazdu = brak, TBD.
