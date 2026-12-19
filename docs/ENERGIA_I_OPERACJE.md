# UGV — energia i operacje: profile, monitoring, rezerwa, ładowanie

Zasady gospodarowania energią pojazdu patrolowego. Wartości liczbowe
(pojemność, zużycie, progi) pochodzą wyłącznie z zamkniętych pozycji
tabeli `hardware/PYTANIA_I_POMIARY_TBD.md` (B1–B7, C1, G5, G6, G8);
do czasu pomiarów dokument określa metodę i ograniczenia obsługi,
nie deklaruje zasięgu ani czasu pracy.

**Ładowanie wykonuje użytkownik ręcznie.** Dokowanie automatyczne nie
jest warunkiem eksploatacji, testów ani akceptacji; jeśli powstanie
w przyszłości, będzie osobną decyzją z własną oceną ryzyka i blokadą
jazdy (F1–F3).

## 1. Warianty zasilania

| Wariant | Pakiet | Zastosowanie | Warunek użycia |
|---|---|---|---|
| A (stanowisko) | dwa pakiety 10S, każdy na swoją płytę | testy RC/ESP32, pierwsze jazdy nadzorowane | B5, E1, F2 dla wariantu A |
| B (docelowy) | jeden pakiet 12S2P pryzmatyczny, wspólna szyna, BMS | patrol docelowy | A1–A3, B1–B4, E2, F2 dla wariantu B |

Przejście A→B jest zmianą konstrukcyjną: powtarza się testy karty
akceptacyjnej wskazane dla wariantu B, nie przenosi się wyników z A.

## 2. Profile pracy

Profil to zapisany scenariusz obciążenia, dla którego mierzymy prąd,
temperaturę i zużycie energii. Dwa profile obowiązkowe:

### Profil testowy (stanowisko i pierwsze jazdy)

- Koła uniesione: komendy gaz/skręt, arm/disarm, stopy — pomiar prądów
  jałowych i szczytowych bez obciążenia (C1 wstępne).
- Jazda nadzorowana RC, minimalny limit CH6, krótka trasa na posesji,
  częste zatrzymania; masa robocza bez ładunku dodatkowego.
- Cel: kierunki, hamowanie, temperatury startowe, weryfikacja telemetrii
  energii przed profilem docelowym.

### Profil docelowy (patrol)

- Trasa reprezentatywna dla posesji (~3000 m², kostka/asfalt), prędkość
  patrolowa z A8, skręty w miejscu w punktach zwrotnych, postoje
  obserwacyjne, praca nocna z lampami i kamerą, łączność LTE/Wi-Fi.
- Masa robocza z ładunkiem dopuszczalnym (G3), najgorsze warunki
  otoczenia dla termiki (G5) — osobno próba letnia i zimowa, jeśli
  pojazd ma pracować cały rok.
- Cel: zużycie energii na dystans i na godzinę, prądy szczytowe (C1),
  temperatury (G5), zasięg/czas do rezerwy (G8).

Każdy pomiar profilu zapisuje: wariant zasilania, SOC początkowy
i końcowy, masę, trasę, prędkość, temperaturę otoczenia, osobę i datę.
Wynik bez tych warunków nie nadaje się do budżetu energii.

## 3. Monitoring energii

Monitorowane wielkości i ich źródła (stan docelowy; braki oznaczone TBD):

| Wielkość | Źródło | Stan |
|---|---|---|
| Napięcie szyny / pakietu | telemetria EFeru `vbat` (kalibracja A6) | do kalibracji |
| Prąd całego pojazdu | czujnik Hall/bocznik na szynie | TBD — dobór wg C1 |
| Prądy gałęzi płyt | pomiar stanowiskowy; pokładowo opcjonalnie | TBD |
| SOC | metoda z B7 (napięcie i/lub liczenie ładunku) z znanym błędem | TBD |
| Temperatury: silniki/płyty, pakiet/BMS, przetwornice, SBC | czujniki pokładowe / telemetria EFeru | TBD wg G5 |
| Zużycie energii misji | całkowanie mocy z prądu i napięcia szyny | po wdrożeniu pomiaru prądu |

Zasady monitoringu:

- Alerty panelu: niski SOC (próg rezerwy), wysoka temperatura elementu,
  nagły spadek napięcia pod obciążeniem, brak telemetrii energii.
  Alert nie zastępuje toru bezpieczeństwa RC/E-stop.
- Zapis przebiegów misji (prąd, napięcie, SOC, temperatury, zdarzenia)
  do historii panelu; przegląd po każdej misji testowej, okresowo
  w eksploatacji.
- Brak pomiaru prądu całego pojazdu = brak deklaracji zużycia i zasięgu;
  operacje opierają się wtedy wyłącznie na napięciu i czasie, z większą
  rezerwą ustaloną przez właściciela.

## 4. Rezerwa energii i progi

- **Rezerwa misji:** energia potrzebna na kontrolowane zakończenie misji
  z najdalszego punktu obszaru (powrót do miejsca postoju albo dojazd
  do bezpiecznego miejsca postoju) + margines na błąd SOC (B7)
  i warunki (wiatr, mokra nawierzchnia, temperatura). Liczbowo dopiero
  po G8; do tego czasu misje testowe kończą się przy pierwszym alercie
  niskiego napięcia, a operator jest przy pojeździe.
- **Progi:** ostrzeżenie (planuj zakończenie), rezerwa (zakończ misję
  teraz), krytyczny (zatrzymaj w bezpiecznym miejscu, nie rozładowuj
  głębiej niż limity ogniw B1/BMS B3). Progi ustala właściciel na
  podstawie B1/B3/B7 i wpisuje tutaj z datą; progi EFeru (A6) i BMS
  są zabezpieczeniem, nie planem misji.
- **SOC startu misji:** przy prawie pełnym pakiecie uwzględnić
  rekuperację (D5) — jeśli napięcie szyny przy hamowaniu zbliża się do
  limitów płyt, misję zaczyna się poniżej ustalonego SOC albo ogranicza
  hamowanie; decyzja po pomiarze D5.

## 5. Kontrolowane zakończenie misji

Kolejność preferencji przy niskiej energii, awarii lub utracie łączności:

1. Powrót do miejsca postoju trasą znaną, z limitem prędkości, pod
   nadzorem RC, jeśli energia i stan pojazdu na to pozwalają.
2. Dojazd do najbliższego bezpiecznego miejsca postoju (poza trasą
   pieszą, płaskie, nieblokujące bramy/wjazdu) i postój ze środkiem
   postojowym (D3).
3. Zatrzymanie w miejscu: rozbrojenie, środek postojowy, oznaczenie
   pojazdu lampami, powiadomienie operatora (panel/telefon), odbiór
   pojazdu ręcznie.

Zakończenie misji nigdy nie polega na wyczerpaniu pakietu do odcięcia
BMS w ruchu (D4) ani na samoczynnym wznowieniu po powrocie zasilania
lub łączności (E4). Po zakończeniu z powodu energii pojazd ładuje się
ręcznie przed kolejną misją; przyczyna i SOC końcowy trafiają do
historii zdarzeń.

## 6. Ładowanie przez użytkownika

Procedura (szczegóły obsługi: `PRZEWODNIK_PL.md` pkt 5):

1. Pojazd w miejscu ładowania (`WARUNKI_PRACY_NA_POSESJI.md` pkt 7),
   rozbrojony (CH5 dół), środek postojowy zastosowany, nadajnik wyłączony.
2. Oględziny złącza i przewodu ładowarki; podłączenie tylko ładowarki
   dobranej do pakietu (B4) — inna ładowarka = zakaz podłączania.
3. Ładowanie pod nadzorem użytkownika; kontrola temperatury pakietu
   i ładowarki; przerwanie przy zapachu, grzaniu, uszkodzeniu przewodu.
4. Po zakończeniu: odłączenie ładowarki, zaślepka złącza, dopiero potem
   ewentualny arm. Jazda z podłączoną ładowarką jest zabroniona
   proceduralnie, a docelowo blokowana sprzętowo/programowo (F1–F3,
   test T11).
5. Zapis w dzienniku: data, osoba, SOC przed/po (jeśli mierzony),
   uwagi. Pakiety 10S w wariancie A ładuje się osobno, każdy swoją
   ładowarką 42 V, poza pojazdem albo w miejscu ładowania — decyzja
   po B5.

Przechowywanie: SOC i temperatura przechowywania wg karty ogniw (B1);
pakiet uszkodzony mechanicznie, spuchnięty lub po zalaniu nie jest
ładowany ani używany — decyzja właściciela o utylizacji zgodnej
z przepisami dla danej chemii.

## 7. Budżet energii (szablon do wypełnienia pomiarami)

| Pozycja | Wariant A | Wariant B | Źródło |
|---|---|---|---|
| Pojemność użyteczna pakietu | TBD | TBD | B2, B7 |
| Pobór postojowy (SBC, router, kamery, lampy) | TBD | TBD | G6 |
| Zużycie profilu patrolowego na km i na godzinę | TBD | TBD | G6, G8 |
| Czas/dystans do progu rezerwy | TBD | TBD | G8 |
| Rezerwa na zakończenie misji | TBD | TBD | pkt 4 |
| Czas ładowania ręcznego | TBD | TBD | B4, T23 |

Budżet aktualizuje się po każdej zmianie pakietu, ładunku, trasy
i osprzętu; wartości TBD oznaczają brak deklaracji zasięgu.
