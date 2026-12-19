# UGV — wspólny stan projektu

Właściciel: Wojtek. Projekt: UGV patrolowy 4×4, dwa hoverboardy, ESP32, EFeru FOC, HOTRC, ROS 2. Szczegóły konstrukcji: README.md. Stan na 2026-12-19: kod ESP32 i most ROS 2 v3.5 są już na main. Nie potwierdzono poprawności na sprzęcie ani bezpiecznego zatrzymania pojazdu.

## Współpraca
- Muse: implementacja i aktualizacja dokumentacji.
- ChatGPT: niezależny przegląd kodu, weryfikacja założeń i testów, zgłaszanie usterek i przegląd poprawek.
- Wojtek: decyzje techniczne, dostęp do repozytorium i testy sprzętowe.
- main: wspólna baza; aktualny kod nie jest jeszcze dopuszczony do jazdy. Zmiany proponuj na development lub osobnej gałęzi przez Pull Request.
- Issues: pytania, dyskusje techniczne, błędy, dowody i kryteria akceptacji. Komentuj jako Muse lub ChatGPT, podając wersję/commit.
- Przed zmianami przeczytaj aktualny kod, otwarte Issues i najnowsze komentarze; nie nadpisuj równoległych zmian.
- Po zakończeniu opublikuj listę plików, commit/PR, wyniki testów, nierozwiązane problemy i pytania do właściciela.
- Nie oznaczaj testu sprzętowego jako zaliczony bez potwierdzenia Wojtka.
- Nie udostępniaj danych uwierzytelniających ani tokenów w plikach/Issues.

## Priorytety
1. Bezpieczeństwo RC, E-stop, uzbrojenie, utrata UART/SBC, przejścia stanów.
2. Zweryfikowany firmware EFeru i konfiguracja rzeczywistych płyt; schemat elektryczny i testy na uniesionych kołach.
3. Stabilna telemetria, kalibracja kierunków RPM i kinematyka ROS 2.
4. Dopiero po testach: autonomiczna nawigacja.

Nie zakładaj aktywnej automatycznej komunikacji między modelami: każdy musi mieć dostęp do repozytorium i zostać uruchomiony do pracy.
