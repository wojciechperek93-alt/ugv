"""Codex 12: 4 RPM w statusie, prąd jawnie niedostępny, trwały przebieg REAL.

Host, bez ROS: czysta logika mostu wycinana ze źródła (jak
test_bridge_logic), adapter z atrapą zegara, czyste funkcje JS
komputera podróży wykonywane w node (jeśli dostępny).
"""
import importlib.util
import json
import math
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).parent.parent
src = (ROOT / "ros2_ws/src/ugv_bridge/ugv_bridge/ugv_bridge.py").read_text()
ns = {"math": math}
exec(src[src.index("TELEMETRY_STATES"):src.index("class UgvBridge")], ns)
status_telemetry_fields = ns["status_telemetry_fields"]

GOOD = {"state": "ARMED", "armed": 1, "auto": 1, "rc_ok": 1, "fault": 0,
        "estop": 0, "fs_guard": 0, "fb_f": 1, "fb_r": 1,
        "auto_ready": 1, "mode_hold": 0,  # kontrakt Codex 09 (integracja)
        "rpm_fl": 10, "rpm_fr": -20, "rpm_rl": 30.5, "rpm_rr": 0,
        "vbat_f": 42.0, "vbat_r": 41.0}


def test_status_has_4_rpm_and_current_unavailable():
    f = status_telemetry_fields(GOOD, True)
    assert f["wheel_rpm"] == {"fl": 10, "fr": -20, "rl": 30.5, "rr": 0}
    # Brak czujnika prądu: jawnie null/unknown, nigdy zgadywana liczba.
    assert f["current_a"] is None
    assert f["current_available"] is False
    assert f["current_source"] == "unavailable_no_sensor"


def test_rpm_null_per_dead_board_and_when_stale():
    f = status_telemetry_fields({**GOOD, "fb_r": 0}, True)
    assert f["wheel_rpm"]["fl"] == 10 and f["wheel_rpm"]["fr"] == -20
    assert f["wheel_rpm"]["rl"] is None and f["wheel_rpm"]["rr"] is None
    for tel, fresh in ((GOOD, False), (None, False), ({}, True)):
        f = status_telemetry_fields(tel, fresh)
        assert f["wheel_rpm"] == {"fl": None, "fr": None,
                                  "rl": None, "rr": None}, (tel, fresh)
        assert f["current_a"] is None and f["current_available"] is False


def _adapter():
    spec = importlib.util.spec_from_file_location(
        "ros_adapter", ROOT / "operator/ros_adapter.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ros_adapter"] = mod
    spec.loader.exec_module(mod)
    now = [1000.0]
    ad = mod.RosAdapter(node=None, clock=lambda: now[0])
    ad.node = object()  # status() wymaga node do available=True
    return ad, now


def test_adapter_passes_rpm_current_only_when_fresh():
    ad, now = _adapter()
    ad.last = {"state": "ARMED", "rc_ok": True,
               "wheel_rpm": {"fl": 5, "fr": 6, "rl": "x", "rr": None},
               "current_a": None, "current_available": False,
               "current_source": "unavailable_no_sensor"}
    ad.last_t = now[0]
    st = ad.status()
    assert st["wheel_rpm"] == {"fl": 5, "fr": 6, "rl": None, "rr": None}
    assert st["current_a"] is None and st["current_available"] is False
    assert st["current_source"] == "unavailable_no_sensor"
    now[0] += 10.0  # status nieświeży: RPM nie udają bieżących
    st = ad.status()
    assert st["wheel_rpm"] == {"fl": None, "fr": None,
                               "rl": None, "rr": None}
    assert st["current_a"] is None


def test_trip_real_persistence_js():
    html = (ROOT / "operator/index.html").read_text()
    assert "ugv_trip_real_v1" in html
    seg = html[html.index("/* codex12-trip:start */"):
               html.index("/* codex12-trip:end */")]
    # Zapis trwały tylko na ścieżce REAL; DEMO sesyjne jak dotąd.
    assert 'src==="REAL"' in html and "tripRealSave" in html
    if not shutil.which("node"):
        return
    js = seg + """
const store={m:{},getItem(k){return k in this.m?this.m[k]:null},
 setItem(k,v){this.m[k]=String(v)}};
let s=tripRealLoad(store);
if(s.source!=="REAL"||s.distanceM!==0||s.maxKmh!==0)throw Error("empty");
s=tripIntegrate(s,2,2,1.5);            // odcinek 2 m/s * 1,5 s
if(Math.abs(s.distanceM-3)>1e-9)throw Error("dist "+s.distanceM);
if(Math.abs(s.maxKmh-7.2)>1e-9)throw Error("max "+s.maxKmh);
tripRealSave(store,s);
let back=tripRealLoad(store);          // restart karty: przebieg wraca
if(Math.abs(back.distanceM-3)>1e-9||back.source!=="REAL")
  throw Error("reload "+JSON.stringify(back));
store.m[TRIP_REAL_KEY]=JSON.stringify({source:"DEMO",distanceM:99});
if(tripRealLoad(store).distanceM!==0)throw Error("demo-as-real");
store.m[TRIP_REAL_KEY]="{zepsute";
if(tripRealLoad(store).distanceM!==0)throw Error("corrupt");
let g=tripIntegrate({source:"REAL",distanceM:10,maxKmh:5},3,3,10);
if(g.distanceM!==10)throw Error("gap>2.5s dopisuje dystans");
console.log("trip-js OK");
"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "trip-js OK" in r.stdout


if __name__ == "__main__":
    test_status_has_4_rpm_and_current_unavailable()
    test_rpm_null_per_dead_board_and_when_stale()
    test_adapter_passes_rpm_current_only_when_fresh()
    test_trip_real_persistence_js()
    print("codex12: OK")
