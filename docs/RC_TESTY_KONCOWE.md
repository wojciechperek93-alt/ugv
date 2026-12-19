# RC 1.0.0-rc2 — ostatnie testy przed zamknięciem etapu programowego

Data: 2026-12-19. Środowisko: Ubuntu 24.04, Python 3.12, Chromium
(Playwright), ROS 2 Jazzy zainstalowany czysto z repozytorium ROS.
Bez nowych funkcji; dwie naprawy wykryte testami (niżej).

## 1. Testy przeglądarkowe Playwright — ZALICZONE ✅

Playwright 1.66.1 + Chromium headless, żywy serwer panelu DEMO:

- `tests/test_browser_panel.py` — PASS (deadman: zwolnienie,
  przełączenie zakładki i offline zatrzymują pojazd; zrzuty docs/ui/).
- `tests/test_q1_browser.py` — PASS (pulpit ścienny, misja+trasa,
  globalny alert z innej zakładki, ack offline→resync, utrata sieci,
  diagnostyka, STOP niezasłonięty, telefon, dzień/noc; zrzuty
  docs/ui/q1-*.png).
- Naprawa testu: asercja „Kamera 1 niedostępna" była nieaktualna po
  wprowadzeniu kamer DEMO; teraz test wymaga oznaczonej SYMULACJI.

## 2. ROS 2 / colcon / Nav2 — ZALICZONE w zakresie środowiska ✅ / częściowo NIEWYKONANE

ZALICZONE:

- Czysta instalacja ROS 2 Jazzy (ros-base, Nav2, slam_toolbox,
  robot_localization, colcon) na Ubuntu 24.04.
- `colcon build` ros2_ws: **6/6 pakietów** (ugv_bridge,
  ugv_description, ugv_missions, ugv_navigation, ugv_perception,
  ugv_bringup).
- Bringup integracyjny: `ros2 launch ugv_bringup ugv.launch.py
  enable_navigation:=true enable_missions:=true nav_mode:=mapping`
  z mockiem ESP32 na wirtualnym porcie szeregowym: **19 procesów
  wystartowało, 0 umarło** (robot_state_publisher, ugv_bridge, EKF,
  slam_toolbox, keepout mask/info, controller/planner/bt_navigator,
  mission_node itd.).
- Fail-closed potwierdzony w runtime: bez potwierdzonej maski
  keepout Nav2 ma autostart=false i AUTO jest niedostępne.
- Naprawa wykryta testem: `robot_description` w
  description.launch.py wymagał ParameterValue(value_type=str),
  inaczej launch padał na parsowaniu YAML.

NIEWYKONANE (z przyczynami):

- Aktywacja lifecycle Nav2 i wysłanie celu NavigateToPose: wymaga
  potwierdzonej maski keepout, mapy, TF i skanu LiDAR — brak w tym
  środowisku (celowo fail-closed). Dodatkowo discovery DDS z CLI
  (`ros2 node list`) nie działa w piaskownicy (multicast), więc
  weryfikacja odbyła się przez logi launch.
- Pakiety `ros-jazzy-nav2-bringup`/`nav2-map-server` nie instalują
  się przez apt w tym środowisku (konflikt wersji bibliotek
  systemowych GraphicsMagick/libheif); do testu wydobyto je z .deb.
  Na czystym Ubuntu/SBC instalują się normalnie:
  `sudo apt install ros-jazzy-desktop ros-jazzy-nav2-bringup
  ros-jazzy-slam-toolbox python3-colcon-common-extensions python3-serial`
  potem `colcon build` w ros2_ws i launch jak wyżej z
  `keepout_confirmed:=true` po przygotowaniu maski posesji.

### Próba aktywnego NavigateToPose na danych syntetycznych (2026-12-19)

Wynik: **NIEWYKONANE** — przyczyna środowiskowa, udokumentowana
próbą, nie brakiem danych/bramek.

Przygotowano i zweryfikowano: ROS 2 Jazzy/Nav2 w lokalnym prefiksie,
colcon 6/6 pakietów, syntetyczna mapa occupancy x[-2,10] y[-3,3],
maska keepout zgodna z geofence (-1,-2)-(7,2) potwierdzona
(`keepout_confirmed:=true`, launch: „AUTO dozwolone”), węzeł
syntetyczny TF map→odom→base_footprint→base_link, /scan 5 m,
bateria 80%, /ugv/status, /odom_filtered, integracja /cmd_vel.
Węzły Nav2 i keepout startują (po uzupełnieniu bibliotek prefiksu
żaden proces nie umiera).

Bloker: piaskownica blokuje wysyłkę UDP (`PermissionError: Operation
not permitted` przy sendto unicast i multicast na 127.0.0.1), więc
discovery DDS nie działa w żadnym wariancie: multicast, FastDDS
Discovery Server 127.0.0.1:11811, unicast initialPeers ani sam
transport SHM (metatraffic discovery wymaga UDP). Węzły nie widzą
się nawzajem (`ros2 topic list` pusty poza /rosout), lifecycle
manager nie aktywuje Nav2, cel NavigateToPose nie dociera.
Bramki geofence/keepout/energii nie były wyłączane.

Instrukcja na SBC/PC (normalna sieć/loopback UDP): instalacja jak
wyżej, `colcon build`, syntetyka lub realne czujniki, launch
`ugv_navigation navigation.launch.py mode:=none
keepout_confirmed:=true keepout_mask_file:=<maska>` + mission_node
z geofence_polygon posesji, cel przez /ugv/mission_cmd
`{"action":"start","waypoints":[[x,y,yaw]]}` w geofence;
oczekiwane: aktywacja lifecycle, /cmd_vel, mission_done.

## 3. CI GitHub Actions — NIEWYKONANE ❌ (brak uprawnienia)

Próba pushu `.github/workflows/ci.yml` na rc-final przez integrację:
**403 Resource not accessible by integration** — aplikacja Muse
nie ma uprawnienia `workflows`. Workflow jest gotowy w
`docs/ci-workflow.yml` (wszystkie testy hosta, skan sekretów, SBOM,
C++ ASan/UBSan; testy przeglądarkowe oznaczone SKIP != PASS).

Instrukcja dla Wojtka (2 minuty w UI GitHub):
1. Repo → zakładka Actions → „set up a workflow yourself" albo
   Add file → Create new file: `.github/workflows/ci.yml`.
2. Wklej zawartość `docs/ci-workflow.yml` (bez komentarza na górze).
3. Commit. CI ruszy na push/PR; wynik w zakładce Actions.
Alternatywnie: Settings → Applications → Muse → nadaj uprawnienie
Workflows, wtedy aktywuję zdalnie.

## Podsumowanie

Etap programowy: testy przeglądarkowe i ROS 2/colcon/bringup
zaliczone na żywo; aktywacja Nav2 z celem, CI w Actions oraz testy
fizyczne/kalibracja pozostają otwarte z przyczyn środowiskowych
i sprzętowych — bez deklaracji gotowości do jazdy.
