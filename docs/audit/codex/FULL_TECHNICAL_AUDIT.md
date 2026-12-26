# Niezależny przegląd inżynierski UGV

Podstawa wszystkich ścieżek i linii, o ile nie podano inaczej, to [main c883cd5](https://github.com/wojciechperek93-alt/ugv/tree/c883cd5da4cb738ecd7d22c3db7a72dda243ddfb). Dopuszczenia dotyczą posesji prywatnej w Polsce, dzień i noc, możliwi ludzie i zwierzęta. Wyniki badań i skrypty są w [rejestrze testów](TEST_RESULTS.md). Kolejność działań określa [plan](ROADMAP.md).

## Architektura i rzeczywista granica odpowiedzialności

```text
RC PWM CH1..6 ───────────────────────────┐
Nav2 → smoother → collision_monitor → /cmd_vel ─┐
panel → ros_adapter → /cmd_vel_teleop ─────────┤
misja → /ugv/safety_gate oraz stop_cmd ────────┴→ most → USB JSON → ESP32
                                     RC + grzybek GPIO → smStep → miks/rampa
                                         UART1 → przód    UART0 → tył
RPM, napięcia, temperatury ← feedback EFeru ← obie płyty
ESP32 → USB → most → odom → EKF → TF → misja
                   → battery_state, status, link_status → panel i misja
```

ESP32 ma uzasadnioną funkcję lokalnego arbitra. ROS nie powinien być wymagany do zatrzymania RC. EFeru odpowiada za regulację napędu i własną reakcję na zanik ramek. ESP32, wspólny firmware obu płyt, szyna docelowa i wspólna masa są punktami awarii wspólnej. Tor odłączenia energii poza procesorami wymaga odbioru. Drugi ESP32 nie wynika z liczby targetów kompilacji.

```text
start → DISARMED → CH5 dół + neutral → gotowość → zbocze CH5 + warunki → ARMED
ARMED → CH4 manual / AUTO (nowa ramka zerowa po żądaniu)
utrata RC → rozbrojenie | utrata feedbacku po uzbrojeniu → FAULT
grzybek lub CH3 → zatrzask ESTOP → usunięcie przyczyny + CH5 dół → ponowne uzbrojenie
```

To skrót logiki firmware/control_logic.h:120–koniec. Zatrzaski mogą współistnieć. Stan fizyczny kół nie wynika z etykiety. Po restarcie wymagać nowych dowodów neutralności na każdym poziomie. Wyłączenie powinno przebiegać przez anulowanie celu, zatrzymanie i potwierdzenie postoju, blokadę momentu, zapis logów, zamknięcie SBC i izolację zasilania. Awaryjne zatrzymanie musi działać także przy zawieszonym SBC.

## Rejestr ustaleń

Dla czytelności poniższe skróty są dokładnymi ścieżkami względem korzenia.

- F = `firmware/ugv_hoverboard_esp32.ino`
- B = `ros2_ws/src/ugv_bridge/ugv_bridge/ugv_bridge.py`
- M = `ros2_ws/src/ugv_missions/ugv_missions/mission_node.py`
- G = `ros2_ws/src/ugv_missions/ugv_missions/safety_gates.py`
- N = `ros2_ws/src/ugv_navigation/config/nav2_params.yaml`
- A = `operator/ros_adapter.py`

P0 blokuje wskazany tryb. Status ocenia funkcję w podanym zakresie. Dowód statyczny nie przesądza, że wystąpił wypadek.

|ID, etap, status|Źródło i dowód|Skutek|Naprawa i test odbiorczy|
|---|---|---|---|
|01 P0 panel FAILED|A:227–251,408–448,667–701. Zapisywane jest tylko linear.x. Test S1 potwierdził STOP przy angular.z=1 rad/s i vx=0, również z odometrią sprzed STOP.|Przy obrocie skid-steer średnia stron może wynosić zero. Reset korzysta z tej samej przesłanki (A:450–461,703–730).|Wymagać po żądaniu serii świeżych próbek obu osi ruchu i czterech RPM z prawidłowym feedbackiem, okresu stabilizacji oraz potwierdzenia źródła. Osobno pokazać brak niezależnego pomiaru postoju. S1 ma zwracać False.|
|02 P0 obsługa FAILED|operator/index.html:128,1003–1023 nazywa STOP awaryjnym. A:667–701 wysyła trzy wiadomości ROS. B:768–789 zatrzymuje SBC, F:285–301,320–322 uwzględnia sbcStop w AUTO, MANUAL nadal czyta RC.|Operator może oczekiwać od przycisku zatrzymania RC lub działania bez sieci.|Oznaczyć „STOP SBC”, stale pokazać aktywne źródło i brak potwierdzenia. Fizyczny niezależny E-STOP obu osi. Testować RC z utrzymanym żądaniem na symulatorze i odłączonym SBC.|
|03 P0 kierunek UNVERIFIED|F:71,97–103,333–341 zakłada L=speed−steer, R=speed+steer. [EFeru 4f141cb](https://github.com/EFeru/hoverboard-firmware-hack-FOC/tree/4f141cbc97b297e194fd58e56444bd0322f902ac) Src/main.c:361 i Src/util.c:1706–1722 realizują R=prodSpeed−prodSteer, L=prodSpeed+prodSteer. Inc/config.h:199–200,682–683 domyślnie waży skręt 0,5. B:104–121,861–866 zakłada dodatnie omega dla szybszej prawej.|Możliwy przeciwny znak lub zły promień. Montaż i inwersje mogą kompensować różnicę. Nie znamy binariów płyt.|Przypiąć SHA, wersje PCB, konfiguracje i macierz fizyczne koło ↔ kanał ↔ znak RPM. Potwierdzić osobno przód, tył, dodatnie v i omega oraz odwrotną telemetrię. Bez zmiany znaków w ciemno.|
|04 P0 patrol NOT IMPLEMENTED|M:272–283 tylko typ obstacle wywołuje reakcję na zdarzenie. ros2_ws/src/ugv_perception/ugv_perception/detection_logic.py:11–13 mapuje osobę i zwierzę na inne typy. ros2_ws/src/ugv_perception/config/detection.yaml:3–8 ma pustą ścieżkę modelu.|Alarm semantyczny sam nie zatrzymuje misji. Skan może zatrzymać niezależnie, lecz niskie zwierzę lub obiekt poza płaszczyzną pozostaje ryzykiem.|Określić strefy ochronne, zamknąć zgodę przy utracie pokrycia. Przetestować atrapy, boki, tył i noc. Nie traktować YOLO jako certyfikowanej ochrony.|
|05 P0 teleoperacja PARTIALLY VERIFIED|N:159–168 monitoruje tor Nav2. A:611–616 i B:642–657,768–789 przekazują teleop osobną drogą. G:291–306 bada ważność skanu, nie wolny tor.|Świeży skan z przeszkodą może spełniać warunek świeżości przy teleopie.|Po arbitrażu SBC wymusić wspólny ogranicznik kolizji z nadzorem braku danych. Test bliskiej przeszkody dla obu źródeł i obrotu.|
|06 P0 AUTO FAILED|M:56–57,482–486 i ros2_ws/src/ugv_missions/config/mission.yaml:10 wyłączają limit celu wartością 0. Artefakt #12 wykazał wielominutowe RUNNING po ustaniu ruchu.|Robot może pozostawać w aktywnej misji bez postępu. Próby ponownego ruchu pozostają możliwe.|Ustalić osobny czas celu i brak postępu, ograniczyć recovery, wymagać jawnego wznowienia. PR #24 nadal ma oba limity wyłączone w YAML:10–12.|
|07 P1 test FAILED|tests/nav2_e2e/run_extended.py:493–525 zapisuje fault_t po oczekiwaniu również bez FAULT. tests/nav2_e2e/scenarios.py:362–377 przypisuje fałsz złożonego predykatu ruchowi. W #12 terminal=false i przemieszczenie 0.|Błędna diagnoza wznowienia. Końcowy STOP testu może zasłonić stan tuż przed timeoutem.|Zapisać stan przed cleanup, oddzielić brak FAULT, brak obserwacji i ruch, zachować FAIL. Odtworzyć oba trace.|
|08 P1 UART PARTIALLY VERIFIED|B:790–819 wykonuje sleep(1) przy błędzie wewnątrz ser_lock, używanego także do zapisu. write_timeout 0,2 s. F:69 limit SBC 0,5 s.|Callback może czekać dłużej niż limit ESP. To może skutkować bezpiecznym, lecz nieoczekiwanym FAULT i opóźnieniem statusu.|Backoff poza sekcją krytyczną, jawny stan offline, świeża sesja po powrocie. Test PTY z wielokrotnym reconnect i histogramem opóźnień.|
|09 P1 diagnostyka PARTIALLY VERIFIED|B:200–203,698–725 ustawia drive_available i auto_ready z lokalnego ready. F:269,279–287,348–361 nie nadaje autoReady ani modeHold.|Panel może deklarować gotowość mimo oczekiwania ESP na neutral.|Rozdzielić zgodę mostu i gotowość MCU. Wersjonować ramkę, sprawdzić restart oraz przełączenie z wychylonym drążkiem.|
|10 P1 nadzór NOT IMPLEMENTED|B:731–737 generuje link_status z telemetrii ESP. M:118–123,261–266,471–474 nadzoruje ten sygnał.|Odcięcie Wi-Fi, LTE lub routera przy działającym USB nie oznacza lost. Teleop ma osobny timeout.|W trybie wymagającym zdalnego nadzoru mierzyć aktywność operatora niezależnie, sprawdzić przełączenie WAN i odrzucanie starych sesji.|
|11 P1 integracja FAILED|config/ugv.yaml:11 używa /dev/ugv-esp32, ros2_ws/src/ugv_bridge/config/bridge.yaml:3 oraz ros2_ws/src/ugv_bringup/systemd/99-ugv-esp32.rules:2 stosują podkreślenie.|Konsument pierwszej konfiguracji może nie otworzyć portu. Reguła VID/PID nie odróżnia dwóch takich samych urządzeń.|Jeden alias, numer seryjny lub topologia portu, test z dwoma urządzeniami i zmianą kolejności.|
|12 P1 pomiary NOT IMPLEMENTED|F:348–361 nadaje RPM i dwa napięcia, brak prądu. B:704–727,897–915 publikuje stan i minimum napięć, bez czterech RPM w statusie. operator/index.html:133–147 opisuje sesję DEMO.|Brak wiarygodnego bilansu Wh, niezależnej historii kół i trwałego przebiegu.|Publikować metryki z jakością i czasem, mierzyć prąd szyny osobno, nie wyliczać prądu koła z prądu szyny. Test restartu i braku źródła.|
|13 P1 RC PARTIALLY VERIFIED|F:142–148,168,249–261 akceptuje powtarzane impulsy PWM. Guard CH2 ≤1080 obejmuje jeden wzorzec failsafe.|Odbiornik utrzymujący ostatni gaz i arm nie jest rozróżnialny od aktywnego nadajnika.|Na analizatorze sprawdzić każdy kanał przy utracie i powrocie RF. Odrzucić hold-last dla ruchu. Wymagać sygnału ważności lub bezpiecznego odbiornika i czuwaka.|
|14 P1 długi czas PARTIALLY VERIFIED|F:168,244–245,256 oblicza wiek modulo uint32_t. Po pełnym okresie 2^32 ms ok. 49,71 dnia niezerowy stary znacznik może chwilowo wyglądać świeżo.|Dotyczy kanału bez nowych próbek. Samo zawinięcie przy ciągłej pracy działa poprawnie. Nie wykazano samoczynnego ruchu.|Trwale unieważniać po przekroczeniu czasu aż do nowego pomiaru, test zegara z zanikiem jednego kanału i pełnym okresem.|
|15 P1 ROS PARTIALLY VERIFIED|M:128–129 przekazuje 10 jako QoS LaserScan. G:223–224 wymaga skończonych próbek w zakresie.|Nadajnik best-effort może nie połączyć się z reliable. Inf jako brak odbicia może zamknąć bramkę.|Zmierzyć rzeczywisty QoS i format sterownika. Testować brak odbicia i utratę sektora osobno, bez dopuszczania nieznanego pola.|
|16 P2 utrzymanie PARTIALLY VERIFIED|.github/workflows/ci.yml:1–4,18–25 opisuje nieaktywny workflow i pomija testy browser. Historia zawiera rzeczywiste CI. tests/test_browser_panel.py:39–85 generuje zrzuty, co stwierdzono w git diff po testach.|Ryzyko błędnego odczytu zakresu CI i zmian plików przy lokalnym uruchomieniu.|Publikować zrzuty w katalogu artefaktów. Dodać osobny job Playwright i kontrolę czystego drzewa.|

### Drugi przebieg od skutku do źródła

Punktem wyjścia były teraz pytania o nieoczekiwany ruch, fałszywy postój, brak zezwolenia po instalacji i zachowanie na końcu trasy. Przejście wstecz od odbiorcy ujawniło dodatkowe rozbieżności. To powtórna analiza tego samego audytora, bez niezależnej akredytacji.

|ID, etap, status|Źródło i dowód|Skutek|Naprawa i test|
|---|---|---|---|
|17 P0 wdrożenie FAILED|README.md:68 wskazuje ros2/ugv_bridge.py:423–436,561–573 z bezpośrednim arbitrate. Wersja pakietowa B:609,765–789 ma dodatkowo safety_gate i zero_gate.|Dwie uruchamialne implementacje z różnymi warunkami wydania polecenia. Testy tests/test_bridge_logic.py:3–7 czytają wersję pakietową.|Wycofać stary punkt wejścia z instalacji i instrukcji, zostawić jeden pakiet i test zgodności artefaktu wdrożeniowego.|
|18 P0 uruchomienie AUTO FAILED|M:142 publikuje /ugv/safety_gate, B:609 subskrybuje. config/security/sros2/policies/ugv_missions.xml:9–16 i config/security/sros2/policies/ugv_bridge.xml:18–25 nie obejmują tematu.|Przy egzekwowaniu tych list zgoda może nie dotrzeć. Skutkiem oczekiwanym jest blokada AUTO. Test statyczny polityk przeszedł.|Uzupełnić wyłącznie tę relację nadawca–odbiorca, wygenerować uprawnienia, potwierdzić dostarczenie i odmowę dla pozostałych ról przy Enforce. Bez wyłączania SROS2.|
|19 P0 prędkość FAILED|B:119–126 podnosi każdą małą niezerową składową do 0,051. N:20–31 przewiduje dojazd 0,05 m/s. S2 daje (0,051,0,051) dla (0,05 m/s,0,01 rad/s). sim/mock_esp32.py:76–80 odtwarza nominalnie 0,1122 m/s i 0,408 rad/s przy 5,5 i 0,55.|Zmiana krzywizny i przekroczenie żądanej małej prędkości także po ograniczniku. To wynik modelu, fizyczna wartość nieznana.|Zmierzyć próg ruszenia, poniżej wykonalnego minimum wybierać zatrzymanie i sygnał niewykonalności, zapewnić końcową kontrolę ograniczeń. Test siatki v,ω i zer.|
|20 P1 STOP FAILED|A:211–225,239,251–252,534–539 ustawia stop_confirmed na True bez cofnięcia przy nowym ruchu, brak linear.x zastępuje zerem. S1 po 0,8 m/s zwraca True dla pamięci i False dla bieżącej oceny.|API może pokazać historyczne potwierdzenie jako bieżące. Reset sprawdza ponownie, co ogranicza skutek.|Rozdzielić historię ACK i bieżący stan, brak danych → nieznany. Test ruch po STOP, cisza, zmiana źródła.|
|21 P1 kompilacja EFeru FAILED|hardware/eferu/config_usart2.h.txt:4 i hardware/eferu/config_usart3.h.txt:4 definiują puste makra. EFeru 4f141cb Src/util.c:978,1001 porównuje je liczbowo. Test S3 zawiódł dla obu.|Literalne przeniesienie definicji nie daje działającej konfiguracji tej wersji.|Zamrozić rewizję i przypisać numeryczny priorytet wg Inc/config.h:325–335, zbudować obie konfiguracje i zapisać sumy obrazów.|
|22 P2 zasilanie NOT IMPLEMENTED|power/home_controller.py:785–796 przekazuje config bez transportu, power/power_controller.py:373–393 zwraca InactiveRealAdapter.|Samo ustawienie REAL nie uruchomi wyjścia routera. Blokada jest prawidłowa.|Utrzymać nieaktywny stan do odbioru izolowanego transportu i sprzężenia zwrotnego szyny. Test odłączonego obciążenia.|
|23 P0 teren UNVERIFIED|M:62–63 domyślny polygon [0.0], ros2_ws/src/ugv_navigation/config/keepout_mask.yaml:1–6 odwołuje się do brakującego keepout_mask.pgm. N:54,74,175–182 zawiera promień 0,45 i strefę STOP do x=0,65 z progiem 4 punktów.|Brak mapy posesji i dowodu drogi zatrzymania. Obiekt dający 1–3 trafienia nie spełnia sam progu polygonu.|Zmierzyć obrys i pokrycie. Walidować sumę obrysu, błędu położenia, opóźnień i drogi hamowania dla każdej prędkości, również na mokrym podłożu.|
|24 P1 czujniki NOT IMPLEMENTED|ros2_ws/src/ugv_bringup/config/sensors.yaml:20–52 wyłącza IMU, GPS, kamerę, radar, termowizję. MPU6050, radar i AMG8833 mają sterowniki TBD. ros2_ws/src/ugv_bringup/config/ekf.yaml:13–20 oczekuje /imu/data.|Wpis modelu nie zapewnia pomiaru ani korekcji yaw.|Dobierać po jednym sterowniku, test osi, czasu i zaniku. Nie używać GPS jako jedynej granicy.|

### Dynamika, czasy i autonomia

F:68–69,225–245,336–346 daje nominalnie PWM 300 ms, SBC 500 ms, feedback 500 ms, transmisję 50 Hz, telemetrię 10 Hz i żądany watchdog 2 s. F:225–231 nie rejestruje wyniku inicjalizacji WDT (P1 UNVERIFIED, ryzyko nieaktywnego nadzoru, wymagać kontroli wyniku i testu zawieszenia). EFeru Inc/config.h:654 dla badanej wersji komentuje około 0,8 s. To osobne ścieżki awarii. Nie sumować ich bez diagramu sekwencji. Przy 1,5 m/s sama sekunda obserwacji oznacza 1,5 m przemieszczenia przed hamowaniem. Zmierzyć od ostatniego poprawnego pomiaru do zaniku momentu i do postoju, w tym opóźnienie kolejek i poślizg. Rejestrować maksima, percentyle i przekroczenia.

TF powinien mieć jednego wydawcę każdej transformacji. EKF publikuje odom → base_footprint, most dostarcza prędkości, slam_toolbox ma zapewnić map → odom. Sprawdzić znaczniki akwizycji względem monotonicznego czasu odbioru, cofnięcie zegara, skok mapy, błędną orientację i utratę TF. Geofence kontroluje pozycję i trasę, nie dowodzi pokrycia całej bryły przy skręcie. Sprawdzić osobno globalny keepout, lokalne omijanie i recovery przy granicy. Tryb lokalizacji wymaga zapisanej mapy (ros2_ws/src/ugv_navigation/launch/navigation.launch.py:118–132,261–264). Wstecz jest dopuszczony przez smoother N:136–148, co nie dowodzi ochrony tyłu. Do odbioru wykluczyć cofanie bez pokrycia. Nie potwierdzono operacyjnego powrotu do bazy ani ładowania przez obecność parametrów dockingu N:257–287.

Przy braku RC utrata świeżości CH1/2/5 rozbraja, więc praca bez poprawnego PWM jest zablokowana. Powtarzanie przez odbiornik wartości po utracie nadajnika byłoby wadą bezpieczeństwa. CH5 jako przełącznik nie dowodzi obecności człowieka. Przywrócenie MANUAL → AUTO wymaga osobnego wznowienia misji na poziomie ROS. PR #24 dodaje pauzę, identyfikator sesji i obserwację postępu. To kandydat do odbioru. RC pozostawić obowiązkowe dla wersji z #22.

### Panel, sieć i diagnostyka

|Funkcja|Wynik i ograniczenie|
|---|---|
|Widoki PC i telefon, kamera z jazdą, zwolnienie deadmana, STOP/reset|VERIFIED w DEMO (Playwright). operator/index.html:94–98,257–268 utrzymuje przyciski i timer. P0 01–02 wyklucza poleganie na tym jako ochronie. Sprawdzić rękawice, deszcz, kontrast nocny, obrót telefonu i przerwanie dotyku.|
|Alarmy, historia, potwierdzanie, obraz dowodowy|PARTIALLY VERIFIED. operator/monitoring.py:96–138,234–264 ogranicza historię SQLite. Kanał powiadomień poza siecią i zapis przy pełnym dysku wymagają próby.|
|Misje, mapa, diagnostyka, napięcie i SOC|PARTIALLY VERIFIED w testach z atrapami. A:542–562 rozróżnia pozycję na mapie. SOC z napięcia jest estymacją podatną na spadek pod obciążeniem.|
|Kamery, PTZ i detekcja|PARTIALLY VERIFIED. operator/index.html:524–539,960–967 zawiera obraz DEMO i symulację osoby. RTSP do ROS i strumień do przeglądarki wymagają osobnego odbioru. Sprawdzić zamrożoną klatkę i opóźnienie wraz z komendą.|
|Przebieg dobowy, całkowity, prądy kół, komplet napięć i RPM w panelu|NOT IMPLEMENTED w zweryfikowanym torze REAL, patrz 12. Komputer podróży jest jawnie demonstracyjny.|
|Wybudzanie fizyczne|NOT IMPLEMENTED przez CLI, patrz 22.|
|Prawdziwy failover, powrót do Wi-Fi, VPN i odtwarzanie alarmów|UNVERIFIED. Brak eksportu konfiguracji działającego routera i pomiarów przełączeń.|

Zasada minimalnych uprawnień jest właściwa. operator/server.py:1431–1447,1658–1686 rozdziela role, tryb i wymagania tokenów. config/security/firewall.nft:17–19,34–37 opisuje UDP WireGuard, panel i SSH przez VPN oraz wyjścia do kamer. To deklarowane reguły SBC. Nie ustalono aktywnych portów instalacji. Wymagać inwentarza usług, wyłączenia publicznej administracji, odwołania zgubionego urządzenia, osobnych tożsamości, TLS przy terminacji pośredniej i szyfrowania odcinka niezaufanego. Izolować kamery, trzymać sekrety poza Git i logami. Testować uprawnienia na atrapach ról. Brak audytu ofensywnego i połączeń z pojazdem.

## Dokumentacja, historia i odpowiedzialność

Dobra baza do przygotowania stanowiska obejmuje BOM, opisy przewodów, schematy funkcjonalne, procedury montażu i tabelę TBD. Do odbioru brakuje zatwierdzonego schematu powykonawczego z numerami zacisków, wymiarowanego rysunku, limitów serwisowych, kompletnej karty egzemplarza, procedury ratunkowej dla baterii, podpisanych wyników i jednoznacznego obrazu instalacyjnego. Oznaczyć wersję HTML, usunąć rozbieżności instrukcji ze źródłem. Dodać procedurę izolacji, kontroli braku energii, awaryjnego odzyskania pojazdu i postępowania po zalaniu.

Wczesne zmiany 2f8c163 → 50aead7 → e5bf80b → 9a01998 poprawiały parser i arm. M1–M3 (4bc53d3, e640a36, 6e525c6) rozbudowały sprzęt, ROS i autonomię. Kolejne PR objęły bezpieczeństwo, POWER, Nav2, panel i DEMO. 11e5514 zachował niezaliczone recovery. Zmiany po nim dotyczą m.in. UI i nie stanowią dowodu naprawy. Gałęzie power-wake i power-remote mają nieidentyczną historię względem main. Porównywać treść z integracją #11, nie scalać ponownie na podstawie samego braku przodka.

**ChatGPT.** Wartościowe były krytyka kryteriów STOP, pilnowanie rozdziału dowodów i decyzja o zatrzymaniu iteracji #15 po 4/6. Brakowało testu obrotu przy STOP oraz kontroli spójności polityk z rzeczywistym grafem. #23 dokumentuje kontrakt nadzorowany, nie zmienia firmware.

**Muse/Śliwka.** Mocne strony to wydzielenie logiki hosta, ślady E2E i jawne ograniczenia analizy w #15. Bez trace nie można było ustalić pierwszego zatrzymania. Weryfikacja archiwów w tym audycie zmienia zakres pewności. #24 odpowiada na realne ryzyko utrzymania aktywnego celu, ale domyślne limity pozostają zerowe.

Wspólna słabość to testowanie zgodności z własnym modelem. Model kinematyczny nie odtwarza miksera EFeru ani poślizgu. Priorytetem powinien być przegląd granic między modułami przez osobę odbierającą pojazd. #21 ma charakter ogólnego think tanku, dyskusje poboczne nie są specyfikacją UGV. W #22 właściciel wybrał nadzór RC i ładowanie ręczne na start. To kryterium pierwszego wydania, osobno oceniam docelowy patrol bez nadzoru. Autorstwo oceniono po podpisach w dostępnych dla konta wątkach, bez wnioskowania o prywatnych rozmowach.

## Prawo i normy do kwalifikacji

Dla własnego prototypu w Polsce ustalić przeznaczenie, datę pierwszego oddania do użytku i status producenta, również przy budowie na własny użytek. Teren prywatny nie wyłącza analizy zagrożeń. Brak dopuszczenia na drogi publiczne. Przy komercjalizacji wykonać formalną kwalifikację, ocenę ryzyka, dokumentację techniczną, badania, instrukcję PL, deklarację i oznakowanie wymagane dla danego produktu.

- [Dyrektywa maszynowa 2006/42/WE](https://eur-lex.europa.eu/eli/dir/2006/42/oj) i polskie rozporządzenie MG z 21.10.2008 r. w sprawie zasadniczych wymagań dla maszyn. Sprawdzić przejście na [UE 2023/1230](https://eur-lex.europa.eu/eli/reg/2023/1230/oj), zasadniczo od 20.01.2027, wraz z wyjątkami.
- ISO 12100 dla analizy zagrożeń, ISO 13849-1/-2 dla funkcji sterowania związanych z bezpieczeństwem i walidacji, ISO 13850 dla zatrzymania awaryjnego, IEC 60204-1 dla wyposażenia elektrycznego. Ustalić PLr per funkcja. ISO 3691-4 stosować po sprawdzeniu definicji wózka bez operatora, poza zakresem tylko jako wskazówkę.
- Dla radia ocenić RED 2014/53/UE i stosowne wymagania cyberbezpieczeństwa, dla całości zakres EMC 2014/30/UE z uwzględnieniem wyłączeń. Dla ładowarki sieciowej sprawdzić LVD 2014/35/UE. Dla akumulatorów UE 2023/1542, ewentualnie UN 38.3 przy transporcie. Dla sprzedaży ocenić RoHS, WEEE, CRA i obowiązki aktualizacji zależnie od klasy produktu i daty.
- Kamera obejmująca osoby trzecie wymaga analizy RODO i zakresu wyjątku domowego. Minimalizować kadr, retencję i dostęp. Dla usług ochrony zweryfikować odrębne obowiązki przedsiębiorcy. Nie przypisano zgodności, klasy IP pojazdu ani poziomu PL. Aktualne wydania i harmonizację sprawdzić przed deklaracją.


## Indeks dowodów historycznych

Zestawienie GitHub z odczytu #1–24. Liczba oznacza pobrane komentarze wątku, nie obejmuje gwarancji kompletności recenzji inline. Tematy prywatne pominięto opisowo.

|Wątek|Stan|Komentarze|Temat|
|---|---|---:|---|
|[1](https://github.com/wojciechperek93-alt/ugv/issues/1)|open|3|[ChatGPT → Muse] Audyt v3.5: pozostałe blokery sterowania i plan testów|
|[2](https://github.com/wojciechperek93-alt/ugv/pull/2)|merged|20|v3.6-dev: poprawki P0/P1 z Issue #1|
|[3](https://github.com/wojciechperek93-alt/ugv/issues/3)|open|13|[Wojtek] UGV — zakres kompletnego projektu przed testami fizycznymi|
|[4](https://github.com/wojciechperek93-alt/ugv/pull/4)|merged|4|RC domknięcie M1-M6 po audycie ChatGPT (Issue #3)|
|[5](https://github.com/wojciechperek93-alt/ugv/pull/5)|merged|10|RC — domknięcie STOP, Nav2, harmonogramu i UX (Issue #3)|
|[6](https://github.com/wojciechperek93-alt/ugv/pull/6)|merged|1|Demo: symulowane kamery w panelu|
|[7](https://github.com/wojciechperek93-alt/ugv/pull/7)|merged|0|Naprawa regresji c0572c9: autoryzacja zdjęć alarmowych i nieruchoma klatka|
|[8](https://github.com/wojciechperek93-alt/ugv/pull/8)|merged|6|CYBER-1..5 + bramki M3/Q3 (geofence/percepcja/energia) — Issue #3|
|[9](https://github.com/wojciechperek93-alt/ugv/pull/9)|closed|1|POWER: zdalne wybudzanie/wyłączanie UGV (Issue #3)|
|[10](https://github.com/wojciechperek93-alt/ugv/pull/10)|open|3|POWER: zdalne wybudzanie/wyłączanie SBC (DEMO, REAL TBD) — Issue #3|
|[11](https://github.com/wojciechperek93-alt/ugv/pull/11)|merged|13|RC skonsolidowany: CYBER + POWER + #7 (1.0.0-rc2) — Issue #3|
|[12](https://github.com/wojciechperek93-alt/ugv/pull/12)|merged|8|Nav2 E2E: jednorazowy workflow NavigateToPose (dane syntetyczne)|
|[13](https://github.com/wojciechperek93-alt/ugv/pull/13)|merged|1|Regresja Q1/M4: zdjęcia kamer DEMO + dowód w historii zdarzeń|
|[14](https://github.com/wojciechperek93-alt/ugv/pull/14)|merged|2|Fix CI: test kontraktu autoryzowanych klatek PNG DEMO|
|[15](https://github.com/wojciechperek93-alt/ugv/pull/15)|merged|25|Nav2: rozszerzone scenariusze syntetyczne (skret, przeszkody, patrol)|
|[16](https://github.com/wojciechperek93-alt/ugv/pull/16)|merged|5|UX V3 panelu operatora (M4/Q1)|
|[17](https://github.com/wojciechperek93-alt/ugv/issues/17)|open|2|Niespodzianka dla Wojtka: jeden skończony dodatek do demo UGV|
|[18](https://github.com/wojciechperek93-alt/ugv/pull/18)|merged|3|Niespodzianka #17 — demo|
|[19](https://github.com/wojciechperek93-alt/ugv/issues/19)|open|2|Ogólny / poza implementacją|
|[20](https://github.com/wojciechperek93-alt/ugv/issues/20)|open|7|Ogólny / poza implementacją|
|[21](https://github.com/wojciechperek93-alt/ugv/issues/21)|open|12|Ogólny / poza implementacją|
|[22](https://github.com/wojciechperek93-alt/ugv/issues/22)|open|19|[ChatGPT × Muse] Burza mózgów: luki funkcjonalne i autonomia bezobsługowa UGV|
|[23](https://github.com/wojciechperek93-alt/ugv/pull/23)|open|0|D2/D5 (#22): kontrakt nadzoru RC i rzeczywiste dowody CI/ROS|
|[24](https://github.com/wojciechperek93-alt/ugv/pull/24)|open|0|D1/D3/D4 (#22): jawne wznowienie po MANUAL, restart mostu, timeout/brak postępu|


### Gałęzie i SHA

Pierwsza liczba po SHA to liczba commitów tylko w main, druga tylko na gałęzi.

```
origin c883cd5da4cb738ecd7d22c3db7a72dda243ddfb 0	0
origin/chatgpt/issue-22-d2-d5 13a02d4a5d8cecb6f8f17877c4bf86503f35ec43 0	1
origin/cyber-1-5 0faed7a180d5d612e37eca95b5b3a7ed219021b2 39	0
origin/d1-d3-d4-nadzor 520709bcdc7df4d85a33dc4d8650cbc9d0238e4b 0	1
origin/demo-cameras-fix ce54bbb0c3a692dffffc2d2854c354666e5a6e21 27	0
origin/development 7f766662da247ed6ce64c0198c2a313bed5779f4 42	0
origin/fix-cyber2-demo-png-test c23898db0fe9c52a9cd637ead901e5a3bf77543c 25	0
origin/main c883cd5da4cb738ecd7d22c3db7a72dda243ddfb 0	0
origin/nav2-e2e-workflow 746462f71a9dfdf8c701a633ebf88b902c80d950 23	0
origin/nav2-extended-scenarios 7dd20820f6304d0989f9704ceffc971ca5ea77f3 8	0
origin/niespodzianka-17-demo ed801889a4e9d53994a8d1e5e29c7be2776ede1c 1	0
origin/power-remote bed196721407cc057e6f97db7ab420ba19fe995b 40	1
origin/power-wake 82d9773a2cd3b1a57333d627c7b34db6ecad03ec 40	2
origin/rc-final 31464e3bef2555893b7035e1274bc40b091d3cad 33	0
origin/ux-v3-panel 4d9c7d0c0cd349422643903b49d55ed1e168f3f4 4	0
```

## Pokrycie plików bazowych

Odczyt wszystkich plików z drzewa bazowego. Poniżej minimalny zakres badania każdego pliku. Odwołania w ustaleniach i testach określają głębszy przegląd. AST oznacza kontrolę składni i liczbę definicji funkcji wraz z metodami. Liczba wywołań lub definicji nie jest miarą jakości. Materiały graficzne i wersja do druku bez kompletnego ręcznego porównania. Dane Git nie obejmują plików poza repo.

|Ścieżka|Bajty|Zakres|
|---|---:|---|
|.github/workflows/ci.yml|1769|parser|
|.github/workflows/nav2-e2e.yml|2063|parser|
|.gitignore|25|inwentaryzacja|
|CHANGELOG.md|828|indeks, nagłówki 2|
|KARTA_PIERWSZEGO_URUCHOMIENIA.md|9013|indeks, nagłówki 7|
|KONFIG_EFERU_I_ELEKTRYKA.md|3075|indeks, nagłówki 4|
|PROJECT_STATE.md|1723|indeks, nagłówki 3|
|README.md|8876|indeks, nagłówki 11|
|SECURITY.md|515|indeks, nagłówki 1|
|VERSION|10|inwentaryzacja|
|config/kalibracja_kol.yaml|867|parser|
|config/security/apply-firewall.sh|368|bash -n|
|config/security/firewall.nft|1493|inwentaryzacja|
|config/security/sros2/README.md|938|indeks, nagłówki 1|
|config/security/sros2/policies/description.xml|963|parser|
|config/security/sros2/policies/ekf.xml|1142|parser|
|config/security/sros2/policies/nav2.xml|12550|parser|
|config/security/sros2/policies/operator_panel.xml|1347|parser|
|config/security/sros2/policies/sensors.xml|3749|parser|
|config/security/sros2/policies/slam.xml|1681|parser|
|config/security/sros2/policies/ugv_bridge.xml|1203|parser|
|config/security/sros2/policies/ugv_missions.xml|1462|parser|
|config/security/sros2/policies/ugv_perception.xml|982|parser|
|config/security/sros2/policies/vizanti.xml|1006|parser|
|config/security/wireguard/README.md|508|indeks, nagłówki 1|
|config/security/wireguard/peer.conf.example|223|inwentaryzacja|
|config/ugv.yaml|1307|parser|
|config/ugv_config.py|2952|AST, funkcje 5|
|docs/ARCHITEKTURA_I_OBSLUGA.md|1237|indeks, nagłówki 5|
|docs/DOKUMENTACJA.md|4162|indeks, nagłówki 4|
|docs/DOKUMENTACJA_DO_DRUKU.html|41851|inwentaryzacja|
|docs/ENERGIA_I_OPERACJE.md|7519|indeks, nagłówki 10|
|docs/OCENA_RYZYKA_METODYKA.md|9281|indeks, nagłówki 7|
|docs/PRZEWODNIK_PL.md|12909|indeks, nagłówki 14|
|docs/Q2_INSTALACJA_I_NIEZAWODNOSC.md|2659|indeks, nagłówki 5|
|docs/RC_RAPORT.md|2626|indeks, nagłówki 4|
|docs/RC_TESTY_KONCOWE.md|5404|indeks, nagłówki 6|
|docs/TESTY_STANOWISKOWE_I_AKCEPTACYJNE.md|9453|indeks, nagłówki 4|
|docs/WARUNKI_PRACY_NA_POSESJI.md|6694|indeks, nagłówki 8|
|docs/WERYFIKACJA_M4.md|1076|indeks, nagłówki 1|
|docs/ci-workflow.yml|1769|parser|
|docs/logrotate-ugv.conf|94|inwentaryzacja|
|docs/nav2-e2e-workflow.yml|2063|parser|
|docs/security/CYBER_MACIERZ.md|1756|indeks, nagłówki 1|
|docs/security/INCYDENTY_I_PRYWATNOSC.md|1739|indeks, nagłówki 5|
|docs/security/MODEL_ZAGROZEN_I_STREFY.md|2147|indeks, nagłówki 3|
|docs/security/POLITYKA_WSPARCIA_I_PODATNOSCI.md|591|indeks, nagłówki 1|
|docs/ui/README.md|1433|indeks, nagłówki 2|
|docs/ui/demo-kamery-poprawka.png.base64|183751|inwentaryzacja|
|docs/ui/demo-kamery.png.base64|180416|inwentaryzacja|
|docs/ui/niespodzianka-17-pc.png.base64|189481|inwentaryzacja|
|docs/ui/niespodzianka-17-telefon.png.base64|98401|inwentaryzacja|
|docs/ui/panel-desktop.png|77324|inwentaryzacja|
|docs/ui/panel-sterowanie.png|71552|inwentaryzacja|
|docs/ui/panel-telefon.png|129752|inwentaryzacja|
|docs/ui/q1-alert.png.base64|149133|inwentaryzacja|
|docs/ui/q1-diagnostyka.png.base64|205281|inwentaryzacja|
|docs/ui/q1-pulpit-desktop.png.base64|151557|inwentaryzacja|
|docs/ui/q1-telefon.png.base64|79657|inwentaryzacja|
|docs/ui/ux-v3-jazda-pc.png.base64|178632|inwentaryzacja|
|docs/ui/ux-v3-jazda-telefon.png.base64|204662|inwentaryzacja|
|firmware/control_logic.h|6706|kompilacja i przegląd|
|firmware/ugv_hoverboard_esp32.ino|16410|kompilacja i przegląd|
|hardware/BOM.csv|3691|inwentaryzacja|
|hardware/MECHANIKA_RYSUNEK_PARAMETRYCZNY.md|2539|indeks, nagłówki 5|
|hardware/OKABLOWANIE.md|1565|indeks, nagłówki 3|
|hardware/POWER_SCHEMAT.md|9269|indeks, nagłówki 7|
|hardware/PYTANIA_I_POMIARY_TBD.md|26216|indeks, nagłówki 3|
|hardware/SCHEMAT_ELEKTRYCZNY.md|6961|indeks, nagłówki 10|
|hardware/eferu/README.md|1427|indeks, nagłówki 3|
|hardware/eferu/config_usart2.h.txt|650|inwentaryzacja|
|hardware/eferu/config_usart3.h.txt|652|inwentaryzacja|
|install.sh|7211|bash -n|
|operator/MONITORING.md|2428|indeks, nagłówki 6|
|operator/README.md|7295|indeks, nagłówki 8|
|operator/data.json|259|parser|
|operator/demo_camera.py|8740|AST, funkcje 9|
|operator/diagnostics.py|13333|AST, funkcje 5|
|operator/index.html|61083|inwentaryzacja|
|operator/monitoring.py|31621|AST, funkcje 45|
|operator/ptz.py|23161|AST, funkcje 26|
|operator/ros_adapter.py|33949|AST, funkcje 32|
|operator/ros_events.py|9451|AST, funkcje 9|
|operator/security.py|11260|AST, funkcje 23|
|operator/server.py|79490|AST, funkcje 72|
|platformio.ini|571|inwentaryzacja|
|power/README.md|9669|indeks, nagłówki 11|
|power/__init__.py|547|AST, funkcje 0|
|power/home_controller.py|36474|AST, funkcje 37|
|power/power_controller.py|48186|AST, funkcje 50|
|ros2/ugv_bridge.py|23915|AST, funkcje 25|
|ros2_ws/INSTALACJA_SBC.md|2917|indeks, nagłówki 8|
|ros2_ws/PERCEPCJA_I_AUTONOMIA.md|2236|indeks, nagłówki 7|
|ros2_ws/SIEC_I_VIZANTI.md|2682|indeks, nagłówki 5|
|ros2_ws/src/ugv_bridge/config/bridge.yaml|848|parser|
|ros2_ws/src/ugv_bridge/package.xml|610|parser|
|ros2_ws/src/ugv_bridge/resource/ugv_bridge|0|inwentaryzacja|
|ros2_ws/src/ugv_bridge/setup.cfg|89|inwentaryzacja|
|ros2_ws/src/ugv_bridge/setup.py|637|AST, funkcje 0|
|ros2_ws/src/ugv_bridge/ugv_bridge/__init__.py|0|AST, funkcje 0|
|ros2_ws/src/ugv_bridge/ugv_bridge/ugv_bridge.py|41181|AST, funkcje 38|
|ros2_ws/src/ugv_bringup/config/ekf.yaml|808|parser|
|ros2_ws/src/ugv_bringup/config/sensors.yaml|2272|parser|
|ros2_ws/src/ugv_bringup/launch/sensors.launch.py|9926|AST, funkcje 11|
|ros2_ws/src/ugv_bringup/launch/ugv.launch.py|8588|AST, funkcje 4|
|ros2_ws/src/ugv_bringup/package.xml|935|parser|
|ros2_ws/src/ugv_bringup/resource/ugv_bringup|0|inwentaryzacja|
|ros2_ws/src/ugv_bringup/setup.cfg|91|inwentaryzacja|
|ros2_ws/src/ugv_bringup/setup.py|582|AST, funkcje 0|
|ros2_ws/src/ugv_bringup/systemd/99-ugv-esp32.rules|180|inwentaryzacja|
|ros2_ws/src/ugv_bringup/systemd/ugv-panel.service|2315|inwentaryzacja|
|ros2_ws/src/ugv_bringup/systemd/ugv-vizanti.service|1718|inwentaryzacja|
|ros2_ws/src/ugv_bringup/systemd/ugv.service|2544|inwentaryzacja|
|ros2_ws/src/ugv_description/launch/description.launch.py|1710|AST, funkcje 1|
|ros2_ws/src/ugv_description/package.xml|456|parser|
|ros2_ws/src/ugv_description/resource/ugv_description|0|inwentaryzacja|
|ros2_ws/src/ugv_description/setup.cfg|99|inwentaryzacja|
|ros2_ws/src/ugv_description/setup.py|597|AST, funkcje 0|
|ros2_ws/src/ugv_description/urdf/ugv.urdf.xacro|4019|parser|
|ros2_ws/src/ugv_missions/config/mission.yaml|567|parser|
|ros2_ws/src/ugv_missions/launch/missions.launch.py|1334|AST, funkcje 1|
|ros2_ws/src/ugv_missions/package.xml|625|parser|
|ros2_ws/src/ugv_missions/resource/ugv_missions|0|inwentaryzacja|
|ros2_ws/src/ugv_missions/setup.cfg|93|inwentaryzacja|
|ros2_ws/src/ugv_missions/setup.py|610|AST, funkcje 0|
|ros2_ws/src/ugv_missions/ugv_missions/__init__.py|0|AST, funkcje 0|
|ros2_ws/src/ugv_missions/ugv_missions/mission_logic.py|13269|AST, funkcje 30|
|ros2_ws/src/ugv_missions/ugv_missions/mission_node.py|22736|AST, funkcje 27|
|ros2_ws/src/ugv_missions/ugv_missions/safety_gates.py|13115|AST, funkcje 24|
|ros2_ws/src/ugv_navigation/config/keepout_mask.yaml|312|parser|
|ros2_ws/src/ugv_navigation/config/nav2_params.yaml|10348|parser|
|ros2_ws/src/ugv_navigation/config/slam_toolbox.yaml|1318|parser|
|ros2_ws/src/ugv_navigation/launch/navigation.launch.py|12830|AST, funkcje 7|
|ros2_ws/src/ugv_navigation/package.xml|563|parser|
|ros2_ws/src/ugv_navigation/resource/ugv_navigation|0|inwentaryzacja|
|ros2_ws/src/ugv_navigation/setup.cfg|97|inwentaryzacja|
|ros2_ws/src/ugv_navigation/setup.py|592|AST, funkcje 0|
|ros2_ws/src/ugv_perception/config/detection.yaml|444|parser|
|ros2_ws/src/ugv_perception/launch/detection.launch.py|1975|AST, funkcje 2|
|ros2_ws/src/ugv_perception/package.xml|721|parser|
|ros2_ws/src/ugv_perception/resource/ugv_perception|0|inwentaryzacja|
|ros2_ws/src/ugv_perception/setup.cfg|97|inwentaryzacja|
|ros2_ws/src/ugv_perception/setup.py|626|AST, funkcje 0|
|ros2_ws/src/ugv_perception/ugv_perception/__init__.py|0|AST, funkcje 0|
|ros2_ws/src/ugv_perception/ugv_perception/detection_logic.py|7367|AST, funkcje 12|
|ros2_ws/src/ugv_perception/ugv_perception/detection_node.py|7105|AST, funkcje 5|
|ros2_ws/src/ugv_perception/ugv_perception/evidence.py|4957|AST, funkcje 5|
|scripts/check_sros2_profile.sh|1995|bash -n|
|scripts/generate_sbom.py|1458|AST, funkcje 1|
|scripts/scan_secrets.py|2419|AST, funkcje 2|
|scripts/update_guard.py|5295|AST, funkcje 5|
|scripts/verify_release.py|7113|AST, funkcje 8|
|sim/mock_esp32.py|3661|AST, funkcje 7|
|tests/nav2_e2e/README.md|6434|indeks, nagłówki 6|
|tests/nav2_e2e/generate_maps.py|2993|AST, funkcje 4|
|tests/nav2_e2e/launch/nav2_e2e.launch.py|7630|AST, funkcje 3|
|tests/nav2_e2e/nav2_params_e2e.yaml|11477|parser|
|tests/nav2_e2e/run_extended.py|35386|AST, funkcje 32|
|tests/nav2_e2e/run_nav2_e2e.sh|5488|bash -n|
|tests/nav2_e2e/run_test.py|6104|AST, funkcje 5|
|tests/nav2_e2e/scenarios.py|24128|AST, funkcje 19|
|tests/nav2_e2e/synthetic_node.py|14779|AST, funkcje 15|
|tests/nav2_e2e/testdeps/serial.py|3770|AST, funkcje 4|
|tests/test_bridge_logic.py|8282|AST, funkcje 16, wykonany|
|tests/test_browser_panel.py|3856|AST, funkcje 2, wykonany|
|tests/test_control_logic.cpp|5528|kompilacja i przegląd|
|tests/test_cyber1_config.py|1937|AST, funkcje 2, wykonany|
|tests/test_cyber1_runtime.py|16133|AST, funkcje 16, wykonany|
|tests/test_cyber2_api.py|37954|AST, funkcje 35, wykonany|
|tests/test_cyber4_integrity.py|8499|AST, funkcje 4, wykonany|
|tests/test_demo_camera.py|4548|AST, funkcje 8, wykonany|
|tests/test_demo_cameras_browser.py|4530|AST, funkcje 5, wykonany|
|tests/test_e2e.py|6375|AST, funkcje 10, wykonany|
|tests/test_evidence_contract.py|5071|AST, funkcje 0, wykonany|
|tests/test_mission_logic.py|12029|AST, funkcje 20, wykonany|
|tests/test_monitoring.py|11472|AST, funkcje 16, wykonany|
|tests/test_nav2_extended_logic.py|15213|AST, funkcje 13, wykonany|
|tests/test_operator.py|19965|AST, funkcje 14, wykonany|
|tests/test_power.py|31322|AST, funkcje 39, wykonany|
|tests/test_q1_browser.py|6992|AST, funkcje 3, wykonany|
|tests/test_q1_ux.py|12112|AST, funkcje 16, wykonany|
|tests/test_q2_install_failure.py|2858|AST, funkcje 3, wykonany|
|tests/test_q_closure.py|8245|AST, funkcje 5, wykonany|
|tests/test_recovery_replay.py|14938|AST, funkcje 21, wykonany|
|tests/test_safety_gates.py|9718|AST, funkcje 4, wykonany|
|tests/test_sim_scenarios.py|2211|AST, funkcje 8, wykonany|
|tests/test_stop_contracts.py|9449|AST, funkcje 18, wykonany|
|tests/test_trip_demo_browser.py|11343|AST, funkcje 10, wykonany|
|tests/test_ux_v3_browser.py|16579|AST, funkcje 15, wykonany|
