#!/usr/bin/env python3
"""Aktualizacja tylko w bezpiecznym zatrzymaniu (CYBER-4).
Czyta plik stanu JSON {armed, stop_latch, state}; odmawia gdy uzbrojony
lub brak zatrzasku STOP. Rollback: poprzednie wydanie + manifest."""
import json, sys, pathlib
def allowed(state):
    if not isinstance(state,dict): return False,"brak stanu"
    if state.get("armed") is True: return False,"naped uzbrojony"
    if state.get("stop_latch") is not True: return False,"brak zatrzasku STOP"
    if str(state.get("state","")).upper() not in ("DISARMED","ESTOP","STOPPED",""):
        return False,f"stan {state.get('state')}"
    return True,"bezpieczne zatrzymanie"
if __name__=="__main__":
    try: state=json.loads(pathlib.Path(sys.argv[1]).read_text())
    except Exception as e: print("odmowa:",e); sys.exit(1)
    ok,why=allowed(state); print(("OK: " if ok else "ODMOWA: ")+why)
    sys.exit(0 if ok else 1)
