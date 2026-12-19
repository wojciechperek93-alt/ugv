# Końcowy test Nav2 NavigateToPose (dane syntetyczne)

Jednorazowy test programowy Q2: aktywny Nav2 na syntetycznej
mapie/TF/skanie/masce keepout, bez fizycznego pojazdu i bez jazdy.

## Pliki

- `synthetic_node.py` — wirtualny pojazd: TF map→odom→base_footprint
  →base_link, `/scan` 5 m, `/odom_filtered`, status/bateria; całkuje
  `/cmd_vel` (start 0,0).
- `generate_maps.py` — mapa x[-2,10] y[-3,3] i maska keepout zgodna
  z geofence (-1,-2)-(7,2) jako PGM P2 + YAML.
- `nav2_params_e2e.yaml` — produkcyjne parametry Nav2 z jawnymi
  pluginami i prędkością testową 0.5 m/s.
- `launch/nav2_e2e.launch.py` — map_server + węzeł syntetyczny +
  produkcyjny `navigation.launch.py` (mode=none, keepout
  potwierdzona maską syntetyczną).
- `run_test.py` — klient akcji i kryteria PASS/FAIL.
- `run_nav2_e2e.sh` — całość: build (jeśli trzeba), mapy, launch,
  test, sprzątanie. Exit code 0=PASS, 1=FAIL.
- `../../docs/nav2-e2e-workflow.yml` — gotowy workflow GitHub
  Actions do skopiowania przez UI (patrz niżej).

## Kryteria PASS (wszystkie)

1. Lifecycle `bt_navigator`, `controller_server`, `planner_server`
   w stanie `active`.
2. Akcja `navigate_to_pose` dostępna i cel (3,0) przyjęty.
3. `/cmd_vel` niezerowe z dodatnią składową w stronę celu.
4. Akcja `SUCCEEDED` w 120 s i pozycja końcowa ≤0.5 m od celu.

Inaczej FAIL z wypisaną przyczyną (np. lifecycle nieaktywne, cel
odrzucony, brak cmd_vel, ABORTED/TIMEOUT, za daleko od celu).
Bramki geofence/keepout nie są wyłączane — cel i maska są zgodne.

## Uruchomienie lokalne / na SBC

```bash
source /opt/ros/jazzy/setup.bash
bash tests/nav2_e2e/run_nav2_e2e.sh
```

## Uruchomienie w GitHub Actions (instrukcja dla Wojtka)

Integracja Muse nie ma uprawnienia `workflows`, więc plik
workflow trzeba utworzyć ręcznie przez interfejs GitHuba:

1. W repozytorium `wojciechperek93-alt/ugv` wybierz gałąź
   `nav2-e2e-workflow` (albo `main` po ewentualnym scaleniu PR).
2. **Add file → Create new file**, nazwa dokładnie:
   `.github/workflows/nav2-e2e.yml`
3. Wklej całą treść pliku `docs/nav2-e2e-workflow.yml` z tej
   gałęzi i zatwierdź (**Commit changes**).
4. Zakładka **Actions → „Nav2 E2E (syntetyczny)” → Run workflow**
   (gałąź jak wyżej). Push na gałąź `nav2-e2e-workflow` też
   uruchamia test automatycznie.
5. Wynik: zielony przebieg = **PASS** (w logu kroku testu
   `NAV2 E2E: PASS`), czerwony = **FAIL** (w logu
   `NAV2 E2E: FAIL — <przyczyna>`; pełny log launch w artefakcie
   `nav2-e2e-logi` na stronie przebiegu).
