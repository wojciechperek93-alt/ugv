# UGV patrolowy 4×4 — dokumentacja: jeden indeks

To jest jedyny indeks dokumentacji projektu. Wszystkie dokumenty poniżej
tworzą komplet; wersja drukowana zawiera całość w jednym pliku HTML.

> **Stan:** pakiet przed testami fizycznymi — **to nie jest zgoda na
> jazdę**. Decyzje i pomiary fizyczne są w jednej tabeli TBD, testy
> akceptacyjne są NIEWYKONANE do czasu wpisania wyników na sprzęcie.

## Dokumenty

| Dokument | Zawartość | Dla kogo |
|---|---|---|
| [`PRZEWODNIK_PL.md`](PRZEWODNIK_PL.md) | Szybki start (demo panelu ze zrzutami UI), montaż ilustrowany opisem, złącza i oznaczenia, instalacja, obsługa nietechniczna, alerty, serwis, backup i rollback | operator, osoba montująca |
| [`../hardware/PYTANIA_I_POMIARY_TBD.md`](../hardware/PYTANIA_I_POMIARY_TBD.md) | **Jedna tabela decyzji i pomiarów TBD**: PCB EFeru, akumulator/chemia/BMS/ładowarka, zabezpieczenia i okablowanie, hamowanie i postój, niezależny E-stop obu napędów w wariantach 10S i 12S2P, blokada jazdy przy ładowaniu, pomiary drogi zatrzymania, masy, nośności, stabilności, temperatur i obciążeń; kolumny: decyzja/pomiar, metoda, kryterium, status TBD, osoba/data | właściciel, osoba testująca |
| [`TESTY_STANOWISKOWE_I_AKCEPTACYJNE.md`](TESTY_STANOWISKOWE_I_AKCEPTACYJNE.md) | Karta testów akceptacyjnych: kryteria, warunki przerwania, otoczenie, wynik, osoba/data, powiązanie TBD; wszystkie testy jawnie NIEWYKONANE | osoba testująca, właściciel |
| [`OCENA_RYZYKA_METODYKA.md`](OCENA_RYZYKA_METODYKA.md) | Metodyka oceny ryzyka: obszar pracy, rejestr zagrożeń i awarii, dowody, zasady decyzji; bez deklaracji zgodności z normami ISO | właściciel |
| [`WARUNKI_PRACY_NA_POSESJI.md`](WARUNKI_PRACY_NA_POSESJI.md) | Warunki posesji: obudowy, przewody i odciążenia, szczelność/termika/kondensacja (bez deklaracji klasy IP), serwis, lampy i oznaczenia, mocowania, osłony ruchomych części | właściciel, osoba montująca |
| [`ENERGIA_I_OPERACJE.md`](ENERGIA_I_OPERACJE.md) | Energia i operacje: profil testowy i docelowy, monitoring prądu/SOC/temperatury, rezerwa, kontrolowane zakończenie misji, ładowanie ręczne przez użytkownika (dokowanie nie jest warunkiem) | operator, właściciel |
| [`ARCHITEKTURA_I_OBSLUGA.md`](ARCHITEKTURA_I_OBSLUGA.md) | Architektura systemu, instalacja, konfiguracja i kalibracja, obsługa w skrócie | osoba techniczna |
| [`DOKUMENTACJA_DO_DRUKU.html`](DOKUMENTACJA_DO_DRUKU.html) | Kompletna wersja drukowana (HTML, styl print): przewodnik, tabela TBD, karta akceptacyjna, ocena ryzyka, warunki posesji, energia i operacje | wydruk na warsztat/posesję |

## Dokumenty sprzętowe i projektowe (poza `docs/`)

| Dokument | Zawartość |
|---|---|
| `../KARTA_PIERWSZEGO_URUCHOMIENIA.md` | Piny ESP32-C3/S3, zasady okablowania, kolejność testów na klockach, bramka failsafe HOTRC |
| `../hardware/SCHEMAT_ELEKTRYCZNY.md` | Schemat blokowy, szyny, zabezpieczenia, warianty zasilania A (10S) i B (12S2P) |
| `../hardware/OKABLOWANIE.md` | Połączenia sygnałowe i mocy, złącza, przekroje startowe |
| `../hardware/MECHANIKA_RYSUNEK_PARAMETRYCZNY.md` | Rysunek parametryczny, mocowania, dostęp serwisowy |
| `../hardware/BOM.csv` | Lista części, status, alternatywy |
| `../hardware/eferu/` | Szablony konfiguracji EFeru (USART2/USART3) |
| `../ros2_ws/INSTALACJA_SBC.md`, `../ros2_ws/SIEC_I_VIZANTI.md`, `../ros2_ws/PERCEPCJA_I_AUTONOMIA.md` | SBC/ROS 2, sieć i Vizanti, percepcja i autonomia w symulacji |
| `../operator/MONITORING.md` | Panel operatora: misje, harmonogramy, historia zdarzeń, powiadomienia |
| `ui/README.md` | Zrzuty panelu demo użyte w przewodniku |

## Kolejność czytania

1. Operator nietechniczny: `PRZEWODNIK_PL.md` pkt 1, 5, 6.
2. Montaż i pierwsze uruchomienie: przewodnik pkt 2–4, karta pierwszego
   uruchomienia, dokumenty sprzętowe, tabela TBD.
3. Dopuszczenie do jazdy: tabela TBD → karta akceptacyjna → ocena ryzyka
   → warunki posesji i energia/operacje (ograniczenia po pomiarach).
4. Wydruk kompletu: `DOKUMENTACJA_DO_DRUKU.html` (Ctrl+P; tabele TBD
   i karty akceptacyjnej drukują się z kolumnami do wypełnienia ręcznie).
