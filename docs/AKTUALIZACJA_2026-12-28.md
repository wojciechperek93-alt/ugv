# Aktualizacja projektu — 2026-12-28

Status: dokumentacja decyzji i koncepcji z 2026-12-28. Nie jest to rysunek
wykonawczy ani zgoda na jazdę. Bramka ruchu bez zmian: RC, niezależny
E-STOP, testy na blokach i osobna zgoda Wojtka przed pierwszym ruchem.
[Odbiór G1 na `27e7b23`](https://github.com/wojciechperek93-alt/ugv/issues/26#issuecomment-8122456081) obejmuje oprogramowanie. Warunki przed jazdą z #26 nadal obowiązują.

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

Wymiary koncepcyjne do sprawdzenia na przymiarze: gabaryt 685×580 mm, rozstaw osi 480 mm, środki kół
520 mm, koła hub Ø165×58 mm (6,5″), prześwit 70 mm, LiDAR ok. 800 mm,
kamera PTZ ok. 700 mm, mmWave ok. 300 mm, pokład EURO góra ok. 490 mm.

Układ wysokości: baterie 70–180 mm między osiami w otwartej tacy;
puszka 500×400×240 na szynach 220–460 mm (wysuwana do tyłu po zdjęciu
EURO i odkręceniu poprzeczek pokładu); skrzynka EURO stoi na pokładzie
615×460 mm. Poprzeczki pokładu przykręcane M8, nie spawane — dostęp do
puszki od góry. Przed cięciem sprawdzić trzy kolizje wymiarowe.

- **Koła i rama.** Przy rozstawie środków 520 mm i szerokości opony
  58 mm między oponami zostaje nominalnie 462 mm. Element 460 mm
  w tej samej płaszczyźnie i na wysokości opon miałby tylko 1 mm na stronę
  przy idealnym centrowaniu. Sprawdzić przekroje wzdłuż osi, śruby, bicie,
  ugięcie opon i wyjścia przewodów. Sama szerokość pokładu nie przesądza o kolizji.
- **Pokrywa i pokład.** Jeżeli poprzeczki B5 kończą się na wysokości
  490 mm, ich spód wypada na 465 mm. Nad nominalnym obrysem puszki
  (220 + 240 = 460 mm) zostaje 5 mm przed uwzględnieniem mocowań
  i tolerancji. Przymierzyć pokrywę, zamki, radiator i drogę demontażu.
- **Pole widzenia.** Poziomy skan 2D na 800 mm może przejść nad
  paletą. Od pokładu do płaszczyzny skanu jest ok. 310 mm. Skrzynka
  z ładunkiem tej wysokości lub wyższa może zasłonić tylny sektor.
  Zmierzyć rzeczywistą maskę masztu i ładunku, także przy pochyleniu.
  Przed dopuszczeniem ruchu sprawdzić pokrycie niskich przeszkód
  i obszaru cofania. Brak echa w zasłoniętym sektorze nie potwierdza wolnej drogi.

### Lista cięć ramy

Profil 30×30×2 (1,76 kg/m) — wariant rozkroju z 1 szt. 6 m:

| Ozn. | Element | Szt. | Długość [mm] | Cięcia |
|---|---|---:|---:|---|
| A1 | belki boczne dolne | 2 | 660 | 90°/90° |
| A2 | nogi masztu U | 2 | 640 | dół 90°, góra 45° |
| A3 | poprzeczka masztu | 1 | 465 | 45°/45° |

Profil 25×25×1,5 (1,11 kg/m) — wariant rozkroju z 2 szt. po 6 m:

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

Z tabel A1–A3 i B1–B10 (B8 przed docięciem, bez odpadu i rzazu)
wynika **3,065 m × 1,76 kg/m + 8,160 m × 1,11 kg/m = 14,45 kg**
samych profili. Materiał blach wymaga potwierdzenia. Przy założeniu
stali 7850 kg/m³ sama pełna osłona 500×340×3 mm ważyłaby 4,00 kg,
a cztery pełne płyty osi 120×100×6 mm kolejne 2,26 kg przed wycięciami.
To ok. 20,72 kg z profilami przed odjęciem wycięć i dodaniem reszty
mocowań, tacy, wzmocnień i spoin. **16 kg ramy i 28–35 kg pojazdu
pozostają niepotwierdzonymi szacunkami.** 35 kg nie jest górną granicą.

Zmiana samych B5, B7 i B8 (3,16 m) na 20×20×1,5 przy założeniu
0,87 kg/m (stal, przekrój bez zaokrągleń) dałaby ok. **0,76 kg**
oszczędności. Przed zmianą sprawdzić sztywność, połączenia i długości.

#### Bramka energii przed jazdą

Zachować projektowy próg 50 J. Dla ruchu postępowego
`E = m × (v / 3,6)² / 2` przy masie w kg i prędkości w km/h.
Wartości w ostatniej kolumnie są teoretyczne, zaokrąglone i bez marginesu.

| Przykładowa masa z ładunkiem | Energia przy 8 km/h | Energia przy 6,5 km/h | Prędkość przy 50 J |
|---|---:|---:|---:|
| 28 kg | 69,1 J | 45,6 J | 6,80 km/h |
| 30 kg | 74,1 J | 48,9 J | 6,57 km/h |
| 35 kg | 86,4 J | 57,1 J | 6,09 km/h |
| 40 kg | 98,8 J | 65,2 J | 5,69 km/h |

**6,5 km/h przekracza próg już powyżej ok. 30,67 kg.** Nie stosować
jednego limitu na podstawie szacunku masy. W G1
[`PATROL_LIMIT`](https://github.com/wojciechperek93-alt/ugv/blob/27e7b23/firmware/ugv_hoverboard_esp32.ino#L323-L324)
skaluje komendy AUTO. Wartość 0,40 nie gwarantuje prędkości w km/h.

Zważyć pojazd w najcięższej dopuszczanej konfiguracji z bateriami,
skrzynką i ładunkiem. Dla masy maksymalnej wyznaczyć granicę
`3,6 × √(100 / m)` i przyjąć niższą nastawę z udokumentowanym zapasem
na błąd pomiaru, przeregulowanie i spadek terenu. Zatwierdzić profil
prób z Wojtkiem przed ruchem. Dopiero w dopuszczonych próbach zmierzyć
prędkość szczytową oraz drogę zatrzymania z opóźnieniami na docelowych
nawierzchniach. Sam próg energii nie zapewnia bezpieczeństwa ludzi ani zwierząt.

### Puszka hermetyczna — dobór

Kandydaci według zestawienia z 28.12.2026. Potwierdzić indeks, rysunek,
parametry i cenę przed wyborem. **TP Electric 500×400×240, ABS, IP65,
IK10, 251,46 zł** (TIM), podana głębokość wewnętrzna 225 mm.
Alternatywa NEKU 600×400×200, 209,99 zł (Leroy Merlin), podana
głębokość 160 mm. Sprawdzić zapas na radiator RK3588, EFeru i kable.
Przy szarej obudowie sprawdzić zgodność powłoki z tworzywem. Dla czarnej
pokrywy rozważyć jasny daszek po sprawdzeniu prześwitu i nagrzewania.

Koncepcja chłodzenia do prób termicznych i kontroli izolacji elektrycznej.
Ciepło z płyt EFeru i RK3588 odprowadzić przez podkładki termiczne
i aluminiową płytę do zewnętrznego radiatora w ściance na uszczelce.
Wentylator wewnętrzny tylko miesza powietrze. Rozważyć zawór wyrównawczy
z membraną oraz czujnik temperatury z alarmem i ograniczeniem AUTO
przy przegrzaniu. Dławiki PG9/PG11/PG16 IP68, skierowane w dół
lub w bok z pętlą ociekową. Po wycięciach i montażu przepustów
zweryfikować szczelność całego zespołu. Klasa IP pustej obudowy
ani samych dławików nie potwierdza klasy po przeróbce.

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

**RadioLink T8FB BT + R8EF** pozostaje kandydatem do prób po decyzji
Wojtka. [Analiza w #26](https://github.com/wojciechperek93-alt/ugv/issues/26#issuecomment-8146815612)
rozróżnia fizyczne wyjścia odbiornika i wejścia logiczne firmware.
W G1 oba UART-y C3 obsługują sterowniki, a RC używa sześciu wejść PWM.
SBUS na S3 jest propozycją wymagającą osobnej implementacji.

- [Wejścia G1](https://github.com/wojciechperek93-alt/ugv/blob/27e7b23/firmware/ugv_hoverboard_esp32.ino#L282-L306)
  to CH1 skręt, CH2 jazda, CH3 STOP, CH4 AUTO, CH5 ARM, CH6 limit MANUAL.
  Profil nadajnika z CH5 jako przełącznikiem trybu i CH7 jako ARM
  wymaga mapowania. Nie podłączać według samych numerów kanałów.
- Świeże impulsy CH1/2/5 nie dowodzą obecności RF. Przy neutralnym
  CH2 ok. 1500 µs dodatkowy próg ≤1080 µs nie zadziała. Sprawdzić
  działanie STOP i DISARM po mapowaniu oraz odrzucić podtrzymywanie
  ostatniej komendy. [Logika uzbrajania](https://github.com/wojciechperek93-alt/ugv/blob/27e7b23/firmware/control_logic.h#L162-L189)
  wymaga sprawdzenia również podczas przejść między stanami odbiornika.
- **Odbiór bez zasilania napędu.** Zarejestrować poziomy napięć, PWM
  wszystkich kanałów i komendy do obu osi przy utracie i powrocie RF,
  resetach TX/RX/MCU oraz zaniku zasilania RX w MANUAL i AUTO.
  Wymagać zatrzymania, braku wznowienia z ARM HIGH i świadomego
  DISARM → ARM po odzyskaniu łącza przy neutralnym drążku.
  Syntetyczny DISARM z failsafe nie może zastępować działania operatora.
  Do potwierdzenia całego toru obowiązuje **NO-GO do jazdy**.

## 3. Symulator podwórka

Według relacji Śliwki powstał symulator UGV na podwórku testowym Wojtka (space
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

1. Maksymalny ładunek, margines i profil prób po ważeniu z zachowaniem 50 J.
2. Materiał osłony i weryfikacja sztywności przed zmianą profili B5/B7/B8.
3. Patrol ze skrzynką EURO na pokładzie czy EURO tylko do wożenia
   w MANUAL? Wysokość skrzynki EURO do zmierzenia.
4. Puszka TP Electric 500×400×240 (układ v5) czy niższa?
5. Parametry ESP32 w panelu konfiguracji przez kanał config w STOP
   + NVS czy stałe firmware (decyzja 1 z 7 panelu)?
6. Ocena kompletnego zestawu RC do 200 zł z dostawą przed decyzją o zakupie.

— Śliwka, 2026-12-28. Korekta obliczeń i warunków prób przez Codex w #53.
