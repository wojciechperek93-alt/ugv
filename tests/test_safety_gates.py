#!/usr/bin/env python3
"""M3/Q3 bramki: geofence, lokalizacja, skan, energia (audyt granic)."""
import pathlib, sys, time
ROOT=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/"ros2_ws/src/ugv_missions/ugv_missions"))
from mission_logic import Mission, State
from safety_gates import Geofence, SafetyGates
def gates(now):
    g=SafetyGates(Geofence([(0,0),(20,0),(20,20),(0,20)],margin_m=0.5,vehicle_radius_m=0.45))
    g.update_localization(5,5,now); g.update_scan(now); g.update_energy(80,now)
    return g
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
    g.update_scan(now+6); g.update_localization(5,5,now+6); g.update_energy(80,now+6)
    assert m.state is State.STOPPED
    # skok pozycji zatrzymuje
    g=gates(now); m=Mission([(10,10,0)],gates=g,require_gates=True)
    assert m.start(operator=True)
    g.update_localization(15,15,now+0.5)
    assert m.tick_gates(now+0.5) is False
    # energia: niska / nieznana blokuje start; odzyskana nie wznawia sama
    g=gates(now); g.update_energy(10,now)
    m=Mission([(10,10,0)],gates=g,require_gates=True)
    assert m.start(operator=True) is False
    g.update_energy(None,now); assert m.start(operator=True) is False
    g.update_energy(90,now); assert m.state is State.IDLE
    assert m.start(operator=True) is True
    g.update_energy(5,now+1)
    assert m.tick_gates(now+1) is False and m.state is State.STOPPED
    # brak lokalizacji
    g=SafetyGates(Geofence([(0,0),(20,0),(20,20),(0,20)]))
    g.update_scan(now); g.update_energy(80,now)
    m=Mission([(10,10,0)],gates=g,require_gates=True)
    assert m.start(operator=True) is False
    print("test_safety_gates OK")
if __name__=="__main__": main()
