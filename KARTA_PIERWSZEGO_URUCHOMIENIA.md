# Karta pierwszego uruchomienia — etap 3–4 (RC + ESP32)

Do wydruku / na telefon przy stole. Firmware v3.6-dev (2026-12-19, audyt Issue #1): zestaw
pinów przełącza się sam zależnie od płytki. **Nie okablowuj ESP32-S3
wg pinów C3** — na S3 GPIO20 to USB D+, a GPIO0/GPIO3 to piny strapping
(sygnał RC przy resecie mógłby wprowadzić układ w tryb download).

**Najważniejsze z v3.2 — failsafe HOTRC:** fabrycznie odbiornik przy
utracie sygnału może dawać najniższy gaz (~1000 µs, hamulec/wsteczny dla
modelu RC) zamiast neutralnego 1500 µs i dalej generuje impulsy, więc
timeout w ESP32 tego nie widzi. W naszym mapowaniu 1000 µs = pełny
wsteczny. Firmware traktuje teraz CH2 ≤ 1080 µs jako stop (pełne
pchnięcie spustu = hamulec), ale i tak ustaw failsafe HOTRC na neutral
i zweryfikuj to w teście 2, zanim podepniesz płyty EFeru.

## Piny

| Sygnał | ESP32-C3 Super Mini | ESP32-S3 |
|---|---|---|
| RC CH1 skręt | GPIO0 | GPIO4 |
| RC CH2 gaz | GPIO1 | GPIO5 |
| RC CH3 przycisk stopu programowego | GPIO2 | GPIO6 |
| RC CH4 przycisk trybu AUTO | GPIO3 | GPIO7 |
| RC CH5 pokrętło arm | GPIO4 | GPIO15 |
| RC CH6 pokrętło limitu prędkości | GPIO5 | GPIO16 |
| Płyta PRZEDNIA RX ← TX płyty | GPIO20 | GPIO17 |
| Płyta PRZEDNIA TX → RX płyty | GPIO21 | GPIO18 |
| Płyta TYLNA RX ← TX płyty | GPIO6 | GPIO8 |
| Płyta TYLNA TX → RX płyty | GPIO7 | GPIO9 |
| Grzybek E-stop (NC do masy) | GPIO10 | GPIO10 |
| USB do SBC / telemetria | natywne USB (GPIO18/19) | natywne USB (GPIO19/20) |

## Zasady okablowania

- **Wspólna masa wszędzie:** ESP32, odbiornik F-06A i obie płyty EFeru
  muszą mieć połączone GND, inaczej UART i PWM nie będą działać.
- **UART na krzyż:** TX ESP32 → RX płyty, RX ESP32 ← TX płyty.
  Nie łącz szyny 3,3/5 V płyty hoverboardowej z ESP32 — tylko TX, RX, GND.
- **Kabel sideboarda hoverboarda (4 przewody):** typowo niebieski = TX
  płyty, zielony = RX płyty, czarny = GND, czerwony = 12/15 V. **Na
  niektórych płytach czarny to 15 V, a GND jest zamienione** — przed
  podłączeniem zmierz multimetrem, który przewód jest masą, i nigdy nie
  podawaj czerwonego 15 V na ESP32 (tylko przez buck 5 V, jeśli w ogóle).
  Kolory traktuj jako podpowiedź, nie pewnik.
- **Kabel musi pasować do configu EFeru:** lewy (długi) = USART2
  (`CONTROL/FEEDBACK_SERIAL_USART2`, nie jest 5 V tolerant — ESP32 3,3 V
  jest OK), prawy (krótki) = USART3 (`..._USART3`, 5 V tolerant).
  Niezgodność = płyta głucha i niema (3 niskie piknięcia timeoutu).
- **Odbiornik F-06A zasilaj osobno 5 V** (specyfikacja 4–9 V), nie z pinu
  3,3 V ESP32. Z odbiornika do ESP32 idą tylko sygnały CH1–CH6 i GND.
- **Sprawdź amplitudę PWM przed podłączeniem do GPIO:** ESP32 nie jest
  5 V tolerant. Zmierz oscyloskopem/multimetrem (szczyt impulsu) — jeśli
  sygnał z F-06A ma ~5 V, daj dzielnik 10 kΩ/20 kΩ na każdy kanał albo
  konwerter poziomów. Jeśli ~3,3 V, łącz bezpośrednio.
- **Grzybek E-stop:** styk NC między GPIO10 a GND. Bez grzybka (rozwarte)
  firmware celowo trzyma napęd w stopie — na stole do testów bez płyt
  możesz zewrzeć GPIO10 do GND zworką, ale nie jeździj tak.
- **Mapowanie wg fizycznych kontrolek CT-6A (zmiana w v3.3):** CH3/CH4
  to przyciski, CH5/CH6 to pokrętła — nie da się ich przypisać dowolnie.
  Poprzednia karta zakładała limit na pokrętle CH3 i E-stop na
  przełączniku CH6, co na tej aparaturze nie istnieje. Teraz: CH3
  przycisk = stop programowy (zatrzask; kasuje go pokrętło CH5 w dół
  przy zwolnionym CH3), CH4 przycisk = tryb AUTO, dopóki kanał jest
  wysoki, CH5 pokrętło = arm powyżej 1600 µs, CH6 pokrętło = limit
  prędkości 30–100%. W teście 2 sprawdź, czy przyciski CH3/CH4 są
  chwilowe (impuls wraca po puszczeniu), czy przełączane (zostaje) —
  stop CH3 działa w obu wariantach, ale jeśli CH4 jest chwilowy, AUTO
  działa tylko przy trzymanym przycisku i trzeba będzie dodać logikę
  przełączania zboczem.

## Kolejność testów (koła w powietrzu do pkt 6)

1. Sam ESP32 na USB: telemetria JSON 10 Hz leci, `rc_ok:0`, `estop:1`
   (bez grzybka). Zworka na GPIO10 → `estop:0`.
2. Podłącz F-06A (bez płyt EFeru): `rc_ok:1`, w telemetrii widać
   impulsy `rc:[CH1..CH6]` w µs. Pokrętło CH5 najpierw w dół, potem
   w górę (>1600 µs) → `armed:1` (pokrętło zostawione w górze przy
   starcie nie uzbraja). Naciśnij przycisk CH3 → `estop:1` i trzyma
   się po puszczeniu (zatrzask); CH5 w dół kasuje go. Przy okazji
   zanotuj, czy `rc[2]`/`rc[3]` wracają po puszczeniu przycisków
   CH3/CH4, czy zostają wysokie do kolejnego naciśnięcia.
   **Test failsafe:** przy `armed:1` wyłącz nadajnik i patrz na `rc[1]`
   (CH2): ma pójść w okolice 1500 µs (neutral) albo zniknąć (`rc_ok:0`).
   Jeśli spada do ~1000 µs — ustaw failsafe HOTRC na neutral: nadajnik
   wyłączony → trzymaj dolny przycisk ST TRIM i włącz nadajnik (dioda
   odbiornika miga szybko) → ustaw spust w neutral → naciśnij ST TRIM
   w dół jeszcze raz. Procedurę potwierdź w instrukcji swojego zestawu.
   Do tego czasu firmware i tak trzyma stop przy CH2 ≤ 1080 µs
   (`fs_guard:1`), ale nie jedź na samym zabezpieczeniu programowym.
3. Jedna płyta EFeru (przednia), koła w powietrzu, pokrętło CH6 (limit) na minimum:
   gaz = oba koła zgodnie, skręt = przeciwne kierunki. Odwrotna strona →
   flagi `INV_*` w kodzie, nie przekładanie przewodów silników.
   W telemetrii `fb_f:1` i `vbat_f` ma pokazać napięcie pakietu —
   jak `fb_f:0`, UART nie gada (sprawdź krzyż TX/RX i wspólną masę).
   `fb_f`/`fb_r` to świeżość feedbacku (<500 ms): po odpięciu płyty
   spadają do 0, zamiast pokazywać stare napięcie i RPM.
4. Druga płyta: wszystkie 4 koła zgodnie, skręt w miejscu.
5. Failsafe: w trakcie „jazdy" na klockach wyłącz nadajnik — koła mają
   stanąć (neutral z testu 2 albo `rc_ok:0`), nie ruszyć wstecz.
   Pokrętło CH5 w dół = napęd martwy mimo gazu. Przycisk CH3 = stop
   od razu i zatrzask do sekwencji re-arm (CH5 w dół, potem w górę).
   Pełne pchnięcie spustu (CH2 ≤ 1080 µs) = stop z `fs_guard:1` —
   to celowe, wsteczny działa przy łagodniejszym pchnięciu.
6. Dopiero potem ziemia: pokrętło CH6 (limit) na minimum, pusty plac, grzybek pod ręką.

**Uwagi z audytu v3.4:**
- Zwolnienie grzybka E-stop NIE rusza pojazdu samo — zatrzask kasuje
  dopiero CH5 w dół (potem w górę). To samo po utracie i powrocie RC:
  CH5 zostawione w górze nie uzbraja, trzeba sekwencji dół→góra.
- Tryb AUTO wymaga żywego RC i uzbrojenia CH5 przez cały czas — wyłączenie
  nadajnika zatrzymuje też patrol autonomiczny. To świadome zabezpieczenie
  na etap testów; docelowy patrol bez RC to osobna decyzja projektowa.
- ESP32-C3: CH3 siedzi na GPIO2, pinie strapping C3 (wolnych pinów brak).
  Jeśli płytka nie wstaje z podpiętym odbiornikiem, odpinaj CH3 na czas
  resetu/flashowania. Na ESP32-S3 tego problemu nie ma.
- W configu EFeru ustaw timeout UART — po resecie/zawieszeniu ESP32
  (watchdog 2 s) płyty muszą same zatrzymać silniki.

Firmware v3.5 skompilowany 2026-12-19 w PlatformIO dla obu celów
(C3 i S3 — SUCCESS), nadal nietestowany na fizycznym sprzęcie.

## Zmiany v3.5 (po przeglądzie ChatGPT, 2026-12-19)

- Maszyna stanów w telemetrii: `state` = DISARMED / ARMED / FAULT / ESTOP.
- Uzbrojenie tylko przy neutralnym gazie i skręcie; CH5 w górę przy
  wciśniętym spuście nie uzbraja.
- Utrata feedbacku z dowolnej płyty w trakcie jazdy = FAULT, stop całego
  pojazdu i wymagana sekwencja re-arm. Bez obu płyt (`fb_f`/`fb_r`)
  napęd stoi — w teście 2 (sam RC) `armed:1` przy `cmd_t:0` to norma.
- fs_guard (CH2 ≤ 1080 µs) zatrzymuje też skręt i AUTO oraz zatrzaskuje
  FAULT do re-arm. Nie pchaj spustu do samego końca: wsteczny max −50%
  przy ~1250 µs, głębsze pchnięcie to hamowanie do zera.
- Przełączenie AUTO↔MANUAL zatrzymuje pojazd do czasu neutralnych
  drążków i zerowej komendy z SBC.


## Zmiany v3.6-dev (Issue #1, przegląd ChatGPT)

- Uzbrojenie wymaga obu świeżych płyt EFeru i żywego kanału CH3 —
  w teście 2 (sam RC, bez płyt) pojazd celowo NIE uzbroi się
  (`state:DISARMED`), widać tylko impulsy `rc:[...]`.
- CH5 w środku (1400–1600 µs) rozbraja; sekwencja arm jest konsumowana.
- Utrata SBC w AUTO albo kanału CH3 = FAULT do pełnego re-arm.
- Neutral = martwa strefa 40 µs, spójnie z mapowaniem drążków.


## Bramka sprzętowa: failsafe HOTRC (wymaganie, nie opcja)

Jeżeli odbiornik F-06A po utracie RF nadal generuje świeże impulsy
(neutralny gaz + aktywne CH5/CH4), oprogramowanie NIE odróżni tego od
działającego nadajnika. Przed dopuszczeniem jazdy: udowodnić na
stanowisku zachowanie WSZYSTKICH kanałów po wyłączeniu nadajnika
(impulsy w telemetrii `rc:[...]`) oraz niezawodne rozbrojenie na utratę
RF i niezależny tor sprzętowy E-stop. Bez tego: bez jazdy.
