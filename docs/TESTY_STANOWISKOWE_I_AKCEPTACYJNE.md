# Karta testów stanowiskowych i akceptacyjnych UGV

Karta do wypełnienia na sprzęcie. Każdy test ma status **NIEWYKONANY**,
dopóki osoba wykonująca nie wpisze wyniku, osoby i daty. Test bez
wpisanego wyniku nie jest zaliczony „domyślnie". Kolejność jest
obowiązkowa: test późniejszy wolno wykonać dopiero po zaliczeniu
wcześniejszych bramek, od których zależy.

Powiązania: decyzje i pomiary `hardware/PYTANIA_I_POMIARY_TBD.md`
(identyfikatory A1–H7), kolejność pierwszego uruchomienia
`KARTA_PIERWSZEGO_URUCHOMIENIA.md`, metodyka ryzyka
`OCENA_RYZYKA_METODYKA.md`.

## Zasady ogólne

- **Otoczenie domyślne:** koła uniesione (klocki) do testu T12 włącznie,
  E-stop w zasięgu ręki osoby testującej, druga osoba przy pojeździe
  przy testach na ziemi, pusty teren bez ludzi i zwierząt w strefie
  zatrzymania, limit prędkości CH6 na minimum przy pierwszych jazdach.
- **Wariant zasilania** wpisuje się przy każdym teście (A = 10S,
  B = 12S2P). Wynik dla A nie zalicza testu dla B tam, gdzie karta
  wymaga obu wariantów (E-stop, blokada ładowania, hamowanie).
- **Kryterium** ustala się przed testem; jeśli kryterium liczbowe nie
  jest jeszcze ustalone w tabeli TBD, test można wykonać pomiarowo,
  ale nie można go zaliczyć jako akceptacyjnego.
- **Przerwanie testu** następuje natychmiast przy: nieoczekiwanym ruchu
  koła/pojazdu, zapachu/dymie/nagrzewaniu przewodów lub złącz, napięciu
  szyny poza zakresem wariantu, utracie kontroli RC, wejściu osoby lub
  zwierzęcia w strefę testu. Po przerwaniu: E-stop, CH5 dół, odłączenie
  pakietu, wpis przyczyny w kolumnie wyniku; ponowna próba dopiero po
  usunięciu przyczyny i odnotowaniu jej w karcie.
- **Wynik** zapisuje się jako: zaliczony / niezaliczony / przerwany +
  wartości pomiarowe + nazwa dowodu (zdjęcie, zapis telemetrii).
  Samo „OK" bez wartości nie zamyka testu pomiarowego.

## Karta testów

| ID | Test | Kryterium zaliczenia | Warunki przerwania (dodatkowe) | Otoczenie | Wynik | Osoba / data | TBD |
|---|---|---|---|---|---|---|---|
| T01 | ESP32 sam na USB: telemetria, `estop:1` bez grzybka, `estop:0` ze zworką GPIO10 | Telemetria JSON płynie; stany zgodne z kartą pierwszego uruchomienia | — | stół, bez płyt i pakietu | NIEWYKONANY | — / — | H1 |
| T02 | Odbiornik RC bez płyt: impulsy CH1–CH6, typ przycisków CH3/CH4, amplituda PWM | Impulsy zgodne z kontrolkami; amplituda zmierzona przed GPIO | amplituda powyżej dopuszczalnej dla GPIO bez dzielnika | stół, bez płyt | NIEWYKONANY | — / — | C8, H2 |
| T03 | Failsafe RC: wyłączenie nadajnika, zachowanie wszystkich kanałów | Żaden kanał nie utrzymuje jazdy ani uzbrojenia po utracie RF | dowolny kanał utrzymuje komendę jazdy | stół/klocki, bez płyt lub z płytami na klockach | NIEWYKONANY | — / — | E6 |
| T04 | Identyfikacja przewodów sideboardów obu płyt (masa/TX/RX/15 V) | Identyfikacja pomiarem dla każdej płyty; 15 V nie trafia do ESP32 | niepewna identyfikacja któregokolwiek przewodu | pakiet odłączony, multimetr | NIEWYKONANY | — / — | A4, C9 |
| T05 | Jedna płyta EFeru (przednia), koła uniesione: kierunki, `INV_*`, feedback, `vbat` | Koła zgodne z komendą; `vbat` zgodne z multimetrem w ustalonej granicy | ruch odwrotny do komendy po korekcie flag, grzanie przewodów | klocki, wariant A | NIEWYKONANY | — / — | A6, A7 |
| T06 | Druga płyta: 4 koła zgodnie, skręt w miejscu, arm tylko z obiema płytami | Arm niemożliwy przy jednej płycie; utrata płyty = FAULT i stop | arm przy jednej płycie, ruch po utracie płyty | klocki, wariant A | NIEWYKONANY | — / — | A7, E4 |
| T07 | Stop programowy CH3, fs_guard, sekwencje re-arm, brak samoczynnego restartu | Zatrzask stopu do pełnej sekwencji re-arm przy neutrali | samoczynny ruch po zwolnieniu stopu/powrocie RC | klocki | NIEWYKONANY | — / — | E4, E5 |
| T08 | Timeout UART EFeru po resecie/odłączeniu ESP32 | Obie płyty zatrzymują silniki samodzielnie w ustalonym czasie | koła kręcą się po upływie ustalonego czasu | klocki | NIEWYKONANY | — / — | A5 |
| T09 | Niezależny E-stop, wariant A (dwa pakiety 10S): odcięcie obu napędów | Oba napędy bez zasilania/momentu niezależnie od ESP32/SBC; brak zasilania zwrotnego | którykolwiek napęd zachowuje moment | klocki, potem ziemia | NIEWYKONANY | — / — | E1, E3 |
| T10 | Niezależny E-stop, wariant B (12S2P): odcięcie obu napędów + napięcie szyny po odcięciu | Jak T09 oraz napięcie szyny w limitach płyt; ponowne załączenie tylko z precharge | napięcie szyny poza limitami A2/A3 | klocki, potem ziemia; dopiero po A1–A3, B1–B4 | NIEWYKONANY | — / — | E2, C4, D4 |
| T11 | Blokada jazdy podczas ładowania, wariant A i B osobno | Brak uzbrojenia/momentu przez całe ładowanie; brak samoczynnego arm po odłączeniu | jakikolwiek moment na kołach przy ładowarce | klocki, ładowarka podłączona | NIEWYKONANY | — / — | F1–F4 |
| T12 | Precharge i załączanie szyny; prądy szczytowe gałęzi i szyny | Prąd początkowy i szczyty w granicach ustalonych przed testem; przebiegi zapisane | iskrzenie/zgrzewanie styków, zadziałanie bezpiecznika | klocki, pomiar Hall/bocznik | NIEWYKONANY | — / — | C1–C5 |
| T13 | Pierwsza jazda po ziemi: minimum CH6, pusty teren, prosta i skręt | Pojazd reaguje zgodnie z komendami; stop z RC/CH3/grzybka skuteczny | nieoczekiwany kierunek, utrata RC, osoba/zwierzę w strefie | ziemia, nawierzchnia posesji, asekuracja | NIEWYKONANY | — / — | D1, E3 |
| T14 | Droga i czas zatrzymania: prędkości patrolowa i maksymalna, stop RC/CH3/E-stop/utrata RC | Najgorszy wynik ≤ limitu ustalonego przed testem dla obszaru pracy | przekroczenie strefy testu | ziemia, znaczniki/taśma, masa robocza | NIEWYKONANY | — / — | D2, G1 |
| T15 | Hamowanie przy wysokim SOC i po odcięciu zasilania w ruchu | Napięcie szyny w limitach; zatrzymanie bez niekontrolowanej zmiany kierunku | napięcie szyny poza limitami, zarzucanie pojazdu | ziemia, pusty teren | NIEWYKONANY | — / — | D4, D5 |
| T16 | Postój na nachyleniu posesji, środek postojowy, bez zasilania | Brak staczania po zastosowaniu środka postojowego | staczanie mimo środka postojowego | największe nachylenie obszaru pracy | NIEWYKONANY | — / — | D3 |
| T17 | Masa, rozkład nacisków, środek masy; nośność kosza/ramy | Wartości zapisane; brak trwałych odkształceń przy ładunku dopuszczalnym | odkształcenie, luz mocowań, unoszenie kół | waga platformowa, obciążenie stopniowane | NIEWYKONANY | — / — | G2, G3 |
| T18 | Stabilność: przechył, skręt z ładunkiem, przeszkoda/krawężnik | Brak unoszenia kół/przewracania w warunkach ustalonych przed próbą | unoszenie kół, przesuwanie ładunku/pakietu | teren posesji, asekuracja, stopniowanie | NIEWYKONANY | — / — | G4 |
| T19 | Temperatury profilu patrolowego (silniki, płyty, pakiet/BMS, DC/DC, SBC, złącza) | Każda temperatura poniżej limitu producenta z ustalonym zapasem | zapach, dym, mięknięcie izolacji, alert temperaturowy | trasa reprezentatywna, zapis otoczenia | NIEWYKONANY | — / — | G5, G6 |
| T20 | Profil energii: zużycie, zasięg/czas do rezerwy, kontrolowane zakończenie misji | Rezerwa wystarcza na powrót/postój wg `ENERGIA_I_OPERACJE.md`; błąd SOC znany | SOC poniżej rezerwy bez zakończenia misji | trasa patrolowa, wariant A i B osobno | NIEWYKONANY | — / — | B7, G8 |
| T21 | Szczelność/kondensacja obudów po deszczu/rosie; osłony i oznaczenia | Brak wody/kondensatu na elektronice; oznaczenia czytelne dzień/noc | woda na elektronice, nieczytelny E-stop | ekspozycja na warunki posesji, oględziny | NIEWYKONANY | — / — | G9, H6, H7 |
| T22 | AUTO z SBC pod nadzorem RC: świeża zerowa komenda, utrata SBC/RC w AUTO | Brak ruchu bez świeżej komendy; utrata łączności = STOP bez samowznowienia | ruch po utracie SBC/RC, samowznowienie | ziemia, pusty teren, operator z RC | NIEWYKONANY | — / — | E4, E6 |
| T23 | Ładowanie przez użytkownika od początku do końca (podłączenie, nadzór, odłączenie, re-arm) | Procedura z przewodnika wykonalna bez improwizacji; blokada T11 działa | grzanie złącza/pakietu, niepewna polaryzacja | miejsce ładowania wg warunków posesji | NIEWYKONANY | — / — | B4, F1–F4 |

## Akceptacja etapu

Etap uznaje się za zaakceptowany, gdy:

1. wszystkie testy wymagane dla danego wariantu zasilania mają wpisany
   wynik „zaliczony" z osobą i datą (brak pozycji NIEWYKONANY w zakresie
   etapu),
2. powiązane pozycje tabeli TBD są zamknięte wynikami pomiarów,
3. ograniczenia wynikające z testów (prędkość, ładunek, nachylenie,
   obszar, rezerwa energii) są wpisane do `WARUNKI_PRACY_NA_POSESJI.md`
   i `ENERGIA_I_OPERACJE.md`,
4. właściciel pojazdu potwierdził akceptację podpisem/datą poniżej.

| Etap | Zakres | Decyzja | Osoba / data |
|---|---|---|---|
| Stanowisko A (10S, klocki) | T01–T09, T11–T12 (wariant A) | NIEWYKONANE — brak decyzji | — / — |
| Jazda nadzorowana A | T13–T23 (wariant A) | NIEWYKONANE — brak decyzji | — / — |
| Stanowisko i jazda B (12S2P) | T10–T23 (wariant B) po A1–A3, B1–B4 | NIEWYKONANE — brak decyzji | — / — |
| Patrol AUTO pod nadzorem | T22 + ograniczenia z oceny ryzyka | NIEWYKONANE — brak decyzji | — / — |

Symulacja, testy hosta i tryb demo panelu **nie** zaliczają żadnego testu
z tej karty.
