# Q2 — instalacja, niezawodność, prywatność

## Instalacja użytkownika (bez testów deweloperskich)
- `./install.sh --check` — jawne sprawdzenie: python3, walidacja `config/ugv.yaml`, miejsce na dysku; nie uruchamia testów ani sprzętu.
- `./install.sh` — demo; `./install.sh --ros2` — budowa ROS 2 (wymaga colcon; kompilacja i próba E2E ROS 2 na danych syntetycznych są dokumentowane niżej; uruchomienie na docelowym SBC i odbiór fizyczny **NIEWYKONANO**. Procedura dla odrębnie zatwierdzonego odbioru sprzętowego: `cd ros2_ws && colcon build --symlink-install && source install/setup.bash && ros2 launch ugv_bringup ugv.launch.py`).
- `./install.sh --dev-tests` — testy deweloperskie osobno (nie wymagane do obsługi; przeglądarkowe pomijane bez Playwright).
- `./install.sh --version` — wersja z pliku `VERSION`.
- Backup/rollback: `./install.sh --backup DIR`, `./install.sh --rollback DIR` (konfiguracja + dane panelu + zdarzenia); po rollback panel startuje z zatrzaskiem STOP.
- Błąd/brak miejsca: instalator kończy się czytelnym komunikatem PL i kodem != 0.
- Usługi: `./install.sh --systemd` instaluje unit+udev przez jawne sudo; autostart `systemctl enable --now ugv.service`; wymaganie odbioru: restart usługi/panelu/SBC nie może powodować niezamierzonego ruchu (zatrzask STOP, bramki RC/ESP32). Szybki restart samego mostu w trakcie misji wymaga odrębnego testu D3; nie uznawać tej własności za już potwierdzoną.

## Dostęp i prywatność
- Poza loopback tylko LAN/VPN, bez publicznych portów i domyślnych haseł; sekrety wyłącznie env.
- Role: `UGV_OPERATOR_TOKEN` = sterowanie (POST), `UGV_VIEWER_TOKEN` = podgląd (tylko GET). Strumienie kamer i dowody zdarzeń prywatne: retencja i uprawnienia 0600 (Q1), dostęp przez panel z tokenem, nie publikować URL-i kamer.
- Rotacja logów: `docs/logrotate-ugv.conf` (skopiować do /etc/logrotate.d/ugv) + retencja zdarzeń `UGV_EVENTS_RETENTION_DAYS`.

## CI
`docs/ci-workflow.yml` opisuje testy hosta + C++ + PlatformIO C3/S3. Historyczne dowody GitHub Actions, zweryfikowane na poziomie statusu zadań i kroków 2026-12-23 (nie są wynikami testów nowego PR):

| Dowód | Wynik | Zakres i ograniczenia |
|---|---|---|
| [CI 50739962498](https://github.com/wojciechperek93-alt/ugv/actions/runs/50739962498) | PASS | `host-tests`: Python, C++ UBSan/ASan, YAML/XML, skan sekretów i SBOM. `firmware`: build PlatformIO C3/S3. Nie jest to dowód ruchu, bezpieczeństwa terenowego ani zaliczenia D1–D4. |
| [Nav2 E2E 50549720296](https://github.com/wojciechperek93-alt/ugv/actions/runs/50549720296) | FAIL | Instalacja ROS 2 Jazzy i Nav2, colcon build oraz upload artefaktów: PASS; krok NavigateToPose na danych syntetycznych: FAIL. Nie zalicza całej nawigacji ani recovery. |
| Nowe testy D1–D4 (Issue #22) | NIEWYKONANO w chwili tego zapisu | Oceniać na SHA testowanego PR, z odrębnymi dowodami dla misji, mostu i logiki firmware. |
| Stanowisko / teren / fizyczny E-stop i hamowanie | NIEWYKONANO | Wymaga sprzętu, niezależnej akceptacji i pomiarów; nie zastępować wynikami CI. |

Dowody historyczne nie zastępują wyników dla aktualnego HEAD. Lokalnie `./install.sh --dev-tests` uruchamia testy deweloperskie; nie uruchamiać fizycznego napędu w ramach audytu #22.

## D2 — kontrakt wydania nadzorowanego (Issue #22)

Zakres zatwierdzony 2026-12-23: autonomia nadzorowana z RC, ładowanie ręczne. Brak panelu/LAN/WAN/VPN nie jest tożsamy z utratą RC ani z awarią UART/mostu. Zdalny STOP w panelu nie zastępuje niezależnego sprzętowego E-stop. Jazda bez nadzoru, zdalny nadzór wyłącznie przez VPN, automatyczny dok są poza zakresem; istniejących bramek RC nie wolno osłabiać.

Warunki dopuszczenia kontynuacji wyłącznie przy utracie panelu/sieci zewnętrznej (wymagania odbioru, nie stwierdzenie ich obecnego spełnienia):

- Operator jest fizycznie obecny, obserwuje pojazd i jego otoczenie bez polegania na obrazie z panelu, posiada sprawną aparaturę RC i pozostaje w zwalidowanym zasięgu.
- Operator potrafi natychmiast zatrzymać pojazd; niezależny E-stop, droga i czas zatrzymania oraz wszystkie lokalne bramki RC/ESP32/percepcji pozostają obowiązkowe. Utrata którejkolwiek wymaganej bramki nie może być traktowana jako zwykła utrata internetu.
- Teren, warunki obserwacji, dopuszczalny zasięg i maksymalny czas bez panelu muszą zostać określone w procedurze odbioru przed jazdą. Nie ustalono ich w tym audycie; brak potwierdzenia warunków oznacza brak zezwolenia na kontynuację. Jeżeli operator traci nadzór, zatrzymuje pojazd. Nie zakładać, że kod potrafi automatycznie stwierdzić obecność operatora lub samodzielnie wymusić limit niezwalidowany w terenie.
- Powrót sieci/panelu nie może sam wznowić misji przerwanej przez STOP, utratę wymaganej bramki lub przejęcie manualne. Jawna decyzja operatora oraz wszystkie bramki pozostają wymagane. Wznawianie i restart mostu podlegają D1/D3.

Testy programowe D2 (symulowany panel, most i RC, bez połączenia ze sprzętem): osobno utrata WAN przy działającym LAN, utrata LAN/panelu przy świeżym RC i mostku, jednoczesna utrata RC lub mostu, powrót sieci po STOP. Rejestrować stan misji oraz wyjście AUTO z mostu, rozróżniać politykę operacyjną od automatycznej detekcji. Warunki fizycznego nadzoru i czas reakcji pozostają bramkami odbioru A–C; wynik testu hostowego ich nie zalicza.

## Scenariusze awarii (status odzyskiwania, bramki wznowienia)
| Awaria | Zachowanie | Wznowienie |
|---|---|---|
| Łączność/UART ESP32 | most: STOP zatrzask, status niedostępny | jawny reset + świeży status + RC |
| Restart SBC/panelu/routera | wymaganie: bez niezamierzonego wznowienia przerwanej misji; rozróżnić restart routera od restartu procesu sterowania | jawna decyzja operatora, wszystkie wymagane bramki |
| Restart samego mostu przy aktywnym celu | wymaganie D3: stary cel anulowany lub unieważniony, brak niezerowego wyjścia AUTO do jawnej decyzji; test również przed upływem watchdoga i po STOP | jawny reset/wznowienie lub nowa misja wg stanu, nie sama zerowa ramka |
| AUTO→MANUAL→AUTO podczas misji | wymaganie D1: misja PAUSED/FAULT, stare komendy AUTO odizolowane, legalny MANUAL bez zmian | jawne wznowienie/start, nie samo CH4 |
| Utrata panelu/LAN/WAN | polityka D2; nie utożsamiać ze sprawnym nadzorem RC; bezpieczeństwo lokalne bez zmian | odzyskana łączność nie wznawia przerwanej misji |
| Cel Nav2 bez wyniku lub brak postępu | wymaganie D4: odrębne testy timeoutu i braku postępu, bezpieczne zakończenie/przerwanie i alert; progi terenowe do potwierdzenia | jawna decyzja operatora po usunięciu przyczyny |
| Czujnik/kamera | diagnostyka „brak danych", nie zielony | po powrocie świeżych danych |
| Nieaktualna telemetria | wygaszenie baterii/odom, blokada planowania | świeży ważny status |
| Dysk/powiadomienia | komunikat błędu, kolejka retransmisji bez duplikatów | po zwolnieniu miejsca/kanale |
Dowody: `tests/test_q2_install_failure.py`, `tests/test_stop_contracts.py`, `tests/test_e2e.py`, `tests/test_q1_ux.py`.
