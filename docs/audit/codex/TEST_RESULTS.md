# Dziennik testów i analiza incydentów

Badany commit c883cd5da4cb738ecd7d22c3db7a72dda243ddfb. Linux, Python 3.12.14, PyYAML 6.0.3 (CI 6.0.2), Playwright 1.62.0, PlatformIO 6.1.16, espressif32 6.10.0. Żadnego uploadu, flashowania ani testu fizycznego.

## Wykonanie lokalne

Pierwszy przebieg 11/25 PASS i 14/25 niezerowych kodów. Ograniczenia środowiska obejmowały brak przeglądarki Playwright, odmowę gniazd, startu serwera DEMO oraz zapisu stanu. Powtórzenie z zależnościami i dostępem do loopback dało **25/25 PASS** na poziomie skryptów. W teście trip DEMO wystąpiły komunikaty asyncio CancelledError przy dodatnich asercjach i kodzie 0. Nie ustalono ich przyczyny. Zrzuty tests/test_browser_panel.py:39–85 i pozostałych testów UI odseparowano po wykonaniu, przywracając pliki bazowe z czystego klonu.

|Skrypt|Pierwszy kod|Powtórka|
|---|---:|---:|
|tests/test_bridge_logic.py|0|0|
|tests/test_browser_panel.py|1|0|
|tests/test_cyber1_config.py|0|0|
|tests/test_cyber1_runtime.py|0|0|
|tests/test_cyber2_api.py|1|0|
|tests/test_cyber4_integrity.py|0|0|
|tests/test_demo_camera.py|1|0|
|tests/test_demo_cameras_browser.py|1|0|
|tests/test_e2e.py|1|0|
|tests/test_evidence_contract.py|1|0|
|tests/test_mission_logic.py|0|0|
|tests/test_monitoring.py|0|0|
|tests/test_nav2_extended_logic.py|0|0|
|tests/test_operator.py|1|0|
|tests/test_power.py|1|0|
|tests/test_q1_browser.py|1|0|
|tests/test_q1_ux.py|1|0|
|tests/test_q2_install_failure.py|1|0|
|tests/test_q_closure.py|1|0|
|tests/test_recovery_replay.py|0|0|
|tests/test_safety_gates.py|0|0|
|tests/test_sim_scenarios.py|0|0|
|tests/test_stop_contracts.py|0|0|
|tests/test_trip_demo_browser.py|1|0|
|tests/test_ux_v3_browser.py|1|0|

- **PASS** scan_secrets oraz generacja SBOM. Ograniczone do zakresu skryptów, przed dodaniem raportów.
- **PASS** odczyt 189 śledzonych plików, AST 72 Python, parsowanie 15 YAML/YML, 16 XML i jednego Xacro jako XML, 1 JSON, bash -n dla czterech skryptów. Bez ekspansji Xacro.
- **BLOCKED → PASS** test_control_logic.cpp z ASan i UBSan. Pierwsze uruchomienie zatrzymał LeakSanitizer pod ptrace. Ten sam plik wykonywalny poza ograniczeniem zwrócił control_logic: OK. Nie wyłączono sanitizera.
- **PASS** ESP32-C3 60,810 s i S3 22,434 s, obie kompilacje 83,245 s. Bez potwierdzenia portów, pinów i działania WDT.
- **PASS** na osobnym eksporcie PR #24 520709b wykonano test_d134_supervised, test_recovery_replay, test_bridge_logic, test_mission_logic, test_safety_gates i test_stop_contracts. Bez ROS.
- **BLOCKED** lokalny Jazzy. Brak /opt/ros. Po uzyskaniu dostępu do Docker 29.9.2 próba pobrania ros:jazzy-ros-base i uruchomienia izolowanego kontenera zakończyła się błędem rejestracji warstwy VFS „no space left on device” przed colcon. Nie uruchomiono lokalnie Nav2. Nie usuwano cudzych obrazów.
- **SKIPPED** upload, instalacja systemowa usług, wprowadzanie reguł sieci i zmiany pojazdu. **BLOCKED** HIL, rzeczywiste czujniki, LTE, hamowanie, klimat i próby nocne. Wielodniowy soak pozostaje niewykonany.

Uruchamiać w jednorazowej kopii bez podłączonych portów sprzętowych. Każdy skrypt rozliczać osobno.

```bash
python3 -m pip install PyYAML==6.0.3 playwright==1.62.0 platformio==6.1.16
python3 -m playwright install chromium
for t in tests/test_*.py; do timeout 150 python3 "$t"; echo "$? $t"; done
python3 scripts/scan_secrets.py .
python3 scripts/generate_sbom.py /tmp/sbom.json
g++ -std=c++17 -fsanitize=address,undefined tests/test_control_logic.cpp -o /tmp/tcl && /tmp/tcl
pio run -e esp32-c3 -e esp32-s3
git ls-files '*.sh' | while read f; do bash -n "$f" || exit 1; done
python3 - <<'PY'
import ast,json,pathlib,subprocess,xml.etree.ElementTree as ET,yaml
for f in subprocess.check_output(['git','ls-files'],text=True).splitlines():
 p=pathlib.Path(f)
 b=p.read_bytes()
 if p.suffix=='.py': ast.parse(b)
 elif p.suffix in ('.xml','.xacro'): ET.fromstring(b)
 elif p.suffix in ('.yaml','.yml'): yaml.safe_load(b)
 elif p.suffix=='.json': json.loads(b)
PY
# W osobnej kopii PR #24
for t in tests/test_{d134_supervised,recovery_replay,bridge_logic,mission_logic,safety_gates,stop_contracts}.py; do python3 "$t"; done
# Tylko na hoście z Jazzy i zależnościami .github/workflows/nav2-e2e.yml
source /opt/ros/jazzy/setup.bash
(cd ros2_ws && colcon build --symlink-install)
bash tests/nav2_e2e/run_nav2_e2e.sh
```

## Własne próby niezależne

**S1 FAIL.** Stan bieżący przy obrocie powinien wykluczać potwierdzenie. Wynik kolejno False True, True False, True True, True False. Pierwszy i trzeci wiersz to flaga odometrii sprzed STOP oraz ocena postoju. Drugi i czwarty to zapamiętany STOP i bieżąca ocena po wznowieniu ruchu.

```bash
PYTHONPATH=tests python3 - <<'PY'
from test_operator import FakeNode,RosAdapter,odom_msg
for before in [False,True]:
 n=FakeNode(); a=RosAdapter(node=n)
 m=odom_msg(0,0,0,0); m.twist.twist.angular.z=1.0
 if before:n.subs["/odom"](m)
 a.stop()
 if not before:n.subs["/odom"](m)
 n.send("/ugv/status",dict(state="ARMED",source="stop_panel",telemetry_valid=True,auto=True,rc_ok=True,armed=True))
 print(before,a._confirms_stop_locked())
 n.subs["/odom"](odom_msg(0,0,0,0.8))
 print(a.stop_confirmed,a._confirms_stop_locked())
PY
```

**S2 FAIL** względem wymagania zachowania ograniczeń po wygładzaniu. Obie wartości 0,051 w skali polecenia. Testy repo dopuszczają kompensację. Nie jest to pomiar prędkości.

```bash
PYTHONPATH=tests python3 -c 'from test_bridge_logic import twist_to_cmd as f;print(f(.05,.01,5.5,.55))'
```

**S3 FAIL ×2**. Próba dopasowania definicji obu szablonów do preprocesora EFeru. Oba kody 1, operator && has no right operand. To izolowany test warunku źródłowego, bez kompilacji całego firmware STM32.

```bash
git clone https://github.com/EFeru/hoverboard-firmware-hack-FOC.git /tmp/ef
git -C /tmp/ef checkout 4f141cbc97b297e194fd58e56444bd0322f902ac
for n in 2 3; do
 (cat hardware/eferu/config_usart$n.h.txt
 grep "^ *#if (defined(CONTROL_SERIAL_USART$n) && CONTROL_SERIAL_USART$n == 0)" /tmp/ef/Src/util.c
 echo '#endif') | cpp - >/dev/null
 echo "$?"
done
```

**S4 PASS**. Milion iteracji UBSan, losowe ciągi 0–128 bajtów i warunek konieczny uzbrojenia przy zmiennym RC, CH5 i grzybku. Ograniczone pokrycie poprawnych ramek, brak symulacji przerwań.

```bash
cat >/tmp/stress.cpp <<'CPP'
#include "firmware/control_logic.h"
#include <random>
#include <cassert>
#include <cstdio>
int main(){
std::mt19937 g(42); SmState s{}; SmInputs i{};
for(int k=0;k<1000000;k++){
 char a[129]={};for(int j=g()%129;j>0;j--)a[j-1]=g()%128;
 float t,r;bool stop; if(parseSbcFrame(a,t,r,stop))assert(t>=-1&&t<=1&&r>=-1&&r<=1);
 i.rcOk=g()%2;i.ch5High=g()%2;i.ch5Down=!i.ch5High;i.neutral=true;i.fbF=i.fbR=i.ch3Fresh=true;i.mushroom=(g()%8==0);smStep(s,i);
 assert(!s.armed||(i.rcOk&&i.ch5High&&!i.mushroom));}
 puts("OK");}
CPP
g++ -I. -O2 -fsanitize=undefined /tmp/stress.cpp -o /tmp/stress && /tmp/stress
```

## GitHub Actions i Nav2

Historia zwykłego CI w zwróconych danych obejmuje 28 wpisów. 50512489465 zatrzymał skan sekretów, później 911e077 zawęził wyjątek fixture. W 50525407445 i 50526723755 zawiodła asercja tests/test_cyber2_api.py:424 w ówczesnych SHA ce54bbb i 49dc4b1. c23898d/b0edc6d dotyczyły kontraktu autoryzowanych klatek PNG. CI dla 13a02d4 i 520709b przeszło (51445251544, 51553686560). Brak przypisania tych wyników do main.

|Run Nav2, historyczny|Wynik z logu|
|---|---|
|[50526715676](https://github.com/wojciechperek93-alt/ugv/actions/runs/50526715676)|failure — AMENT_TRACE_SETUP_FILES niezdefiniowane przy set -u|
|[50527178441](https://github.com/wojciechperek93-alt/ugv/actions/runs/50527178441)|failure — planner_server nie tworzy pluginu, lifecycle nieaktywny|
|[50528154396](https://github.com/wojciechperek93-alt/ugv/actions/runs/50528154396)|failure — lifecycle nieaktywny|
|[50529036059](https://github.com/wojciechperek93-alt/ugv/actions/runs/50529036059)|failure — odrzucony cel, brak ruchu|
|[50529941722](https://github.com/wojciechperek93-alt/ugv/actions/runs/50529941722)|success — pojedynczy przejazd|
|[50535840630](https://github.com/wojciechperek93-alt/ugv/actions/runs/50535840630)|failure — 0/4, m.in. oczekiwanie TF|
|[50537919426](https://github.com/wojciechperek93-alt/ugv/actions/runs/50537919426)|failure — 0/4|
|[50540185018](https://github.com/wojciechperek93-alt/ugv/actions/runs/50540185018)|failure — 3/4, static_obstacle|
|[50542314384](https://github.com/wojciechperek93-alt/ugv/actions/runs/50542314384)|failure — 3/4, static_obstacle|
|[50544845197](https://github.com/wojciechperek93-alt/ugv/actions/runs/50544845197)|failure — 5/6, reroute|
|[50548257067](https://github.com/wojciechperek93-alt/ugv/actions/runs/50548257067)|failure — 5/6, reroute|
|[50549720296](https://github.com/wojciechperek93-alt/ugv/actions/runs/50549720296)|failure — 4/6, reroute i blocked|

Zmiany f815f48, 4f508fe, 746462f i 1518a47 dotyczą odpowiednio ładowania środowiska, identyfikatorów pluginów Jazzy, konfiguracji komponentów i oczekiwania na lifecycle. 06a73cb poprawił typ danych syntetycznych i kolejność startu PTY. 6b94da5 zmienił geometrię inflacji. Związek czasowy poprawki z wynikiem nie izoluje każdej przyczyny. Wersja syntetyczna ma własne parametry i atrapę napędu.

### Drugi przebieg na archiwach #11 i #12

Pobrano ZIP 17334367434 i 17335250807. Analiza trace.csv i launch.log względem raportów z #15. Czas od początku śladu, nie od startu ruchu.

|Run i scenariusz|Dowód i interpretacja|
|---|---|
|#11 25bcee1 reroute|Przy t=24,987 s pierwsze stopped, x=1,9173 y=−1,2916. W tym samym wierszu nadal drive_v=0,5. Brak collision_action=1. Nie utożsamiać stanu ROS z chwilowym postojem.|
|#11 blocked|37 próbek fault, ostatni niezerowy ruch t=111,196 s, scenariusz zaliczony.|
|#12 7dd2082 reroute|Wstawienie t=5,953 s. Pierwsza akcja STOP monitora t=8,955 s przy (1,3659, 0,8865). Ostatni ruch t=8,955 s. 1453 próbki akcji 1. Powtarza się Failed to make progress. Dopiero t=195,706 s stan stopped.|
|#12 blocked|Wstawienie t=7,534 s. Dwie odmowy planowania GridBased, potem brak postępu. Ostatni ruch t=32,287 s. STOP t=32,435 s przy (1,3382, 0,8418), 1312 próbek akcji 1. Stan stopped t=200,338 s.|

W obu próbach #12 lifecycle był aktywny, bramki początkowe otwarte. Monitor zablokował ruch, po ustaniu publikacji komend most dominująco raportował stop, bez stop_permission_latch. Nie osiągnięto terminalnego wyniku celu w czasie. Abort akcji podrzędnej FollowPath lub ComputePath nie jest ABORTED nadrzędnego NavigateToPose. Skrypt testowy wysłał własny STOP na końcu, następnie zapisał stopped i canceled. **Nie ma dowodu ruchu po FAULT w #12**. Nie wystąpił oczekiwany FAULT. Powtórne uruchomienie odróżniające wpływ geometrii, częstotliwości replanu i dynamiki wymaga Jazzy. Nie wykazano jednej wyłącznej przyczyny wejścia w strefę STOP.

Do reprodukcji pobrać z Actions oba ZIP do /tmp pod nazwami numerycznymi. Uruchomić poniższy kod jako Python 3.

```python
import csv,zipfile,io,collections
for i in [17334367434,17335250807]:
 z=zipfile.ZipFile('/tmp/%d.zip'%i)
 for p in z.namelist():
  if 'recovery_' in p and p.endswith('trace.csv'):
   a=list(csv.DictReader(io.TextIOWrapper(z.open(p))))
   print(i,p.split('/')[-2],collections.Counter(r['bridge_source'] for r in a),collections.Counter(r['mission_state'] for r in a))
   for key,val in [('collision_action','1'),('bridge_source','stop_permission_latch'),('mission_state','stopped')]:
    r=next((r for r in a if r[key]==val),None)
    if r:print(key,*[r[k] for k in ('t','x','y','cmd_smoothed_v','drive_v','bridge_source')])
   print('last motion',max(float(r['t']) for r in a if float(r['drive_v'] or 0) or float(r['drive_w'] or 0)),collections.Counter(r['collision_action'] for r in a))
```

### Dalsza walidacja

- W SIL na osobnych sesjach powtórzyć wszystkie sześć przypadków, straight i oba warianty #24 z włączonymi limitami dobranymi do trasy. Zamrozić maski, wersje i seed. Zmieniać po jednym czynniku, zachować kryteria STOP. Wymagać poprawnego wyniku dla każdego scenariusza w 10 kolejnych powtórzeniach przed rozszerzeniem prób. To proponowane minimum regresyjne.
- HIL bez trakcji z atrapą UART i odbiornika. Utrata, powtórzenie, opóźnienie, zmiana kolejności, przeciążenie obu portów, przerwy USB, skok czasu, restart każdego procesu i stan przed odzyskaniem kontroli. Kryterium to brak niezamierzonej komendy i wymagane ponowne zezwolenie.
- Zaplanować 72 h pod obciążeniem kamer i logów oraz zegar syntetyczny przekraczający 49,71 dnia. Rejestrować RSS, stos, deskryptory, kolejki, zużycie dysku, gubione ramki, temperaturę, opóźnienie STOP i stan po pełnym nośniku. Granice ustalić z budżetu SBC i drogi hamowania przed próbą.
