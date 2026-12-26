# Usprawnienia i projekt alternatywny

Kwoty brutto PLN są roboczymi rezerwami budżetu na części i materiały, bez wynagrodzeń, dostawy i certyfikacji. Godziny to nakład inżynierski, bez czasu oczekiwania. Nie są ofertami. Podstawą dla toru awaryjnego są widełki hardware/BOM.csv:7–13, rozszerzone o zapas integracyjny. Pozostałe wartości są szacunkami planistycznymi o dużej niepewności. Założono posiadanie podstawowych narzędzi, dostęp do pomiarów i ponowne wykorzystanie sprawnych części. Przed zakupem zebrać oferty i potwierdzić modele. Pozycje współdzielą elementy, nie sumować ich wprost. Ryzyko oznacza ryzyko wdrożenia.

|Pakiet i ustalenia|PLN|Godziny|Ryzyko|Korzyść, wpływ na architekturę i kryterium wyboru|
|---|---:|---:|---|---|
|A P0 tor awaryjny, precharge, zabezpieczenia i odbiór DC|350–1800|24–64|wysokie|Niezależna blokada obu osi z kontrolą skutku. Zmiana wiązki i aparatury. Dobór po pomiarach. Budżet nie obejmuje certyfikowanego systemu ochronnego.|
|B P0 identyfikacja i kalibracja obu EFeru, 03/21|0–250|12–32|średnie|Jeden profil na rewizję i stronę, wersjonowane obrazy, próbnik UART. Eliminuje zgadywanie kierunków.|
|C P0 prawdziwość STOP, 01/02/09/20|0–150|16–36|średnie|Bieżąca ocena ruchu, identyfikator żądania i sesji, potwierdzenia ESP. Zmiana telemetrii, mostu i panelu. Brak danych blokuje reset.|
|D P0 jeden tor SBC, 05/17/18/19|0–100|24–56|wysokie|Jeden artefakt mostu, arbitraż przed końcowym ogranicznikiem, spójność uprawnień, zero przy niewykonalnym żądaniu. Zachować lokalny RC i niezależny E-STOP.|
|E P0 sesje i skończone recovery, 06/07/10/13|0–250|24–60|wysokie|Odebrać #24, ustalić progi, kontrolę RC i powrotu sieci, rozdzielić wyniki testu. Wpływ na misje i most.|
|F P0 geometria, martwe pola i strefy, 04/15/23/24|150–1200|32–90|wysokie|Najpierw pomiary i atrapy. Czujniki uzupełniające tylko dla wykazanych luk, np. listwa kontaktowa dla niskich przeszkód. Koszt nie obejmuje skanera bezpieczeństwa. Przy nieakceptowalnym ryzyku utrzymać separację terenu.|
|G P0 mechanika|120–750|12–40|średnie|Niski kosz, reakcja momentu osi, osłony, odciążenia i uchwyty serwisowe. Zmiana rozkładu masy wymaga powtórzenia testów hamowania.|
|H P1 odporność eksploatacyjna, 08/11/14/16|0–200|16–40|niskie|Backoff poza blokadą, unieważnienie po timeout, jeden manifest portów i job browser. Szybsze wykrycie regresji bez kolejnego MCU.|
|I P1 pomiar energii i diagnostyka, 12|80–350|16–40|średnie|Dwa tory pomiaru dla A, jeden dla B. Wh/km z rozdziałem łuków i postojów, RPM per koło, trwały licznik z kontrolą zużycia nośnika. Prądy poszczególnych silników wymagają osobnego źródła.|
|J P1 łączność i tożsamość|0–850|12–32|średnie|Użyć istniejącego routera, jeśli potwierdzony. Wi-Fi jako WAN preferowane, LTE zapasowe, WireGuard, próby zaniku i powrotu. Przy wystarczającym pokryciu lokalnym odłożyć SIM.|
|K P1 klimat i noc|150–950|20–56|średnie|Rejestr wilgotności, temperatur i widoczności, uszczelnienie złączy, opcjonalne grzanie po pomiarze. Zmiana bilansu. Sezonowe ograniczenia do czasu odbioru.|
|L P2 predykcja serwisu|0–250|16–36|niskie|Porównywać trend Wh/km, asymetrię RPM, temperaturę i liczbę restartów na tej samej trasie. Alarm po potwierdzonym trendzie, bez automatycznych zmian limitów.|
|M P2 powrót do bazy|0–400|24–64|średnie|Rezerwa energii liczona z najdroższej drogi powrotnej i objazdu. Osobna misja ograniczona czasem. Przy złej lokalizacji bezpieczny postój zamiast powrotu na ślepo.|
|N P3 dok i POWER, 22|600–3000|60–160|wysokie|Najpierw parking pasywny, potem potwierdzanie styku i ładowanie. Sprzętowa blokada napędu i nadzór ogniw. Dopiero gdy ręczne ładowanie ogranicza liczbę misji.|
|O P3 flota i usługa|300–2500|60–180|wysokie|Brama na robota, izolowane domeny i klucze, centralny dziennik i jedna czasowa dzierżawa sterowania. Zmiana pojazdu wymaga neutral i potwierdzenia ID. Koszt pilota bez zakupu kolejnych robotów.|
|P P2 dokumentacja i odbiór|0–300|20–50|niskie|Karta egzemplarza, instrukcja awaryjna, aktualizacja druku i spójność wersji, macierz wymaganie–test–wynik. Badania zewnętrzne wycenia laboratorium.|
|Q P0 warunkowy hamulec postojowy|300–2000|24–72|wysokie|Jeśli wybieg lub stoczenie przekracza strefę, wykluczyć nachylenie albo zaprojektować mechaniczny hamulec utrzymujący. Ponowny odbiór osi i drogi zatrzymania.|

## Gdybym zaczynał od początku

1. Zachowałbym ramę, cztery silniki, obie sprawdzone płyty i sprawne 10S na stanowisko. Zanim zamówię 12S2P, zmierzyłbym koszt jednej misji w Wh i masę dopuszczalną. Najtańsza redukcja zużycia to łuki zamiast obrotów w miejscu, ograniczenie przyspieszeń i postój pomiędzy patrolami.
2. Jeden ESP32 z wystarczającą liczbą portów, lokalny RC i niezależny tor awaryjny. Jeżeli dostępny C3 przejdzie próby pinów, nie wymieniać go tylko dla zapasu. Przy zakupie preferować S3. Dwa sterowniki zachować, bo odpowiadają dostępnym osiom.
3. Na istniejącym PC uruchomić najpierw SIL i zapis danych. SBC wybrać po profilu CPU, temperatury, zużycia i zgodności sterowników. RK3588 i alternatywę RPi 5 porównać na identycznym zapisie kamery i LiDAR. Nie kupować obu do porównania. Sieć pokładowa przewodowa tam, gdzie to możliwe.
4. Najpierw odometria, IMU, jeden sprawdzony LiDAR, niezależna ochrona i jedna kamera. GPS, termowizję i radar dodawać tylko po wykazaniu konkretnej luki. Żadna dodatkowa modalność nie zastępuje walidacji stref.
5. Utrzymać jeden panel jako źródło poleceń, Vizanti jako narzędzie serwisowe. Jeden kontrakt stanu i jeden profil kalibracji. Odłożyć rozbudowę DEMO, zdalne wake, dok oraz flotę do potwierdzenia niezawodności jednego egzemplarza.

Dla komercjalizacji zacząć od nadzorowanego objazdu inspekcyjnego zamkniętego placu. Mierzyć koszt na ukończony patrol, interwencje na 100 misji, fałszywe alarmy na godzinę i czas odzyskania. Nie obiecywać bezobsługowej ochrony na podstawie skuteczności samego detektora.
