#!/usr/bin/env python3
"""M3/Q3 bramki: geofence, lokalizacja/TF, skan, energia, bramka AUTO
mostu (audyt granic A3: stemple pomiarów, walidacja treści, fail-closed)."""
import math, pathlib, sys, time
ROOT=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/"ros2_ws/src/ugv_missions/ugv_missions"))
from mission_logic import Mission, State
from safety_gates import Geofence, SafetyGates, effective_require_gates

def scan(ranges=(2.0,)*11, **over):
    s={"ranges":list(ranges),"angle_min":-0.5,"angle_max":0.5,
       "angle_increment":0.1,"range_min":0.1,"range_max":12.0,
       "frame_id":"laser"}
    s.update(over); return s

def gates(now):
    g=SafetyGates(Geofence([(0,0),(20,0),(20,20),(0,20)],margin_m=0.5,vehicle_radius_m=0.45))
    g.update_tf(5,5,now,now); g.update_scan(scan(),now,stamp=now)
    g.update_energy(0.8,now,stamp=now)
    return g

def bridge_logic():
    src=(ROOT/"ros2_ws/src/ugv_bridge/ugv_bridge/ugv_bridge.py").read_text()
    ns={"math":math}
    exec(src[src.index("TELEMETRY_STATES"):src.index("class UgvBridge")],ns)
    return ns

def main():
    now=time.monotonic()
    # repro ChatGPT: cel 100000 bez obszaru nie startuje w REAL/AUTO
    m=Mission([(100000,100000,0)],gates=SafetyGates(),require_gates=True)
    assert m.start(operator=True) is False
    # cel poza obszarem / przy granicy (margines+obrys)
    g=gates(now); m=Mission([(19.8,10,0)],gates=g,require_gates=True)
    assert m.start(operator=True) is False
    # poprawna trasa startuje
    g=gates(now); m=Mission([(10,10,0)],gates=g,require_gates=True)
    assert m.start(operator=True) is True
    # utrata skanu w trakcie = kontrolowane zakończenie, brak auto-resume
    assert m.tick_gates(now+5) is False and m.state is State.STOPPED
    g.update_scan(scan(),now+6,stamp=now+6)
    g.update_tf(5,5,now+6,now+6); g.update_energy(0.8,now+6,stamp=now+6)
    assert m.state is State.STOPPED
    # skok pozycji zatrzymuje
    g=gates(now); m=Mission([(10,10,0)],gates=g,require_gates=True)
    assert m.start(operator=True)
    g.update_tf(15,15,now+0.5,now+0.5)
    assert m.tick_gates(now+0.5) is False
    # energia: niska / nieznana blokuje start; odzyskana nie wznawia sama
    g=gates(now); g.update_energy(0.1,now,stamp=now)
    m=Mission([(10,10,0)],gates=g,require_gates=True)
    assert m.start(operator=True) is False
    g.update_energy(None,now); assert m.start(operator=True) is False
    g.update_energy(0.9,now,stamp=now); assert m.state is State.IDLE
    assert m.start(operator=True) is True
    g.update_energy(0.05,now+1,stamp=now+1)
    assert m.tick_gates(now+1) is False and m.state is State.STOPPED
    # brak lokalizacji
    g=SafetyGates(Geofence([(0,0),(20,0),(20,20),(0,20)]))
    g.update_scan(scan(),now,stamp=now); g.update_energy(0.8,now,stamp=now)
    m=Mission([(10,10,0)],gates=g,require_gates=True)
    assert m.start(operator=True) is False

    # --- energia: kontrakt BatteryState.percentage 0..1 ---
    for bad in (200,2.0,1.01,-0.1,float("nan"),float("inf"),None,"0.8",True):
        g=gates(now)
        assert g.update_energy(bad,now,stamp=now) is False, bad
        assert g.check(now)[0] is False, bad
    g=gates(now); assert g.update_energy(1.0,now,stamp=now) and g.check(now)[0]
    g=gates(now); assert g.update_energy(0.3,now,stamp=now) and g.energy_ok(now)
    # stary stempel energii nie odświeża; brak stempla pomiaru (None) też nie
    g=gates(now)
    assert g.update_energy(0.9,now+20,stamp=now) is False
    assert g.energy_ok(now+20) is False
    g=gates(now)
    # jawny brak stempla pomiaru (zerowy stempel ROS z węzła) nie odświeża
    assert g.update_energy(0.9,now+5,stamp=None) is False
    assert g.update_scan(scan(),now+5,stamp=None) is False
    g=gates(now); g.update_energy(0.9,now+1,stamp=float("nan"))
    assert g.energy_ok(now+1) is True  # poprzedni świeży pomiar, nie odświeżony złym

    # --- TF: stary stempel nie odświeża lokalizacji ---
    g=gates(now)
    assert g.update_tf(5,5,now-10,now) is False       # stary TF, świeży odbiór
    assert g.localization_ok(now) is True             # poprzedni pomiar jeszcze świeży
    assert g.localization_ok(now+3) is False          # i starzeje się do blokady
    g=SafetyGates(Geofence([(0,0),(20,0),(20,20),(0,20)]))
    g.update_scan(scan(),now,stamp=now); g.update_energy(0.8,now,stamp=now)
    assert g.update_tf(5,5,now-10,now) is False
    assert g.check(now)[0] is False                   # nieaktualny TF = brak AUTO
    assert g.update_tf(5,5,None,now) is False
    assert g.update_tf(5,5,now+60,now) is False       # stempel z przyszłości
    assert g.check(now)[0] is False

    # --- skan: walidacja treści i stempla ---
    bad_scans=[scan(ranges=[]), scan(ranges=[float("nan")]*11),
               scan(ranges=[float("-inf")]*11), scan(ranges=[0.0]*11),
               scan(ranges=[-1.0]*11), scan(ranges=[True]*11),
               scan(ranges=[0.01]*11),
               scan(ranges=[99.0]*11), scan(ranges=[2.0]*5),
               scan(angle_increment=0), scan(angle_increment=-0.1),
               scan(angle_min=0.5,angle_max=-0.5), scan(range_min=-1),
               scan(range_max=0.05), scan(frame_id=""), scan(frame_id=None),
               scan(angle_min=float("nan")), None, {}]
    for bad in bad_scans:
        g=gates(now)
        assert g.update_scan(bad,now,stamp=now) is False, bad
        assert g.check(now)[0] is False, bad
    # sam czas odbioru (stary kontrakt) nie jest skanem
    g=gates(now); assert g.update_scan(now) is False and g.check(now)[0] is False
    # stary stempel skanu nie odświeża
    g=gates(now)
    assert g.update_scan(scan(),now+5,stamp=now) is False
    assert g.scan_ok(now+5) is False
    # oczekiwana rama skanu
    g=SafetyGates(Geofence([(0,0),(20,0),(20,20),(0,20)]),
                  expected_scan_frame="laser")
    assert g.update_scan(scan(frame_id="camera"),now,stamp=now) is False
    assert g.update_scan(scan(),now,stamp=now) is True

    # --- Codex 15: +Inf = brak odbicia (wolne daleko) ---
    inf=float("inf")
    # cały skan bez odbić (otwarta przestrzeń) otwiera bramkę
    g=gates(now)
    assert g.update_scan(scan(ranges=[inf]*11),now,stamp=now) is True
    assert g.check(now)[0] is True
    # mieszany: przeszkody + brak odbicia w reszcie sektora
    g=gates(now)
    assert g.update_scan(scan(ranges=[2.0,inf,inf,3.0]+[inf]*7),
                         now,stamp=now) is True
    assert g.scan_ok(now) is True
    # jedna zła próbka wśród +Inf nadal zamyka (fail-closed)
    for bad_v in (float("nan"),float("-inf"),0.0,-0.5,0.01,99.0,True,"2"):
        g=gates(now)
        assert g.update_scan(scan(ranges=[inf]*5+[bad_v]+[inf]*5),
                             now,stamp=now) is False, bad_v
        assert g.check(now)[0] is False, bad_v
    # zero zamyka też przy range_min == 0 (nie jest "wolne")
    g=gates(now)
    assert g.update_scan(scan(ranges=[0.0]*11,range_min=0.0),
                         now,stamp=now) is False
    assert g.check(now)[0] is False

    # --- Codex 15: utrata sektora wykrywana ---
    # sektor zniknął z ranges przy tym samym nagłówku kątów
    g=gates(now)
    assert g.update_scan(scan(ranges=[2.0]*6),now,stamp=now) is False
    assert g.check(now)[0] is False
    # sektor raportuje NaN zamiast pomiaru
    g=gates(now)
    assert g.update_scan(scan(ranges=[2.0]*6+[float("nan")]*5),
                         now,stamp=now) is False
    assert g.check(now)[0] is False
    # nagłówek zawężony do połowy zakresu (spójna liczba próbek)
    g=gates(now)
    assert g.update_scan(scan(ranges=[2.0]*6,angle_max=0.0),
                         now,stamp=now) is False
    assert g.check(now)[0] is False  # poprzedni pełny skan nie trzyma bramki
    # ten sam zakres, ale grubszy krok (mniej próbek na sektor)
    g=gates(now)
    assert g.update_scan(scan(ranges=[2.0]*6,angle_increment=0.2),
                         now,stamp=now) is False
    assert g.check(now)[0] is False
    # zakres przesunięty (sektor z przodu zamieniony na inny)
    g=gates(now)
    assert g.update_scan(scan(angle_min=-0.1,angle_max=0.9),
                         now,stamp=now) is False
    assert g.check(now)[0] is False
    # zmiana frame_id w trakcie pracy
    g=gates(now)
    assert g.update_scan(scan(frame_id="inny_laser"),now,stamp=now) is False
    assert g.check(now)[0] is False
    # jitter sterownika w tolerancji nie zamyka: +-1 próbka na krawędzi
    g=gates(now)
    assert g.update_scan(scan(ranges=[2.0]*10,angle_max=0.4),
                         now,stamp=now) is True
    assert g.scan_ok(now) is True
    # po utracie sektora powrót pełnego skanu znów otwiera bramkę
    g=gates(now)
    assert g.update_scan(scan(ranges=[2.0]*6,angle_max=0.0),
                         now,stamp=now) is False
    assert g.update_scan(scan(ranges=[inf]*11),now,stamp=now) is True
    assert g.check(now)[0] is True

    # --- Codex 15: QoS subskrypcji LaserScan = sensor (best-effort) ---
    # Host bez rclpy: kontrola źródła węzła (jak bridge_logic wyżej).
    node_src=(ROOT/"ros2_ws/src/ugv_missions/ugv_missions"
              "/mission_node.py").read_text()
    assert "from rclpy.qos import qos_profile_sensor_data" in node_src
    sub=node_src[node_src.index("LaserScan, str(self.get_parameter"):]
    sub=sub[:sub.index("self._on_battery")]
    assert "qos_profile_sensor_data" in sub, sub
    assert ", 10)" not in sub, sub  # depth=10 = reliable, nie łączy się z BE

    # --- require_gates niewyłączalne w REAL ---
    assert effective_require_gates(False,use_sim_time=False) is True
    assert effective_require_gates(True,use_sim_time=False) is True
    assert effective_require_gates(False,use_sim_time=True) is False
    m=Mission([(10,10,0)],gates=SafetyGates(),
              require_gates=effective_require_gates(False,use_sim_time=False))
    assert m.start(operator=True) is False

    # --- niezależna bramka wyjściowa AUTO w moście ---
    ns=bridge_logic()
    gated=ns["gated_arbitrate"]; AutoGateState=ns["AutoGateState"]
    # Codex 05: otwarta bramka AUTO wymaga też zgody geometrii strefy STOP
    CLEAR={"forward":True,"reverse":True,"rotate":True}
    # obejście misji innym źródłem AUTO (/cmd_vel) przy zamkniętej bramce
    cmd,stop,src=gated(now,None,0,(0.5,0.0),now-0.1,auto_gate_ok=False)
    assert cmd==(0.0,0.0) and stop==1 and src=="stop_auto_gate"
    # brak stanu bramki (domyślnie) też blokuje
    assert gated(now,None,0,(0.5,0.0),now-0.1)[1]==1
    # otwarta bramka przepuszcza AUTO
    cmd,stop,src=gated(now,None,0,(0.5,0.0),now-0.1,auto_gate_ok=True,clearance=CLEAR)
    assert cmd==(0.5,0.0) and stop==0 and src=="nav"
    # bramka obejmuje WSZYSTKIE niezerowe komendy SBC w AUTO, także
    # /cmd_vel_teleop (P1 audytu CYBER: brak wyjątku dla teleopa)
    cmd,stop,src=gated(now,(0.3,0.0),now-0.1,(0.5,0.0),now-0.1,
                       auto_gate_ok=False)
    assert cmd==(0.0,0.0) and stop==1 and src=="stop_auto_gate"
    cmd,stop,src=gated(now,(0.3,0.0),now-0.1,None,0,auto_gate_ok=False)
    assert cmd==(0.0,0.0) and stop==1 and src=="stop_auto_gate"
    # niezerowy skręt teleopa też blokowany; brak stanu bramki też
    assert gated(now,(0.0,-0.2),now-0.1,None,0,auto_gate_ok=False)[1]==1
    assert gated(now,(0.3,0.0),now-0.1,None,0)[1]==1
    # otwarta bramka przepuszcza teleop
    cmd,stop,src=gated(now,(0.3,0.0),now-0.1,(0.5,0.0),now-0.1,
                       auto_gate_ok=True,clearance=CLEAR)
    assert cmd==(0.3,0.0) and stop==0 and src=="teleop"
    # komenda zerowa zawsze przechodzi, z obu źródeł, także przy
    # zamkniętej bramce (zero teleopa nie wpuszcza przy tym Nav2)
    cmd,stop,src=gated(now,(0.0,0.0),now-0.1,(0.5,0.0),now-0.1,
                       auto_gate_ok=False)
    assert cmd==(0.0,0.0) and stop==0 and src=="teleop"
    cmd,stop,src=gated(now,None,0,(0.0,0.0),now-0.1,auto_gate_ok=False)
    assert cmd==(0.0,0.0) and stop==0 and src=="nav"
    # jawny STOP teleopa nigdy nie jest blokowany bramką
    cmd,stop,src=gated(now,(0.3,0.0),now-0.1,(0.5,0.0),now-0.1,
                       teleop_stop=True,auto_gate_ok=False)
    assert cmd==(0.0,0.0) and stop==1 and src=="stop_teleop_latch"
    # zatrzask STOP po teleopie nadal działa przy zamkniętej bramce
    cmd,stop,src=gated(now,(0.3,0.0),now-10,(0.5,0.0),now-0.1,
                       auto_gate_ok=False)
    assert stop==1 and src=="stop_teleop_latch"
    # stan bramki: start zamknięty, świeże ok otwiera, stale/zła ramka zamyka
    gate=AutoGateState(timeout_s=2.0)
    assert gate.is_ok(now) is False
    assert gate.update({"ok":True,"source":"mission_gates","stamp":100.0,
                        "reason":""},now,now_stamp=100.0) is True
    assert gate.is_ok(now+1) is True
    assert gate.is_ok(now+5) is False                 # brak świeżych ramek
    assert gate.update({"ok":True,"source":"mission_gates","stamp":90.0},
                       now,now_stamp=100.0) is False  # stary stempel
    assert gate.is_ok(now) is False
    assert gate.update({"ok":"true","source":"mission_gates","stamp":100.0},
                       now,now_stamp=100.0) is False
    assert gate.update(None,now,now_stamp=100.0) is False
    assert gate.update({"ok":False,"source":"mission_gates","stamp":100.0,
                        "reason":"brak_swiezego_skanu"},now,now_stamp=100.0)
    assert gate.is_ok(now) is False
    print("test_safety_gates OK")
if __name__=="__main__": main()
