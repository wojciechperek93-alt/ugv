"""Monitoring UGV (M5): historia zdarzeń, reguły, powiadomienia, harmonogramy.

Czysta logika stdlib, testowana na hoście. Sekrety kanałów TYLKO ze
zmiennych środowiskowych (UGV_WEBHOOK_URL, UGV_NTFY_URL/UGV_NTFY_TOPIC,
UGV_TELEGRAM_BOT_TOKEN + UGV_TELEGRAM_CHAT_ID) — nigdy w repo ani configu
panelu. Kanał bez konfiguracji = status "unavailable", wysyłka nie jest
udawana.
"""
import json, os, sqlite3, time, urllib.request
from datetime import datetime
from pathlib import Path

PRIORITIES = {"info": 0, "warn": 1, "alert": 2, "critical": 3}
# kind -> (priorytet, cooldown_s, powiadamiać)
RULES = {
    "person_detected": ("alert", 120, True),
    "vehicle_detected": ("alert", 120, True),
    "animal_detected": ("warn", 300, True),
    "obstacle": ("warn", 60, True),
    "link_lost": ("alert", 60, True),
    "low_battery": ("warn", 600, True),
    "critical_battery": ("critical", 300, True),
    "fault": ("critical", 30, True),
    "estop": ("critical", 30, True),
    "mission_done": ("info", 0, True),
    "mission_started": ("info", 0, False),
    "system": ("info", 0, False),
}


class EventStore:
    """Trwała historia zdarzeń: SQLite (stdlib), rotacja do max_events."""

    def __init__(self, path, max_events=5000):
        self.path, self.max_events = str(path), max_events
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS events("
            "id INTEGER PRIMARY KEY, ts REAL, kind TEXT, priority TEXT,"
            " msg TEXT, notified INTEGER)")
        self.db.commit()

    def add(self, kind, msg, priority="info", ts=None, notified=False):
        ts = time.time() if ts is None else ts
        cur = self.db.execute(
            "INSERT INTO events(ts,kind,priority,msg,notified)"
            " VALUES(?,?,?,?,?)", (ts, kind, priority, msg, int(notified)))
        self.db.execute(
            "DELETE FROM events WHERE id NOT IN"
            " (SELECT id FROM events ORDER BY id DESC LIMIT ?)",
            (self.max_events,))
        self.db.commit()
        return cur.lastrowid

    def list(self, limit=100, kind=None, min_priority=None):
        q, args = "SELECT id,ts,kind,priority,msg,notified FROM events", []
        where = []
        if kind:
            where.append("kind=?"); args.append(kind)
        if where:
            q += " WHERE " + " AND ".join(where)
        q += " ORDER BY id DESC LIMIT ?"; args.append(int(limit))
        rows = [dict(zip(("id", "ts", "kind", "priority", "msg", "notified"), r))
                for r in self.db.execute(q, args)]
        if min_priority:
            rows = [r for r in rows
                    if PRIORITIES[r["priority"]] >= PRIORITIES[min_priority]]
        for r in rows:
            r["t"] = datetime.fromtimestamp(r["ts"]).strftime("%Y-%m-%d %H:%M:%S")
            r["notified"] = bool(r["notified"])
        return rows

    def export_jsonl(self, path):
        rows = self.list(limit=self.max_events)[::-1]
        Path(path).write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
            encoding="utf-8")
        return len(rows)


def _post(url, data, headers=None, timeout=5, opener=None):
    req = urllib.request.Request(
        url, data=data, method="POST",
        headers=headers or {"Content-Type": "application/json"})
    open_fn = opener or urllib.request.urlopen
    with open_fn(req, timeout=timeout) as r:
        return getattr(r, "status", 200)


class Notifier:
    """Kanały powiadomień na telefon; konfiguracja wyłącznie z env."""

    def __init__(self, env=None, opener=None):
        self.env = os.environ if env is None else env
        self.opener = opener

    def channels(self):
        e = self.env
        return {
            "webhook": bool(e.get("UGV_WEBHOOK_URL")),
            "ntfy": bool(e.get("UGV_NTFY_TOPIC")),
            "telegram": bool(e.get("UGV_TELEGRAM_BOT_TOKEN")
                             and e.get("UGV_TELEGRAM_CHAT_ID")),
        }

    def status(self):
        ch = self.channels()
        return {"channels": {k: ("configured" if v else "unavailable")
                             for k, v in ch.items()},
                "any_configured": any(ch.values())}

    def send(self, title, msg, priority="info"):
        """Zwraca {kanał: 'sent'|'unavailable'|'error: ...'}."""
        e, out = self.env, {}
        text = f"{title}: {msg}"
        if e.get("UGV_WEBHOOK_URL"):
            try:
                _post(e["UGV_WEBHOOK_URL"],
                      json.dumps({"title": title, "msg": msg,
                                  "priority": priority}).encode(),
                      opener=self.opener)
                out["webhook"] = "sent"
            except Exception as exc:
                out["webhook"] = f"error: {exc}"
        else:
            out["webhook"] = "unavailable"
        if e.get("UGV_NTFY_TOPIC"):
            base = e.get("UGV_NTFY_URL", "https://ntfy.sh").rstrip("/")
            try:
                _post(f"{base}/{e['UGV_NTFY_TOPIC']}", text.encode(),
                      headers={"Title": title,
                               "Priority": {"critical": "urgent",
                                            "alert": "high"}.get(priority,
                                                                 "default")},
                      opener=self.opener)
                out["ntfy"] = "sent"
            except Exception as exc:
                out["ntfy"] = f"error: {exc}"
        else:
            out["ntfy"] = "unavailable"
        if e.get("UGV_TELEGRAM_BOT_TOKEN") and e.get("UGV_TELEGRAM_CHAT_ID"):
            try:
                _post("https://api.telegram.org/bot"
                      f"{e['UGV_TELEGRAM_BOT_TOKEN']}/sendMessage",
                      json.dumps({"chat_id": e["UGV_TELEGRAM_CHAT_ID"],
                                  "text": text}).encode(),
                      opener=self.opener)
                out["telegram"] = "sent"
            except Exception as exc:
                out["telegram"] = f"error: {exc}"
        else:
            out["telegram"] = "unavailable"
        return out


class Monitor:
    """Reguły zdarzeń: priorytety, deduplikacja/cooldown, powiadomienia."""

    def __init__(self, store, notifier=None, rules=None):
        self.store, self.notifier = store, notifier or Notifier()
        self.rules = rules or RULES
        self._last_notify = {}  # kind -> ts ostatniej wysyłki

    def emit(self, kind, msg, ts=None):
        ts = time.time() if ts is None else ts
        priority, cooldown, notify = self.rules.get(kind, ("info", 0, False))
        due = notify and ts - self._last_notify.get(kind, -1e18) >= cooldown
        sent = False
        if due:
            res = self.notifier.send(f"UGV {kind}", msg, priority)
            sent = any(v == "sent" for v in res.values())
            if sent:
                self._last_notify[kind] = ts
        eid = self.store.add(kind, msg, priority, ts=ts, notified=sent)
        return {"id": eid, "kind": kind, "priority": priority,
                "notified": sent, "suppressed": bool(notify and not due)}

    def check_status(self, st, ts=None):
        """Reguły ze statusu pojazdu; zwraca listę wyemitowanych zdarzeń."""
        out = []
        batt = st.get("battery_pct")
        if batt is not None:
            if batt < 15:
                out.append(self.emit("critical_battery",
                                     f"Bateria krytyczna: {batt}%", ts))
            elif batt < 30:
                out.append(self.emit("low_battery",
                                     f"Niska bateria: {batt}%", ts))
        if st.get("state") == "FAULT":
            out.append(self.emit("fault",
                                 st.get("stop_reason") or "FAULT napędu", ts))
        if st.get("state") == "ESTOP":
            out.append(self.emit("estop",
                                 st.get("stop_reason") or "E-stop", ts))
        if st.get("available") is False:
            out.append(self.emit("link_lost",
                                 st.get("stop_reason") or "utrata łączności",
                                 ts))
        return out


def validate_schedule(s):
    """Harmonogram: {name, time 'HH:MM', days [0=pon..6=niedz], mission,
    enabled}. Zwraca znormalizowany dict albo rzuca ValueError."""
    t = str(s.get("time", ""))
    hh, _, mm = t.partition(":")
    if not (hh.isdigit() and mm.isdigit()
            and 0 <= int(hh) <= 23 and 0 <= int(mm) <= 59):
        raise ValueError(f"zła godzina harmonogramu: {t!r}")
    days = s.get("days", list(range(7)))
    if not days or any(not isinstance(d, int) or d < 0 or d > 6 for d in days):
        raise ValueError("days: lista 0..6 (0=poniedziałek)")
    return {"name": str(s.get("name") or "patrol"),
            "time": f"{int(hh):02d}:{int(mm):02d}", "days": sorted(set(days)),
            "mission": str(s.get("mission") or "patrol"),
            "enabled": bool(s.get("enabled", True))}


class Scheduler:
    """Harmonogramy patroli cron-like; bez samowznowienia po fault."""

    def __init__(self, min_battery=30.0):
        self.min_battery = min_battery
        self._fired = set()  # (nazwa, data, godzina) — raz na termin

    def due(self, schedules, now, status):
        """Lista harmonogramów do startu teraz; [] gdy bateria/awaria."""
        if status.get("state") in ("FAULT", "ESTOP"):
            return []  # po fault start tylko decyzją operatora
        batt = status.get("battery_pct")
        if batt is not None and batt < self.min_battery:
            return []
        if not status.get("rc_ok", True):
            return []
        out = []
        for raw in schedules:
            try:
                s = validate_schedule(raw)
            except ValueError:
                continue
            if not s["enabled"] or now.weekday() not in s["days"]:
                continue
            if now.strftime("%H:%M") != s["time"]:
                continue
            key = (s["name"], now.strftime("%Y-%m-%d"), s["time"])
            if key in self._fired:
                continue
            self._fired.add(key)
            out.append(s)
        return out
