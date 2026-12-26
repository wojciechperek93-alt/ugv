# Centrum operatorskie UGV (M4)

Działający panel ścienny (kiosk) / telefon / PC — jeden serwer Python
stdlib, bez zależności, responsywny UI.

## Uruchomienie
```bash
python3 operator/server.py            # DEMO: mock protokołu, działa od razu
python3 operator/server.py --real     # REAL: ROS 2 przez ros_adapter.py
```
Domyślny bind: `127.0.0.1:8080` (demo i real). Konfiguracja bindu:
`--host/--port` > `UGV_OPERATOR_HOST/UGV_OPERATOR_PORT` > domyślny.
Opcjonalnie `--data <plik>` / `UGV_OPERATOR_DATA` (config panelu) oraz
`--events-db <plik>` / `UGV_OPERATOR_EVENTS_DB` (SQLite zdarzeń).

### Autoryzacja tokenem
```bash
UGV_OPERATOR_TOKEN=<sekret> python3 operator/server.py --real --host 0.0.0.0
```
- Z ustawionym `UGV_OPERATOR_TOKEN` całe `/api/*` wymaga nagłówka
  `X-UGV-Token: <sekret>` (albo `Authorization: Bearer <sekret>`);
  brak/zły token = HTTP 403. W UI token wpisuje się w Ustawieniach —
  trzymany jest tylko w `sessionStorage` karty, nie na serwerze.
- Bez tokenu serwer wolno bindować **tylko na loopback** (demo i real);
  bind poza loopback bez tokenu = odmowa startu. Demo bez tokenu działa
  więc wyłącznie lokalnie, a dostęp z LAN/kiosku wymaga tokenu.
- **Nie wystawiaj panelu do internetu** — dostęp tylko LAN/VPN (WireGuard).

## Kontrakt real: panel -> ROS 2 -> ESP32
Panel (`operator/ros_adapter.py`) subskrybuje stan i publikuje komendy;
niczego nie wymyśla — brak świeżych danych = `unavailable`.

| Kierunek | Temat | Typ | Treść |
|---|---|---|---|
| most -> panel | `/ugv/status` | `std_msgs/String` JSON | `{state, source, stop_reason, armed, auto, rc_ok, ...}`; **brak pola `rc_ok` = False** |
| most -> panel | `/odom` | `nav_msgs/Odometry` | pozycja x/y/yaw + prędkość (mapa) |
| most -> panel | `/battery_state` | `sensor_msgs/BatteryState` | `percentage` 0..1 |
| misja -> panel | `/ugv/mission_status` | `std_msgs/String` JSON | `{state, waypoint_index, waypoints_total, current, waypoints?}` |
| percepcja/misja -> panel | `/ugv/events` | `std_msgs/String` JSON | `{kind\|type\|label, msg\|message}` |
| panel -> most | `/cmd_vel_teleop` | `geometry_msgs/Twist` | teleop deadman (priorytet nad Nav2, timeout mostu) |
| panel -> misja | `/ugv/mission_cmd` | `std_msgs/String` JSON | `{"action": "start\|pause\|resume\|stop\|cancel\|waypoints", "waypoints": [[x,y,yaw],...], "source": "operator_panel", "ts": ...}` |
| panel -> most | `/ugv/stop_cmd` | `std_msgs/String` JSON | `{"stop": true\|false, "source": "operator_panel", "ts": ...}` |

Wymagania wobec węzłów ROS (poza panelem): węzeł misji wykonuje akcje
z `/ugv/mission_cmd` (JSON, w tym `cancel` = anulowanie i `waypoints` =
nowa trasa) i potwierdza je zmianą `/ugv/mission_status`; most honoruje
`/ugv/stop_cmd` jako zatrzask `stop=1` do ESP32 blokujący także
`/cmd_vel` z Nav2, do czasu `{"stop": false}`. Panel deklaruje tylko
publikację komendy (`awaiting_confirmation`), nie docelowy stan misji.

`POST /api/mission` działa w real przez adapter (nie 501):
`start/pause/resume/stop/cancel` oraz `waypoints` (trasa z formularza
w zakładce Misje). Bez ROS 2 komendy zwracają 503, a status
`available: false`.

## Widoki
Status (stan, bateria, prędkość, tryb, przyczyna stopu, potwierdzenie
STOP), mapa canvas z pozycją pojazdu i trasą, kamery (URL
MJPEG/RTSP-proxy w Ustawieniach), sterowanie teleop deadman, misje
patrolowe (start/pauza/wznów/stop/anuluj + formularz waypointów),
harmonogramy, zdarzenia, ustawienia (w tym token). Formularze nie są
przebudowywane przy odświeżaniu co 1 s, więc wpisywany tekst nie znika;
błędy HTTP (403/501/503/409) pokazują komunikat błędu i nigdy nie są
deklarowane jako sukces.

## Bezpieczeństwo
- Teleop tylko przy aktywnym RC (`rc_ok` ze świeżego `/ugv/status`
  mostu; brak pola/stary status = False) — inaczej HTTP 403. Komenda
  zero (puszczenie przycisku) nigdy nie jest blokowana.
- Deadman UI: jeden globalny timer; przełączenie zakładki, przebudowa
  DOM, ukrycie/zamknięcie strony, utrata połączenia i błąd fetch
  czyszczą timer i wysyłają zero. Po stronie serwera/mostu komenda
  wygasa po 0,4 s bez odświeżenia.
- STOP panelu (przycisk „⛔ STOP panelu”): publikacja zera teleop +
  `/ugv/stop_cmd {"stop": true}` + pauza misji oraz zatrzask po stronie
  panelu/adaptera (teleop i start misji blokowane lokalnie). **To stop
  programowy przez sieć, nie E-STOP:** nie zastępuje fizycznego E-STOP
  (grzybek, osobna bramka sprzętowa), **nie zatrzymuje jazdy RC
  w MANUAL** (firmware czyta wtedy RC, `sbcStop` działa w AUTO)
  i bez łączności panel–pojazd nie działa wcale. W zagrożeniu: CH3
  albo grzybek. Odpowiedź: 200 = status potwierdził
  zatrzymanie, 202 = opublikowano, oczekiwanie na potwierdzenie
  w `/ugv/status` (source=stop / ESTOP / stop_reason, prędkość ~0),
  503 = nieopublikowano (zatrzask panelu i tak ustawiony).
- Reset STOP w real kasuje zatrzask dopiero po potwierdzeniu
  neutralnego stanu (świeży `/ugv/status`, brak aktywnego źródła
  komend, prędkość ~0, misja nie-running) i udanej publikacji
  `{"stop": false}`; inaczej HTTP 409 i zatrzask zostaje.
- Brak samowznowienia misji po STOP/awarii; start przy zatrzasku = 403.
- Monitoring i harmonogramy (M5) działają także w real: reguły statusu
  oraz start patrolu z harmonogramu przez `/ugv/mission_cmd`, nigdy przy
  zatrzasku STOP, niedostępnym pojeździe ani braku RC.
- Tryb real bez ROS 2 pokazuje `unavailable`, nie udaje danych.

## Testy
`python3 tests/test_operator.py` — serwer demo (endpointy, bramka RC,
deadman, STOP, misje, trasa) oraz regresje real na fake adapterze ROS:
403 bez tokenu, misja real przez `/ugv/mission_cmd`, zatrzask STOP
i reset po neutralnym stanie, `rc_ok` z braku pola, bind/token,
monitoring w real i logika deadman UI (node, jeśli dostępny).

## Q1: pulpit, alerty, diagnostyka, PTZ
- **Pulpit** (widok startowy, ekran ścienny): dostępność kamer, mapa
  z warstwą occupancy (`/map` OccupancyGrid przez `ros_adapter`,
  downsampling do ~160×160; demo: syntetyczna mapa oznaczona `demo`),
  pozycja/trajektoria/waypointy, misja, telemetria, alert — jeden widok.
  `GET /api/map` zwraca siatkę osobno od statusu 1 Hz.
- **Źródło danych** zawsze w nagłówku: `DEMO` / `REAL` / `NIEZNANY`
  (brak świeżego statusu w real = NIEZNANY, statusy po polsku).
  Telefon: zwarty układ, cele ≥52 px, STOP przyklejony na dole;
  tryb dzień/noc (preferencja lokalna), kontrast, aria, focus.
- **Globalny baner alert/critical** z każdej zakładki: klasa PL
  („Wykryto osobę"), czas, pewność/niepewność, lokalizacja/klatka albo
  „niedostępne", potwierdzenie/wyciszenie (trwałe, API ack), opcjonalny
  dźwięk; nie zasłania STOP i nie wywołuje automatycznych działań.
- **Diagnostyka** (`GET /api/diagnostics`, zakładka Diagnostyka):
  kamery+model, LiDAR, IMU, GNSS, płyty, RC, SBC, router, BMS/prąd,
  temperatury, dysk, świeżość, przyczyna blokady + podpowiedź.
  Brak czujnika = „brak danych" (nigdy OK). Dane real z
  `status.diagnostics` mostu i/lub `/diagnostics` (DiagnosticArray).
- **PTZ** konfiguracyjnie w Ustawieniach per kamera: typ `http`
  (szablon URL z `{action}/{pan}/{tilt}/{zoom}`) albo `onvif`
  (endpoint usługi PTZ + profil); `POST /api/ptz`,
  `GET /api/ptz/status` (realny probe), `GET /api/cameras` (probe URL
  kamer, cache 10 s). Poświadczenia tylko env `UGV_PTZ_USER` /
  `UGV_PTZ_PASSWORD`; URL z userinfo jest odrzucany.
- Testy Q1: `python3 tests/test_q1_ux.py` oraz przeglądarkowe
  `python3 tests/test_q1_browser.py` (Playwright; zrzuty DEMO
  `docs/ui/q1-*.png`).
