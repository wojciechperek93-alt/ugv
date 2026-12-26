"""Codex 10: utrata WAN/panelu wykrywana osobno od USB ESP32 (host)."""
import importlib.util, json, math, pathlib, sys
ROOT = pathlib.Path(__file__).parent.parent
src = (ROOT / "ros2_ws/src/ugv_bridge/ugv_bridge/ugv_bridge.py").read_text()
ns = {"math": math, "json": json}
exec(src[src.index("TELEMETRY_STATES"):src.index("class UgvBridge")], ns)
sys.path.insert(0, str(ROOT / "ros2_ws/src/ugv_missions"))
from ugv_missions import mission_logic as _ml  # noqa: E402
Mission, State = _ml.Mission, _ml.State
parse_link_status = getattr(_ml, "parse_link_status", None)


def hb(seq=1, session="panel-session-1"):
    return json.dumps({"source": "operator_panel", "session_id": session,
                       "seq": seq, "ts": 1000.0 + seq})


def test_parse_heartbeat_strict():
    parse = ns["parse_operator_heartbeat"]
    assert parse(hb())["seq"] == 1
    for raw in ("", "ok", "{}", "[]", hb(seq=True), hb(seq=-1),
                json.dumps({"source": "viewer", "session_id": "x" * 9,
                            "seq": 1, "ts": 1.0}),
                json.dumps({"source": "operator_panel", "seq": 1,
                            "ts": 1.0}),
                json.dumps({"source": "operator_panel",
                            "session_id": "panel-session-1", "seq": 1,
                            "ts": "teraz"})):
        assert parse(raw) is None, raw


def test_operator_link_timeout_and_replay():
    link = ns["OperatorLink"](timeout_s=10.0)
    assert not link.ok(0.0) and link.age_s(0.0) is None
    assert link.feed(hb(1), 100.0) and link.ok(110.0)
    assert not link.ok(110.1)                      # WAN/panel zniknął
    assert not link.feed(hb(1), 111.0)             # replay tej samej ramki
    assert not link.ok(111.0)
    assert link.feed(hb(2), 112.0) and link.ok(112.0)


def test_old_session_cannot_revive_after_new():
    link = ns["OperatorLink"](timeout_s=10.0)
    assert link.feed(hb(5, "panel-session-1"), 0.0)
    assert link.feed(hb(1, "panel-session-2"), 1.0)   # restart panelu
    assert not link.feed(hb(6, "panel-session-1"), 2.0)  # stara sesja
    assert link.feed(hb(2, "panel-session-2"), 3.0)


def test_link_payload_distinguishes_esp_and_operator():
    payload = ns["link_status_payload"]
    assert payload(True, True)["reason"] == "ok"
    p = payload(True, False, operator_age_s=42.0, timeout_s=10.0)
    assert p["ok"] is False and p["esp_ok"] is True
    assert p["operator_ok"] is False and p["reason"] == "operator_lost"
    assert payload(False, True)["reason"] == "esp_lost"
    assert payload(False, False)["reason"] == "esp_and_operator_lost"


def test_parse_link_status_json_and_legacy():
    assert parse_link_status(json.dumps(
        {"esp_ok": True, "operator_ok": False})) == (True, False)
    assert parse_link_status("lost") == (False, False)
    # Stary most "ok" dowodzi tylko ESP/USB, nie operatora: fail-closed.
    assert parse_link_status("ok") == (True, False)
    for raw in ("", "garbage", "{}", '{"esp_ok":1,"operator_ok":true}'):
        assert parse_link_status(raw) is None, raw


def test_operator_loss_pauses_auto_no_auto_resume():
    m = Mission([(1, 0, 0)], require_operator_link=True)
    assert not m.start(operator=True)        # brak heartbeat = brak AUTO
    m.operator_link_restored(); m.drain_actions()
    assert m.start(operator=True); m.drain_actions()
    m.operator_link_lost()                   # USB ESP nadal sprawne
    assert m.state is State.PAUSED and m.blocked_reason == "operator_link_lost"
    assert m.esp_link_ok is True and m.operator_link_ok is False
    acts = m.drain_actions()
    assert any(a["action"] == "cancel_goal" for a in acts)
    assert any(a["action"] == "stop" for a in acts)
    assert not m.resume(operator=True)
    m.operator_link_restored()
    assert m.state is State.PAUSED           # powrót sieci != wznowienie
    assert m.resume(operator=True)


def test_esp_loss_distinct_from_operator_loss():
    m = Mission([(1, 0, 0)], require_operator_link=True)
    m.operator_link_restored()
    assert m.start(operator=True); m.drain_actions()
    m.link_lost()                            # ESP/USB
    assert m.state is State.PAUSED and m.blocked_reason == "link_lost"
    assert m.esp_link_ok is False and m.operator_link_ok is True
    assert not m.resume(operator=True)
    m.link_restored(); assert m.resume(operator=True)


def test_adapter_publishes_heartbeat_with_seq_and_session():
    spec = importlib.util.spec_from_file_location(
        "ros_adapter", ROOT / "operator/ros_adapter.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    published = []

    class Pub:
        def __init__(self, topic): self.topic = topic
        def publish(self, msg): published.append((self.topic, msg.data))

    class Node:
        def create_publisher(self, _t, topic, _q): return Pub(topic)
        def create_subscription(self, *a): return None
    adapter = mod.RosAdapter(node=Node(), map_msg_type=None,
                             diag_msg_type=None)
    assert adapter.note_operator_activity() is True
    assert adapter.note_operator_activity() is True
    beats = [json.loads(d) for t, d in published
             if t == "/ugv/operator_heartbeat"]
    assert [b["seq"] for b in beats] == [1, 2]
    assert beats[0]["session_id"] == beats[1]["session_id"]
    assert beats[0]["source"] == "operator_panel"


def test_server_heartbeat_only_from_operator_request():
    server = (ROOT / "operator/server.py").read_text()
    assert "note_operator_activity" in server
    # Heartbeat z żądania przeglądarki operatora/admina, nie z pętli tła
    # ani od viewera: utrata WAN ma zatrzymać heartbeat.
    assert 'auth["role"] in ("operator", "admin")' in server
    bridge = src
    assert "/ugv/operator_heartbeat" in bridge
    assert "operator_heartbeat_timeout_s" in bridge


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print(name, "OK")
