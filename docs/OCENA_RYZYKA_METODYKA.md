# UGV — ocena ryzyka: metodyka

Dokument opisuje **metodę** oceny ryzyka dla pojazdu patrolowego na
posesji właściciela. Nie jest deklaracją zgodności z żadną normą
(w szczególności nie deklaruje zgodności z normami ISO) i nie zastępuje
pomiarów z tabeli `hardware/PYTANIA_I_POMIARY_TBD.md` ani testów z karty
`TESTY_STANOWISKOWE_I_AKCEPTACYJNE.md`. Ocena jest kompletna dopiero,
gdy pozycje TBD powiązane z danym zagrożeniem zostaną zamknięte
wynikami, a środki zaradcze zweryfikowane testami.

## 1. Zakres i założenia

- Pojazd: 4×4 skid-steer na dwóch hoverboardach, płyty EFeru, ESP32,
  RC HOTRC jako tor bezpieczeństwa, SBC/ROS 2 jako warstwa misji.
  Wariant A: pakiety 10S. Wariant B: pakiet 12S2P.
- Obszar pracy: posesja właściciela, nawierzchnie utwardzone
  (kostka/asfalt), dzień i noc, prędkość patrolowa niższa od
  maksymalnej — wartości liczbowe dopiero z pomiarów D2/G4/G8.
- Osoby narażone: operator, domownicy, goście, dzieci, zwierzęta
  domowe, osoby postronne przy granicy posesji; mienie: pojazdy,
  ogrodzenie, roślinność, instalacje posesji.
- Poza zakresem do osobnej decyzji: jazda poza posesją, ruch w pobliżu
  dróg publicznych, przewożenie osób/zwierząt, autonomia bez żywego RC
  i nadzoru operatora.

## 2. Metoda

Dla każdego zagrożenia zapisujemy w rejestrze (pkt 4):

1. **Scenariusz:** co się dzieje, w jakiej fazie (montaż, ładowanie,
   postój, jazda RC, patrol AUTO, serwis, transport).
2. **Przyczyny:** awaria sprzętu, błąd oprogramowania, błąd operatora,
   warunki otoczenia, zużycie.
3. **Skutek:** najgorszy wiarygodny skutek dla osób/mienia.
4. **Środki istniejące:** projektowe (tor sprzętowy, failsafe, limity),
   proceduralne (checklisty, strefa, nadzór), informacyjne (oznaczenia).
5. **Dowód:** pozycja TBD i test z karty akceptacyjnej, które
   weryfikują środek. Środek bez dowodu traktujemy jako nieistniejący.
6. **Ryzyko resztkowe i decyzja:** akceptowalne przy ograniczeniach
   (prędkość, obszar, nadzór, ładunek) albo nieakceptowalne do czasu
   dodatkowego środka. Decyzję podejmuje właściciel, z datą.

Ocena jakościowa (niska/średnia/wysoka) osobno dla prawdopodobieństwa
i skutku; nie używamy liczbowych wskaźników, dopóki nie ma danych
z eksploatacji. Po każdej awarii, incydencie lub zmianie konstrukcji
rejestr aktualizujemy przed kolejną jazdą.

## 3. Obszar pracy — czynniki do opisania przed jazdą

Właściciel opisuje obszar w `WARUNKI_PRACY_NA_POSESJI.md`: granice,
nawierzchnie i ich stan (mokre, oblodzone, liście, żwir), nachylenia,
krawężniki i progi, miejsca o ograniczonej widoczności, trasy piesze
i miejsca przebywania dzieci/zwierząt, oświetlenie nocne, zasięg RC
i Wi-Fi/LTE w całym obszarze, miejsce ładowania i postoju. Strefa
bezpieczeństwa wokół toru jazdy wynika z drogi zatrzymania (D2)
i niepewności lokalizacji — do czasu pomiaru D2 obowiązuje zakaz jazdy
w pobliżu ludzi i zwierząt oraz minimalny limit prędkości.

## 4. Rejestr zagrożeń i awarii (szablon z pozycjami startowymi)

Status każdego wiersza: **OTWARTY**, dopóki dowód (TBD + test) nie
zostanie zamknięty. Wiersze dopisujemy, nie usuwamy.

| # | Zagrożenie / awaria | Faza | Środki zaradcze (projekt/procedura) | Dowód (TBD / test) | Ryzyko resztkowe i ograniczenia | Status |
|---|---|---|---|---|---|---|
| R1 | Niezamierzony ruch: błędna komenda, odwrotne kierunki kół, arm przy wychylonych drążkach | jazda, stanowisko | arm tylko zboczem CH5 przy neutrali i obu płytach; test kierunków na klockach; limit CH6 | A7, E4 / T05–T07 | do oceny po testach | OTWARTY |
| R2 | Utrata RC przy odbiorniku generującym świeże impulsy (failsafe nie wykrywa utraty RF) | jazda, AUTO | weryfikacja wszystkich kanałów po wyłączeniu nadajnika; fs_guard; niezależny E-stop | E6, E1/E2 / T03, T09–T10 | bez zamknięcia E6: zakaz jazdy | OTWARTY |
| R3 | Zawieszenie/reset ESP32 lub SBC, utrata UART do płyt | jazda, AUTO | timeout UART EFeru; watchdog; AUTO wymaga świeżej komendy; brak samowznowienia | A5, E4 / T08, T22 | do oceny po testach | OTWARTY |
| R4 | Utrata jednej płyty napędowej / jednego pakietu w ruchu (asymetria momentu) | jazda | FAULT i stop całego pojazdu; re-arm dopiero po usunięciu przyczyny | E4 / T06 | do oceny po testach | OTWARTY |
| R5 | E-stop programowy mylony ze sprzętowym; grzybek nie odcina zasilania | awaria, obsługa | dwa styki NC, tor sprzętowy obu napędów w obu wariantach; oznaczenia; szkolenie operatora | E1–E5 / T09–T10 | bez E1/E2: grzybek traktowany tylko jako stop programowy | OTWARTY |
| R6 | Jazda z podłączoną ładowarką, wyrwanie przewodu ładowania | ładowanie, jazda | blokada jazdy przy ładowaniu; zakaz proceduralny do czasu blokady; miejsce ładowania poza torem jazdy | F1–F4 / T11, T23 | do oceny po testach | OTWARTY |
| R7 | Zwarcie, przepalenie bezpiecznika, zespawanie stycznika, łuk przy załączaniu szyny | montaż, jazda, serwis | bezpiecznik przy pakiecie, dobór DC wg prądów szczytowych, precharge, osłony złącz | C1–C5 / T12 | do oceny po pomiarach | OTWARTY |
| R8 | Przegrzanie silników/płyt/pakietu/przetwornic, pożar pakietu | jazda, ładowanie, postój | limity prądu EFeru/BMS, monitoring temperatury, ładowanie pod nadzorem w miejscu wyznaczonym, brak ładowania bez nadzoru do osobnej decyzji | B3, G5 / T19, T23 | do oceny po pomiarach | OTWARTY |
| R9 | Rekuperacja przy pełnym pakiecie: wzrost napięcia szyny, odcięcie BMS w ruchu | hamowanie | limity napięciowe płyt, progi BMS, ograniczenie SOC startu misji, test odcięcia | A2, A3, D4, D5 / T10, T15 | bez A2/A3: zakaz wariantu B | OTWARTY |
| R10 | Niedostateczne hamowanie: długa droga zatrzymania, mokra/oblodzona nawierzchnia, duży ładunek | jazda | pomiar drogi zatrzymania, strefa bezpieczeństwa, limit prędkości i ładunku, zakaz jazdy w warunkach poza próbą | D1, D2, G3 / T14 | ograniczenia wpisać po T14 | OTWARTY |
| R11 | Staczanie się pojazdu na nachyleniu po wyłączeniu zasilania | postój | środek postojowy (klin/blokada), procedura postoju, miejsce postoju na płaskim | D3 / T16 | do oceny po teście | OTWARTY |
| R12 | Przewrócenie / unoszenie kół: skręt z ładunkiem, krawężnik, wysoki środek masy | jazda | pomiar środka masy, limit ładunku i prędkości skrętu, ograniczenie nachyleń | G2–G4 / T17–T18 | do oceny po pomiarach | OTWARTY |
| R13 | Kontakt osób/zwierząt z kołami i ruchomymi częściami, przygniecenie stopą | jazda, obsługa | osłony kół, strefa bezpieczeństwa, sygnalizacja stanu, nadzór operatora, zakaz jazdy przy dzieciach/zwierzętach w strefie do czasu D2 | H6, H7 / T13, T21 | do oceny po testach | OTWARTY |
| R14 | Kolizja z przeszkodą/pojazdem/ogrodzeniem wskutek błędu lokalizacji lub percepcji w AUTO | patrol AUTO | AUTO tylko pod nadzorem RC, limit prędkości AUTO, geofence obszaru, stop na utratę łączności | E4, E6 / T22 | autonomia bez nadzoru poza zakresem | OTWARTY |
| R15 | Wilgoć, kondensacja, korozja złącz; zwarcie po deszczu | postój, jazda, serwis | obudowy i odpływy wg warunków posesji, oględziny po ekspozycji, suszenie przed jazdą | G9 / T21 | bez deklaracji klasy szczelności | OTWARTY |
| R16 | Błąd operatora nietechnicznego: zła kolejność arm, ładowanie, postój | obsługa | przewodnik PL, checklisty, oznaczenia, alerty panelu, rozróżnienie CH3/grzybek | E5, H6 / T23 | do oceny po próbie obsługi | OTWARTY |
| R17 | Utrata zasilania pomocniczego (DC/DC 5 V, SBC, router) w ruchu | jazda | ESP32/RC niezależne od SBC; failsafe; stop bez samowznowienia | C6, E4 / T22 | do oceny po testach | OTWARTY |
| R18 | Transport i podnoszenie pojazdu: upadek, przygniecenie, uszkodzenie pakietu | transport, serwis | oznaczone punkty podparcia/podnoszenia, masa znana z G2, pakiet demontowany osobno przy transporcie (decyzja) | G2 / T17 | do oceny po pomiarze masy | OTWARTY |
| R19 | Modyfikacja bez ponownej weryfikacji (okablowanie, EFeru, firmware, pakiet) | serwis | po każdej zmianie karta pierwszego uruchomienia i właściwe testy od nowa; dziennik warsztatu | cała tabela TBD / karta testów | zasada stała | OTWARTY |

## 5. Zasady decyzji

- Jazda nadzorowana RC jest dopuszczalna dopiero po zamknięciu
  pozycji: E6 (failsafe), E1 albo E2 (E-stop dla używanego wariantu),
  A7 (kierunki), D2 (droga zatrzymania) oraz testów T01–T14 dla tego
  wariantu — albo przy pisemnie zaakceptowanych ograniczeniach
  zastępczych (np. niższa prędkość, większa strefa) zapisanych
  w rejestrze z datą i osobą.
- Wariant B (12S2P) dodatkowo wymaga A1–A3 i B1–B4 przed pierwszym
  podłączeniem pakietu do płyt.
- Patrol AUTO wymaga zamknięcia R2, R3, R14 i testu T22; autonomia
  bez żywego RC wymaga osobnej oceny i decyzji właściciela.
- Każde ryzyko resztkowe „wysokie" blokuje daną fazę eksploatacji do
  czasu dodatkowego środka zaradczego.

## 6. Przegląd oceny

Przegląd: po zamknięciu etapu karty akceptacyjnej, po każdej awarii
lub incydencie, po zmianie obszaru pracy, ładunku, pakietu lub
oprogramowania wpływającego na napęd. Wynik przeglądu: zaktualizowany
rejestr z datą i osobą; poprzednie wersje zachowane w historii repo.
