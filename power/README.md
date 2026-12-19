# POWER — zdalne wybudzanie / wyłączanie SBC UGV

Zdalne wybudzenie, kontrolowane wyłączenie/restart SBC i zaplanowane
wybudzenie, dostępne z domu/telefonu także przy wyłączonym SBC.
**Wake wyłącznie uruchamia elektronikę — nie uzbraja napędu, nie omija
RC, E-stop, ładowania ani precharge. Po boot/reconnect/restart zawsze
DISARMED; uzbrojenie tylko odrębną, świadomą sekwencją RC.
Wyłączenie POWER nie jest E-stopem** i nie zastępuje niezależnego
sprzętowego E-stop ani RC.

> Stan: **programowo gotowe na mocku DEMO; REAL nieaktywny** bez jawnej
> konfiguracji i potwierdzonych parametrów sprzętowych (TBD w
> `hardware/PYTANIA_I_POMIARY_TBD.md`, sekcja P). Schemat koncepcyjny:
> `hardware/POWER_SCHEMAT.md`.

## Architektura — dlaczego osobny kontroler domowy

Panel operatora działa na SBC, więc przy wyłączonym SBC jest
niedostępny. Autorytetem POWER jest więc **kontroler domowy**
(`power/home_controller.py`, czysty stdlib Pythona) działający w domu
(np. mini-PC/Raspberry Pi/NAS — wybór TBD), który rozmawia z modułem
zasilania na pojeździe (kandydat: router RUT901 z VPN i wyjściem OC —
interfejs TBD). Panel operatora pokazuje status POWER ze świeżością
i przyciski w zakładce **Zasilanie**, ale w trybie REAL jawnie zgłasza
nieaktywność adaptera (503) zamiast udawać zdalne wake z wyłączonego
SBC; w DEMO działa tam mock. To świadomy wybór mniejszego ryzyka
regresji: jedna implementacja automatu (`power/power_controller.py`),
dwa fronty (kontroler domowy = właściwy, panel = podgląd/demo).

```
telefon/panel domowy ──VPN──> kontroler domowy ──VPN──> router/moduł
                              (role, replay,          zasilania UGV
                               harmonogram)           (gałąź czuwania)
                                                            │ wake (sygnał)
                                                            ▼
                                                   SBC (po boot DISARMED)
```

## Kontrakt stanów i potwierdzeń

Stany: `OFF` (fizyczne odłączenie, zdalnie nieosiągalny) · `STANDBY`
(router/moduł zasilania działa, SBC i napęd wyłączone) · `BOOTING` ·
`READY/DISARMED` · `SHUTTING_DOWN` · `FAULT` · `UNKNOWN`.

- **Komenda ≠ potwierdzenie.** Przyjęcie komendy przez adapter to tylko
  ack; stan jest potwierdzony dopiero świeżym odczytem fizycznym
  (sygnał zwrotny). Status rozróżnia `command.confirmed`
  (`null` = oczekiwanie) od `physical_state`.
- **Brak fałszywego online.** `online` tylko przy świeżym, osiągalnym
  odczycie; zerwanie łącza albo przeterminowanie → `UNKNOWN`,
  `stale: true`, ostatni znany stan i wiek danych osobno.
  Brak danych o uzbrojeniu pokazuje `armed: null`, nigdy „rozbrojony".
- **Brak autostartu.** Po odzyskaniu zasilania gałęzi czuwania układ
  wraca do `STANDBY`, nigdy samoczynnie do `BOOTING`.
- **Timeouty** startu/wyłączania → `FAULT` z opisem. Timeout ani brak
  potwierdzenia **nigdy nie odcina zasilania** (adapter celowo nie ma
  operacji force-cut), zwłaszcza w ruchu.
- **Shutdown/restart** tylko z `READY/DISARMED` po potwierdzonym
  bezpiecznym zatrzymaniu, rozbrojeniu i gotowości usług/zapisu danych
  (jawne potwierdzenia w świeżym odczycie; brak danych = odmowa).
  Restart w ruchu jest odrzucany.
- **Niskie napięcie** pakietu blokuje wake (rezerwa energii).
- Uzbrojenie zgłoszone sygnałem zwrotnym zaraz po boot = `FAULT`.

## Role i bezpieczeństwo

Osobne role, osobne tokeny (bez domyślnych haseł, tokeny muszą być
różne): `view` (status), `wake` (tylko wybudzenie), `shutdown`
(wyłączenie/restart), `admin` (wszystko + harmonogram + odwołania).
Wake nie daje shutdown i odwrotnie.

- Token roli wymienia się na krótkotrwałą sesję (`POST /api/session`,
  nagłówki `X-UGV-Power-Token` / `X-UGV-Power-Session`); sesja wiązana
  z IP i odciskiem tokenu (mechanizmy z `operator/security.py`:
  `SessionStore`, `LoginRateLimiter`, `SecurityLog` JSONL 0600 bez
  sekretów).
- Komendy mutujące wymagają jednorazowego `nonce` + `ts` w oknie
  ±120 s; `idempotency_key` sprawia, że duplikat zwraca zapisany
  wynik bez ponownego wykonania, a replay nonce dostaje 409.
- Limit nieudanych logowań per IP (429), dziennik zdarzeń bez
  sekretów (`GET /api/power/events` + plik `power-security.jsonl`).
- Odwołanie: `DELETE /api/session` (własna), `DELETE /api/sessions`
  (admin — wszystkie), `POST /api/admin/revoke` (admin — sesje roli
  i opcjonalnie wyłączenie jej klucza). Rotacja tokenu unieważnia
  sesje wydane na stary token.
- **Tylko VPN/zaufana sieć.** Bind domyślnie `127.0.0.1:8091`;
  allowlista CIDR (`--allowlist` / `UGV_POWER_ALLOWLIST`, domyślnie
  loopback + sieci prywatne/VPN). Bind poza loopback wymaga tokenów;
  `0.0.0.0`/adres publiczny tylko jawnie (`--allow-public-bind`)
  z allowlistą. Brak publicznych portów domyślnie, żadnych otwartych
  komend SMS/HTTP, sekretów w repo ani automatycznego uzbrajania.

## Instalacja kontrolera domowego

Wymagany tylko Python 3 (stdlib), bez ROS 2 i bez sprzętu do DEMO:

```bash
# DEMO (mock, bez tokenów tylko loopback):
python3 power/home_controller.py --demo
# otwórz http://127.0.0.1:8091 — responsywna strona (telefon/panel)
```

Wersja domowa przez VPN (przykład; tokeny wygeneruj losowo, np.
`python3 -c "import secrets; print(secrets.token_urlsafe(32))"`,
trzymaj poza repo, np. w pliku env 0600):

```bash
UGV_POWER_VIEW_TOKEN=... UGV_POWER_WAKE_TOKEN=... \
UGV_POWER_SHUTDOWN_TOKEN=... UGV_POWER_ADMIN_TOKEN=... \
python3 power/home_controller.py --host <adres-IP-VPN> \
    --allowlist <CIDR-VPN> --state-dir ~/.local/state/ugv-power
```

Stan (harmonogram wake, dziennik) ląduje w katalogu stanu
(`UGV_POWER_STATE_DIR` albo `~/.local/state/ugv-power`), nie w repo.
Na stałe warto uruchamiać jako usługę systemd z `EnvironmentFile`
0600 i restartem po awarii; po restarcie kontrolera harmonogram jest
wczytywany, ale **żadna komenda nie jest ponawiana automatycznie**
i pojazd nie startuje sam — wake następuje tylko z harmonogramu
o zaplanowanej minucie albo ręcznie.

### REAL — jawna konfiguracja (sprzęt TBD)

REAL jest nieaktywny, dopóki nie podasz kompletnej konfiguracji
i nie potwierdzisz parametrów na sprzęcie; sam plik konfiguracji bez
transportu sprzętowego (interfejs routera/modułu — TBD) też daje
jawny błąd 503, nie udawaną kompatybilność:

```bash
python3 power/home_controller.py --host <IP-VPN> --allowlist <CIDR> \
    --real-config /etc/ugv/power-real.json
```

```json
{"enabled": true, "interface": "<interfejs TBD>",
 "device_id": "<id pojazdu>", "feedback_source": "<sygnał zwrotny TBD>",
 "hardware_params_confirmed": true}
```

`hardware_params_confirmed: true` wolno ustawić dopiero po zamknięciu
pozycji P w `hardware/PYTANIA_I_POMIARY_TBD.md`.

## Instrukcja użytkownika (PL)

1. Połącz telefon z VPN domu/pojazdu, otwórz stronę kontrolera
   domowego, wklej token swojej roli i zaloguj się (sesja krótkotrwała;
   token znika z karty).
2. Status pokazuje stan POWER i świeżość danych. `UNKNOWN` /
   „brak świeżego potwierdzenia" znaczy: nie wiemy — nie zakładaj,
   że pojazd jest wyłączony ani gotowy.
3. **Wybudź SBC** działa ze `STANDBY`. Poczekaj na potwierdzenie
   fizyczne `READY/DISARMED` — samo przyjęcie komendy to jeszcze nie
   gotowość. Napęd nadal jest rozbrojony; uzbrojenie tylko przez RC.
4. **Wyłącz/Restart SBC** zadziała tylko, gdy pojazd stoi, jest
   rozbrojony i usługi są gotowe do zamknięcia; inaczej dostaniesz
   odmowę z powodem. To nie jest E-stop — w nagłej sytuacji używaj
   sprzętowego E-stop/RC.
5. **Harmonogram wake** (admin) wybudza SBC o podanej godzinie —
   nie uzbraja i nie startuje misji.
6. Przy `FAULT` (np. timeout startu) zasilanie nie zostało odcięte;
   sprawdź SBC lokalnie. Przy niskim napięciu wake jest zablokowany
   do naładowania.
7. `OFF` (lokalny wyłącznik / odłączony pakiet) jest zdalnie
   nieosiągalny — to celowe, lokalne wyłączenie ma pierwszeństwo.

## API (kontroler domowy)

| Metoda i ścieżka | Rola | Opis |
|---|---|---|
| `GET /` | — | responsywna strona (telefon/panel domowy) |
| `GET /api/power/status` | view | status ze świeżością/łącznością |
| `POST /api/session` | token roli | wymiana tokenu na sesję |
| `DELETE /api/session` | sesja | odwołanie własnej sesji |
| `DELETE /api/sessions` | admin | odwołanie wszystkich sesji |
| `POST /api/power/wake` | wake | wybudzenie ze STANDBY |
| `POST /api/power/shutdown` | shutdown | kontrolowane wyłączenie |
| `POST /api/power/restart` | shutdown | shutdown + boot (DISARMED) |
| `GET /api/power/schedule` | view | harmonogram wake |
| `POST /api/power/schedule` | admin | zapis harmonogramu wake |
| `GET /api/power/events` | view | dziennik zdarzeń (bez sekretów) |
| `POST /api/admin/revoke` | admin | odwołanie sesji/klucza roli |

Komendy POST (poza sesją): JSON z `nonce`, `ts`, opcjonalnie
`idempotency_key`. Panel operatora wystawia te same komendy pod
`/api/power/*` (rola operator; DEMO mock, REAL 503 do czasu
konfiguracji) oraz status w `GET /api/status` (pole `power`).

## Testy

```bash
python3 tests/test_power.py
```

Pokrywa m.in.: wake i brak ARM po boot, replay/duplikat, zerwanie
łącza i stale status, timeouty startu/wyłączenia bez odcięcia
zasilania, niskie napięcie, zanik/odzyskanie prądu bez autostartu,
restart w ruchu odrzucony, harmonogram w czuwaniu, uprawnienia ról,
sesje/odwołania/limit prób/allowlistę oraz demo/real separation.
Fizyczne testy stanowiskowe: `hardware/POWER_SCHEMAT.md`.
