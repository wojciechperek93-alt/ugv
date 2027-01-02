# Monitoring i powiadomienia (M5)

## Historia zdarzeń
Trwały zapis SQLite `operator/events.db` (rotacja, domyślnie 5000
zdarzeń), API panelu: `GET /api/events?limit=&kind=&min_priority=`,
`POST /api/events {"kind": "...", "msg": "..."}` (np. z percepcji M3).
Eksport JSONL: `EventStore.export_jsonl()`.

## Reguły
Wykrycie osoby/pojazdu, przeszkoda, utrata łączności, niska/krytyczna
bateria, FAULT, E-stop, koniec misji — z priorytetami
info/warn/alert/critical oraz deduplikacją i cooldownem per rodzaj
(`operator/monitoring.py: RULES`). Status pojazdu sprawdzany cyklicznie
przez serwer panelu.

## Powiadomienia na telefon (bez sekretów w repo)
Konfiguracja wyłącznie zmiennymi środowiskowymi procesu panelu:
- webhook: `UGV_WEBHOOK_URL`
- ntfy: `UGV_NTFY_TOPIC` (+ opcjonalnie `UGV_NTFY_URL`)
- Telegram: `UGV_TELEGRAM_BOT_TOKEN` + `UGV_TELEGRAM_CHAT_ID`

Kanał bez konfiguracji ma status `unavailable` (`GET /api/notifications`)
i wysyłka nie jest udawana. Tokenów nie wpisuj do repo ani ustawień panelu.

## Harmonogramy patroli
`POST /api/schedules` z listą `{name, time "HH:MM", days [0=pon..6=niedz],
mission, enabled}` — walidowane serwerowo. Start tylko przy aktywnym RC,
baterii ≥30% i braku FAULT/ESTOP; po awarii brak samowznowienia —
ponowny start wymaga decyzji operatora. Każdy termin odpala raz.

## Q1: alerty, payload, retencja, offline
- `GET /api/alerts` — niepotwierdzone alert/critical (globalny baner
  w UI z każdej zakładki; klasa PL, czas, pewność/niepewność,
  lokalizacja i klatka albo „niedostępne", opcjonalny dźwięk).
- `POST /api/alerts/ack {"id", "action": "ack"|"mute", "minutes"}` —
  trwałe potwierdzenie/wyciszenie w SQLite; po odświeżeniu/restarcie
  alert nie wraca. UI kolejkuje ack offline (localStorage) i wysyła
  po powrocie sieci; komendy ruchu/STOP nigdy nie są kolejkowane.
- Pełny payload zdarzenia (`RosEventAdapter` / `POST /api/events`):
  confidence, uncertainty, location {x,y,frame_id,zone|lat,lon},
  evidence.image_url (tylko http(s)/ścieżka panelu), source, camera;
  sekrety z payloadu są odrzucane. `client_id`/`event_id` = idempotentna
  resynchronizacja bez duplikatów i bez ponownego powiadomienia.
- Retencja: `UGV_EVENTS_RETENTION_DAYS` (domyślnie 90, 0 = bez limitu
  czasu) + rotacja liczby wpisów; niepotwierdzone alert/critical nie
  znikają z wiekiem. Pliki bazy (db/WAL/SHM) mają uprawnienia 0600.

## Zdarzenia napędu v5

W REAL monitor co ok. sekundę zapisuje do events.db zmiany stanu napędu,
łączności, blokady uzbrojenia i potwierdzeń STOP jako drive_state.
Krótka zmiana pomiędzy próbkami może umknąć. Nie ma ciągłego zapisu UART.
Identyfikator stop_id wiąże zgłoszenie STOP, stan zatrzasku i reset
z wpisami security.jsonl. Potwierdzenie komendy i postój według odometrii
są osobne. Odometrii nie traktuj jako niezależnego pomiaru ruchu podwozia.
Pola boards.front i boards.rear pokazują napięcie i temperaturę po sprawdzeniu
świeżości. W DriveFrame v1 pole drive zawiera Iq oraz DC na kanał, stan wyjść,
kody i liczniki. Licznik odcięć pomaga wychwycić krótkie zdarzenie, także
gdy kolejna próbka pokazuje już normalny prąd. Prąd pakietu nadal jest
niedostępny. Zapis reaguje na zmiany flag i liczników, bez próbkowania
każdej zmiany prądu. Przy ciągłym ograniczaniu może szybciej rotować historię.
Brak łączności z SBC lub utrata zasilania może uniemożliwić zapis.
