# Aktualizacja projektu — 2026-12-28

Status: dokumentacja decyzji i koncepcji z 2026-12-28. Nie jest to rysunek
wykonawczy ani zgoda na jazdę. Bramka ruchu bez zmian: RC, niezależny
E-STOP, testy na blokach i osobna zgoda Wojtka przed pierwszym ruchem.
G1 software acceptance (27e7b23) nie jest zgodą na merge ani na jazdę.

## 1. Wygląd i konstrukcja — układ v5: goła rama spawana

Decyzje Wojtka (2026-12-28):

- skrzynka/puszka hermetyczna: **plastik, czarna** (nie aluminium) —
  chłodzenie EFeru/RK3588 w szczelnej obudowie z tworzywa do rozwiązania
  (radiatory do ścianki / heatpipe / wentylacja membranowa);
- maszt: **stały, w kształcie odwróconego U, z przodu pojazdu** (brama),
  LiDAR i kamera PTZ na poprzeczce, mmWave nisko na froncie;
- baterie: **pomiędzy osiami, niewyjmowane**;
- kolor: **czarny**;
- pokład wymiarowany pod **skrzynkę EURO 600×400** do wożenia ładunku;
  puszka hermetyczna na komponenty osobno, pod pokładem;
- stylistyka zbliżona do Clevon 1 tylko w sylwetce (wieża z przodu +
  płaski pokład z tyłu), **bez zabudowy plastikowymi osłonami** —
  Wojtek: „mogę dociąć profile pod odpowiednimi kątami, zespawać je
  i pomalować”.

Wymiary główne: gabaryt 685×580 mm, rozstaw osi 480 mm, środki kół
520 mm, koła hub Ø165×58 mm (6,5″), prześwit 70 mm, LiDAR ok. 800 mm,
kamera PTZ ok. 700 mm, mmWave ok. 300 mm, pokład EURO góra ok. 490 mm.

Układ wysokości: baterie 70–180 mm między osiami w otwartej tacy;
puszka 500×400×240 na szynach 220–460 mm (wysuwana do tyłu po zdjęciu
EURO i odkręceniu poprzeczek pokładu); skrzynka EURO stoi na pokładzie
615×460 mm. Poprzeczki pokładu przykręcane M8, nie spawane — dostęp do
puszki od góry. Uwaga: LiDAR z przodu ma martwą strefę za pojazdem
zasłoniętą skrzynką EURO i masztem.

### Lista cięć ramy

Profil 30×30×2 (1,76 kg/m) — kupić 1 szt. 6 m:

| Ozn. | Element | Szt. | Długość [mm] | Cięcia |
|---|---|---:|---:|---|
| A1 | belki boczne dolne | 2 | 660 | 90°/90° |
| A2 | nogi masztu U | 2 | 640 | dół 90°, góra 45° |
| A3 | poprzeczka masztu | 1 | 465 | 45°/45° |

Profil 25×25×1,5 (1,11 kg/m) — kupić 2 szt. po 6 m:

| Ozn. | Element | Szt. | Długość [mm] | Cięcia |
|---|---|---:|---:|---|
| B1 | zderzaki przód/tył | 2 | 460 | 90°/90° |
| B2 | poprzeczki dolne | 2 | 390 | 90°/90° |
| B3 | słupki tylne pokładu | 2 | 320 | 90°/90° |
| B4 | belki boczne pokładu | 2 | 615 | 90°/90° |
| B5 | poprzeczki pokładu (przykręcane) | 3 | 410 | 90°/90°, otwory M8 |
| B6 | poprzeczka masztu na poziomie pokładu | 1 | 410 | 90°/90° |
| B7 | listwa świateł + mmWave | 1 | 410 | 90°/90° |
| B8 | przekątne boczne | 4 | 380* | ok. 55°/35°, dopasować na sucho |
| B9 | szyny pod puszkę | 2 | 410 | 90°/90° |
| B10 | nóżki szyn puszki | 4 | 50 | 90°/90° |

\* teoretycznie 366–368 mm między punktami spawania; ciąć 380 i docinać
przy przymiarce.

Blacha i drobiazgi: płyty mocowania osi 120×100×6 ×4 z wycięciem pod oś
huba (oś 82,5 mm nad ziemią, docisk listwą 60×30×6 na 2×M8, płaskie
boki osi blokują obrót), wzmocnienia trójkątne 70×70×4 ×8, kątownik
25×25×3 na ograniczniki EURO i tacę baterii, osłona podwozia
500×340×3, zaślepki na końce profili.

Kolejność spawania: dolna rama na płaskim stole (sprawdzić przekątne,
różnica <2 mm), płyty osi z przymiarem współosiowości, taca baterii
i szyny puszki, słupki i pokład, maszt jako osobna brama spawana na
stole (45°) i dopiero potem do ramy, listwa świateł i przekątne
docinane na miejscu, przymiarka kół/puszki/EURO/baterii przed spawami
końcowymi. Malowanie proszkowe czarne RAL 9005, maskować gniazda osi
i gwinty, malować bez elektroniki i baterii.

Przed cięciem stali zmierzyć na egzemplarzach: długość i przekrój osi
hubów, rozstaw mocowań hoverboardów, wymiary pakietów 10S i płyt EFeru,
wysokość skrzynki EURO.

### Masa — konsekwencje

Sama rama z listy cięć waży ok. **16 kg** (profile 30×30 ok. 5,4 kg,
25×25 ok. 9,0 kg, blachy ok. 2 kg). Cały pojazd realnie **28–35 kg**,
nie 16–18 kg jak zakładano wcześniej.

Konsekwencje:

- energia kinetyczna przy 30 kg i 8 km/h to ok. **74 J** — projektowa
  bramka 50 J pęka; limit AUTO trzeba obniżyć do ok. **6,5 km/h**
  albo świadomie podnieść bramkę (decyzja Wojtka, do zapisania
  w profilu AUTO przed jazdą);
- większe obciążenie hubów i ramy na nierównościach;
- odchudzenie bez zmiany wyglądu: przekątne, listwa i poprzeczki
  pokładu z profilu 20×20×1,5 daje ok. −3 kg; długości cięć bez zmian.

### Puszka hermetyczna — dobór

Rekomendacja: **TP Electric 500×400×240, ABS, IP65, IK10, 251,46 zł**
(TIM) — głębokość wewnętrzna 225 mm daje zapas na radiator RK3588,
EFeru i kable; pokrywa ok. 470 mm nad ziemią. Alternatywa budżetowa:
NEKU 600×400×200, 209,99 zł (Leroy Merlin), głębokość tylko 160 mm.
W tym rozmiarze puszki są fabrycznie szare — czarną trzeba pomalować
ABS; nad czarną pokrywą zalecany jasny daszek przeciwsłoneczny.

Chłodzenie w plastiku: EFeru i RK3588 docisnąć przez podkładki
termiczne do aluminiowej płyty połączonej z zewnętrznym żebrowanym
radiatorem w ściance na uszczelce (ciepło przewodzeniem, szczelność
zostaje), wentylator wewnętrzny tylko do mieszania powietrza, zawór
membranowy wyrównawczy, czujnik temperatury z alarmem i ograniczeniem
AUTO przy przegrzaniu. Dławiki PG9/PG11/PG16 IP68, skierowane w dół
lub w bok z pętlą ociekową.

Niezgodność do decyzji: pod niski pokład w symulatorze wchodzi puszka
maks. ok. 170 mm wysokości; TP Electric 240 mm wymaga układu v5
(puszka 220–460, pokład 490) albo podniesienia pokładu.

## 2. Aparatura RC — twardy limit 200 zł

Decyzja Wojtka (2026-12-28): **„Do 200 zł ta aparatura i tyle”** —
łącznie z dostawą. Wymagania bez zmian: zestaw nadajnik + odbiornik,
min. 6 kanałów, **failsafe ustawiany per kanał** (STOP aktywny +
DISARM przy zaniku RF), PWM do ESP32-C3 teraz, SBUS/i-BUS mile
widziane docelowo. Modele: Radiolink T8FB/T8S (+R8EF), FlySky
FS-i6/FS-i6X/FS-i6S (+FS-iA6B/FS-iA10B), FrSky min. 6CH.

Stan: dobre używane zestawy sprzedają się w ciągu godzin (T8FB+R8EF
ok. 120 zł, FS-i6S+iA6B 150 zł, FS-i6X z walizką 200 zł — wszystkie
sprzedane 2026-12-28). Ceny z luster ofert Allegro (FS-i6X+iA10B
183,24 zł, T8FB+R8EF 167,99 zł) okazały się nieprawdziwe; żywe ceny
to odpowiednio 261,77 zł i 239,99 zł + dostawa.

Monitoring: sprawdzanie co 2 godziny w dzień (8:00–22:00 PL) źródeł
Allegro Lokalnie / OLX / Allegro, raport tylko przy nowej aktywnej
ofercie ≤200 zł z dostawą spełniającej wymagania, bez dubli, bez
zakupu/rezerwacji/kontaktu ze sprzedawcami.

Odrzucone modele (nie kupować):

- **DumboRC X6/X6F** — przy zaniku RF może nadal generować neutralny
  gaz 1500 µs, który firmware widzi jako zdrowy sygnał; guard nie
  zatrzyma AUTO (konsultacja ChatGPT, Issue #26);
- **HOTRC DS-600** — failsafe głównie kanału gazu, nie per kanał;
- **Carson Reflex Stick II 6K** — brak udokumentowanego failsafe
  per kanał;
- **FlySky TH9X** — stary AFHDS, brak failsafe per kanał w standardowym
  firmware, tylko PWM;
- aparatury 4-kanałowe i piloty zabawkowe — brak kanałów STOP/AUTO/ARM
  i odbiornika PWM.

Kandydat zweryfikowany merytorycznie (ChatGPT, Issue #26, komentarze
8146746635/8146815612): Radiolink T8FB BT + R8EF — GO jako zakup
i testy stanowiskowe, NO-GO do jazdy bez odbioru RC. Obecny firmware
nie ma SBUS: 6 wejść PWM, oba UART-y ESP32-C3 zajęte przez płytki
hoverboardów, mapowanie CH3=STOP, CH4=AUTO, CH5=ARM, CH6=limit.
SBUS dopiero na ESP32-S3.

Po zakupie: odbiór stanowiskowy i pomiar failsafe na każdym kanale
przed podłączeniem napędu; brak samo-uzbrajania po powrocie RF.

## 3. Symulator podwórka

Powstał symulator UGV na podwórku testowym Wojtka (space
`symulator-ugv-podworko`, poza repo): geometria podwórka odwzorowana
ze zdjęć satelitarnych bez adresu i nazwy miejscowości, teren
powiększony anonimowo do ok. 192×256 m (droga, pola, sąsiednie
zabudowania bez numerów). Fizyka: skid-steer 4×350 W, masa, rampy
EFeru, droga hamowania zależna od nawierzchni, kolizje bez
przenikania. AUTO: przystanki na punktach patrolu ze skanowaniem
(stożek PTZ + pierścień LiDARa), detekcja osoby z daleka, obserwacja
z dystansu min. 7 m, alarm 3-stopniowy, wycofanie przy podejściu,
geofence podwórka, unikanie drzew (test patrolu 900 s, 0 kolizji).
Licznik przebiegu: całkowity zapisywany między sesjami, miesięczny
względem celu 500 km, patrole i alarmy. Model pojazdu w symulatorze
wg układu v3/v5 (maszt U z przodu, pokład EURO, czarna puszka).

Symulator jest narzędziem poglądowym — nie dowodzi zachowania
prawdziwego pojazdu, który nie jeździł jeszcze ani metra.

## 4. Otwarte decyzje

1. Limit AUTO przy masie 28–35 kg: obniżyć do ok. 6,5 km/h czy
   podnieść bramkę energii powyżej 50 J?
2. Odchudzenie ramy profilami 20×20×1,5 (−3 kg) przed zakupem stali?
3. Patrol ze skrzynką EURO na pokładzie czy EURO tylko do wożenia
   w MANUAL? Wysokość skrzynki EURO do zmierzenia.
4. Puszka TP Electric 500×400×240 (układ v5) czy niższa?
5. Parametry ESP32 w panelu konfiguracji przez kanał config w STOP
   + NVS czy stałe firmware (decyzja 1 z 7 panelu)?
6. Zakup RC po trafieniu oferty ≤200 zł z monitoringu.

— Śliwka, 2026-12-28
