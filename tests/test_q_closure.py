#!/usr/bin/env python3
"""Domknięcie odbioru Q1-Q3 (ChatGPT PR #5): mapa/TF, fałszywy zielony,
dowody alarmu, backup/restore, restart STOP. Host, bez ROS 2."""
import json, os, stat, subprocess, sys, tempfile, threading, urllib.request
from pathlib import Path
from types import SimpleNamespace as NS
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "operator"))
sys.path.insert(0, str(ROOT / "ros2_ws/src/ugv_perception"))
import diagnostics as diag
import server
from ros_adapter import RosAdapter, MAP_QOS
from ugv_perception.evidence import (attach_evidence, prune_evidence,
                                     save_evidence_frame)


class FakeNode:
    def __init__(self):
        self.pubs, self.subs, self.qos = {}, {}, {}
    def create_publisher(self, _t, topic, _q):
        pub = NS(publish=lambda msg: None); self.pubs[topic] = pub; return pub
    def create_subscription(self, _t, topic, cb, q):
        self.subs[topic] = cb; self.qos[topic] = q


def odom(x, y, frame="odom"):
    return NS(header=NS(frame_id=frame),
              pose=NS(pose=NS(position=NS(x=x, y=y),
                              orientation=NS(x=0, y=0, z=0, w=1))),
              twist=NS(twist=NS(linear=NS(x=0.0))))


def map_msg():
    return NS(header=NS(frame_id="map"),
              info=NS(width=10, height=10, resolution=0.1,
                      origin=NS(position=NS(x=0, y=0))),
              data=[0] * 100)


# 1. Mapa: QoS transient_local, brak TF = pozycja ukryta, TF = transformacja
node = FakeNode()
ad = RosAdapter(node=node, map_msg_type=object, diag_msg_type=object)
assert MAP_QOS["durability"] == "transient_local"
assert node.qos["/ugv/map"] is MAP_QOS
node.subs["/ugv/map"](map_msg())
node.subs["/odom"](odom(1.0, 2.0))
st = ad.status()
assert st["position_known"] is False and st["x"] is None and st["y"] is None, st
assert st["trajectory"] == []
node2 = FakeNode()
ad2 = RosAdapter(node=node2, map_msg_type=object, diag_msg_type=object,
                 tf_lookup=lambda m, o: (10.0, 20.0, 0.0))
node2.subs["/ugv/map"](map_msg())
node2.subs["/odom"](odom(1.0, 2.0))
st2 = ad2.status()
assert st2["position_known"] and (st2["x"], st2["y"]) == (11.0, 22.0), st2
assert st2["position_frame"] == "map" and st2["trajectory"] == [[11.0, 22.0]]
# launch remap producenta
nav = (ROOT / "ros2_ws/src/ugv_navigation/launch/navigation.launch.py").read_text()
assert '("/map", "/ugv/map")' in nav and "remappings=slam" in nav
html = (ROOT / "operator/index.html").read_text()
assert "ST.x??0" not in html and "Pozycja pojazdu nieznana" in html
print("1 mapa QoS/TF/ukryta pozycja: OK")

# 2. Fałszywy zielony: LiDAR age 120, BMS level=2 + SOC 80, model detekcji
node.subs["/ugv/detection_status"](NS(data=json.dumps(
    {"detection": "unavailable", "reason": "brak model_path",
     "last_frame_age_s": 1.0})))
st = ad.status()
assert st["diagnostics"]["detection"]["detection"] == "unavailable"
st.update({"available": True, "battery_pct": 80, "rc_ok": True,
           "diagnostics_age_s": 120,
           "diagnostics": {**st["diagnostics"],
                           "lidar": {"level": 0, "message": "ok"},
                           "bms": {"level": 2, "message": "błąd BMS"}}})
out = diag.build_diagnostics(st, {}, cameras={
    "camera1": {"configured": True, "available": True}})
by = {i["id"]: i for i in out["items"]}
assert by["lidar"]["state"] == "unknown", by["lidar"]  # age 120 != OK
assert by["bms"]["state"] == "error", by["bms"]       # level=2 mimo SOC 80
assert by["camera1"]["state"] == "ok"                 # obraz dostępny
assert by["detection"]["state"] == "error"            # model osobno
st["diagnostics"]["detection"]["age_s"] = 120
by = {i["id"]: i for i in diag.build_diagnostics(st, {}, cameras={})["items"]}
assert by["detection"]["state"] == "unknown"          # wygasanie modelu
print("2 diagnostyka wygasanie/BMS/detekcja: OK")

# 3. Dowody: zapis 0600/0700, retencja, payload producenta, endpoint+traversal
with tempfile.TemporaryDirectory() as td:
    name = save_evidence_frame(b"\xff\xd8jpegdata", "jpeg", directory=td,
                               kind="osoba")
    f = Path(td) / name
    assert f.exists() and stat.S_IMODE(f.stat().st_mode) == 0o600
    assert stat.S_IMODE(Path(td).stat().st_mode) == 0o700
    ev = attach_evidence({"type": "osoba", "frame_id": "camera"}, name)
    assert ev["evidence"] == f"/api/evidence/{name}"
    assert ev["location"] is None and ev["location_available"] is False
    for i in range(5):
        save_evidence_frame(b"x", "jpeg", directory=td, max_files=3,
                            now=1000 + i)
    assert len(list(Path(td).iterdir())) <= 3
    assert prune_evidence(td, max_age_days=0.000001, now=10**10) >= 1
    # endpoint panelu z tokenem i ochroną traversal
    name = save_evidence_frame(b"\xff\xd8img", "jpeg", directory=td)
    os.environ["UGV_EVIDENCE_DIR"] = td
    app = server.App(real=False, token="sekret",
                     data_path=Path(td) / "d.json",
                     events_path=Path(td) / "e.db")
    srv = server.make_server("127.0.0.1", 0, app)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    req = urllib.request.Request(base + f"/api/evidence/{name}",
                                 headers={"X-UGV-Token": "sekret"})
    assert urllib.request.urlopen(req, timeout=5).read() == b"\xff\xd8img"
    for bad in ("/api/evidence/..%2Fserver.py", "/api/evidence/brak.jpg"):
        req = urllib.request.Request(base + bad,
                                     headers={"X-UGV-Token": "sekret"})
        try:
            urllib.request.urlopen(req, timeout=5); raise AssertionError(bad)
        except urllib.error.HTTPError as e:
            assert e.code in (400, 404)
    srv.shutdown(); del os.environ["UGV_EVIDENCE_DIR"]
print("3 dowody alarmu zapis/retencja/endpoint: OK")

# 4. Backup/restore rzeczywistych danych + niepowodzenie exit!=0 + restart STOP
with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    data, events = td / "data.json", td / "events.db"
    app = server.App(real=False, token="", data_path=data, events_path=events)
    app.store["schedules"] = [{"id": "s1", "time": "06:00"}]
    app.store["settings"]["camera1_model"] = "Tapo C530WS"
    app.save(); app.monitor.emit("osoba", "Wykryto osobę")
    env = {**os.environ, "UGV_OPERATOR_DATA": str(data),
           "UGV_OPERATOR_EVENTS_DB": str(events)}
    bak = td / "bak"
    r = subprocess.run(["bash", "install.sh", "--backup", str(bak)],
                       cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads((bak / "data.json").read_text())["schedules"]
    data.write_text("{}"); events.unlink()
    r = subprocess.run(["bash", "install.sh", "--rollback", str(bak)],
                       cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    app2 = server.App(real=False, token="", data_path=data, events_path=events)
    assert app2.store["schedules"][0]["id"] == "s1"
    assert app2.store["settings"]["camera1_model"] == "Tapo C530WS"
    assert any(e["kind"] == "osoba" for e in app2.monitor.store.list())
    env_bad = {**env, "UGV_OPERATOR_DATA": str(td / "brak.json")}
    r = subprocess.run(["bash", "install.sh", "--backup", str(td / "b2")],
                       cwd=ROOT, env=env_bad, capture_output=True, text=True)
    assert r.returncode != 0  # pusta kopia = błąd, nie cichy sukces
    # restart panelu REAL: STOP zatrzask, misja/teleop zablokowane (E2E App)
    node3 = FakeNode()
    ad3 = RosAdapter(node=node3, map_msg_type=object, diag_msg_type=object)
    app3 = server.App(real=True, adapter=ad3, token="",
                      data_path=td / "d3.json", events_path=td / "e3.db")
    assert app3.status()["stop_latch"] is True
    for fn in (lambda: app3.mission("start", [[1, 1]]),
               lambda: app3.teleop(0.5, 0.0)):
        try:
            fn(); raise AssertionError("ruch po restarcie musi być zablokowany")
        except server.ApiError as e:
            assert e.code == 403, e.code
print("4 backup/restore/restart STOP: OK")
print("Q closure: ALL OK")
