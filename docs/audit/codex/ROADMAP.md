# Plan działań i bramki odbioru

Pakiety literowe i budżety są w [propozycjach](IMPROVEMENT_PROPOSALS.md). Testy Txx odpowiadają docs/TESTY_STANOWISKOWE_I_AKCEPTACYJNE.md. Każde przejście wymaga karty z wersją sprzętu i programu, limitem ustalonym przed pomiarem, wynikiem najgorszym, dowodem i decyzją odpowiedzialnej osoby. Zmiana pakietu, mapy, masy lub wersji sterowania otwiera ponownie zależne próby.

|Kolejność|Odpowiedzialność|Działanie|Kryterium wyjścia|
|---|---|---|---|
|0 teraz|Właściciel i elektryk|Inwentaryzacja, wariant A, ograniczenia posesji, źródła, A/B/G/P|Schemat wykonawczy, dane wszystkich krytycznych części, brak otwartych pytań o polaryzację, maksymalne napięcie i odłączenie|
|1 równolegle|Embedded i ROS|B/C/D/H, usunięcie rozbieżności 01–03, 08–09, 11, 14, 17–21|S1–S3 spełniają nowe wymagania, S4 i dotychczasowe testy przechodzą bez łagodzenia zabezpieczeń. Jedna wersja instalacyjna|
|2 przed trakcją|Elektryk i mechanik|A/G/Q, stanowisko bez momentu, checklista sprzętowa, HIL|Obie osie tracą zezwolenie niezależnie od procesorów, brak samostartu, potwierdzony stan po pojedynczej awarii|
|3 próby nadzorowane|Właściciel i osoba asekurująca|B/E/I, T01–T09 i T11–T12 dla A, osobny T10 dla B|Odbiór stanowiskowy tylko dla sprawdzonego wariantu, podpisana zgoda na wydzieloną próbę hamowania|
|4 manual|Operator i mechanik|T13–T14 i pozostałe wymagane testy karty, ograniczony teren, pomiar wybiegu|Spełnione warunki MANUAL poniżej|
|5 AUTO nadzorowane|ROS, operator, osoba od bezpieczeństwa|C–F/H/J, SROS2, geofence, pełny Nav2, osobny powrót M|Najpierw komplet SIL/HIL, następnie wydzielona trasa bez osób postronnych i zwierząt, RC i obserwator|
|6 noc i sezon|Operator i serwis|I/K/L, weryfikacja T21 i pozostałych kryteriów terenowych|Odbiór każdego wariantu widoczności i nawierzchni z osobna, obszary nieodebrane wyłączone|
|7 przyszłość|Właściciel i niezależny odbiorca|Odrębna ocena pracy bez RC, N/O po uzasadnieniu|Nowy projekt bezpieczeństwa, formalna kwalifikacja prawna oraz powtórzenie odbiorów|

## Reguły dopuszczenia

**Montaż.** Dopuszczona inwentaryzacja i sucha przymiarka po odłączeniu energii. Wiercenie, docelowe mocowanie i elektryka dopiero po zamrożeniu wymiarów, wytrzymałości, BOM, zabezpieczeń i schematu. Zasilanie logiki jako osobna próba po pozytywnych pomiarach pasywnych. Napęd pozostaje odłączony.

**Pierwsze próby z momentem.** Obie osie zabezpieczone przed przemieszczeniem, brak osób w zasięgu, odbiór podpór i awaryjnego odłączenia, limit energii i prędkości zatwierdzony przed próbą, ustalony sposób odzyskania. Zamknięte P0 dotyczące stanowiska. Próba fizyczna poza tym audytem.

**MANUAL.** Wymagane potwierdzone znaki i cztery sprzężenia, sprawny niezależny STOP, deadman, odrzucenie hold-last, brak auto-rearm przy wszystkich kolejnościach restartu, bezpieczna utrata osi, pełny i słaby pakiet, zatwierdzone limity termiczne. Wyznaczyć graniczną prędkość z pomiaru na wydzielonej próbie T14. Wymagać, aby najgorsza droga od wystąpienia zagrożenia do pełnego postoju wraz z marginesem nie przekraczała dostępnej strefy. Uwzględnić stoczenie. Zakaz przejazdu poza zasięgiem wzroku i na drodze publicznej.

**AUTO z RC.** Wszystkie wymagania manualne, wyznaczony operator z nadajnikiem, kompletna mapa, sprawdzone TF, strefy, detekcja utraty danych i położenia. Niezależna ochrona dla ruchu we wszystkich dopuszczonych kierunkach. Przy braku ochrony tyłu zablokować wszystkie źródła cofania, także recovery. Dla człowieka i zwierzęcia przetestować atrapy w najgorszej widoczności bez narażania ludzi i zwierząt. Zaliczyć 6/6 E2E oraz HIL, zatrzymanie po utracie zezwolenia, zmianie trybu i restarcie, kontrolowany powrót do bazy albo bezpieczny postój. Żadnego automatycznego wznowienia po interwencji.

**Bezobsługowo.** Obecna architektura nie spełnia wymagań. Wymagane niezależne wykrywanie awarii i ochrona osób, udowodnione zatrzymanie i utrzymanie postoju bez łączności, rezerwa energetyczna, procedura odzyskania, eskalacja alarmu i walidacja dostępu. Wyłączenie warunku RC nie stanowi rozwiązania. Automatyczny dok nie jest wymagany do wersji nadzorowanej z ładowaniem ręcznym.

## Decyzje właściciela

1. Potwierdzić egzemplarze, rewizje, budżet pierwszego etapu i osoby kompetentne do odbioru. Zachować decyzję [#22](https://github.com/wojciechperek93-alt/ugv/issues/22#issuecomment-7958179867) o aktywnym RC i ręcznym ładowaniu.
2. Przyjąć 10S jako osobne stanowisko. Odroczyć 12S2P do wyników energetycznych oraz zatwierdzenia chemii, masy i ochrony.
3. Wyznaczyć granice posesji, spadki, bramy, obecność dzieci i zwierząt, minimalne odległości, zakazane warunki pogodowe i odpowiedzialność za przerwanie misji.
4. Zdecydować o mechanizmie utrzymania postoju oraz fizycznym czuwaku. Ustalić kryteria czasu, prędkości i drogi na podstawie pomiarów.
5. Oddzielnie odebrać PR #23 i #24 po testach. Zatwierdzić wersję mostu, politykę po utracie WAN, zasady retencji i uprawnienia operatorów.
6. Zatwierdzić dopiero po odbiorze wariant pracy nocnej, przyszły brak RC, dok, flotę i ewentualny model komercyjny.

Przerwać próbę przy nieoczekiwanym ruchu, braku świeżego pomiaru krytycznego, błędnej orientacji, niewiarygodnym STOP, utracie granic, nagrzewaniu poza limitem lub wejściu osoby do strefy. Odizolować energię według zatwierdzonej procedury, zachować logi i ponownie otworzyć ryzyko.
