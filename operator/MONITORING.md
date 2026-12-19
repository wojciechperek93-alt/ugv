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
