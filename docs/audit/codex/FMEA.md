# FMEA — pojazd na prywatnej posesji

Analiza wstępna przed odbiorem. Brak danych ekspozycji i częstości fizycznych awarii. S oznacza ciężkość najgorszego wiarygodnego skutku (1 drobna niedogodność, 4 przerwana misja, 7 uszkodzenie lub uraz, 9 ciężki uraz, 10 skutek potencjalnie śmiertelny). O jest hipotezą porządkową dla planowania testów (1 wyjątkowe, 3 możliwe, 5 powtarzalne warunki użytkowania, 7 częste w danym scenariuszu, 10 deterministyczne przy wskazanym bodźcu). D oznacza trudność wykrycia przed skutkiem (1 niezależny dowód, 3 jawna diagnostyka, 5 częściowa, 7 pośrednia, 10 brak). Wartości pośrednie to interpolacja ekspercka. O nie jest prawdopodobieństwem statystycznym. RPN = S×O×D służy wyłącznie do porządkowania prób w tej analizie. Nie zastępuje oceny ryzyka wg ISO 12100 ani klasyfikacji P0.

Pewność kodu i danych S1–S3 oraz #12 jest wyższa niż prognoz sprzętowych. Wszystkie oceny O sprzętu mają niską pewność. W kolumnie końcowej podano warunek ograniczenia ryzyka. Do jego odbioru ryzyko resztkowe jest otwarte, bez obniżenia punktacji. Nawet po odbiorze pozostają wybieg, poślizg, możliwe błędy wspólne i ograniczenia widoczności. Ocenić je ponownie z rzeczywistymi częstościami, czasami i wynikami prób.

|ID|Awaria → skutek|Obecna reakcja lub luka|S/O/D|RPN|Warunek ograniczenia i test|
|---|---|---|---|---:|---|
|R1 P0|Zanik PWM → utrata sterowania|RC 300 ms, rozbrojenie|9/3/5|135|Potwierdzić czas do postoju i brak rearm po powrocie|
|R2 P0|Utrata RF z hold-last → dalsza jazda|Świeże impulsy mogą wyglądać poprawnie|9/3/9|243|Odrzucić taki odbiornik, sprawdzić RF dla każdego kanału|
|R3 P0|CH4 MANUAL i powrót → stary cel|Neutral firmware, luka w sesji ROS|9/5/8|360|Jawne wznowienie z nowym celem, odbiór #24|
|R4 P0|CH5 wysoko przy restarcie → uzbrojenie|Zbocze i neutral w smStep|9/3/3|81|Sekwencje brownout i drgania przełącznika bez momentu|
|R5 P0|ESP zawieszony → ostatnia komenda|WDT i timeout płyt niezmierzone|9/3/7|189|Test zatrzymania strumienia na obu płytach i niezależnej blokady|
|R6 P0|SBC zawieszony → brak świeżego AUTO|Limit SBC 500 ms|9/3/5|135|Wstrzymać proces w SIL, zmierzyć zwłokę i zablokować kontynuację|
|R7 P0|Szybki restart mostu → utrata zatrzasków|Stan procesu ulotny|9/3/8|216|Identyfikator sesji i STOP po zmianie, próba przed timeoutem|
|R8 P0|Utrata jednej płyty → skręt|Feedback 500 ms, FAULT po utracie|9/4/5|180|Odłączyć symulowany kanał, zmierzyć asymetrię obu stron|
|R9 P0|Jedno koło zablokowane → skręt, grzanie|Ramki płyty mogą nadal przychodzić|9/3/9|243|Porównać RPM, prąd, IMU i żądanie, sprawdzić zacięcie w modelu|
|R10 P0|Zły znak lub kanał → odwrócenie kierunku|Rozbieżność miksera 03|9/5/8|360|Zatwierdzić tabelę czterech kół i znak yaw|
|R11 P0|Mała komenda → skok prędkości|S2, kompensacja martwej strefy|8/10/7|560|Test siatki po wszystkich ogranicznikach|
|R12 P0|E-STOP nie rozłącza obu osi → ruch|GPIO i projekt NC, brak odbioru|10/3/9|270|T09 lub T10, pojedyncze uszkodzenia i kontrola styków|
|R13 P0|Odcięcie → utrata hamowania na spadku|Brak dowodu hamulca postojowego|10/4/8|320|T14, hamulec lub wykluczenie spadku z zapasem|
|R14 P0|Pełna bateria + regeneracja → przepięcie|Nieznane limity BMS|10/4/9|360|Model odrzutu energii, pomiar szyny i ograniczenie zwrotu|
|R15 P0|Zwarcie, odwrotna polaryzacja → pożar|Bezpieczniki TBD|10/3/8|240|Odbiór selektywności i odporności DC bez zwarcia pakietu|
|R16 P0|Spadek SOC jednej osi → utrata napędu|Minimum napięć, brak pomiaru Ah|9/5/7|315|Próg rezerwy obu baterii, symulacja zapadu|
|R17 P0|Zanik i powrót zasilania → niespójny stan|Lokalny reset, brak odbioru całości|9/4/8|288|Macierz kolejności startu bez automatycznego ruchu|
|R18 P0|Brak skanu → ślepa jazda|Freshness, collision monitor|9/4/4|144|Zanik, opóźnienie i utrata sektora, pomiar drogi|
|R19 P0|Fałszywy lecz świeży LiDAR → kolizja|Walidacja zakresu nie wykrywa wszystkich odbić|9/5/9|405|Test szkła, deszczu, ciemnych obiektów i obszarów niewidocznych|
|R20 P0|Błędny yaw IMU lub TF → wyjazd poza trasę|EKF, kontrola wieku TF|9/4/8|288|Symulować dryf, zamianę osi, skok mapy, zatrzymać przy niespójności|
|R21 P1|Błędny GPS → myląca pozycja|Poza lokalnym EKF|5/5/6|150|Oznaczyć brak fix i rozbieżność z mapą|
|R22 P0|Człowiek lub zwierzę → potrącenie|04, pojedyncza płaszczyzna skanu|10/5/9|450|Atrapy różnych wysokości, boki i tył, ograniczyć obszar pracy|
|R23 P0|Teleop omija monitor → kolizja|05, tylko ważność skanu|9/5/8|360|Wspólna bramka końcowa dla poleceń SBC|
|R24 P0|Pozorny postój → zbliżenie operatora|01 i 20, S1|9/10/9|810|Potwierdzić obrót, ruch po STOP i brak danych|
|R25 P0|Przewrócenie → uraz lub uszkodzenie baterii|Brak pomiaru środka ciężkości|9/3/9|243|Próba statyczna stabilności, granice nachylenia i mocowania|
|R26 P1|Utrata Wi-Fi → stary obraz|Teleop ma timeout, brak dowodu failover|8/5/7|280|Test zaniku Wi-Fi, status wieku obrazu i brak odtworzenia komend|
|R27 P1|Utrata LTE i Wi-Fi → brak alarmu|USB nadal może być świeże|8/4/8|256|Bufor alarmów, polityka przerwania i potwierdzony odbiór po powrocie|
|R28 P0|Awaria routera → utrata nadzoru zdalnego|RC lokalne, brak pomiaru nadzoru WAN|9/3/8|216|Test bez routera, w wersji nadzorowanej wymagać operatora z RC|
|R29 P0|Nieuprawnione polecenie → ruch|Role i VPN w projekcie, egzekwowanie TBD|10/3/9|270|Odbiór uprawnień, unieważnienie sesji i izolacja robotów|
|R30 P1|Brak uprawnienia safety_gate → brak AUTO|18, oczekiwane zamknięcie|4/7/4|112|Test pełnego grafu SROS2 Enforce|
|R31 P0|Recovery bez końca → ruch po zwłoce|#12 brak terminalnego FAULT|8/5/7|280|Limit postępu i celu, anulowanie bez wznowienia|
|R32 P1|Zapełnienie dysku → utrata dowodów|Retencja zdarzeń, obrazy wymagają pomiaru|6/5/7|210|Quota, alarm i test pełnego wolumenu|
|R33 P0|Woda, EMC, przegrzanie → reset lub zwarcie|Brak prób egzemplarza|9/4/8|288|T21, pomiar temperatur i odporności przy obciążeniu|
|R34 P0|Zimne ładowanie → uszkodzenie ogniw|Chemia TBD, brak dowodu blokady|10/3/9|270|Blokada wg kart ogniw, próba błędnego czujnika|
|R35 P1|Zawinięcie czasu → stara próbka|14, modulo 32 bit|8/2/9|144|Syntetyczny zegar i unieważnienie danych|
|R36 P0|Awaria wspólna SBC, RC i przetwornicy → brak kontroli|Brak odbioru niezależności|10/3/9|270|Na atrapie wyłączyć całe zasilanie logiki, wymagać bezpiecznego stanu|
