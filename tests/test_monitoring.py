"""Testy M5: reguły/cooldown, historia, harmonogram, kanały (mock HTTP)."""
import json, sys, tempfile
from datetime import datetime
from pathlib import Path
ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "operator"))
from monitoring import (EventStore, Monitor, Notifier, Scheduler,  # noqa: E402
                        validate_schedule)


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
    ok = {"battery_pct": 80, "state": "ARMED", "rc_ok": True}
    assert len(sched.due(s, now, ok)) == 1
    assert sched.due(s, now, ok) == []  # nie dwa razy ten sam termin
    sched2 = Scheduler()
    assert sched2.due(s, now, {**ok, "battery_pct": 20}) == []  # niska bateria
    assert sched2.due(s, now, {**ok, "state": "FAULT"}) == []  # bez samowznowienia
    assert sched2.due(s, now, {**ok, "rc_ok": False}) == []
    print("monitoring: OK")


if __name__ == "__main__":
    main()
