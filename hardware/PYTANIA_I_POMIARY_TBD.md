# UGV — jedna tabela pytań i pomiarów TBD (M1)

Wszystkie niezweryfikowane parametry w jednym miejscu. Odpowiedzi Wojtka /
pomiary stanowiskowe odblokowują dobór elementów; praca programowa idzie
dalej na wartościach parametrycznych.

| # | Pytanie / pomiar | Po co | Status |
|---|---|---|---|
| 1 | Rewizja płyt hoverboarda (oznaczenia PCB, foto obu stron) | szablon EFeru, limity | TBD |
| 2 | Napięcie znamionowe kondensatorów szyny DC na płytach | czy 12S w ogóle dopuszczalne | TBD |
| 3 | Wersja/commit EFeru na płytach | zgodność konfiguracji | TBD |
| 4 | Która płytka ESP32: C3 Super Mini / S3 / brak | piny, flash | TBD |
| 5 | HOTRC: posiadany? przyciski CH3/CH4 momentary czy toggle? | mapowanie AUTO/stop | TBD |
| 6 | Failsafe F-06A: impulsy wszystkich kanałów po wyłączeniu nadajnika | bramka bezpieczeństwa jazdy | TBD |
| 7 | Amplituda PWM odbiornika (V) | dzielnik przed GPIO | TBD |
| 8 | Prądy szczytowe napędu (ruszanie, skręt w miejscu) | bezpiecznik, BMS, stycznik, przewody | TBD |
| 9 | Pojemność szyny DC płyt (precharge) | dobór rezystora precharge | TBD |
| 10 | Ogniwa 12S2P: model, Ah, wymiary, masa, chemia | pakiet, BMS, ładowarka, obudowa | TBD |
| 11 | Masa pojazdu i payload | zasięg, hamowanie | TBD |
| 12 | Rozstaw kół (track), promień koła pod obciążeniem | odometria/Nav2 | TBD |
| 13 | Kierunki kół i znaki RPM (test na klockach) | INV_*, sign_* | TBD |
| 14 | RPM przy komendzie 0,4 (SPD_MODE czy nie) | realny limit AUTO | TBD |
| 15 | SBC: model i napięcie zasilania | DC/DC, M2 | TBD |
| 16 | Radar mmWave: model i interfejs | M3 | TBD |
| 17 | Posiadane czujniki: MPU6050/NEO-M8N/AMG8833? | BOM status | TBD |
| 18 | Kamera/router: finalny wybór, PoE czy WiFi | sieć, zasilanie | TBD |

## Dopisane po audycie M1 (mechanika/zasilanie)

| # | Pomiar/decyzja | Dlaczego |
|---|---|---|
| M-1 | Rozstaw kół i osi, wymiary ramy, prześwit | rysunek parametryczny, URDF, costmapa |
| M-2 | Masa pojazdu i pakietów, środek masy | nośność, stabilność, prądy |
| M-3 | Topologia pakietów 10S (osobno vs równolegle) | prądy wyrównawcze, zabezpieczenia |
| M-4 | Prądy szczytowe gałęzi i szyny | bezpieczniki, stycznik, złącza |
| M-5 | Pozycje czujników i E-stop | pole widzenia, dostęp |
| M-6 | Blokada jazdy podczas ładowania 12S | bezpieczeństwo |
