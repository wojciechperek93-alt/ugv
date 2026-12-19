# UGV — rysunek parametryczny mechaniki (M1)

Status: **szkic parametryczny, nie rysunek wykonawczy**. Wymiary oznaczone
TBD nie zostały zmierzone na pojeździe Wojtka; nie zgadujemy wymiarów ani
nośności. Po pomiarach (tabela `PYTANIA_I_POMIARY_TBD.md`) wartości wpisać
tutaj i do `config/kalibracja_kol.yaml`.

## Widok z góry (parametry)

```
        przód pojazdu
   FL o----------------o FR     o = koło 6,5" (promień TBD z obciążeniem)
      |  płyta EFeru F |        rozstaw kół (track) = TBD (start 0,55 m)
      |   [ESP32] [RC] |        rozstaw osi (wheelbase) = TBD
      |  EURO 600x400  |        kosz: 600x400 mm (EURO), wysokość TBD
      |  [SBC] [router]|        elektronika pod/w koszu: TBD
      |  płyta EFeru R |        czujniki: LiDAR przód TBD, kamera maszt TBD
   RL o----------------o RR     osłony kół/przewodów: TBD
        tył pojazdu
```

## Elementy i mocowania (do potwierdzenia pomiarami)

| Element | Mocowanie (projekt) | Parametry TBD |
|---|---|---|
| Hoverboardy (2) | rama stalowa kątownik, śruby przez obudowy | rozstaw, sztywność/sprężystość ramy, moment dokręcenia |
| Kosz EURO 600x400 | rama, pasy/śruby, szybki demontaż | wysokość, nośność, środek masy z ładunkiem |
| Pakiet(y) | nisko, między hoverboardami, pasy + osłona | masa, wymiary, wentylacja, dostęp do BMS |
| ESP32 + odbiornik RC | płyta montażowa w koszu, anteny RC na zewnątrz | pozycja anten, separacja od przewodów mocy |
| SBC + router | kosz, radiatory, anteny LTE/Wi-Fi na zewnątrz | model SBC, pobór, temperatura |
| LiDAR | przód, sztywny wspornik, pole widzenia bez kosza | wysokość, kąt, model |
| Kamera PTZ | maszt/składany wspornik | wysokość, drgania, zasilanie |
| Radar mmWave / AMG8833 | przód, osłona niemetalowa | model radaru, kąty widzenia |
| E-stop grzybek | dostępny z zewnątrz, oznaczony | pozycja, drugi styk w cewce stycznika |
| Osłony | koła, przewody mocy, złącza | materiał, prześwit, serwis |

## Dostęp serwisowy

- Kosz zdejmowalny bez rozpinania napędu; złącza serwisowe oznaczone.
- Płyty EFeru dostępne do pomiaru napięcia kondensatorów szyny i UART.
- Bezpieczniki i rozłącznik dostępne bez demontażu pakietu.
- Punkty podnoszenia/podparcia na klocki oznaczone na ramie (TBD).

## Obliczenia do wykonania po pomiarach

Masa całkowita i rozkład na koła, środek masy, momenty przy skid-steer,
prześwit, kąt natarcia, obciążenie ramy koszem. Bez pomiarów: TBD,
nie deklarujemy nośności ani stabilności.
