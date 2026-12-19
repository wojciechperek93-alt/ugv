# Testy Nav2 NavigateToPose (dane syntetyczne)

Aktywny Nav2 na syntetycznej mapie/TF/skanie/masce keepout, bez
fizycznego pojazdu i bez jazdy. Historyczny przejazd prosty Q2
(start (0,0), cel (3,0), pusta mapa) pozostaje ważny i jest dostępny
przez `NAV2_E2E_MODE=straight`; nie jest ponownie otwierany.

Domyślnie `run_nav2_e2e.sh` wykonuje jednorazową weryfikację sześciu
rozszerzonych scenariuszy, każdy na świeżym launchu i osobnej domenie
DDS, z osobnym PASS/FAIL. Spójny model syntetyczny: promień pojazdu
0,30 m wspólny dla bramki misji, `robot_radius` kosztmap i oceny
całego śladu, margines geofence 0,50 m, geofence (-1,-2,4)-(7,2,4),
więc bramka dopuszcza środek w x[-0,2,6,2], y[-1,6,1,6]; maska
keepout jest odsunięta od geofence o margines (+ zapas śledzenia
0,20 m w y), więc twarda granica planowania środka to y[-1,4,1,4]
wewnątrz bramki. Inflation 0,70 m daje nominalny korytarz
y=±1,15 m (zapas planowania 0,25 m, bramki 0,45 m) i przekracza
zasięg narożnika PolygonStop 0,64 m.
Kryterium całego śladu wymaga dodatniego zapasu względem bramki
(promień + margines), nie tylko braku przecięcia keepout:

1. **turn90** — start (1,-1, yaw 0), cel (1,1, yaw 90°): niezerowe
   `angular.z`, zmiana yaw ≥1.2 rad, NavigateToPose SUCCEEDED,
   błąd pozycji ≤0.5 m i orientacji ≤0.4 rad.
2. **static_obstacle** — przeszkoda (1.8,-0.45)-(2.2,0.45) na prostej
   (0,0)→(4,0), ta sama geometria w mapie statycznej i raycaście
   `/scan`; rzeczywista trajektoria musi objechać przeszkodę bez
   przecięcia obrysu (koło r=0.3 m z parametrów testowych) i keepout,
   SUCCEEDED i ≤0.5 m. Sam plan nie zalicza testu.
3. **sudden_obstacle** — przeszkoda (1.55,-0.65)-(1.85,0.65) pojawia
   się w skanie dopiero w ruchu przy x≥1.0 m. Wymagane: stan STOP
   collision_monitor, zerowy `cmd_vel` na jego wyjściu przy niezerowym
   wejściu, brak przecięcia obrysu, pauza misji po zdarzeniu
   `obstacle`, a po usunięciu przeszkody brak samoczynnego wznowienia
   (misja nadal paused, brak ruchu i napędu przez 5 s). Krok syntetyka
   0.05 s, skan 10 Hz; miary nie mówią nic o drodze hamowania REAL.
4. **patrol** — trzy niekolinearne waypointy (2,1), (4,-1), (5.5,1)
   przez istniejący tor misji: potwierdzenia w kolejności, co najmniej
   3 NavigateToPose SUCCEEDED, zakończenie misji i zero napędu.
5. **recovery_reroute** — start/cel (0,0,35)→(4,0,35), centralna
   przeszkoda w mapie; po wejściu pojazdu w górny korytarz
   (y≥0,72) skan ujawnia blokadę górnego korytarza do granicy
   geofence. Wymagane: rzeczywista zmiana strony na dolny korytarz
   (min y≤-0,8 po blokadzie), przeplanowanie przed STOP
   collision_monitor i naruszeniem bramki, SUCCEEDED, ≤0,5 m i
   zero napędu. Cofanie nie jest wymuszane geometrią kołowego
   skid-steer; ślad zapisuje `min_drive_v_mps`/`min_cmd_v_mps`,
   więc ewentualny BackUp byłby widoczny jako ujemna prędkość
   rzeczywistego toru mocka.
6. **recovery_blocked** — jak wyżej, ale skan zamyka oba
   korytarze. Wymagane: bounded FAULT po NavigateToPose ABORTED,
   brak SUCCEEDED, zero napędu, brak ruchu/samoczynnego
   wznowienia przez 5 s po FAULT i brak dojścia do STOP.

Scenariusze rozszerzone używają prawdziwego toru
Nav2 → collision_monitor → `/cmd_vel` → `ugv_bridge` → PTY →
`MockEsp32` (`sim/mock_esp32.py`) oraz węzła misji z włączonymi
bramkami geofence/skan/energia. Most egzekwuje bramkę AUTO i zatrzask
STOP; mock egzekwuje armed/RC/AUTO, PATROL_LIMIT i timeout SBC.
Status/baterię publikuje most na podstawie telemetrii mocka
(40.2 V, profil 10S). Keepout i collision_monitor nie są wyłączane.
`testdeps/serial.py` jest wyłącznie testowym transportem POSIX tty,
bo workflow nie instaluje pyserial; logika mostu jest produkcyjna.

## Pliki

- `scenarios.py` — definicje scenariuszy, geometria, raycast,
  kryteria PASS/FAIL i generator mapy SVG z rzeczywistego śladu.
- `synthetic_node.py` — wirtualny pojazd: TF, raycast `/scan`,
  `/odom_filtered`, przeszkoda nagła, MockEsp32 przez PTY.
- `generate_maps.py` — mapa x[-2,10] y[-3,3] z przeszkodami
  statycznymi scenariusza i maska keepout zgodna z geofence
  (-1,-2)-(7,2) jako PGM P2 + YAML.
- `nav2_params_e2e.yaml` — parametry Nav2 z jawnymi pluginami,
  collision_monitor i prędkością testową 0.5 m/s.
- `launch/nav2_e2e.launch.py` — map_server + węzeł syntetyczny +
  produkcyjny `navigation.launch.py` (mode=none, keepout
  potwierdzona maską syntetyczną); scenariusz dokłada misję i most.
- `run_extended.py` — klient/recorder scenariuszy, raporty i summary.
- `run_test.py` — historyczny klient przejazdu prostego Q2.
- `run_nav2_e2e.sh` — całość: build (jeśli trzeba), mapy, launche,
  testy, sprzątanie. Exit code 0=PASS, 1=FAIL.
- `../../docs/nav2-e2e-workflow.yml` — kopia workflow GitHub Actions.

## Dowody

Artefakty trafiają do `ros2_ws/log/nav2_extended/` (istniejący workflow
zbiera `ros2_ws/log/` oraz `/tmp/nav2_e2e_launch.log`, więc nie trzeba
modyfikować pliku workflow):

- `summary.md` / `summary.json` — osobny status każdego scenariusza;
- `<scenariusz>/report.md` / `report.json` — kryteria i miary;
- `<scenariusz>/trace.csv` — czas, x/y/yaw, cmd_vel wejście/wyjście
  collision_monitor, stan misji i napędu;
- `<scenariusz>/map.svg` — rzeczywista trajektoria, przeszkody,
  keepout/geofence, strefy slow/stop, wykres cmd_vel i miejsca stopu;
- `<scenariusz>/launch.log` — pełny log ROS.

Samo przygotowanie harnessu nie jest PASS. Wynik istnieje dopiero po
przebiegu na runnerze ROS 2 Jazzy. Wynik syntetyczny nie jest
deklaracją gotowości fizycznego pojazdu do jazdy.

## Uruchomienie lokalne / na SBC

```bash
source /opt/ros/jazzy/setup.bash
bash tests/nav2_e2e/run_nav2_e2e.sh
# historyczny przejazd prosty:
NAV2_E2E_MODE=straight bash tests/nav2_e2e/run_nav2_e2e.sh
```

## Uruchomienie w GitHub Actions

Workflow `.github/workflows/nav2-e2e.yml` istnieje już na `main` i
wywołuje `bash tests/nav2_e2e/run_nav2_e2e.sh`, więc scenariusze
rozszerzone nie wymagają edycji pliku workflow ani zmiany uprawnień.
Jedyna czynność w UI: **Actions → „Nav2 E2E (syntetyczny)” →
Run workflow → gałąź `nav2-extended-scenarios` → Run workflow**.
Zielony przebieg = PASS wszystkich sześciu scenariuszy; czerwony =
FAIL co najmniej jednego, z osobnymi statusami w logu i artefakcie
`nav2-e2e-logi`.
