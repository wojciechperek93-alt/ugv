# UGV 4×4 — decyzja po przeglądzie inżynierskim

**31/100 punktów udokumentowanej gotowości do patrolu. NO-GO dla jazdy.** Podstawa [main c883cd5](https://github.com/wojciechperek93-alt/ugv/tree/c883cd5da4cb738ecd7d22c3db7a72dda243ddfb). Wynik ocenia dowody dostępne dla prywatnej posesji w Polsce z ludźmi i zwierzętami. Nie określa prawdopodobieństwa awarii ani procentu ukończonego kodu.

|Pytanie|Decyzja|
|---|---|
|Czy można montować?|**CONDITIONAL GO** dla inwentaryzacji i odwracalnej przymiarki bez energii. **NO-GO** dla docelowego montażu elektrycznego i zatwierdzenia konstrukcji.|
|Czy można rozpocząć próby fizyczne?|**GO** dla oględzin i pomiarów pasywnych po izolacji. **NO-GO** dla zasilenia trakcji, także na podporach.|
|Czy można jeździć manualnie?|**NO-GO**. Niepotwierdzony odbiornik po utracie RF, kierunki obu płyt, sprzętowe odłączenie i droga hamowania.|
|Czy można patrolować autonomicznie?|**NO-GO** także z nadzorem. Brak odbioru obszaru, toru ochrony i pełnego recovery. Bez prawidłowych impulsów RC firmware nie uzbroi jazdy.|
|Czy projekt nadaje się do dalszych prac?|**GO** dla izolowanych testów oprogramowania, identyfikacji części i projektowania stanowiska.|

## Co wymaga decyzji teraz

1. **Nie polegać na potwierdzeniu STOP w panelu.** Test wykazał potwierdzenie postoju podczas obrotu z prędkością 1 rad/s. Po kolejnym ruchu sygnał historyczny pozostawał prawdziwy. Przycisk SBC nie zatrzymuje niezależnie manualnego RC. Potrzebny odebrany sprzętowy tor obu osi i pomiar wybiegu.
2. **Ustalić rzeczywistą wersję EFeru przed zasileniem.** W porównanej wersji znak miksera różni się od komentarza UGV. Oba szablony makr USART zawiodły w próbie preprocesora. Nie odwracać w ciemno znaków.
3. **Ujednolicić ścieżkę poleceń.** Starszy most wskazany w README ma inny arbitraż. Teleop nie przechodzi przez ten sam monitor kolizji co Nav2. Polityki SROS2 nie wymieniają wymaganej zgody safety_gate.
4. **Zamknąć lukę między alarmem a zatrzymaniem.** Zdarzenie osoby lub zwierzęcia samo nie nakazuje zatrzymania misji. Małe polecenia są podbijane za ogranicznikiem. Potrzebna weryfikacja rzeczywistej strefy ochronnej.
5. **Ograniczyć czas recovery.** Run #12 zakończył się wynikiem 4/6. W dwóch scenariuszach robot stanął, ale misja pozostawała aktywna do interwencji testu. Analiza trace nie potwierdza komunikatu o ponownym ruchu po FAULT.

Wykonano 25/25 skryptów Python z kodem 0 po uzupełnieniu środowiska, test C++ z sanitizerami i dwie kompilacje ESP32. Własne próby S1–S3 ujawniły powyższe rozbieżności. Nie wykonano fizycznego ruchu ani lokalnego testu Nav2 w Jazzy. Wnioski o E2E pochodzą z pobranych logów i archiwów GitHub.

## Jawna macierz oceny

Każdy wiersz ma pięć równoważnych kryteriów. VERIFIED (V) = 1, PARTIALLY VERIFIED (P) = 0,5, FAILED (F), NOT IMPLEMENTED (N) i UNVERIFIED (U) = 0. Litera dotyczy dokładnie opisanego zakresu, np. hosta. Wynik /10 to 2 × suma punktów. Wkład procentowy to waga × wynik /10. Dobór kryteriów jest decyzją audytora. Nie było niezależnej prerejestracji szczegółowych kryteriów przed testami.

|Podsystem|Waga|Kryteria i statusy|/10|Wkład|
|---|---:|---|---:|---:|
|Bezpieczeństwo|20%|V automat arm na hoście, P timeouty, F potwierdzenie postoju, U grzybek obu osi, U hamowanie|3|6|
|Napęd i embedded|15%|V build C3/S3, V parser host, P sprzężenie UART, F zgodność szablonów EFeru, U kinematyka kół|5|7,5|
|Zasilanie|15%|P odczyt napięcia, U bilans, U BMS i regeneracja, U koordynacja zwarciowa, U DC/DC|1|1,5|
|ROS i autonomia|15%|V logika misji host, P patrol SIL, F recovery, U lokalizacja posesji, N reakcja misji na sam alarm osoby|3|4,5|
|Mechanika|10%|P opis parametryczny, U wytrzymałość, U stabilność, U mocowania, U odporność środowiskowa|1|1|
|Sieć i cyber|10%|V testy ról host, P szablony sieci, F kontrakt polityk, U VPN w pojeździe, U failover|3|3|
|Panel|5%|V widoki DEMO, V deadman DEMO, P integracja z ROS na atrapach, F aktualność potwierdzenia STOP, N trwały przebieg REAL|5|2,5|
|Walidacja|5%|V skrypty Python, V ASan/UBSan C++, V archiwa E2E, F pełna regresja Nav2, U HIL|6|3|
|Dokumentacja|5%|V obecność BOM i kart, P instrukcja, P schematy, U dokumentacja egzemplarza, U podpisane wyniki|4|2|
|**Łącznie**|**100%**|**28/45 kryteriów ze statusem innym niż U (62,2%)**||**31%**|

Ryzyko STOP występuje zarówno w funkcji ochronnej, jak i w informacji dla operatora. Ujęto oba skutki osobno. Żaden wynik punktowy nie znosi P0.

### Inwentarz według dojrzałości

- **VERIFIED** w podanym środowisku — logika arm i parser na hoście, budowanie firmware, logika misji, role API, scenariusze przeglądarkowe, generowanie SBOM i podstawowe symulacje.
- **PARTIALLY VERIFIED** — sterowanie UART i telemetria, odometria, bramki, panel REAL z atrapami, Nav2 na syntetycznych TF i mapie bez uruchomienia SLAM, alarmy i monitoring, sterowanie zasilaniem w DEMO. Fizyczny SLAM pozostaje U.
- **FAILED** — S1, S2, S3, pełne recovery i statyczna spójność zgody SROS2. Szczegóły w rejestrze 01–24.
- **NOT IMPLEMENTED** w badanej ścieżce — fizyczny transport POWER z CLI, komplet prądów kół, trwały licznik REAL, reakcja na sam alarm semantyczny. Docelowe automatyczne ładowanie i flota pozostają na poziomie koncepcji. Parametry dokowania nie tworzą kompletnego doku.
- **UNVERIFIED** — montaż, rzeczywiste źródła energii, odbiór mechaniki, E-STOP, warunki nocne i pogodowe, terenowa lokalizacja, realny powrót, aktywne porty i router. Nie dowiedziono braku posiadania sprzętu przez brak zdjęcia.

**Rekomendacja budżetowa.** Zachować posiadany napęd i ramę po kontroli. Zacząć od 10S na stanowisku, jednego ESP32, nadzoru RC i ręcznego ładowania. Odłożyć 12S2P, rozszerzenie sensorów, dok i flotę. Pierwsze środki przeznaczyć na ochronę obu osi, pomiary i przyrządy stanowiskowe.

## Granice przeglądu

Uzyskano klon, 75 commitów osiągalnych z pobranych referencji przed audytem, 14 gałęzi i 189 śledzonych plików. Odczyt i analiza składni całości nie są ręcznym przeglądem każdej linii. Szczegółowa ocena objęła wybrane ścieżki krytyczne. Nie potwierdzono każdego elementu panelu REAL, wszystkich prywatnych rozmów, recenzji inline, wszystkich rewizji zależności, wszystkich norm ani kart producentów. Drugi przebieg wykonał ten sam audytor, bez osobnego zespołu. Oceny są częściowe. Nie jest to certyfikat, opinia prawna ani protokół odbioru.

[Audyt techniczny](FULL_TECHNICAL_AUDIT.md) · [FMEA](FMEA.md) · [Testy](TEST_RESULTS.md) · [Sprzęt](HARDWARE_READINESS.md) · [Propozycje i koszty](IMPROVEMENT_PROPOSALS.md) · [Bramki i decyzje](ROADMAP.md)
