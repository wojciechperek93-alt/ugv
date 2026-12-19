#!/usr/bin/env python3
"""Aktualizacja tylko w potwierdzonym, świeżym, bezpiecznym zatrzymaniu.

Wymagany pełny stan z zaufanego źródła (source="esp32" albo "bridge"):
  {"source": "esp32"|"bridge",
   "timestamp": <epoch s absolutnego czasu odczytu telemetrii>,
   "armed": false, "stop_latch": true,
   "state": "DISARMED"|"ESTOP",
   "speed": <m/s, ~0>   (albo speed_mps/velocity_mps, albo wszystkie
                          rpm_fl/fr/rl/rr ~0)}
Producent stanu MUSI zapisać absolutny "timestamp" w chwili rzeczywistego
świeżego odczytu zaufanej telemetrii; decyzja weryfikuje jego wiek względem
czasu oceny (now), więc odtworzony/opóźniony plik stanu jest odrzucany.
Sam "age_s" z pliku JSON NIE jest dowodem świeżości (można go zapisać raz
i odtwarzać w nieskończoność) i bez "timestamp" zawsze daje odmowę;
"age_s" obecne obok "timestamp" jest tylko dodatkowo walidowane.
Brak któregokolwiek pola, NaN/inf, nieświeży/przyszły stempel, nieznane
źródło, ruch albo uzbrojenie = odmowa (fail-closed). Sam
{"stop_latch": true} NIE wystarcza.
Rollback: poprzednie wydanie + podpisany manifest (verify_release.py).
"""
import json, math, sys, pathlib, time

TRUSTED_SOURCES = ("esp32", "bridge")
SAFE_STATES = ("DISARMED", "ESTOP")
MAX_STATE_AGE_S = 5.0
CLOCK_SKEW_S = 1.0
MAX_STOPPED_SPEED_MPS = 0.05
MAX_STOPPED_RPM = 1.0


def _finite(value):
    return (not isinstance(value, bool)
            and isinstance(value, (int, float))
            and math.isfinite(value))


def _flag(value):
    """True/False dla bool albo int 0/1 z telemetrii; inaczej None."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    return None


def _fresh(state, now, max_age_s):
    """Świeżość WYŁĄCZNIE z absolutnego timestamp (epoch) odczytu
    telemetrii, oceniana względem now w chwili decyzji. Sam age_s
    (deklarowany wiek z pliku) nie dowodzi świeżości i bez timestamp
    jest odrzucany; age_s obecne obok timestamp musi też być poprawne."""
    if "timestamp" not in state:
        return False, "brak absolutnego timestamp stanu (sam age_s nie wystarcza)"
    ts = state["timestamp"]
    if not _finite(ts):
        return False, "zly timestamp stanu"
    age = now - float(ts)
    if age < -CLOCK_SKEW_S:
        return False, "timestamp stanu z przyszlosci"
    if age > max_age_s:
        return False, f"stan nieaktualny ({age:.1f} s)"
    if "age_s" in state:
        declared = state["age_s"]
        if not _finite(declared) or declared < 0:
            return False, "zly age_s stanu"
        if declared > max_age_s:
            return False, f"stan nieaktualny ({float(declared):.1f} s)"
    return True, ""


def _stopped(state):
    """Potwierdzony postój: speed ~0 albo wszystkie koła ~0 RPM."""
    for key in ("speed", "speed_mps", "velocity_mps"):
        if key in state:
            if not _finite(state[key]):
                return False, f"zla predkosc ({key})"
            if abs(float(state[key])) > MAX_STOPPED_SPEED_MPS:
                return False, f"pojazd w ruchu ({key}={state[key]})"
            return True, ""
    rpm_keys = ("rpm_fl", "rpm_fr", "rpm_rl", "rpm_rr")
    if all(k in state for k in rpm_keys):
        if not all(_finite(state[k]) for k in rpm_keys):
            return False, "zle RPM kol"
        if any(abs(float(state[k])) > MAX_STOPPED_RPM for k in rpm_keys):
            return False, "kola w ruchu (RPM)"
        return True, ""
    return False, "brak potwierdzenia postoju (speed/RPM)"


def allowed(state, now=None, max_age_s=MAX_STATE_AGE_S):
    """(True, powód) tylko dla pełnego świeżego stanu bezpiecznego
    zatrzymania; w każdym innym przypadku (False, powód)."""
    if not isinstance(state, dict):
        return False, "brak stanu"
    if now is None:
        now = time.time()
    if not _finite(now):
        return False, "brak czasu oceny"
    source = state.get("source")
    if source not in TRUSTED_SOURCES:
        return False, f"niezaufane/brakujace zrodlo stanu: {source!r}"
    ok, why = _fresh(state, float(now), float(max_age_s))
    if not ok:
        return False, why
    armed = _flag(state.get("armed"))
    if armed is None:
        return False, "brak/zly armed w stanie"
    if armed:
        return False, "naped uzbrojony"
    if _flag(state.get("stop_latch")) is not True:
        return False, "brak zatrzasku STOP"
    if _flag(state.get("fault", False)) is True:
        return False, "FAULT napedu"
    if str(state.get("state", "")).upper() not in SAFE_STATES:
        return False, f"stan {state.get('state')!r} (wymagane DISARMED/ESTOP)"
    ok, why = _stopped(state)
    if not ok:
        return False, why
    return True, "bezpieczne zatrzymanie potwierdzone swiezym stanem"


if __name__ == "__main__":
    # Plik stanu musi nieść absolutny timestamp świeżego odczytu
    # telemetrii; allowed() ocenia go względem bieżącego czasu, więc
    # stary/odtworzony plik (także z age_s=0) dostaje odmowę.
    try:
        state = json.loads(pathlib.Path(sys.argv[1]).read_text())
    except Exception as e:
        print("odmowa:", e); sys.exit(1)
    ok, why = allowed(state)
    print(("OK: " if ok else "ODMOWA: ") + why)
    sys.exit(0 if ok else 1)
