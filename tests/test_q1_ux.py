"""Q1 UX/monitoring: alerty, payload, retencja, diagnostyka, PTZ, mapa.

Czyste testy hosta (bez ROS/sprzętu): fake węzeł ROS, fake opener HTTP,
serwer panelu na wolnym porcie z tymczasową bazą zdarzeń.
"""
import json, os, stat, sys, tempfile, threading, time, urllib.request
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "operator"))
sys.path.insert(0, str(ROOT / "sim"))

import diagnostics as diag_mod  # noqa: E402
import ptz as ptz_mod  # noqa: E402
from monitoring import EventStore, Monitor, Notifier  # noqa: E402
from ros_adapter import RosAdapter  # noqa: E402
from ros_events import RosEventAdapter, normalize_ros_event  # noqa: E402
import server  # noqa: E402


def test_payload_normalization():
    n = normalize_ros_event({
        "type": "osoba", "label": "person", "confidence": 0.82,
        "location": {"x": 3.2, "y": -1.5, "frame_id": "map", "zone": "brama"},
        "evidence": {"image_url": "https://cam.local/frame.jpg"},
        "source": "perception", "event_id": "evt-1",
        "api_token": "sekret", "password": "sekret"})
    assert n["kind"] == "person_detected"
    assert n["label_pl"] == "Wykryto osobę" and "intruz" not in n["msg"].lower()
    assert n["confidence"] == 0.82 and abs(n["uncertainty"] - 0.18) < 1e-9
    assert n["location"]["zone"] == "brama" and n["location"]["x"] == 3.2
    assert n["evidence"]["image_url"].endswith("frame.jpg")
    assert "api_token" not in n["raw"] and "password" not in n["raw"]
    # niebezpieczny dowód / brak lokalizacji = niedostępne, nie wymyślone
    n2 = normalize_ros_event({"type": "person",
                              "image_url": "javascript:alert(1)"})
    assert n2["evidence"] is None and n2["location"] is None
    assert n2["confidence"] is None and n2["uncertainty"] is None
    print("q1 payload normalization: OK")


def test_store_ack_retention_perms_dedup():
    tmp = Path(tempfile.mkdtemp())
    db = tmp / "events.db"
    store = EventStore(db, retention_days=30)
    eid, created = store.add_with_status(
        "person_detected", "Wykryto osobę", "alert",
        payload={"confidence": 0.9}, client_id="c-1")
    assert created
    eid2, created2 = store.add_with_status(
        "person_detected", "duplikat", "alert", client_id="c-1")
    assert eid2 == eid and not created2  # resync offline bez duplikatu
    assert len(store.active_alerts()) == 1
    store.ack(eid, action="mute", minutes=15)
    assert store.active_alerts() == []
    assert len(store.active_alerts(now=time.time() + 16 * 60)) == 1
    store.ack(eid, action="ack")
    # trwałość po ponownym otwarciu (odświeżenie/restart panelu)
    store2 = EventStore(db, retention_days=30)
    assert store2.active_alerts(now=time.time() + 99999) == []
    assert store2.get(eid)["acked"] and store2.get(eid)["payload"]
    # retencja: stary info znika, niepotwierdzony alert zostaje
    old = time.time() - 40 * 86400
    store2.add("system", "stary", "info", ts=old)
    keep = store2.add("fault", "stary alert", "critical", ts=old)
    store2.prune()
    msgs = [r["msg"] for r in store2.list(limit=50)]
    assert "stary" not in msgs and "stary alert" in msgs
    assert store2.get(keep) is not None
    mode = stat.S_IMODE(os.stat(db).st_mode)
    assert mode == 0o600, oct(mode)
    print("q1 store ack/mute/retention/perms/dedup: OK")


def test_monitor_and_ros_adapter_full_payload():
    tmp = Path(tempfile.mkdtemp())
    sent = []

    class FakeNotifier(Notifier):
        def channels(self):
            return {"webhook": True, "ntfy": False, "telegram": False}

        def send(self, title, msg, priority="info", channels=None,
                 idempotency_key=None):
            sent.append((title, msg))
            return {"webhook": "sent"}

    mon = Monitor(EventStore(tmp / "e.db"), FakeNotifier())
    adapter = RosEventAdapter(mon, node=SimpleNamespace(
        create_subscription=lambda *a: None), msg_type=object)
    payload = {"type": "osoba", "confidence": 82, "event_id": "ros-1",
               "location": {"x": 1, "y": 2, "frame_id": "map"}}
    r1 = adapter.handle_payload(payload)
    r2 = adapter.handle_payload(payload)  # retransmisja ROS = dedup
    assert r1["id"] == r2["id"] and r2.get("duplicate")
    rows = mon.store.list()
    assert len(rows) == 1 and rows[0]["payload"]["confidence"] == 0.82
    assert rows[0]["payload"]["location"]["frame_id"] == "map"
    assert len(sent) == 1
    print("q1 ros event adapter full payload/dedup: OK")


class FakeNode:
    def __init__(self):
        self.pubs, self.subs = {}, {}

    def create_publisher(self, _t, topic, _q):
        pub = SimpleNamespace(publish=lambda msg: None)
        self.pubs[topic] = pub
        return pub

    def create_subscription(self, _t, topic, cb, _q):
        self.subs[topic] = cb


def test_ros_adapter_map_trajectory_diagnostics():
    node = FakeNode()
    adapter = RosAdapter(node=node, map_msg_type=object,
                         diag_msg_type=object)
    assert "/map" in node.subs and "/diagnostics" in node.subs
    w, h = 320, 200
    data = [0] * (w * h)
    data[10 * w + 10] = 100
    node.subs["/map"](SimpleNamespace(
        header=SimpleNamespace(frame_id="map"),
        info=SimpleNamespace(width=w, height=h, resolution=0.05,
                             origin=SimpleNamespace(
                                 position=SimpleNamespace(x=-1, y=-2))),
        data=data))
    for x in (0.0, 0.05, 0.3, 0.6):  # trajektoria z progiem 0,1 m
        node.subs["/odom"](SimpleNamespace(
            pose=SimpleNamespace(pose=SimpleNamespace(
                position=SimpleNamespace(x=x, y=0.0),
                orientation=SimpleNamespace(x=0, y=0, z=0, w=1))),
            twist=SimpleNamespace(twist=SimpleNamespace(
                linear=SimpleNamespace(x=0.2)))))
    node.subs["/diagnostics"](SimpleNamespace(status=[
        SimpleNamespace(name="lidar", level=1, message="słaby sygnał",
                        values=[SimpleNamespace(key="hz", value="5")])]))
    st = adapter.status()
    assert st["map"]["width"] <= 160 and 100 in st["map"]["data"]
    assert st["map"]["source"] == "/map"
    assert st["trajectory"] == [] and st["position_known"] is False  # brak TF odom->map: ukryte
    assert st["diagnostics"]["lidar"]["level"] == 1
    assert st["freshness"]["map_age_s"] is not None
    print("q1 ros adapter map/trajectory/diagnostics: OK")


def test_diagnostics_unknown_not_ok():
    st = {"available": False, "demo": False, "source_label": "NIEZNANY",
          "stop_reason": "brak świeżego /ugv/status", "diagnostics": {},
          "freshness": {}, "battery_pct": None, "rc_ok": False}
    out = diag_mod.build_diagnostics(st, {}, cameras={}, disk_path="/tmp/x.db")
    by_id = {i["id"]: i for i in out["items"]}
    for key in ("camera1", "lidar", "imu", "gnss", "boards", "rc", "sbc",
                "router", "bms", "temperatures", "freshness"):
        assert by_id[key]["state"] == "unknown", (key, by_id[key])
        assert "brak danych" in by_id[key]["value"]
    assert out["block"]["blocked"] and out["block"]["hint"]
    # demo: jawnie oznaczone, LiDAR nadal brak danych (nie zielony)
    demo = server.DemoVehicle().status()
    demo["source_label"] = "DEMO"
    out2 = diag_mod.build_diagnostics(demo, {}, cameras={})
    by2 = {i["id"]: i for i in out2["items"]}
    assert by2["lidar"]["state"] == "unknown"
    assert by2["bms"]["state"] == "ok" and by2["disk"]["state"] in (
        "ok", "warn", "error")
    print("q1 diagnostics unknown!=ok + block hint: OK")


def test_ptz_config_and_commands():
    try:
        ptz_mod.validate_url("http://user:pass@cam/ptz")
        raise AssertionError("userinfo w URL musi być odrzucone")
    except ValueError:
        pass
    calls = []

    class Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

    def opener(req, timeout=None):
        calls.append((req.full_url, req.get_method(), req.data))
        return Resp()

    settings = {"ptz1_type": "http",
                "ptz1_url": "http://cam.local/ptz?action={action}&pan={pan}"}
    r = ptz_mod.ptz_command(settings, 1, "left", opener=opener)
    assert r["ok"] and "action=left" in calls[-1][0]
    settings = {"ptz1_type": "onvif",
                "ptz1_url": "http://cam.local/onvif/ptz_service",
                "ptz1_profile": "Profile_1"}
    ptz_mod.ptz_command(settings, 1, "up", opener=opener)
    assert b"ContinuousMove" in calls[-1][2]
    ptz_mod.ptz_command(settings, 1, "stop", opener=opener)
    assert b"<tptz:Stop>" in calls[-1][2]
    try:
        ptz_mod.ptz_command({}, 1, "left", opener=opener)
        raise AssertionError("brak configu PTZ musi być błędem")
    except ValueError:
        pass
    probe = ptz_mod.probe_url("http://127.0.0.1:9/x", timeout=0.3)
    assert not probe["available"] and probe["configured"]
    print("q1 ptz http/onvif/probe: OK")


def test_app_api():
    tmp = Path(tempfile.mkdtemp())
    app = server.App(real=False, token="", data_path=tmp / "data.json",
                     events_path=tmp / "events.db")
    srv = server.make_server("127.0.0.1", 0, app)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    def req(path, body=None):
        r = urllib.request.Request(
            base + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json"},
            method="POST" if body is not None else "GET")
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    try:
        code, st = req("/api/status")
        assert code == 200 and st["source_label"] == "DEMO"
        assert st["map_available"] and "map" not in st
        code, m = req("/api/map")
        assert m["map"]["source"] == "demo" and m["map"]["data"]
        # alert z pełnym payloadem + dedup resync
        ev = {"type": "osoba", "confidence": 0.82, "client_id": "off-1",
              "location": {"zone": "brama", "x": 2, "y": 3}}
        code, r1 = req("/api/events", ev)
        code, r2 = req("/api/events", ev)
        assert r1["id"] == r2["id"] and r2["duplicate"]
        code, alerts = req("/api/alerts")
        assert len(alerts["alerts"]) == 1
        a = alerts["alerts"][0]
        assert a["label_pl"] == "Wykryto osobę"
        assert a["payload"]["uncertainty"] == 0.18
        code, ack = req("/api/alerts/ack", {"id": a["id"], "action": "ack"})
        assert code == 200 and ack["active_alerts"] == []
        code, alerts = req("/api/alerts")
        assert alerts["alerts"] == []  # nie wraca po odświeżeniu
        code, d = req("/api/diagnostics")
        assert code == 200 and any(i["id"] == "lidar" for i in d["items"])
        code, cams = req("/api/cameras")
        # DEMO bez kamery: symulowany feed (jawnie source=demo), nie pusty kafelek
        assert cams["cameras"]["camera1"]["available"] is True
        assert cams["cameras"]["camera1"]["source"] == "demo"
        code, bad = req("/api/settings",
                        {"ptz1_type": "http",
                         "ptz1_url": "http://u:p@cam/ptz"})
        assert code in (400, 403)  # admin wymagany / walidacja URL
        code, bad = req("/api/ptz", {"camera": 1, "action": "left"})
        assert code == 400  # nieskonfigurowane = jawny błąd
        print("q1 app API alerts/map/diagnostics/ptz: OK")
    finally:
        srv.shutdown()
        app.close()


if __name__ == "__main__":
    test_payload_normalization()
    test_store_ack_retention_perms_dedup()
    test_monitor_and_ros_adapter_full_payload()
    test_ros_adapter_map_trajectory_diagnostics()
    test_diagnostics_unknown_not_ok()
    test_ptz_config_and_commands()
    test_app_api()
    print("test_q1_ux OK")
