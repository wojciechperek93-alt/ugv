"""Testy M5: reguły/cooldown, historia, harmonogram, kanały (mock HTTP),
kolejka retransmisji (retry/backoff/dedup/restart), bramka telemetrii
harmonogramu, trwałe terminy, mapowanie zdarzeń ROS /ugv/events."""
import json, sys, tempfile, urllib.error
from datetime import datetime
from pathlib import Path
ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "operator"))
from monitoring import (EventStore, Monitor, NotificationQueue, Notifier,  # noqa: E402
                        Scheduler, validate_schedule)
from ros_events import RosEventAdapter, map_ros_event  # noqa: E402


class FakeResp:
    status = 200
    def __enter__(self): return self
    def __exit__(self, *a): pass


def main():
    tmp = Path(tempfile.mkdtemp())
    store = EventStore(tmp / "events.db", max_events=5)
    calls = []
    def opener(req, timeout=None):
        calls.append((req.full_url, req.data)); return FakeResp()
    notifier = Notifier(env={"UGV_WEBHOOK_URL": "https://example.invalid/hook",
                             "UGV_NTFY_TOPIC": "ugv-test"}, opener=opener)
    assert notifier.status()["channels"]["telegram"] == "unavailable"
    mon = Monitor(store, notifier)

    # reguła + cooldown: drugie wykrycie osoby w 120 s bez powiadomienia
    r1 = mon.emit("person_detected", "Osoba przy bramie", ts=1000)
    r2 = mon.emit("person_detected", "Osoba nadal", ts=1030)
    r3 = mon.emit("person_detected", "Osoba ponownie", ts=1200)
    assert r1["notified"] and r2["suppressed"] and r3["notified"], (r1, r2, r3)
    assert len(calls) == 4  # webhook+ntfy x2 wysyłki
    hook = json.loads(calls[0][1]); assert hook["priority"] == "alert"
    assert calls[1][0].endswith("/ugv-test")

    # kanał wyłączony nie udaje wysyłki
    off = Notifier(env={}, opener=opener)
    assert set(off.send("t", "m").values()) == {"unavailable"}

    # reguły ze statusu
    ev = mon.check_status({"battery_pct": 10, "state": "FAULT",
                           "stop_reason": "utrata płyty", "available": True},
                          ts=2000)
    kinds = {e["kind"] for e in ev}
    assert kinds == {"critical_battery", "fault"}, kinds
    ev = mon.check_status({"available": False, "stop_reason": "brak ROS"},
                          ts=2100)
    assert ev[0]["kind"] == "link_lost"

    # historia: rotacja do 5, filtr, eksport JSONL
    for i in range(4):
        mon.emit("system", f"wpis {i}", ts=3000 + i)
    rows = store.list(limit=50)
    assert len(rows) == 5 and rows[0]["msg"] == "wpis 3", rows
    assert store.list(kind="system")[0]["kind"] == "system"
    assert store.export_jsonl(tmp / "e.jsonl") == 5

    # harmonogram: walidacja, termin, raz na termin, blokady
    assert validate_schedule({"time": "22:00", "name": "nocny"})["days"] == list(range(7))
    try:
        validate_schedule({"time": "25:00"}); assert False
    except ValueError:
        pass
    sched = Scheduler()
    now = datetime(2026, 12, 19, 22, 0)  # sobota
    s = [{"name": "nocny", "time": "22:00", "days": [5], "mission": "patrol"}]
    ok = {"available": True, "battery_pct": 80, "state": "ARMED",
          "armed": True, "auto": True, "rc_ok": True}
    assert len(sched.due(s, now, ok)) == 1
    assert sched.due(s, now, ok) == []  # nie dwa razy ten sam termin
    sched2 = Scheduler()
    assert sched2.due(s, now, {**ok, "battery_pct": 20}) == []  # niska bateria
    assert sched2.due(s, now, {**ok, "state": "FAULT"}) == []  # bez samowznowienia
    assert sched2.due(s, now, {**ok, "rc_ok": False}) == []
    print("monitoring: OK")


def test_scheduler_telemetry_gate():
    """Regresja audytu: available=False / brak telemetrii => NIE due."""
    now = datetime(2026, 12, 19, 22, 0)
    s = [{"name": "nocny", "time": "22:00", "days": [5]}]
    ok = {"available": True, "battery_pct": 80, "state": "ARMED",
          "armed": True, "auto": True, "rc_ok": True}
    for status in ({"available": False}, {}, None, "brak",
                   {"available": True},                       # brak telemetrii
                   {"battery_pct": 80, "state": "ARMED"},     # brak RC
                   {"battery_pct": 80, "rc_ok": True},        # brak stanu
                   {"state": "ARMED", "rc_ok": True},         # brak baterii
                   {**ok, "battery_pct": "80"}, {**ok, "rc_ok": 1},
                   {**ok, "state": "ESTOP"}, {**ok, "available": False}):
        assert Scheduler().due(s, now, status) == [], status
    # zablokowany termin nie jest konsumowany: po powrocie telemetrii
    # w tej samej minucie patrol nadal może wystartować
    sched = Scheduler()
    assert sched.due(s, now, {"available": False}) == []
    assert len(sched.due(s, now, ok)) == 1
    print("scheduler telemetry gate: OK")


def test_scheduler_persistent_fired():
    tmp = Path(tempfile.mkdtemp())
    state = tmp / "events.db"  # ten sam plik co historia zdarzeń
    now = datetime(2026, 12, 19, 22, 0)
    s = [{"name": "nocny", "time": "22:00", "days": [5]}]
    ok = {"available": True, "battery_pct": 80, "state": "ARMED",
          "armed": True, "auto": True, "rc_ok": True}
    assert len(Scheduler(state_path=state).due(s, now, ok)) == 1
    # restart w tej samej minucie: termin już wykonany, bez duplikatu
    assert Scheduler(state_path=state).due(s, now, ok) == []
    # następny tydzień ten sam harmonogram znowu due
    later = datetime(2026, 12, 26, 22, 0)
    assert len(Scheduler(state_path=state).due(s, later, ok)) == 1
    print("scheduler persistent fired: OK")


def _monitor(tmp, opener, env=None, **queue_kw):
    env = env if env is not None else {
        "UGV_WEBHOOK_URL": "https://example.invalid/hook"}
    store = EventStore(tmp / "events.db")
    queue = NotificationQueue(tmp / "events.db", **queue_kw) \
        if queue_kw else None
    return Monitor(store, Notifier(env=env, opener=opener), queue=queue)


def test_notification_retry_backoff_restart_dedup():
    tmp = Path(tempfile.mkdtemp())
    calls, online = [], [False]
    def opener(req, timeout=None):
        calls.append(req)
        if not online[0]:
            raise urllib.error.URLError("offline")
        return FakeResp()
    mon = _monitor(tmp, opener)
    r = mon.emit("person_detected", "Osoba przy bramie", ts=1000)
    assert not r["notified"] and r["queued"], r
    row = mon.queue.get(r["idempotency_key"])
    assert row["attempts"] == 1 and row["next_attempt_at"] == 1030  # backoff 30 s
    assert mon.flush_notifications(ts=1010, force=True) == {}  # za wcześnie
    assert len(calls) == 1
    # dedup: ten sam klucz idempotencji nie tworzy drugiego wpisu
    assert not mon.queue.enqueue(r["idempotency_key"], "t", "m", "alert",
                                 ["webhook"], ts=1010)
    # restart procesu + powrót sieci: zaległe powiadomienie wychodzi raz
    online[0] = True
    mon2 = _monitor(tmp, opener)
    out = mon2.flush_notifications(ts=1030, force=True)
    assert out[r["idempotency_key"]]["status"] == "sent"
    assert len(calls) == 2
    keys = [c.headers.get("Idempotency-key") for c in calls]
    assert keys[0] == keys[1] == r["idempotency_key"], keys
    assert json.loads(calls[1].data)["idempotency_key"] == \
        r["idempotency_key"]
    # kolejny restart: nic do wysyłki, zero duplikatów
    mon3 = _monitor(tmp, opener)
    assert mon3.flush_notifications(ts=2000, force=True) == {}
    assert len(calls) == 2
    # cooldown przetrwał restart: ta sama osoba po 30 s bez nowego alertu
    r2 = mon3.emit("person_detected", "Osoba nadal", ts=1030)
    assert r2["suppressed"] and len(calls) == 2
    print("notification retry/backoff/restart: OK")


def test_notification_partial_failure_and_dead():
    tmp = Path(tempfile.mkdtemp())
    calls, ntfy_ok = [], [False]
    def opener(req, timeout=None):
        calls.append(req.full_url)
        if "ntfy" in req.full_url and not ntfy_ok[0]:
            raise urllib.error.URLError("offline")
        return FakeResp()
    env = {"UGV_WEBHOOK_URL": "https://example.invalid/hook",
           "UGV_NTFY_URL": "https://ntfy.invalid", "UGV_NTFY_TOPIC": "ugv"}
    mon = _monitor(tmp, opener, env=env)
    r = mon.emit("vehicle_detected", "Pojazd", ts=1000)
    assert r["notified"] and r["queued"], r  # webhook poszedł, ntfy czeka
    row = mon.queue.get(r["idempotency_key"])
    assert row["sent_channels"] == ["webhook"]
    assert row["pending_channels"] == ["ntfy"]
    ntfy_ok[0] = True
    mon.flush_notifications(ts=2000, force=True)
    # retry tylko ntfy: webhook NIE wysłany drugi raz
    assert calls.count("https://example.invalid/hook") == 1, calls
    assert mon.queue.get(r["idempotency_key"])["status"] == "sent"

    # dead po wyczerpaniu prób; unavailable bez konfiguracji, bez retry
    tmp2 = Path(tempfile.mkdtemp())
    def always_fail(req, timeout=None):
        raise urllib.error.URLError("offline")
    mon = _monitor(tmp2, always_fail, max_attempts=2, base_backoff_s=10)
    r = mon.emit("fault", "FAULT", ts=1000)
    assert r["queued"]
    mon.flush_notifications(ts=1010, force=True)
    assert mon.queue.get(r["idempotency_key"])["status"] == "dead"
    assert mon.flush_notifications(ts=9999, force=True) == {}
    mon_off = _monitor(Path(tempfile.mkdtemp()), always_fail, env={})
    r = mon_off.emit("fault", "FAULT", ts=1000)
    assert not r["notified"] and not r["queued"]
    assert r["delivery"]["status"] == "unavailable"
    print("notification partial/dead/unavailable: OK")


def test_ros_events_mapping_and_adapter():
    assert map_ros_event({"type": "osoba", "label": "person",
                          "confidence": 0.9})[0] == "person_detected"
    assert map_ros_event('{"type": "pojazd", "label": "car"}')[0] == \
        "vehicle_detected"
    assert map_ros_event({"type": "zwierze", "source": "mock"})[1].endswith(
        "[mock]")
    assert map_ros_event({"type": "obstacle"})[0] == "obstacle"
    assert map_ros_event({"type": "mission_done"})[0] == "mission_done"
    assert map_ros_event({"type": "link_lost", "msg": "brak LTE"}) == \
        ("link_lost", "brak LTE")
    for bad in ({"type": "chair"}, {"foo": 1}, "nie-json", None, 42, []):
        assert map_ros_event(bad) is None, bad

    tmp = Path(tempfile.mkdtemp())
    sent = []
    def opener(req, timeout=None):
        sent.append(req); return FakeResp()
    mon = _monitor(tmp, opener)

    class FakeNode:  # istniejący węzeł panelu (tryb real)
        def __init__(self): self.sub = None
        def create_subscription(self, msg_type, topic, cb, qos):
            self.sub = (topic, cb)
    node = FakeNode()
    adapter = RosEventAdapter(mon, node=node, msg_type=object)
    assert adapter.available and node.sub[0] == "/ugv/events"
    cb = node.sub[1]
    cb(type("M", (), {"data": json.dumps(
        {"type": "osoba", "label": "person", "confidence": 0.9})})())
    assert adapter.handle_payload({"type": "nieznane"}) is None
    st = adapter.status()
    assert st["received"] == 2 and st["mapped"] == 1 and st["ignored"] == 1
    rows = mon.store.list()
    assert rows[0]["kind"] == "person_detected" and rows[0]["notified"]
    assert len(sent) == 1  # powiadomienie poszło przez kolejkę Monitora
    print("ros_events mapping/adapter: OK")


if __name__ == "__main__":
    main()
    test_scheduler_telemetry_gate()
    test_scheduler_persistent_fired()
    test_notification_retry_backoff_restart_dedup()
    test_notification_partial_failure_and_dead()
    test_ros_events_mapping_and_adapter()
