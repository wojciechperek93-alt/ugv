# Karta stanowiskowa v5 — ESP32 i RC przy odłączonej trakcji

[Schemat PDF, 3 strony](hardware/UGV-v5.pdf) · [Firmware obu płyt](hardware/eferu/README.md)

Karta dla gałęzi v5. Warunki uzbrojenia różnią się od starszych wersji.
Odłącz źródła energii napędu i zabezpiecz je przed załączeniem. Nie zwieraj
wejść zabezpieczeń. Próby z zasilonym napędem wymagają osobnego odbioru.

## Piny

| Sygnał | ESP32-C3 Super Mini | ESP32-S3 |
|---|---|---|
| RC CH1 skręt | GPIO0 | GPIO4 |
| RC CH2 gaz | GPIO1 | GPIO5 |
| RC CH3 przycisk stopu programowego | GPIO2 | GPIO6 |
| RC CH4 przycisk trybu AUTO | GPIO3 | GPIO7 |
| RC CH5 pokrętło arm | GPIO4 | GPIO15 |
| RC CH6 pokrętło limitu prędkości | GPIO5 | GPIO16 |
| ESP RX ← TX przodu | GPIO20 | GPIO17 |
| ESP TX → RX przodu | GPIO21 | GPIO18 |
| ESP RX ← TX tyłu | GPIO6 | GPIO8 |
| ESP TX → RX tyłu | GPIO7 | GPIO9 |
| Grzybek E-stop (NC do masy) | GPIO10 | GPIO10 |
| USB do SBC / telemetria | natywne USB (GPIO18/19) | natywne USB (GPIO19/20) |

## Kontrola połączeń

- To numery GPIO. Użyj natywnego USB CDC. Wyklucz konflikt mostka USB–UART
  z GPIO20/21 na C3, komunikaty startowe na TX i zasilanie wsteczne przez USB.
  Sprawdź start C3 z podłączonym RC, bo GPIO2 wpływa na rozruch. Błąd startu
  blokuje odbiór. Nie odpinaj STOP dla obejścia problemu.
- Poziomy UART i PWM zgodne z 3,3 V. Zasilanie RC dobierz do odbiornika.
  Sprawdź GND i napięcia przed połączeniem. Nie łącz wyjść TX.
  Czwarty przewód sideboard może mieć 12–15 V. Pozostaw go zaizolowany.
- NC1 grzybka do GPIO10 i GND, rozwarcie oznacza STOP. NC2 do niezależnego
  toru bezpieczeństwa obu osi. Panelowy STOP dotyczy AUTO i nie zastępuje
  grzybka. Zatrzymanie mechaniczne trzeba potwierdzić oddzielnie.

## Próby logiki bez płyt napędu

1. ESP32 z jednego źródła, terminal USB 115200. Przy braku płyt wymagaj
   `fb_f=0`, `fb_r=0`, `armed=0`, `cmd_t=cmd_s=0`. Z jedną płytą
   również nie wolno uzbroić. Stare liczby w surowym JSON ignoruj po utracie FB.
2. Zapisz przebieg wszystkich sześciu kanałów przy włączaniu i wyłączaniu
   nadajnika, powrocie łącza, resecie odbiornika i ESP. Sprawdź MANUAL i AUTO.
   Wymagaj zaniku krytycznego PWM albo jednoznacznego STOP i rozbrojenia
   w failsafe. Sam neutral CH2, sam niski CH5 lub hold-last nie wystarczą.
   CH2 ≤ 1080 µs uruchamia fs_guard. `rc_ok` informuje o świeżości CH1/2/5,
   nie o obecności RF. USB 10 Hz nie wyłapie każdej zmiany, użyj analizatora PWM.
3. Potwierdź zatrzaśnięcie STOP po CH3 i otwarciu NC1. Sprawdź, że zwolnienie
   STOP nie uzbraja. Utrata CH3 lub CH4 także blokuje uzbrojenie.
4. W symulacji sprawdź start i powrót po wykrytym zaniku RC, STOP lub fs_guard.
   Gdy `rearm_blocked=1`, przy sprawnym RC i watchdogu, zwolnionym STOP,
   MANUAL i neutralnych drążkach poziom CH5 HIGH (>1600 µs) tylko konsumuje
   blokadę. Może być już obecny. Dopiero LOW (<1400 µs) w neutralu kasuje
   zatrzaski, a nowe zbocze HIGH przy obu świeżych płytach może uzbroić.
   Jeśli blokada jest już zdjęta, wystarcza LOW → HIGH. Nie wykonuj tej
   sekwencji przy podłączonej trakcji na podstawie tej karty.
5. Oddzielnie zasymuluj zanik każdej ramki feedbacku podczas pracy, zanik SBC
   w AUTO oraz restart. Wymagaj komend zerowych, bez samoczynnego wznowienia.
   Powrót do AUTO wymaga m.in. nowej zerowej ramki po żądaniu trybu.

## Bramka sprzętowa: failsafe HOTRC (wymaganie, nie opcja)

Jeżeli odbiornik F-06A po utracie RF nadal generuje świeże impulsy
(neutralny gaz + aktywne CH5/CH4), oprogramowanie NIE odróżni tego od
działającego nadajnika. Przed dopuszczeniem jazdy: udowodnić na
stanowisku zachowanie WSZYSTKICH kanałów po wyłączeniu nadajnika
(impulsy w telemetrii `rc:[...]`) oraz niezawodne rozbrojenie na utratę
RF i niezależny tor sprzętowy E-stop. Bez tego: bez jazdy.
