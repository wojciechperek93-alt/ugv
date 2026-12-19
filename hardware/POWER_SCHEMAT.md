# POWER — schemat koncepcyjny gałęzi czuwania i wake SBC

> **Schemat koncepcyjny, nie wykonawczy.** Dobór elementów i interfejs
> konkretnego routera do potwierdzenia na sprzęcie (pozycje P w
> `hardware/PYTANIA_I_POMIARY_TBD.md`). REAL w oprogramowaniu jest
> nieaktywny do czasu zamknięcia tych pozycji. Nie udajemy
> kompatybilności z żadnym konkretnym egzemplarzem sprzętu.

## Zasady nienaruszalne

- Kandydat routera: **Teltonika RUT901** z VPN i wyjściem OC
  (open collector). Według dokumentacji producenta
  (https://wiki.teltonika-networks.com/view/RUT901_Input/Output):
  zasilanie routera **9–30 V**, granice wyjścia OC **30 V / 300 mA**.
  Parametry konkretnego egzemplarza/wariantu potwierdzić przed
  podłączeniem (TBD).
- **Nigdy bezpośrednio do szyny 48 V** (wariant docelowy 12S: do
  50,4 V + stany przejściowe/rekuperacja; wariant stanowiskowy 10S:
  do 42 V). Router zasila wyłącznie przetwornica DC/DC gałęzi
  czuwania o zakresie wejścia dobranym do rzeczywistego pakietu.
- **Wyjście OC nie steruje napędem ani stycznikiem trakcyjnym.**
  OC jest wyłącznie sygnałem logicznym do układu wykonawczego wake
  SBC (prąd i napięcie na OC z zapasem poniżej 30 V/300 mA,
  ograniczenie prądu rezystorem, izolacja — patrz niżej).
- Wake nie omija RC, niezależnego E-stop, blokady ładowania ani
  precharge szyny napędowej. Gałąź czuwania nie zasila napędu.
- Bezpieczny stan domyślny: brak sygnału / restart routera / wiszące
  wyjście OC / zanik zasilania gałęzi = **SBC wyłączony**, napęd
  rozbrojony. Po powrocie zasilania wyłącznie STANDBY, bez autostartu.
- Lokalne `OFF` (wyłącznik gałęzi czuwania / odłączenie pakietu) ma
  pierwszeństwo i jest zdalnie nieosiągalne.

## Schemat blokowy (koncepcyjny)

```
 pakiet (10S: ≤42 V / 12S: ≤50,4 V + przejściowe)
   │
   ├── bezpiecznik główny ── E-stop/stycznik/precharge ── napęd (EFeru)
   │        (tor trakcyjny — POWER go nie dotyka)
   │
   └── bezpiecznik gałęzi czuwania (przy pakiecie, TBD)
         │
         ├── wyłącznik lokalny OFF (serwisowy, mechaniczny)
         │
         ├── nadzór niskiego napięcia (próg + histereza TBD)
         │      └── blokada wake / odcięcie czuwania przy rezerwie
         │
         └── DC/DC czuwania: wejście > maks. napięcie pakietu
             + zapas na przejściowe (TBD), wyjście w zakresie
             9–30 V routera (np. 12 V — TBD), własny bezpiecznik
                   │
                   ├── router RUT901 (VPN) ── wyjście OC (≤30 V/300 mA)
                   │                              │ sygnał logiczny
                   │                              ▼
                   │                    izolacja (transoptor/wejście
                   │                    izolowane TBD) + ograniczenie
                   │                    prądu + podciągnięcie do stanu
                   │                    bezpiecznego (SBC OFF)
                   │                              │
                   └── moduł zasilania/wake ──────┤
                          │  układ wykonawczy SBC (przekaźnik/
                          │  MOSFET o prądzie SBC TBD, stan
                          │  domyślny OFF, brak zatrzasku po
                          │  zaniku sterowania)
                          ▼
                     zasilanie SBC (DC/DC SBC wg modelu SBC, TBD)
                          │
                     sygnał zwrotny ──> moduł/router/kontroler:
                       • napięcie szyny SBC (dzielnik/komparator TBD)
                       • heartbeat SBC / gotowość usług (TBD)
                       • napięcie pakietu (nadzór niskiego napięcia)
                       • stan bezpiecznego zatrzymania/rozbrojenia
                         (z ESP32/RC — źródło TBD, jawne potwierdzenie)
```

## Elementy i wymagania (dobór TBD)

| Blok | Wymaganie koncepcyjne | Status |
|---|---|---|
| Bezpiecznik gałęzi czuwania | Przy pakiecie, napięcie znamionowe DC > maks. szyny, prąd wg poboru czuwania + rozruchu DC/DC | TBD |
| Wyłącznik lokalny OFF | Mechaniczny, odcina całą gałąź czuwania, oznaczony; zdalnie nieosiągalny | TBD |
| DC/DC czuwania | Wejście obejmujące maks. napięcie rzeczywistego pakietu (10S/12S) + stany przejściowe/rekuperację z zapasem; wyjście 9–30 V dla routera; zabezpieczenia zwarciowe/termiczne; pobór własny wliczony do standby | TBD |
| Router RUT901 | Zasilanie tylko z DC/DC czuwania (9–30 V); VPN; wyjście OC ≤30 V/300 mA wyłącznie jako sygnał; zachowanie OC po restarcie routera do sprawdzenia | TBD |
| Izolacja sygnału OC | Transoptor/wejście izolowane; prąd OC ograniczony rezystorem z zapasem; brak bezpośredniego połączenia mas logiki z szyną mocy poza projektem mas (C7) | TBD |
| Układ wykonawczy wake | Załącza wyłącznie zasilanie SBC (nie napęd/stycznik trakcyjny); obciążalność wg poboru SBC; stan domyślny OFF przy braku sterowania; brak samopodtrzymania po zaniku sygnału | TBD |
| Sygnał zwrotny | Potwierdzenie fizyczne: napięcie szyny SBC i/lub heartbeat; rozróżnienie „komenda wysłana" od „SBC działa/wyłączony"; brak sygnału = UNKNOWN, nie online | TBD |
| Nadzór niskiego napięcia | Pomiar napięcia pakietu w gałęzi czuwania; próg blokady wake i próg odcięcia czuwania z histerezą, dobrane do chemii pakietu (B1) i rezerwy energii; nie zastępuje BMS | TBD |
| Potwierdzenie postoju/rozbrojenia | Jawny sygnał bezpiecznego zatrzymania + rozbrojenia + gotowości usług przed shutdown/restart; źródło i tor (ESP32/SBC) TBD; brak sygnału = odmowa wyłączenia | TBD |

## Pobór standby i rezerwa energii (TBD — zmierzyć)

Rzeczywisty pobór gałęzi czuwania (router + DC/DC + moduł + nadzór)
jest **nieznany do pomiaru** — nie zgadujemy wartości. Po pomiarze
pozycji P wpisać: prąd/moc standby dla wariantu 10S i 12S, czas
czuwania do progu rezerwy oraz przyjętą rezerwę energii:

```
czas czuwania [h] ≈ energia użyteczna do progu rezerwy [Wh]
                    / pobór standby [W]
```

Rezerwa ma chronić pakiet przed głębokim rozładowaniem w długim
czuwaniu: nadzór niskiego napięcia najpierw blokuje wake, a przy
progu krytycznym odcina gałąź czuwania (powrót tylko po naładowaniu
i lokalnej/świadomej decyzji — bez samoczynnego startu SBC).

## Sekwencje

- **Wake:** kontroler domowy (rola wake, VPN) → moduł zasilania →
  układ wykonawczy załącza SBC → sygnał zwrotny potwierdza
  `READY/DISARMED` (timeout = FAULT, bez odcinania zasilania).
  Napęd pozostaje rozbrojony; arm tylko sekwencją RC.
- **Shutdown/restart:** tylko po potwierdzeniu postoju, rozbrojenia
  i gotowości usług; SBC zamyka usługi/zapisuje dane, potem układ
  wykonawczy zdejmuje zasilanie SBC; potwierdzeniem jest sygnał
  zwrotny `STANDBY` (restart: potem `BOOTING` → `READY/DISARMED`).
  Brak potwierdzenia = FAULT, zasilanie nie jest odcinane siłowo.
- **Zanik/odzyskanie prądu:** gałąź czuwania wraca do `STANDBY`;
  SBC nie startuje sam; harmonogram wake nie nadrabia zaległych
  minut po czasie.

## Fizyczne testy stanowiskowe (przed REAL)

Wykonywać na stanowisku, koła uniesione/zablokowane, z kryteriami
ustalonymi przed pomiarem (jak w tabeli TBD). Wyniki wpisać do
pozycji P; dopiero komplet zamkniętych pozycji pozwala ustawić
`hardware_params_confirmed: true`.

1. **Granice routera:** potwierdzić wariant RUT901, zakres zasilania
   i limity OC z dokumentacji egzemplarza; zmierzyć napięcie/prąd na
   OC w stanie aktywnym i spoczynkowym (zapas do 30 V/300 mA).
2. **DC/DC czuwania:** napięcie wyjściowe pod obciążeniem routera
   przy min./maks. napięciu pakietu (10S i 12S osobno), zachowanie
   przy stanach przejściowych szyny, temperatura, pobór własny.
3. **Stan domyślny:** restart routera, odłączenie sygnału OC, zanik
   i powrót zasilania gałęzi — SBC zawsze wyłączony/STANDBY, brak
   autostartu, brak impulsu wake.
4. **Wake:** czas do `READY/DISARMED`, potwierdzenie sygnałem
   zwrotnym, napęd rozbrojony, brak momentu na kołach bez sekwencji
   RC; wake podczas ładowania nie omija blokady jazdy (F2).
5. **Shutdown/restart:** tylko po potwierdzeniu postoju/rozbrojenia;
   próba w ruchu (koła uniesione, zadana komenda) odrzucona; timeout
   (zawieszony SBC) nie odcina zasilania siłowo.
6. **Niskie napięcie:** progi blokady wake i odcięcia czuwania,
   histereza, zachowanie przy powrocie napięcia (bez autostartu).
7. **Pobór standby i rezerwa:** pomiar prądu/mocy czuwania w obu
   wariantach pakietu, obliczenie czasu czuwania do rezerwy.
8. **Lokalne OFF:** wyłącznik odcina gałąź czuwania; zdalny wake
   niemożliwy; ponowne załączenie = STANDBY.
9. **Zerwanie łącza:** wyłączenie routera/VPN w każdym stanie —
   kontroler pokazuje `UNKNOWN` (nie fałszywe online), żadna komenda
   nie wykonuje się po powrocie łącza bez nowej autoryzacji/nonce.
10. **Niezależność E-stop/RC:** E-stop i failsafe RC działają tak
    samo przy SBC wyłączonym, startującym i gotowym; POWER nie
    zmienia toru trakcyjnego.
