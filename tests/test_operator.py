"""Testy centrum operatorskiego: demo + regresje kontraktu real (M4).

Real testowany na fake węźle ROS (publikacje/subskrypcje w pamięci):
403 bez tokenu, misja przez /ugv/mission_cmd (nie 501), zatrzask STOP
z potwierdzeniem i reset po neutralnym stanie, rc_ok z braku pola,
monitoring/harmonogram w real, bind/token oraz logika deadman UI.
"""
import json, os, shutil, subprocess, sys, tempfile, threading, time
import urllib.request, urllib.error
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "operator"))
import server as op_server  # noqa: E402
from ros_adapter import RosAdapter, HAS_ROS, String, Twist  # noqa: E402

PORT = 18099
B = f"http://127.0.0.1:{PORT}"


def call(base, path, data=None, headers=None):
    req = urllib.request.Request(
        base + path,
        data=json.dumps(data).encode() if data is not None else None,
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


# -- fake ROS -------------------------------------------------------------
class FakePub:
    def __init__(self):
        self.msgs = []

    def publish(self, msg):
        self.msgs.append(msg)


class FakeNode:
    def __init__(self):
        self.pubs, self.subs = {}, {}
        self.pub_meta = {}  # topic -> (typ wiadomości, QoS/depth)

    def create_publisher(self, _type, topic, _qos):
        self.pub_meta[topic] = (_type, _qos)
        return self.pubs.setdefault(topic, FakePub())

    def create_subscription(self, _type, topic, callback, _qos):
        self.subs[topic] = callback

    def send(self, topic, payload):
        data = payload if isinstance(payload, str) else json.dumps(payload)
        self.subs[topic](SimpleNamespace(data=data))

    def sent_json(self, topic):
        return [json.loads(m.data) for m in self.pubs[topic].msgs]


def odom_msg(x, y, yaw, speed):
    import math
    return SimpleNamespace(
        header=SimpleNamespace(frame_id="odom", stamp=time.time()),
        pose=SimpleNamespace(pose=SimpleNamespace(
            position=SimpleNamespace(x=x, y=y, z=0.0),
            orientation=SimpleNamespace(x=0.0, y=0.0, z=math.sin(yaw / 2),
                                        w=math.cos(yaw / 2)))),
        twist=SimpleNamespace(twist=SimpleNamespace(
            linear=SimpleNamespace(x=speed, y=0.0, z=0.0),
            angular=SimpleNamespace(x=0.0, y=0.0, z=0.0))))


def test_real_fake_adapter(tmp):
    node = FakeNode()
    adapter = RosAdapter(node=node)
    # kontrakt subskrypcji/publikacji
    assert set(node.subs) == {"/ugv/status", "/odom", "/battery_state",
                              "/ugv/mission_status", "/ugv/events", "/ugv/detection_status"}, node.subs
    assert set(node.pubs) == {"/cmd_vel_teleop", "/ugv/mission_cmd",
                              "/ugv/stop_cmd",
                              "/ugv/operator_heartbeat"}, node.pubs
    # typ i QoS każdego publishera (heartbeat: String, depth 10)
    assert node.pub_meta == {
        "/cmd_vel_teleop": (Twist, 10),
        "/ugv/mission_cmd": (String, 10),
        "/ugv/stop_cmd": (String, 10),
        "/ugv/operator_heartbeat": (String, 10),
    }, node.pub_meta
    app = op_server.App(real=True, adapter=adapter, token="sekret-test",
                        data_path=Path(tmp) / "real-data.json",
                        events_path=Path(tmp) / "real-events.db")
    srv = op_server.make_server("127.0.0.1", 0, app)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    tok = {"X-UGV-Token": "sekret-test"}
    code, sess = call(base, "/api/session", {}, tok)
    assert code == 200 and sess["session_id"], (code, sess)
    tok = {"X-UGV-Session": sess["session_id"]}
    try:
        # autoryzacja: 403 bez tokenu i ze złym, 200 z nagłówkiem/Bearer
        code, body = call(base, "/api/status")
        assert code == 403 and "token" in body["error"], (code, body)
        code, _ = call(base, "/api/status",
                       headers={"X-UGV-Token": "zly"})
        assert code == 403
        code, st = call(base, "/api/status",
                        headers={"Authorization": "Bearer sekret-test"})
        assert code == 200 and not st["available"] and not st["rc_ok"], st
        code, _ = call(base, "/api/mission", {"action": "start"})
        assert code == 403 and not node.pubs["/ugv/mission_cmd"].msgs

        # planowanie ruchu bez świeżego statusu = zablokowane (403)
        code, _ = call(base, "/api/mission",
                       {"action": "waypoints", "waypoints": [[1, 2]]}, tok)
        assert code == 403, code
        node.send("/ugv/status", {"state": "ARMED", "source": "stop",
                                  "stop_reason": "brak świeżego /cmd_vel",
                                  "telemetry_valid": True,
                                  "armed": True, "auto": True, "rc_ok": True})
        # restart panelu REAL: zatrzask STOP; jawny reset po neutralnym
        # stanie (świeży status stop + prędkość 0 + misja paused)
        node.subs["/odom"](odom_msg(0.0, 0.0, 0.0, 0.0))
        node.send("/ugv/mission_status", {"state": "paused"})
        node.send("/ugv/status", {"state": "ESTOP", "source": "stop",
                                  "stop_reason": "STOP operatora",
                                  "telemetry_valid": True,
                                  "armed": True, "auto": True,
                                  "rc_ok": True})
        code, r = call(base, "/api/stop/reset", {}, tok)
        assert code == 200 and not r["stop_latch"], (code, r)
        node.send("/ugv/status", {"state": "ARMED", "source": "stop",
                                  "stop_reason": "brak świeżego /cmd_vel",
                                  "telemetry_valid": True, "battery_pct": 80,
                                  "armed": True, "auto": True, "rc_ok": True})
        # misja real przez adapter (nie 501): trasa + start z trasą
        code, r = call(base, "/api/mission",
                       {"action": "waypoints",
                        "waypoints": [[1, 2], [3, 4, 0.5]]}, tok)
        assert code == 200 and r["published"] and r["awaiting_confirmation"], r
        sent = node.sent_json("/ugv/mission_cmd")
        assert sent[-1]["action"] == "waypoints"
        assert sent[-1]["waypoints"] == [[1.0, 2.0, 0.0], [3.0, 4.0, 0.5]]
        code, _ = call(base, "/api/mission",
                       {"action": "waypoints", "waypoints": [[1]]}, tok)
        assert code == 400
        code, _ = call(base, "/api/mission", {"action": "bogus"}, tok)
        assert code == 400
        code, r = call(base, "/api/mission", {"action": "start"}, tok)
        assert code == 200, (code, r)  # regresja: wcześniej 501
        sent = node.sent_json("/ugv/mission_cmd")
        assert sent[-1]["action"] == "start"
        assert sent[-1]["waypoints"] == [[1.0, 2.0, 0.0], [3.0, 4.0, 0.5]]

        # rc_ok ze statusu mostu; brak pola = False -> teleop 403,
        # ale komenda zero zawsze przechodzi
        node.send("/ugv/status", {"state": "ARMED", "source": "nav",
                                  "stop_reason": None, "telemetry_valid": True,
                                  "armed": True, "auto": True})
        _, st = call(base, "/api/status", headers=tok)
        assert st["available"] and st["rc_ok"] is False, st
        code, _ = call(base, "/api/teleop", {"throttle": 0.5, "steer": 0}, tok)
        assert code == 403
        code, _ = call(base, "/api/teleop", {"throttle": 0, "steer": 0}, tok)
        assert code == 200
        node.send("/ugv/status", {"state": "ARMED", "source": "nav",
                                  "stop_reason": None, "telemetry_valid": True,
                                  "armed": True, "auto": True,
                                  "rc_ok": True})
        code, _ = call(base, "/api/teleop", {"throttle": 0.5, "steer": 0}, tok)
        assert code == 200
        assert node.pubs["/cmd_vel_teleop"].msgs[-1].linear.x == 1.0

        # /odom, bateria, misja, zdarzenia -> status panelu (mapa)
        node.subs["/odom"](odom_msg(1.5, -2.0, 1.5708, 0.8))
        node.subs["/battery_state"](SimpleNamespace(percentage=0.5))
        node.send("/ugv/mission_status",
                  {"state": "running", "waypoint_index": 1,
                   "waypoints_total": 2, "current": [3, 4, 0.5]})
        node.send("/ugv/events", {"kind": "person_detected",
                                  "msg": "osoba przy bramie"})
        _, st = call(base, "/api/status", headers=tok)
        assert st["x"] == 1.5 and st["y"] == -2.0 and abs(st["yaw"] - 1.57) < 0.01
        assert st["speed_ms"] == 0.8 and st["battery_pct"] == 50.0, st
        assert st["mission"]["state"] == "running" and st["mission"]["idx"] == 1
        assert st["mission"]["waypoints"][0] == [1.0, 2.0, 0.0]
        assert st["events"][-1]["kind"] == "person_detected"

        # jawny STOP: publikacja + zatrzask, 202 bez potwierdzenia
        code, r = call(base, "/api/stop", {}, tok)
        assert code == 202 and r["published"] and not r["confirmed"], (code, r)
        assert node.sent_json("/ugv/stop_cmd")[-1]["stop"] is True
        assert node.sent_json("/ugv/mission_cmd")[-1]["action"] == "pause"
        assert node.pubs["/cmd_vel_teleop"].msgs[-1].linear.x == 0.0
        _, st = call(base, "/api/status", headers=tok)
        assert st["stop_latch"] and not st["stop_confirmed"], st
        code, _ = call(base, "/api/teleop", {"throttle": 0.5, "steer": 0}, tok)
        assert code == 403
        code, _ = call(base, "/api/mission", {"action": "start"}, tok)
        assert code == 403  # zatrzask blokuje start także lokalnie

        # reset przed neutralnym stanem = 409, zatrzask zostaje
        code, r = call(base, "/api/stop/reset", {}, tok)
        assert code == 409 and r["stop_latch"], (code, r)
        node.subs["/odom"](odom_msg(1.5, -2.0, 1.5708, 0.0))
        node.send("/ugv/mission_status",
                  {"state": "paused", "waypoint_index": 1,
                   "waypoints_total": 2})
        code, _ = call(base, "/api/stop/reset", {}, tok)
        assert code == 409  # source=nav: napęd nadal ma aktywne źródło

        # potwierdzenie neutralnego stanu -> reset kasuje zatrzask
        node.send("/ugv/status", {"state": "ESTOP", "source": "stop",
                                  "stop_reason": "STOP operatora",
                                  "telemetry_valid": True,
                                  "armed": True, "auto": True, "rc_ok": True})
        _, st = call(base, "/api/status", headers=tok)
        assert st["stop_confirmed"], st
        code, r = call(base, "/api/stop/reset", {}, tok)
        assert code == 200 and not r["stop_latch"], (code, r)
        assert node.sent_json("/ugv/stop_cmd")[-1]["stop"] is False

        # pauza/stop/anulowanie misji real
        for action in ("pause", "resume", "stop", "cancel"):
            code, _ = call(base, "/api/mission", {"action": action}, tok)
            assert code == 200, action
            assert node.sent_json("/ugv/mission_cmd")[-1]["action"] == action

        # monitoring/harmonogram także w real (nie tylko demo vehicle)
        node.send("/ugv/status", {"state": "ARMED", "source": "stop",
                                  "stop_reason": None, "telemetry_valid": True,
                                  "armed": True, "auto": True,
                                  "rc_ok": True})
        node.subs["/battery_state"](SimpleNamespace(percentage=0.8))
        app.store["schedules"] = [{"time": "12:34", "name": "realny",
                                   "days": [5]}]  # 2026-12-19 = sobota
        started = app.monitoring_tick(datetime(2026, 12, 19, 12, 34))
        assert started == ["realny"], started
        assert node.sent_json("/ugv/mission_cmd")[-1]["action"] == "start"
        # przy zatrzasku STOP harmonogram nie startuje
        call(base, "/api/stop", {}, tok)
        app.store["schedules"] = [{"time": "12:35", "name": "zablokowany",
                                   "days": [5]}]
        before = len(node.pubs["/ugv/mission_cmd"].msgs)
        assert app.monitoring_tick(datetime(2026, 12, 19, 12, 35)) == []
        assert len(node.pubs["/ugv/mission_cmd"].msgs) == before
    finally:
        srv.shutdown(); app.close()

    # adapter bez ROS: odmawia publikacji, STOP zatrzaskuje lokalnie
    if not HAS_ROS:
        bare = RosAdapter()
        try:
            bare.mission("start"); assert False, "misja bez ROS przeszła"
        except (RuntimeError, PermissionError):
            pass  # brak ROS / brak świeżego statusu: odmowa publikacji
        r = bare.stop()
        assert r["stop_latch"] and not r["published"]
        assert not bare.reset_stop()["ok"]  # brak potwierdzenia neutralnego


def test_bind_and_token():
    rb = op_server.resolve_bind
    assert rb(real=True, token="", env={}) == ("127.0.0.1", 8080)
    assert rb(real=False, token="", env={}) == ("127.0.0.1", 8080)
    assert rb(env={"UGV_OPERATOR_HOST": "0.0.0.0",
                   "UGV_OPERATOR_PORT": "9000"},
              token="x") == ("0.0.0.0", 9000)
    assert rb("127.0.0.1", 1234, env={"UGV_OPERATOR_HOST": "0.0.0.0"},
              token="") == ("127.0.0.1", 1234)  # CLI > env
    for real in (True, False):  # bez tokenu tylko localhost (demo i real)
        try:
            rb("0.0.0.0", 8080, real=real, token="", env={})
            assert False, "bind poza loopback bez tokenu przeszedł"
        except ValueError:
            pass
    # CLI: odmowa startu poza loopback bez tokenu
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("UGV_OPERATOR_")}
    p = subprocess.run([sys.executable, str(ROOT / "operator/server.py"),
                        "--host", "0.0.0.0", "--port", "18098"],
                       capture_output=True, text=True, timeout=10, env=env)
    assert p.returncode != 0 and "UGV_OPERATOR_TOKEN" in p.stderr, p.stderr


def test_deadman_ui(tmp):
    html = (ROOT / "operator/index.html").read_text(encoding="utf-8")
    for needle in ("visibilitychange", "beforeunload", "pagehide",
                   "createDeadman", "X-UGV-Token", "sessionStorage",
                   'id="wp-text"', 'data-mission="cancel"', "if(!r.ok)",
                   "PRESERVE", 'id="map"', "showError", "parseWaypoints"):
        assert needle in html, f"brak w UI: {needle}"
    node_bin = shutil.which("node")
    if not node_bin:
        print("deadman JS: pominięto (brak node)")
        return
    block = html.split("// DEADMAN-BEGIN")[1].split("// DEADMAN-END")[0]
    harness = block + """
const assert=require("assert");
let timers=new Map(),nextId=1,calls=[],errors=[],failNonzero=false;
const si=(fn,ms)=>{const id=nextId++;timers.set(id,fn);return id};
const ci=id=>timers.delete(id);
const send=async(t,s)=>{calls.push([t,s]);
 if(failNonzero&&(t||s))throw new Error("HTTP 403")};
const flush=async()=>{for(let i=0;i<5;i++)await Promise.resolve()};
(async()=>{
 const d=createDeadman({send,setInterval:si,clearInterval:ci,
  intervalMs:150,onError:e=>errors.push(e.message)});
 d.start(0.6,0);await flush();
 assert.deepStrictEqual(calls,[[0.6,0]]);assert.strictEqual(timers.size,1);
 [...timers.values()][0]();await flush();  // tick intervalu
 assert.strictEqual(calls.length,2);
 d.start(0,0.6);await flush();  // nowy kierunek: nadal JEDEN timer
 assert.strictEqual(timers.size,1);
 assert.deepStrictEqual(calls[calls.length-1],[0,0.6]);
 d.stop();await flush();  // puszczenie/przebudowa DOM: timer czysty + zero
 assert.strictEqual(timers.size,0);assert.strictEqual(d.isActive(),false);
 assert.deepStrictEqual(calls[calls.length-1],[0,0]);
 const n=calls.length;d.stop();await flush();
 assert.strictEqual(calls.length,n);  // stop bez aktywności nie wysyła zera
 failNonzero=true;d.start(0.5,0);await flush();  // błąd fetch = stop
 assert.strictEqual(timers.size,0);assert.strictEqual(d.isActive(),false);
 assert.strictEqual(errors.length,1);
 assert.deepStrictEqual(calls[calls.length-1],[0,0]);
 console.log("deadman JS: OK");
})().catch(e=>{console.error(e);process.exit(1)});
"""
    path = Path(tmp) / "deadman_test.js"
    path.write_text(harness)
    p = subprocess.run([node_bin, str(path)], capture_output=True,
                       text=True, timeout=15)
    assert p.returncode == 0, p.stdout + p.stderr


def test_demo_server(tmp):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("UGV_OPERATOR_")}
    srv = subprocess.Popen(
        [sys.executable, str(ROOT / "operator/server.py"),
         "--port", str(PORT), "--host", "127.0.0.1",
         "--data", str(Path(tmp) / "demo-data.json"),
         "--events-db", str(Path(tmp) / "demo-events.db")], env=env)
    try:
        for _ in range(50):
            try:
                code, st = call(B, "/api/status"); break
            except Exception: time.sleep(0.1)
        assert code == 200 and st["demo"] and st["rc_ok"], st
        with urllib.request.urlopen(B + "/", timeout=5) as r:
            html = r.read().decode()
        assert "STOP" in html and "Teleop" in html and "wp-text" in html
        # teleop przy RC + deadman: ruch, potem wygaśnięcie
        code, _ = call(B, "/api/teleop", {"throttle": 0.6, "steer": 0})
        assert code == 200
        time.sleep(0.35)
        _, st = call(B, "/api/status"); assert st["x"] > 0, st
        time.sleep(0.6)
        _, st = call(B, "/api/status"); x1 = st["x"]; time.sleep(0.8)
        _, st = call(B, "/api/status")
        assert abs(st["x"] - x1) < 0.05, "deadman nie zatrzymał"
        # bramka RC (zero zawsze przechodzi)
        call(B, "/api/demo/rc", {"rc_ok": False})
        code, _ = call(B, "/api/teleop", {"throttle": 0.5, "steer": 0})
        assert code == 403
        code, _ = call(B, "/api/teleop", {"throttle": 0, "steer": 0})
        assert code == 200
        call(B, "/api/demo/rc", {"rc_ok": True})
        # trasa z formularza -> API, start/pauza/wznów/anuluj
        code, r = call(B, "/api/mission",
                       {"action": "waypoints", "waypoints": [[2, 0], [2, 2]]})
        assert code == 200 and r["mission"]["waypoints"][1][:2] == [2.0, 2.0]
        code, _ = call(B, "/api/mission",
                       {"action": "waypoints", "waypoints": [["x", 1]]})
        assert code == 400
        call(B, "/api/mission", {"action": "start"})
        time.sleep(0.3)
        _, st = call(B, "/api/status")
        assert st["mission"]["state"] == "running"
        call(B, "/api/mission", {"action": "pause"})
        call(B, "/api/mission", {"action": "resume"})
        _, st = call(B, "/api/status")
        assert st["mission"]["state"] == "running"
        call(B, "/api/mission", {"action": "cancel"})
        _, st = call(B, "/api/status")
        assert st["mission"]["state"] == "idle"
        # STOP zatrzask, start zablokowany, brak samowznowienia po resecie
        call(B, "/api/mission", {"action": "start"})
        time.sleep(0.2)
        code, r = call(B, "/api/stop", {})
        assert code == 200 and r["confirmed"]
        _, st = call(B, "/api/status")
        assert st["state"] == "ESTOP" and st["mission"]["state"] == "paused"
        assert st["stop_latch"]
        code, _ = call(B, "/api/teleop", {"throttle": 0.5, "steer": 0})
        assert code == 403
        code, _ = call(B, "/api/mission", {"action": "start"})
        assert code == 403
        call(B, "/api/stop/reset", {})
        _, st = call(B, "/api/status")
        assert st["mission"]["state"] == "paused" and not st["stop_latch"]
        # harmonogram + ustawienia
        call(B, "/api/schedules",
             {"schedules": [{"time": "22:00", "name": "nocny"}]})
        _, cfg = call(B, "/api/config")
        assert cfg["schedules"][0]["name"] == "nocny"
    finally:
        srv.terminate()
        srv.wait(timeout=5)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        test_bind_and_token()
        test_deadman_ui(tmp)
        test_real_fake_adapter(tmp)
        test_demo_server(tmp)
    print("operator: OK")


if __name__ == "__main__":
    main()
