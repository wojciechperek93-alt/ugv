# G1.2–G1.3 — świeżość danych na wspólnym SBC

Baza #43, odbiór według #26. Aktualizować detektor i misję razem. Starszy status detektora bez nowych pól blokuje zgodę. Nie ma trybu zgodności pomijającego walidację.

## STOP

W profilu REAL zegar ROS mostu i zegar systemowy panelu muszą mieć tę samą podstawę czasu. Panel wymaga stempla /odom późniejszego niż żądanie STOP, poza dotychczasową kontrolą kolejności odbioru, wieku, obu osi i statusu. Próbki równoczesne, przyszłe i bez czasu nie potwierdzają zatrzymania. Na zegarze symulacji o innej epoce takie porównanie nie jest miarodajne. Nie wolno traktować odpowiedzi panelu jako niezależnego pomiaru fizycznego postoju. Most nadaje stempel przy publikacji. Opóźnienia pomiędzy kołem, UART i mostem wymagają osobnej walidacji.

## /ugv/detection_status

Zachować dotychczasowe pola i dodać do JSON:

- status_stamp_ns — dodatni całkowity czas ROS w ns przed pobraniem migawki stanu.
- session_id — niepusty identyfikator procesu detektora, generowany raz przy starcie.
- status_seq — dodatni licznik rosnący przy każdej publikacji w sesji.

Wymagany jeden wydawca i wspólny zegar ROS. Misja odlicza transport od pozostałego czasu ważności wszystkich trzech pomiarów. Powtórzenie lub cofnięcie stempla, powtórzenie numeru, powrót poprzedniej sesji i nieznany czas zamykają zgodę. Zmiana procesu misji kasuje historię sesji w pamięci, nadal obowiązuje kontrola wieku. Po cofnięciu zegara nie wydawać zgody do czasu przywrócenia poprawnej chronologii. Identyfikator nie uwierzytelnia nadawcy, zachować SROS2.

## Odbiór

Uruchomić z korzenia repo:

```bash
python3 tests/test_g1_freshness.py
python3 tests/test_codex_p0b_detection_freshness.py
python3 tests/test_codex04_osoba_zwierze.py
python3 tests/test_stop_contracts.py
```

W SIL sprawdzić także zanik i powrót heartbeat, brak poprawnej inferencji, restart procesu detekcji i dostarczenie zaległej wiadomości. Wymagać zatrzymania bez samoczynnego wznowienia. Pomyślne testy hosta nie zamykają SIL ani G2.
