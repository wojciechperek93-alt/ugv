"""Fake ROS, testowa baza i HTTP na loopback. Bez fizycznego napędu."""
import json
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch

from test_operator import FakeNode, RosAdapter, op_server, odom_msg, call
from test_codex12_rpm_current_trip import GOOD, status_telemetry_fields


def test_board_data():
    tel = dict(GOOD, temp_f=28.7, temp_r=31.0, rearm_blocked=0)
    fields = status_telemetry_fields(tel, True)
    assert fields["boards"]["front"] == {"voltage_v": 42.0, "temperature_c": 28.7}
    assert fields["boards"]["rear"]["temperature_c"] == 31.
    assert fields["rearm_blocked"] is False
    assert fields["current_a"] is None and not fields["current_available"]
    for bad in (float("nan"), float("inf"), True, "32", 9999):
        got = status_telemetry_fields(dict(tel, temp_f=bad), True)
        assert got["boards"]["front"]["temperature_c"] is None
    for sample, valid in ((tel, False), (dict(tel, fb_r=0), True),
                          (dict(tel, rearm_blocked=1), True)):
        got = status_telemetry_fields(sample, valid)
        assert all(v is None for v in got["boards"]["rear"].values())
        assert got["wheel_rpm"]["rr"] is None
    disarmed = dict(tel, state="DISARMED", auto_ready=0, armed=0, rearm_blocked=1)
    assert status_telemetry_fields(disarmed, True)["rearm_blocked"] is True


def test_journal():
    clock = [1000.]
    node = FakeNode()
    adapter = RosAdapter(node=node, clock=lambda: clock[0], wall_clock=lambda: clock[0])
    def feed():
        node.send("/ugv/status", dict(state="DISARMED", source="stop_panel",
                  telemetry_valid=True, armed=False, rc_ok=True, auto=False,
                  **status_telemetry_fields(dict(GOOD, armed=0, state="DISARMED",
                      auto_ready=0, auto=0, temp_f=32., rearm_blocked=1), True)))
        node.send("/ugv/mission_status", {"state": "paused"})
        msg = odom_msg(0, 0, 0, 0)
        msg.header.stamp = clock[0]
        node.subs["/odom"](msg)

    with tempfile.TemporaryDirectory() as d:
        db = Path(d) / "events.db"
        app = op_server.App(real=True, adapter=adapter, token="test-v5-local",
                            data_path=Path(d)/"settings.json", events_path=db)
        srv = op_server.make_server("127.0.0.1", 0, app)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_address[1]}"
        def entries():
            return app.monitor.store.list(kind="drive_state")
        try:
            feed()
            code, result = call(url, "/api/stop", {})
            sid = result["stop_id"]
            assert sid and code == 202 and not result["confirmed"]
            app.monitoring_tick()
            assert not entries()[0]["payload"]["stop_physically_confirmed"]
            clock[0] += .2
            feed()
            app.monitoring_tick()
            latest = entries()[0]["payload"]
            assert latest["stop_id"] == sid and latest["stop_physically_confirmed"]
            assert latest["stop_command_confirmed"] and latest["rearm_blocked"]
            assert latest["boards"]["front"]["temperature_c"] == 32.
            for _ in range(10):
                app.monitoring_tick()
            assert len(entries()) == 2
            clock[0] += 5
            app.monitoring_tick()
            stale = entries()[0]["payload"]
            assert not stale["stop_physically_confirmed"] and not stale["telemetry_valid"]
            assert stale["boards"]["front"]["temperature_c"] is None
            assert stale["stop_id"] == sid and stale["wheel_rpm"]["fl"] is None
            assert stale["state"] == "UNAVAILABLE" and stale["rearm_blocked"] is None
            headers = {"X-UGV-Token": "test-v5-local"}
            code, result = call(url, "/api/stop/reset", {}, headers)
            assert code == 409 and result["stop_id"] == sid
            feed()
            code, result = call(url, "/api/stop/reset", {}, headers)
            assert code == 200 and result["stop_id"] == sid
            assert not adapter.status()["stop_latch"] and adapter.status()["stop_id"] is None
            assert app.monitor.store.list(kind="stop_reset")[0]["payload"]["stop_id"] == sid
            audit = (Path(d)/"security.jsonl").read_text()
            assert "test-v5-local" not in audit
            assert [r["result"] for r in map(json.loads, audit.splitlines())
                    if r.get("stop_id") == sid] == [202, 409, 200]
            with patch.object(app.monitor, "emit", side_effect=OSError("test")):
                code, result = app.stop()
                assert code == 202 and result["published"] and result["stop_id"] != sid
                assert node.sent_json("/ugv/stop_cmd")[-1]["stop"]
            clock[0] += .2
            feed()
            publish = adapter._publish_json
            ids = []
            def overlap(name, payload):
                ids.append(adapter.stop()["stop_id"])
                return publish(name, payload)
            with patch.object(adapter, "_publish_json", side_effect=overlap):
                assert not adapter.reset_stop()["ok"]
            assert adapter.stop_latch and adapter.stop_id == ids[-1]
            assert node.sent_json("/ugv/stop_cmd")[-1]["stop"]
        finally:
            srv.shutdown()
            srv.server_close()
            app.close()


if __name__ == "__main__":
    test_board_data()
    test_journal()
    print("v5 drive telemetry and STOP audit OK")
