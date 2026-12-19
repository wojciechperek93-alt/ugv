#!/usr/bin/env python3
"""Kontrakt alarmu producent->UI + spójność mapy /map (ChatGPT 2073cb8).
E2E: rgb8 -> PNG -> attach_evidence -> RosEventAdapter/DB -> HTTP
z tokenem OK / bez tokena odmowa -> UI fetch blob z X-UGV-Token."""
import json, os, sys, tempfile, threading, urllib.error, urllib.request
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "operator"))
sys.path.insert(0, str(ROOT / "ros2_ws/src/ugv_perception"))
import server
from ros_events import RosEventAdapter, normalize_ros_event
from ugv_perception.evidence import attach_evidence, save_evidence_frame

# normalizacja: string i dict, brak fałszywej lokalizacji z frame_id
n = normalize_ros_event({"type": "osoba", "frame_id": "camera",
                         "evidence": "/api/evidence/x.png",
                         "location": None, "location_available": False})
assert n["evidence"]["image_url"] == "/api/evidence/x.png", n
assert n["location"] is None, n
n2 = normalize_ros_event({"type": "person",
                          "evidence": {"image_url": "/api/evidence/y.jpg"},
                          "location": {"x": 1.0, "y": 2.0,
                                       "frame_id": "map"}})
assert n2["evidence"]["image_url"].endswith("y.jpg")
assert n2["location"] == {"x": 1.0, "y": 2.0, "frame_id": "map"}

with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    # rgb8 2x2 (czerwony, zielony / niebieski, biały) -> PNG przeglądarkowy
    raw = bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 255])
    name = save_evidence_frame(raw, "rgb8", directory=td, width=2,
                               height=2, step=6, kind="osoba")
    assert name and name.endswith(".png"), name
    assert (td / name).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    # bgr8 zamienia kanały; brak wymiarów = None (nie surowy .bgr)
    name_b = save_evidence_frame(bytes([0, 0, 255]), "bgr8", directory=td,
                                 width=1, height=1)
    assert name_b.endswith(".png")
    assert save_evidence_frame(raw, "rgb8", directory=td) is None

    # producent -> adapter -> DB monitora
    os.environ["UGV_EVIDENCE_DIR"] = str(td)
    app = server.App(real=False, token="sekret",
                     data_path=td / "d.json", events_path=td / "e.db")
    event = attach_evidence(
        {"type": "osoba", "confidence": 0.9, "frame_id": "camera"},
        name, location=None)
    adapter = RosEventAdapter.__new__(RosEventAdapter)
    adapter.monitor, adapter.received = app.monitor, 0
    adapter.mapped = adapter.ignored = 0
    adapter.last_error = None
    adapter.handle_payload(json.dumps(event))
    alerts = app.monitor.store.active_alerts()
    assert alerts, "brak alertu w DB"
    payload = alerts[0]["payload"]
    assert payload["evidence"]["image_url"] == f"/api/evidence/{name}", payload
    assert payload["location"] is None, payload

    # HTTP: z tokenem PNG, bez tokena odmowa
    srv = server.make_server("127.0.0.1", 0, app)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    req = urllib.request.Request(base + f"/api/evidence/{name}",
                                 headers={"X-UGV-Token": "sekret"})
    with urllib.request.urlopen(req, timeout=5) as r:
        assert r.headers.get_content_type() == "image/png"
        assert r.read()[:8] == b"\x89PNG\r\n\x1a\n"
    try:
        urllib.request.urlopen(base + f"/api/evidence/{name}", timeout=5)
        raise AssertionError("bez tokena powinno być 403")
    except urllib.error.HTTPError as e:
        assert e.code == 403, e.code
    srv.shutdown()
    del os.environ["UGV_EVIDENCE_DIR"]
print("E2E alarm producent->DB->HTTP token: OK")

# UI kontrakt: fetch blob z tokenem, nie goły img src
html = (ROOT / "operator/index.html").read_text()
assert "data-evidence" in html and "loadEvidence" in html
assert 'headers["X-UGV-Token"]=token' in html
assert "URL.createObjectURL" in html
assert '<img class="evidence" src=' not in html
# Regresja c0572c9 vs 9b9039a: token tylko z sessionStorage, dowód tylko
# z własnego origin i /api/evidence/, cache unieważniany po zmianie tokena
assert 'localStorage.getItem("ugv_token")' not in html
assert 'sessionStorage.getItem("ugv_token")' in html
assert "url.origin!==location.origin" in html
assert 'url.pathname.startsWith("/api/evidence/")' in html
assert "evidenceBlob.token!==token" in html
assert 'redirect:"error"' in html and 'cache:"no-store"' in html
print("UI evidence blob+token: OK")

# Mapa: jeden standardowy /map (producent, Nav2 static_layer, panel)
nav = (ROOT / "ros2_ws/src/ugv_navigation/launch/navigation.launch.py").read_text()
yaml = (ROOT / "ros2_ws/src/ugv_navigation/config/nav2_params.yaml").read_text()
adapter_src = (ROOT / "operator/ros_adapter.py").read_text()
assert '"/ugv/map"' not in nav + yaml + adapter_src
assert "map_topic: /map" in yaml
assert 'create_subscription(map_type, "/map"' in adapter_src
assert '"remappings": []' in nav
print("mapa /map spójna (slam+Nav2+panel): OK")
