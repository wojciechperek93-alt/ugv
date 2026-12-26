# Gotowość sprzętowa i odbiór egzemplarza

**P0 — brak zgody na podanie energii do napędu.** Dokumentacja pozwala na inwentaryzację, oględziny i odwracalną przymiarkę bez baterii. Złącze pasujące mechanicznie nie potwierdza polaryzacji.

## BOM i dowody posiadania

Poniższe statusy dotyczą deklaracji w hardware/BOM.csv oraz hardware/PYTANIA_I_POMIARY_TBD.md. Brak fizycznej inspekcji. Do każdej pozycji dopisać zdjęcie tabliczki, rewizję, numer egzemplarza i wynik kontroli.

|Pozycje BOM|Stan|Warunek zamknięcia|
|---|---|---|
|2–4 dwa hoverboardy z czterema BLDC, rama stalowa i EURO 600×400, dwa 10S|Posiadane wg BOM, stan UNVERIFIED|Masa, wymiary, oględziny połączeń i osi, rewizje PCB, stan i historia pakietów. 350 W jest deklaracją BOM.|
|5–6 HOTRC CT-6A/F-06A, ESP32-S3 lub C3|Kandydaci, posiadanie niepotwierdzone|Sprawdzić model, poziom PWM, sposób zasilania odbiornika, USB CDC, piny startowe, złącza obu UART i masę.|
|7–13 grzybek, stycznik, precharge, zabezpieczenia, DC/DC, prąd|Planowane, dobór otwarty|Karty katalogowe, obciążalność DC, koordynacja zwarciowa i termiczna, reakcja na uszkodzenie.|
|14–19 SBC RK3588, RUT901, STL-27L, Tapo, IMU, GPS|Kandydaci. SBC opisany jako niekupiony|Wybrać po teście kompatybilności, sterowników, portów i zużycia energii. Wpis routera w założeniach nie potwierdza montażu.|
|20 radar mmWave|Posiadany według BOM, identyfikacja otwarta w H4|Ustalić model, protokół, pole widzenia, zgodność radiową i sterownik.|
|21 AMG8833|Opcja, posiadanie niepotwierdzone|Zweryfikować wartość dodaną nocą przed zakupem.|
|22–24 pakiet 12S2P, BMS i ładowarka|Wariant docelowy TBD|Chemia, liczba ogniw, pojemność, granice temperatur i prądów, dokumentacja producenta, dobór ładowarki po wyborze ogniw.|
|25–30 wiązki, złącza, mocowania i osłony|Planowane|Rysunek wykonawczy, przekroje, momenty, zabezpieczenie przed przetarciem i przemieszczeniem.|
|31–39 czuwanie, wake, izolacja, kontroler domowy|Opcjonalne dla pierwszego wydania|Prąd spoczynkowy, niezależne lokalne OFF, potwierdzenie stanu SBC. Uruchomienie SBC nigdy nie uzbraja napędu.|

## Kontrola źródeł i budżet energii

- [Teltonika RUT901 Powering Options](https://wiki.teltonika-networks.com/view/RUT901_Powering_Options) podaje 9–30 V DC. **P0.** Ani nominalne 36 V stanowiska, ani opisane 42/50,4 V nie mieszczą się w tym zakresie. Projektować osobną stabilizowaną gałąź, uwzględnić rozruch i udary. [Wyjście OC](https://wiki.teltonika-networks.com/view/RUT901_Input/Output) ma granice 30 V DC i 300 mA. Nie zasilać z niego SBC ani szyny trakcyjnej.
- [Pomiary producenta](https://wiki.teltonika-networks.com/view/RUT901_Power_Consumption) w scenariuszu czterech urządzeń LAN, CPU, LTE i Wi-Fi dają 3,11 W przy 12 V i 3,44 W przy 24 V. Przy stałym obciążeniu 3,11 W przez dobę wychodzi 74,64 Wh przed stratami. Nie jest to gwarantowane maksimum ani profil czuwania.
- [Tapo C530WS](https://www.tapo.com/en/product/smart-camera/tapo-c530ws/) opisuje zasilacz 9 V DC, IP66 i RTSP. Zweryfikować regionalną rewizję, prąd z tabliczki, PTZ, grzanie, oświetlacz i pobór nocny. Nie przenosić klasy IP na wtyki ani obudowę robota.
- [EFeru](https://github.com/EFeru/hoverboard-firmware-hack-FOC/tree/4f141cbc97b297e194fd58e56444bd0322f902ac) pozwala sprawdzić program. Granice elektryczne zależą od konkretnej płyty. Komplet kart ogniw, BMS, MOSFET, kondensatorów, przewodów, przetwornic, aparatury, SBC i sensorów pozostaje UNVERIFIED. Brak podstaw do wyboru bezpiecznika lub liczby godzin patrolu.

**Dwa osobne bilanse.** A obejmuje dwa niezależne pakiety 10S i dwie płyty. Nie łączyć używanych pakietów równolegle na podstawie samego napięcia nominalnego. B to wspólna szyna 12S2P. 50,4 V zakłada 4,2 V na ogniwo, co wymaga potwierdzenia chemii. Przed B zweryfikować każdy element łącznie z dzielnikiem napięcia, pomiarem ADC, progiem odłączenia, izolacją i rezerwą na regenerację. Odbiór A nie zatwierdza B.

Deklarowane 4 × 350 W = 1,4 kW to suma etykiet. Nie wyznacza prądu zwarcia, obciążenia faz, prądu szyny przy skręcie ani prądu BMS. Zmierzyć U i I obu źródeł ze znakiem w postoju, rozruchu, prostym przejeździe, łuku, obrocie i hamowaniu, w dzień i noc. Obliczyć Wh = całka U·I dt / 3600 dla czasu w sekundach, oddzielić energię odzyskaną. Dodać pomocnicze P/η tylko jeśli pomiar ich nie obejmuje. Czas = dostępne Wh po odjęciu rezerwy powrotnej / średnia W z trasy. Dla każdej gałęzi policzyć spadek I·R pełnej pętli i straty I²R. Granice z kart przy temperaturze wiązki i sposobie ułożenia. Sprawdzić zdolność wyłączania DC, charakterystykę czasową i przepuszczone I²t względem najsłabszego elementu.

### P0 — utrata momentu, hamowanie i regeneracja

Rozdzielić zatrzymanie sterowane, odcięcie możliwości wytworzenia momentu i zabezpieczenie przed stoczeniem. Stycznik może pozbawić układ hamowania elektrycznego. Na pełnym lub zimnym pakiecie BMS może odrzucić energię. Zweryfikować najgorszy przypadek przy odbiorniku energii niedostępnym, najpierw w modelu i na bezpiecznym stanowisku z obciążeniem zastępczym. Zapisać napięcie szczytowe szyny po obu stronach stycznika. Nie akceptować projektu bez marginesu i rozwiązania dla wybiegu. Sprawdzić pojedyncze sklejenie styku, przerwę obwodu NC, zanik cewki, wyłączenie jednej osi oraz zasilanie zwrotne z USB. Reset grzybka nie może przywracać ruchu.

### Mechanika i środowisko

|Pomiar|Decyzja techniczna|
|---|---|
|Masa na każdym kole z obciążeniem, rozstaw osi i śladów, wysokość środka ciężkości, pochylenia trasy|Wyznaczyć rzut środka ciężkości na wielokąt podparcia z uwzględnieniem hamowania i bocznego przyspieszenia. Utrzymać zapas do uniesienia koła na nierównościach.|
|Grubość i gatunek kątownika, spoiny, ugięcie przy przekątnej, moment osi BLDC, luz osi i śrub|Sprawdzić nośność gniazd osi i zabezpieczenie przeciwobrotowe. Zabezpieczyć przewód przy osi. Wprowadzić znaki kontrolne i przegląd po każdej próbie.|
|Obrys skrajny kosza, kół, anten, masztu i przewodów przy ugięciu|Wygenerować footprint, przeskanować martwe pola i zwis przy obrocie. Bateria nisko, unieruchomiona w trzech osiach, z izolacją zacisków. Zapewnić wyjęcie bez manipulacji nad odkrytą szyną.|
|Prąd i temperatura każdej strony, rzeczywiste RPM, promień na mokrej i suchej kostce|Skid-steering wymusza poślizg. Ograniczyć obroty w miejscu, preferować łuki. Wyznaczyć efektywny rozstaw dla nawierzchni i błąd dryfu.|
|Mapa temperatur, kondensacja po wychłodzeniu, test uszczelnień bez energii, poziom zakłóceń przy PWM|Oddzielić trasy faz i UART, kontrolować ścieżki prądu powrotnego, ekranowanie i masy USB. Uszczelnić przepusty, zapewnić odciążenie, odprowadzanie ciepła i dostęp do bezpieczników. Anteny oddalić od metalu i przetwornic.|

Ładować ręcznie zgodnie z chemią i limitami temperatur ogniw. Grzanie rozważyć po bilansie strat, z oddzielnym zabezpieczeniem termicznym i blokadą ładowania. Dok wymaga beznapięciowych dostępnych styków w spoczynku, kontroli polaryzacji, wilgoci, temperatury, potwierdzenia sprzęgnięcia i blokady napędu. Brak takich dowodów wyklucza ładowanie bez nadzoru.

## Checklista przed pierwszym zasileniem

Każde pole wymaga daty, wykonawcy, kryterium przed próbą i śladu pomiarowego. Wszystkie pozostają otwarte.

- [ ] Oznaczyć wariant, schemat, kompletny BOM, firmware obu płyt i wersję okablowania.
- [ ] Odłączyć i zabezpieczyć źródła, sprawdzić brak energii, mocowania, osłony, prześwit, ostre krawędzie i dostęp do odłącznika.
- [ ] Potwierdzić ciągłość, izolację, polaryzację, masy, zabezpieczenie odwrotnej polaryzacji, dobór przewodów, precharge i bezpieczników każdego źródła.
- [ ] Zatwierdzić plan pożarowy, bezpieczną strefę, podporę mechaniczną, obserwatora i przerwanie próby przy nieznanym stanie.
- [ ] Na odłączonej trakcji i ograniczonym zasilaniu pomocniczym potwierdzić DC/DC, poziomy logiczne, brak zasilania zwrotnego i stany po resecie.
- [ ] Na obciążeniu zastępczym potwierdzić tor awaryjny obu osi, diagnostykę uszkodzeń, zachowanie po powrocie energii, WDT i odbiornik RF.
- [ ] Przed jakąkolwiek próbą z napędem uzyskać oddzielną decyzję odbiorową i zatwierdzone limity. Stosować docs/TESTY_STANOWISKOWE_I_AKCEPTACYJNE.md i bramki z ROADMAP.md.
