# UGV — warunki pracy na posesji: obudowy, środowisko, serwis

Wymagania i decyzje dotyczące eksploatacji pojazdu na zewnątrz, na
posesji właściciela (kostka/asfalt, dzień i noc). Dokument nie deklaruje
klasy szczelności obudów (żadnej klasy IP) — szczelność i kondensacja są
pozycją pomiarową G9 w `hardware/PYTANIA_I_POMIARY_TBD.md`, a środki
opisane poniżej trzeba zweryfikować próbą T21 z karty akceptacyjnej.

## 1. Obszar pracy (do opisania przez właściciela)

Przed pierwszą jazdą właściciel opisuje i — jeśli to możliwe — rysuje:

- granice obszaru i miejsca, w które pojazd nie może wjechać
  (rabaty, schody, wykopy, zbiorniki, brama na ulicę);
- nawierzchnie: rodzaj, stan, miejsca śliskie (mokre, liście, lód),
  progi i krawężniki z wysokościami;
- nachylenia: największe nachylenie toru jazdy i miejsca postoju (D3/G4);
- trasy piesze, miejsca zabawy dzieci i przebywania zwierząt,
  godziny ich aktywności;
- oświetlenie nocne i miejsca cienia dla kamery/czujników;
- zasięg RC oraz Wi-Fi/LTE w całym obszarze (martwe strefy);
- miejsce postoju i miejsce ładowania (pkt 7), dostęp do wody/gaśnicy
  i sposób odłączenia pakietu w awarii.

Ograniczenia wynikające z pomiarów (prędkość, ładunek, nachylenie,
strefa bezpieczeństwa z drogi zatrzymania D2) wpisuje się tutaj po
testach; do tego czasu obowiązują ograniczenia z przewodnika
(`PRZEWODNIK_PL.md`) i oceny ryzyka (`OCENA_RYZYKA_METODYKA.md`).

## 2. Obudowy elektroniki

- Elektronika (ESP32, odbiornik RC, SBC, router, przetwornice) w koszu
  EURO lub obudowach zamykanych, z dala od bezpośredniego zalewania
  wodą z kół; otwory wentylacyjne skierowane w dół lub osłonięte.
- Płyty EFeru i pakiet: osłony przed kamieniami i wodą spod kół, ale
  bez zamykania ich w szczelnej skrzyni bez analizy termicznej (pkt 4).
- Materiały odporne na UV i temperaturę pracy z G5; krawędzie bez
  ostrych zadziorów; pokrywy zamykane bez narzędzi specjalnych,
  ale nieotwieralne przypadkowo podczas jazdy.
- Żadna obudowa nie jest deklarowana jako wodoszczelna. Po deszczu
  pojazd wymaga oględzin wnętrza przed kolejną jazdą (pkt 4).

## 3. Przewody, złącza i odciążenia

- Każdy przewód wychodzący z obudowy ma odciążenie mechaniczne
  (dławik, uchwyt, opaska na wsporniku) tak, by szarpnięcie nie
  obciążało zacisków ani lutów.
- Przewody mocy prowadzone najkrótszą trasą, z dala od ostrych krawędzi
  ramy i ruchomych części; w miejscach przejścia przez blachę/kątownik
  — przelotki gumowe; zapas długości tylko tam, gdzie potrzebny do
  serwisu, bez zwisających pętli przy kołach.
- Złącza zewnętrzne skierowane w dół lub osłonięte przed zalewaniem;
  złącze ładowania z zaślepką na czas jazdy (F4); styki pod napięciem
  osłonięte w stanie rozłączonym.
- Przewody sygnałowe oddzielone od mocy; anteny RC/LTE/Wi-Fi poza
  obudowami metalowymi, z odciążeniem i osłoną przed zaczepieniem.
- Po próbach G6: oględziny ocierania, luzowania i pękania izolacji;
  uszkodzone odcinki wymienia się w całości, nie taśmą.

## 4. Szczelność, termika i kondensacja

- Zakładamy pracę w deszczu tylko w zakresie zweryfikowanym próbą G9/T21;
  do czasu próby: jazda w suchych warunkach, postój pod zadaszeniem.
- Kondensacja: obudowy „oddychające" (wentylacja/osłony) albo
  pochłaniacz wilgoci wymieniany w serwisie; elektronika nie może być
  najzimniejszym elementem obudowy przy porannej rosie — decyzja po G9.
- Termika: ciepło SBC, przetwornic i płyt odprowadzane radiatorami/
  przepływem powietrza; obudowa nie może podnosić temperatur ponad
  limity z G5 w słoneczny dzień — próba w najgorszych warunkach
  otoczenia obszaru pracy.
- Po ekspozycji na deszcz/rosę: otwarcie obudów, oględziny, suszenie
  przed jazdą, wpis do dziennika. Woda na elektronice = zakaz jazdy
  do wysuszenia i znalezienia drogi wnikania.

## 5. Mocowania i osłony ruchomych części

- Pakiet, kosz, SBC, router, czujniki i maszt kamery mocowane tak, by
  nie przesuwały się przy skręcie w miejscu, hamowaniu i najeździe na
  krawężnik z obszaru pracy (próby G4/G6); pasy z napinaczem zamiast
  samych opasek kablowych dla pakietu i kosza.
- Śruby mocowań zabezpieczone przed odkręcaniem drganiami (podkładki,
  klej do gwintów tam, gdzie serwis na to pozwala); momenty dokręcenia
  zapisane po ustaleniu elementów (tabela TBD).
- Osłony kół i przewodów silników: brak dostępu palców do ruchomych
  części w normalnej obsłudze (H7), bez blokowania chłodzenia silników
  i bez ocierania o oponę przy ugięciu ramy.
- Ostre krawędzie ramy i kosza zaokrąglone lub osłonięte; punkty
  podnoszenia/podparcia oznaczone (G2).

## 6. Lampy, sygnalizacja i oznaczenia

- Sygnalizacja stanu widoczna bez panelu: uzbrojony / stop / ładowanie
  / awaria — rozróżnialna w dzień i po zmroku z odległości roboczej
  operatora (H6). Lampy pozycyjne przód/tył do jazdy nocnej; kierunek
  jazdy jednoznaczny dla osoby postronnej.
- Sygnał dźwiękowy przy ruszaniu w AUTO — decyzja właściciela po ocenie
  uciążliwości nocnej; do czasu decyzji AUTO tylko pod nadzorem i w dzień
  albo przy oświetlonym obszarze.
- Oznaczenia trwałe: przód pojazdu, E-STOP, napięcie/chemia pakietu
  przy złączu ładowania, limit ładunku, „nie podnosić za kosz/maszt",
  dane kontaktowe właściciela na wypadek wyjazdu pojazdu poza posesję.

## 7. Postój, ładowanie i serwis na posesji

- Miejsce postoju: płaskie, zadaszone, poza trasami pieszymi; środek
  postojowy (klin/blokada) stosowany zawsze przy wyłączonym zasilaniu (D3).
- Miejsce ładowania: suche, wentylowane, z dala od materiałów łatwopalnych,
  ładowarka i pakiet widoczne dla osoby ładującej; ładowanie pod nadzorem
  użytkownika; pojazd rozbrojony i unieruchomiony na czas ładowania
  (blokada F2 + procedura). Dokowanie automatyczne nie jest wymagane.
- Dostęp serwisowy: kosz zdejmowalny bez rozpinania napędu, bezpieczniki
  i rozłącznik dostępne bez demontażu pakietu, płyty dostępne do pomiaru,
  złącza serwisowe oznaczone. Prace przy pakiecie i szynie tylko przy
  odłączonym pakiecie i po sprawdzeniu braku napięcia.
- Przeglądy: mocowania, przewody, osłony, oznaczenia, test grzybka
  i failsafe na klockach, oględziny obudów — interwały do ustalenia po
  próbach G5/G6 i wpisania tutaj; każdy przegląd z datą i osobą
  w dzienniku warsztatu.
- Zima: decyzja o przechowywaniu pakietu (temperatura, SOC) wg karty
  ogniw B1; pojazd nie jeździ po lodzie do czasu próby hamowania
  w takich warunkach (D2) i wpisania ograniczeń.
