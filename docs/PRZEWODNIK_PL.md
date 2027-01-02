# UGV patrolowy — przewodnik użytkownika i montażu (PL)

Przewodnik dla operatora i osoby montującej. Indeks całej dokumentacji:
[`DOKUMENTACJA.md`](DOKUMENTACJA.md). Wersja do druku:
[`DOKUMENTACJA_DO_DRUKU.html`](DOKUMENTACJA_DO_DRUKU.html).

> **Stan projektu:** pakiet przed testami fizycznymi. To nie jest zgoda na
> jazdę. Pozycje z tabeli `hardware/PYTANIA_I_POMIARY_TBD.md` i testy z karty
> `TESTY_STANOWISKOWE_I_AKCEPTACYJNE.md` są **NIEWYKONANE**, dopóki nie
> zostaną zamknięte pomiarami na sprzęcie. Do tego czasu: koła uniesione
> przy testach napędu, E-stop w zasięgu ręki, pusty teren.

## 1. Szybki start (tryb demo, bez pojazdu)

Tryb demo pokazuje panel operatora bez podłączonego sprzętu — służy do
nauki obsługi, nie porusza pojazdem.

1. W katalogu projektu uruchom `./install.sh` (testy hosta + demo panelu).
2. Panel: `python3 operator/server.py`, potem w przeglądarce
   `http://localhost:8080` (PC, telefon albo panel ścienny).
3. Nagłówek panelu w demo pokazuje „DEMO" — jeśli go nie ma, traktuj panel
   jako połączony z pojazdem i zachowaj ostrożność jak przy jeździe.

![Panel operatora — widok Status na PC (demo)](ui/panel-desktop.png)

*Zrzut z trybu demo (nie z pojazdu): widok Status, 1600×900.*

![Panel operatora — zakładka Sterowanie (demo)](ui/panel-sterowanie.png)

*Zakładka Sterowanie z przyciskiem deadman: zwolnienie przycisku,
przełączenie zakładki albo utrata połączenia zatrzymuje pojazd.*

![Panel operatora — widok Status na telefonie (demo)](ui/panel-telefon.png)

*Ten sam panel na telefonie, 390×844. Źródło zrzutów i opis: `ui/README.md`.*

## 2. Montaż — opis ilustrowany

Pojazd: dwa kompletne hoverboardy na ramie z kątowników stalowych,
4× silnik BLDC 350 W w kołach 6,5", sterowanie skid-steer (skręt przez
różnicę prędkości stron), kosz EURO 600×400 na elektronikę i ładunek.
Rysunek parametryczny i mocowania: `hardware/MECHANIKA_RYSUNEK_PARAMETRYCZNY.md`
(wymiary TBD do pomiaru — pozycja G7 w tabeli TBD).

Kolejność montażu (każdy krok kończy się kontrolą, nie tylko dokręceniem):

1. **Rama i hoverboardy.** Przykręć oba hoverboardy do ramy; sprawdź, czy
   płyty i pakiety nie pracują na mocowaniach przy skręcie w miejscu
   (rama kątownikowa jest sprężysta). Kontrola: brak luzów, koła obracają
   się swobodnie, przewody silników nie ocierają o ramę.
2. **Kosz i płyta elektroniki.** Kosz EURO mocowany tak, by dał się zdjąć
   bez rozpinania napędu. ESP32 i odbiornik RC na płycie montażowej,
   anteny RC wyprowadzone na zewnątrz, z dala od przewodów mocy.
3. **Pakiet(y).** Nisko, między hoverboardami, unieruchomione pasami
   i osłoną; dostęp do bezpiecznika i BMS bez demontażu pakietu.
   Wariant A: dwa pakiety 10S, każdy na swoją płytę (nie łączyć
   równolegle bez zamkniętej pozycji B5). Wariant B: jeden pakiet
   12S2P — **nie podłączać** przed zamknięciem A2/A3 (limity napięciowe
   płyt) i B1–B4 (ogniwa, BMS, ładowarka).
4. **Okablowanie mocy.** Bezpiecznik główny tuż przy pakiecie, potem
   rozłącznik/stycznik z precharge, potem osobne gałęzie do płyt
   przedniej i tylnej oraz gałęzie pomocnicze z własnymi bezpiecznikami.
   Schemat: `hardware/SCHEMAT_ELEKTRYCZNY.md`, trasy i złącza:
   `hardware/OKABLOWANIE.md`. Przekroje i złącza dobiera się po pomiarze
   prądów szczytowych (C1/C5) — wartości startowe w tych plikach nie są
   doborem końcowym.
5. **Okablowanie sygnałowe.** UART ESP32↔płyty na krzyż (TX→RX, RX←TX),
   wspólna masa, tylko TX/RX/GND — nigdy przewód 15 V z sideboarda do
   ESP32. Który przewód jest masą, ustala się multimetrem (C9), nie
   kolorem. Kanały RC CH1–CH6 do ESP32 po sprawdzeniu amplitudy PWM (C8).
6. **E-stop.** Grzybek z dwoma stykami NC: styk 1 do GPIO ESP32 (stop
   programowy), styk 2 w niezależnym torze sprzętowym odcinającym oba
   napędy. Tor sprzętowy wymaga walidacji osobno dla wariantu A (E1)
   i B (E2); do czasu zamknięcia tych pozycji nie deklarujemy, że
   grzybek odcina zasilanie — działa tylko stop programowy.
7. **Czujniki i osprzęt** (LiDAR, kamera, radar, router, SBC): pozycje
   i modele TBD (H3–H5). Montaż dopiero po ustaleniu pola widzenia
   i poboru prądu; anteny LTE/Wi-Fi na zewnątrz obudowy.
8. **Osłony i oznaczenia.** Osłony kół i przewodów mocy, oznaczenie
   przodu pojazdu, grzybka E-stop, napięcia pakietu przy złączu
   ładowania i limitu ładunku (H6/H7, G3).

## 3. Złącza i oznaczenia

| Złącze / element | Gdzie | Uwagi |
|---|---|---|
| Pakiet → bezpiecznik → stycznik → szyna | przy pakiecie | typ złącza TBD wg prądu szczytowego (C1/C5); bezpiecznik DC o napięciu znamionowym powyżej napięcia szyny |
| Szyna → płyta EFeru przednia / tylna | osobne gałęzie | nie łączyć płyt szeregowo; każda gałąź zabezpieczona |
| Sideboard hoverboarda (4 przewody) | płyta EFeru | lewy kabel = USART2, prawy = USART3; masa vs 15 V tylko z pomiaru (C9) |
| RC CH1–CH6 (PWM) | odbiornik F-06A → ESP32 | amplituda sprawdzona przed GPIO (C8); zasilanie odbiornika osobne 5 V |
| USB ESP32 ↔ SBC | natywne USB | komendy JSON i telemetria; wymaga USB CDC On Boot |
| Złącze ładowania | pakiet/BMS | polaryzacja mechanicznie zabezpieczona, oznaczenie napięcia (F4); blokada jazdy przy ładowaniu TBD (F1–F3) |
| Grzybek E-stop 2×NC | na zewnątrz pojazdu | styk 1: GPIO ESP32; styk 2: tor sprzętowy (E1/E2) |
| Punkty podparcia na klocki | rama | oznaczyć na ramie po ustaleniu środka masy (G2) |

Oznaczenia na pojeździe (trwałe, czytelne z odległości operatora):
przód pojazdu, E-STOP przy grzybku, napięcie i chemia pakietu przy złączu
ładowania, maksymalny ładunek kosza, „nie podnosić za kosz/maszt".

## 4. Instalacja oprogramowania

1. **Panel i testy hosta:** `./install.sh` — od razu działa demo.
2. **ROS 2 na SBC:** `./install.sh --ros2` (wymaga ROS 2 + colcon),
   szczegóły `ros2_ws/INSTALACJA_SBC.md`; `--systemd` tylko wypisuje
   komendy usługi i reguł udev do ręcznego, świadomego wykonania z sudo.
3. **Firmware ESP32:** PlatformIO, środowiska `esp32-c3` / `esp32-s3`
   (`pio run -e esp32-c3 -e esp32-s3`), USB CDC On Boot obowiązkowe.
   Zestaw pinów zależy od płytki — nie okablowuj S3 wg pinów C3
   (tabela w `KARTA_PIERWSZEGO_URUCHOMIENIA.md` w katalogu głównym).
4. **Konfiguracja:** `config/ugv.yaml` (domyślna), `config/kalibracja_kol.yaml`
   (znaki RPM, promień koła, rozstaw — po pomiarach G7/A7).
5. **Sekrety** (webhook/ntfy/Telegram/WireGuard) wyłącznie ze zmiennych
   środowiskowych, nigdy w repozytorium ani w backupie repo.

## 5. Obsługa dla operatora nietechnicznego

### Przed jazdą (checklista)

- [ ] Obszar pracy pusty: brak ludzi, zwierząt i przeszkód w torze jazdy
      i w strefie zatrzymania (droga zatrzymania D2 — do czasu pomiaru
      przyjmuj zapas z nadwyżką i minimalny limit prędkości).
- [ ] Pakiet naładowany powyżej rezerwy misji, ładowarka **odłączona**
      (blokada jazdy przy ładowaniu jest TBD — do czasu zamknięcia F2
      obowiązuje zakaz jazdy z podłączoną ładowarką jako zasada obsługi).
- [ ] Grzybek E-stop zwolniony, dostępny, pojazd oznaczony przodem
      w znanym kierunku; klin postojowy zdjęty dopiero przed ruszeniem.
- [ ] Nadajnik RC włączony, limit prędkości CH6 ustawiony na minimum
      na pierwsze przejazdy.

### Sterowanie RC (HOTRC CT-6A)

| Kontrolka | Funkcja |
|---|---|
| CH1 | skręt |
| CH2 | gaz (pełne pchnięcie spustu = stop z fs_guard, wsteczny łagodniejszym pchnięciem) |
| CH3 przycisk | stop programowy zatrzaskowy |
| CH4 przycisk | tryb AUTO (wymaga świeżej zerowej komendy SBC i żywego RC) |
| CH5 pokrętło | uzbrojenie zależy od rearm_blocked, patrz karta v5 |
| CH6 pokrętło | limit prędkości |

Zasady, które trzeba znać bez instrukcji technicznej:

- Pojazd rusza tylko po uzbrojeniu CH5 przy neutralnych drążkach
  i z obiema płytami napędowymi sprawnymi.
- Zwolnienie grzybka, powrót zasięgu RC ani powrót zasilania **nie**
  mogą same wznowić ruchu. Przy aktywnej blokadzie wymagane MANUAL, neutral i CH5 góra → dół → góra. Zobacz [kartę v5](../KARTA_PIERWSZEGO_URUCHOMIENIA.md).
- Wyłączenie nadajnika musi zatrzymać pojazd także w AUTO. Wymaga to pomiaru failsafe odbiornika.
- CH3 to stop programowy, grzybek to stop awaryjny — w sytuacji
  zagrożenia używaj grzybka (E5).

### Panel operatora

Widok Status (stan, bateria, zdarzenia), Sterowanie (deadman — trzymaj
przycisk, zwolnienie zatrzymuje), misje patrolowe, harmonogramy,
historia zdarzeń i powiadomienia: `operator/MONITORING.md`.

Przycisk **„⛔ STOP panelu”** to stop programowy przez sieć (zero teleop,
`/ugv/stop_cmd`, pauza misji): zatrzymuje AUTO/teleop, ale **nie zastępuje
fizycznego E-STOP** (grzybek), **nie zatrzymuje jazdy RC w MANUAL**
i bez łączności nie działa wcale. W sytuacji zagrożenia używaj CH3 albo
grzybka, nie panelu. Sieć
i Vizanti: `ros2_ws/SIEC_I_VIZANTI.md`. Percepcja/autonomia działa
w symulacji; fizycznie pojazd jeździ pod RC i nadzorem operatora
(`ros2_ws/PERCEPCJA_I_AUTONOMIA.md`).

### Po jeździe i postój

1. Zatrzymaj pojazd, CH5 w dół (rozbrojenie), wyłącz nadajnik.
2. Zastosuj środek postojowy (klin/blokada koła — D3), zwłaszcza na
   nachyleniu; samo hamowanie elektryczne nie trzyma pojazdu bez
   zasilania.
3. Ładowanie: podłącz ładowarkę dopiero po rozbrojeniu; pojazd nie
   jeździ podczas ładowania. Ładowanie wykonuje użytkownik ręcznie —
   dokowanie automatyczne nie jest wymagane ani zakładane
   (`ENERGIA_I_OPERACJE.md`).

## 6. Alerty — co oznaczają i co robić

| Objaw / alert | Znaczenie | Postępowanie operatora |
|---|---|---|
| Brak uzbrojenia (DISARMED mimo CH5 góra) | brak jednej z płyt, aktywny CH3, drążki nie w neutrali albo brak sekwencji z karty v5 | CH5 dół, drążki w neutral, sprawdź CH3 i telemetrię płyt; nie wymuszaj |
| FAULT | utrata płyty EFeru, fs_guard (CH2 ≤ 1080 µs), utrata CH3 albo SBC w AUTO | zatrzymaj się, CH5 dół, usuń przyczynę, dopiero re-arm; zapisz zdarzenie |
| ESTOP | grzybek wciśnięty albo stop CH3 | usuń zagrożenie, zwolnij grzybek, pełna sekwencja re-arm |
| Niska bateria / rezerwa | SOC zbliża się do rezerwy misji | zakończ misję kontrolowanie (powrót albo postój w bezpiecznym miejscu), naładuj ręcznie |
| Wysoka temperatura | element z G5 przekracza próg operacyjny | przerwij jazdę, pozwól ostygnąć, zgłoś do serwisu; nie kontynuuj patrolu |
| Panel offline / brak telemetrii | utrata łączności panel–pojazd albo UART do płyt | pojazd zatrzymaj z RC; panel nie jest torem bezpieczeństwa |
| Utrata RC | failsafe: stop bez samowznowienia | podejdź do pojazdu, sprawdź zasięg/zasilanie odbiornika, re-arm świadomie |

## 7. Serwis i rozwiązywanie problemów

- **Brak telemetrii płyt (`fb_f`/`fb_r` = 0):** krzyż TX/RX, wspólna masa,
  zgodność kabla sideboarda z konfiguracją USART (A4/C9). Nie włączaj
  `ENABLE_ODOMETRY` w EFeru — zakazane w tym projekcie.
- **Pojazd skręca odwrotnie / koło wstecz:** popraw flagi `INV_*`
  w firmware po teście A7, nie przekładaj przewodów silników.
- **ESP32 nie wstaje z podpiętym odbiornikiem (C3):** CH3 na pinie
  strapping GPIO2 — wstrzymaj odbiór, zweryfikuj układ rozruchu bez obchodzenia STOP.
- **Bezpiecznik przepalony:** wymień tylko na taki sam typ i wartość
  z doboru C2; powtarzalne przepalanie = usterka, nie większy bezpiecznik.
- **Po każdej zmianie okablowania, konfiguracji EFeru lub firmware:**
  powtórz kartę pierwszego uruchomienia od początku, koła uniesione.
- Części i alternatywy: `hardware/BOM.csv`. Logi: historia zdarzeń
  panelu (SQLite), `/ugv/status`, `/diagnostics`.

Przeglądy okresowe (interwały do ustalenia po próbach G5/G6, pozycja
w tabeli TBD): dokręcenie mocowań ramy i kosza, stan przewodów mocy
i złącz, osłony kół, oznaczenia, test grzybka i failsafe RC na klockach,
oględziny wnętrza obudów pod kątem wilgoci (G9).

## 8. Backup i rollback

- Backup przed aktualizacją:
  `tar czf ugv-backup-$(date +%F).tgz config operator/data.json hardware/PYTANIA_I_POMIARY_TBD.md`
  oraz osobno kopia firmware ESP32/EFeru i konfiguracji routera (poza repo).
- Baza zdarzeń/harmonogramów panelu (SQLite): kopiować przy zatrzymanym
  serwerze. Sekrety tylko w zmiennych środowiskowych — nie w backupie.
- Rollback: przywróć katalog z backupu albo poprzednią wersję z repo;
  firmware wgraj poprzednią wersję PlatformIO przy kołach uniesionych.
- Po rollbacku: testy hosta (`./install.sh --demo`) i karta pierwszego
  uruchomienia od nowa. Rollback nie cofa zmian sprzętowych —
  okablowanie i konfigurację EFeru zapisuj w dzienniku warsztatu
  z datą i osobą.

## 9. Czego ten przewodnik nie deklaruje

- Brak deklaracji zgodności z normami i brak deklaracji klasy szczelności
  obudów — ocena ryzyka to metodyka (`OCENA_RYZYKA_METODYKA.md`),
  a szczelność jest pozycją pomiarową G9.
- Limity liczbowe (prądy, temperatury, droga zatrzymania, nośność)
  pochodzą wyłącznie z zamkniętych pozycji tabeli TBD; do tego czasu
  obowiązują ograniczenia obsługi z tego przewodnika i karty akceptacyjnej.
