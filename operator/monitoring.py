"""Monitoring UGV (M5): historia zdarzeń, reguły, powiadomienia, harmonogramy.

Czysta logika stdlib, testowana na hoście. Sekrety kanałów TYLKO ze
zmiennych środowiskowych (UGV_WEBHOOK_URL, UGV_NTFY_URL/UGV_NTFY_TOPIC,
UGV_TELEGRAM_BOT_TOKEN + UGV_TELEGRAM_CHAT_ID) — nigdy w repo ani configu
panelu. Kanał bez konfiguracji = status "unavailable", wysyłka nie jest
udawana.

Trwałość (SQLite, ten sam plik co historia zdarzeń):
- kolejka retransmisji powiadomień: wpis per zdarzenie z kluczem
  idempotencji (evt-<id>), retry z backoffem wykładniczym, wysłane
  kanały są zdejmowane z listy oczekujących przed kolejną próbą, więc
  restart nie wysyła duplikatów; webhook dostaje nagłówek
  Idempotency-Key (dedup po stronie odbiorcy przy awarii między
  wysyłką a zapisem stanu; Telegram nie ma idempotencji — w tym wąskim
  oknie możliwy jest jeden duplikat);
- cooldown powiadomień per rodzaj zdarzenia (restart nie spamuje);
- wykonane terminy harmonogramu (Scheduler(state_path=...) albo env
  UGV_SCHEDULER_DB; bez ścieżki tylko pamięć procesu).
Harmonogram startuje wyłącznie przy pełnej telemetrii: available=False,
brak baterii/stanu/RC albo FAULT/ESTOP => termin NIE jest due i nie jest
konsumowany (może zadziałać w tej samej minucie po powrocie telemetrii;
spóźniony patrol nie startuje sam).
"""
import json, math, os, sqlite3, stat, threading, time, urllib.request
from datetime import datetime
from pathlib import Path

PRIORITIES = {"info": 0, "warn": 1, "alert": 2, "critical": 3}
CHANNELS = ("webhook", "ntfy", "telegram")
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
    "mission_stop": ("info", 0, False),
    "system": ("info", 0, False),
}


EVENT_LABELS_PL = {
    "person_detected": "Wykryto osobę", "vehicle_detected": "Wykryto pojazd",
    "animal_detected": "Wykryto zwierzę", "obstacle": "Wykryto przeszkodę",
    "link_lost": "Utrata łączności", "low_battery": "Niska bateria",
    "critical_battery": "Krytyczny poziom baterii", "fault": "Awaria (FAULT)",
    "estop": "E-stop", "mission_done": "Patrol zakończony",
    "mission_started": "Patrol rozpoczęty", "mission_stop": "STOP misji",
    "drive_state": "Stan napędu", "stop_reset": "Reset STOP panelu",
    "system": "Zdarzenie systemowe",
}


def label_pl(kind):
    return EVENT_LABELS_PL.get(kind, str(kind or "Zdarzenie"))


def secure_event_files(path):
    """Pliki zdarzeń (db+WAL/SHM) tylko dla właściciela: 0600."""
    for suffix in ("", "-wal", "-shm"):
        try:
            os.chmod(str(path) + suffix, 0o600)
        except OSError:
            pass


def _connect(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(path), check_same_thread=False, timeout=5)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA busy_timeout=5000")
    return db


class EventStore:
    """Trwała historia zdarzeń: SQLite (stdlib), rotacja + retencja.

    Q1: pełny payload JSON (dowód/lokalizacja/confidence), trwałe
    potwierdzenie/wyciszenie operatora (ack/mute — po odświeżeniu i
    restarcie alert nie wraca), client_id do idempotentnej resynchronizacji
    bufora offline oraz uprawnienia 0600 na plikach bazy.
    Retencja: zdarzenia starsze niż retention_days (env
    UGV_EVENTS_RETENTION_DAYS, domyślnie 90; 0 = bez limitu czasu) są
    usuwane, ale NIEpotwierdzone alert/critical nigdy nie znikają same.
    """

    _COLS = ("id", "ts", "kind", "priority", "msg", "notified", "payload",
             "acked_at", "acked_by", "muted_until", "client_id")

    def __init__(self, path, max_events=5000, retention_days=None):
        self.path, self.max_events = str(path), max_events
        if retention_days is None:
            try:
                retention_days = float(
                    os.environ.get("UGV_EVENTS_RETENTION_DAYS", 90))
            except ValueError:
                retention_days = 90.0
        self.retention_days = retention_days
        self._lock = threading.RLock()
        self.db = _connect(path)
        with self._lock:
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS events("
                "id INTEGER PRIMARY KEY, ts REAL, kind TEXT, priority TEXT,"
                " msg TEXT, notified INTEGER)")
            cols = {r[1] for r in self.db.execute("PRAGMA table_info(events)")}
            for name, decl in (("payload", "TEXT"), ("acked_at", "REAL"),
                               ("acked_by", "TEXT"), ("muted_until", "REAL"),
                               ("client_id", "TEXT")):
                if name not in cols:
                    self.db.execute(
                        f"ALTER TABLE events ADD COLUMN {name} {decl}")
            self.db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS events_client_id"
                " ON events(client_id) WHERE client_id IS NOT NULL")
            self.db.commit()
            self._prune_locked(time.time())
        secure_event_files(self.path)

    def _prune_locked(self, now):
        deletable = ("NOT (priority IN ('alert','critical')"
                     " AND acked_at IS NULL)")
        if self.retention_days and self.retention_days > 0:
            self.db.execute(
                f"DELETE FROM events WHERE ts<? AND {deletable}",
                (now - self.retention_days * 86400,))
        # Twardy limit liczby wpisów (jak dotąd); retencja czasowa wyżej
        # chroni niepotwierdzone alert/critical przed zniknięciem z wiekiem.
        self.db.execute(
            "DELETE FROM events WHERE id NOT IN"
            " (SELECT id FROM events ORDER BY id DESC LIMIT ?)",
            (self.max_events,))
        self.db.commit()

    def prune(self, now=None):
        with self._lock:
            self._prune_locked(time.time() if now is None else now)
        secure_event_files(self.path)

    @classmethod
    def _row(cls, r):
        d = dict(zip(cls._COLS, r))
        try:
            d["payload"] = json.loads(d["payload"]) if d["payload"] else {}
        except (ValueError, TypeError):
            d["payload"] = {}
        if not isinstance(d["payload"], dict):
            d["payload"] = {}
        d["t"] = datetime.fromtimestamp(d["ts"]).strftime("%Y-%m-%d %H:%M:%S")
        d["notified"] = bool(d["notified"])
        d["label_pl"] = label_pl(d["kind"])
        d["acked"] = d["acked_at"] is not None
        return d

    def get(self, event_id):
        with self._lock:
            r = self.db.execute(
                f"SELECT {','.join(self._COLS)} FROM events WHERE id=?",
                (event_id,)).fetchone()
        return self._row(r) if r else None

    def get_by_client_id(self, client_id):
        if not client_id:
            return None
        with self._lock:
            r = self.db.execute(
                f"SELECT {','.join(self._COLS)} FROM events"
                " WHERE client_id=?", (str(client_id),)).fetchone()
        return self._row(r) if r else None

    def add(self, kind, msg, priority="info", ts=None, notified=False,
            payload=None, client_id=None):
        eid, _created = self.add_with_status(
            kind, msg, priority, ts=ts, notified=notified,
            payload=payload, client_id=client_id)
        return eid

    def add_with_status(self, kind, msg, priority="info", ts=None,
                        notified=False, payload=None, client_id=None):
        """(id, created); ten sam client_id = istniejący wpis, bez duplikatu
        (resync bufora offline po utracie sieci)."""
        ts = time.time() if ts is None else ts
        with self._lock:
            if client_id:
                existing = self.get_by_client_id(client_id)
                if existing:
                    return existing["id"], False
            cur = self.db.execute(
                "INSERT INTO events(ts,kind,priority,msg,notified,payload,"
                "client_id) VALUES(?,?,?,?,?,?,?)",
                (ts, kind, priority, msg, int(notified),
                 json.dumps(payload, ensure_ascii=False)[:20000]
                 if payload else None,
                 str(client_id)[:128] if client_id else None))
            self.db.commit()
            self._prune_locked(ts)
            eid = cur.lastrowid
        secure_event_files(self.path)
        return eid, True

    def ack(self, event_id, action="ack", minutes=15, by="operator",
            now=None):
        """Trwałe potwierdzenie (ack) albo wyciszenie (mute na N minut).
        Idempotentne; zwraca zaktualizowany wpis albo None."""
        now = time.time() if now is None else now
        with self._lock:
            if action == "mute":
                mins = max(1, min(24 * 60, int(minutes or 15)))
                self.db.execute(
                    "UPDATE events SET muted_until=? WHERE id=?",
                    (now + mins * 60, event_id))
            elif action == "ack":
                self.db.execute(
                    "UPDATE events SET acked_at=COALESCE(acked_at,?),"
                    " acked_by=COALESCE(acked_by,?) WHERE id=?",
                    (now, str(by)[:64], event_id))
            else:
                raise ValueError(f"nieznana akcja potwierdzenia: {action!r}")
            self.db.commit()
        secure_event_files(self.path)
        return self.get(event_id)

    def active_alerts(self, now=None, limit=20):
        """Niepotwierdzone i niewyciszone alert/critical (baner globalny)."""
        now = time.time() if now is None else now
        with self._lock:
            rows = self.db.execute(
                f"SELECT {','.join(self._COLS)} FROM events"
                " WHERE priority IN ('alert','critical')"
                " AND acked_at IS NULL"
                " AND (muted_until IS NULL OR muted_until<=?)"
                " ORDER BY CASE priority WHEN 'critical' THEN 0 ELSE 1 END,"
                " id DESC LIMIT ?", (now, int(limit))).fetchall()
        return [self._row(r) for r in rows]

    def set_notified(self, event_id, notified=True):
        with self._lock:
            self.db.execute("UPDATE events SET notified=? WHERE id=?",
                            (int(notified), event_id))
            self.db.commit()

    def list(self, limit=100, kind=None, min_priority=None):
        q = f"SELECT {','.join(self._COLS)} FROM events"
        args, where = [], []
        if kind:
            where.append("kind=?"); args.append(kind)
        if where:
            q += " WHERE " + " AND ".join(where)
        q += " ORDER BY id DESC LIMIT ?"; args.append(int(limit))
        with self._lock:
            rows = [self._row(r) for r in self.db.execute(q, args)]
        if min_priority:
            rows = [r for r in rows
                    if PRIORITIES[r["priority"]] >= PRIORITIES[min_priority]]
        return rows

    def export_jsonl(self, path):
        rows = self.list(limit=self.max_events)[::-1]
        Path(path).write_text(
            chr(10).join(json.dumps(r, ensure_ascii=False) for r in rows) + chr(10),
            encoding="utf-8")
        secure_event_files(path)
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

    def send(self, title, msg, priority="info", channels=None,
             idempotency_key=None):
        """Zwraca {kanał: 'sent'|'unavailable'|'error: ...'}.

        channels: podzbiór kanałów do próby (domyślnie wszystkie);
        idempotency_key trafia do webhooka (nagłówek + pole JSON).
        """
        wanted = [c for c in CHANNELS if channels is None or c in channels]
        return {c: self._send_one(c, title, msg, priority, idempotency_key)
                for c in wanted}

    def _send_one(self, channel, title, msg, priority, idempotency_key):
        e, text = self.env, f"{title}: {msg}"
        try:
            if channel == "webhook":
                if not e.get("UGV_WEBHOOK_URL"):
                    return "unavailable"
                headers = {"Content-Type": "application/json"}
                payload = {"title": title, "msg": msg, "priority": priority}
                if idempotency_key:
                    headers["Idempotency-Key"] = idempotency_key
                    payload["idempotency_key"] = idempotency_key
                _post(e["UGV_WEBHOOK_URL"], json.dumps(payload).encode(),
                      headers=headers, opener=self.opener)
            elif channel == "ntfy":
                if not e.get("UGV_NTFY_TOPIC"):
                    return "unavailable"
                base = e.get("UGV_NTFY_URL", "https://ntfy.sh").rstrip("/")
                _post(f"{base}/{e['UGV_NTFY_TOPIC']}", text.encode(),
                      headers={"Title": title,
                               "Priority": {"critical": "urgent",
                                            "alert": "high"}.get(priority,
                                                                 "default")},
                      opener=self.opener)
            elif channel == "telegram":
                if not (e.get("UGV_TELEGRAM_BOT_TOKEN")
                        and e.get("UGV_TELEGRAM_CHAT_ID")):
                    return "unavailable"
                _post("https://api.telegram.org/bot"
                      f"{e['UGV_TELEGRAM_BOT_TOKEN']}/sendMessage",
                      json.dumps({"chat_id": e["UGV_TELEGRAM_CHAT_ID"],
                                  "text": text}).encode(),
                      opener=self.opener)
            else:
                return "unavailable"
        except Exception as exc:
            return f"error: {exc}"
        return "sent"


class NotificationQueue:
    """Trwała kolejka retransmisji powiadomień (SQLite).

    Wpis: klucz idempotencji (PK), treść, kanały oczekujące/wysłane,
    liczba nieudanych prób, czas kolejnej próby (backoff wykładniczy
    base * 2^(próby-1), cap max_backoff), status
    pending|sent|unavailable|dead. Enqueue istniejącego klucza jest
    no-op (dedup). Offline = błędy kanałów => retry; kanał
    'unavailable' (brak konfiguracji) nie jest ponawiany.
    """

    def __init__(self, path, max_attempts=8, base_backoff_s=30.0,
                 max_backoff_s=3600.0):
        self.path = str(path)
        self.max_attempts = int(max_attempts)
        self.base_backoff_s = float(base_backoff_s)
        self.max_backoff_s = float(max_backoff_s)
        self._lock = threading.RLock()
        self.db = _connect(path)
        with self._lock:
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS notifications("
                "idempotency_key TEXT PRIMARY KEY, title TEXT, msg TEXT,"
                " priority TEXT, pending_channels TEXT, sent_channels TEXT,"
                " attempts INTEGER, next_attempt_at REAL, created_at REAL,"
                " status TEXT, last_error TEXT)")
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS notify_cooldown("
                "kind TEXT PRIMARY KEY, ts REAL)")
            self.db.commit()

    def backoff_delay(self, attempts):
        """Opóźnienie po `attempts` nieudanych próbach (attempts >= 1)."""
        return min(self.max_backoff_s,
                   self.base_backoff_s * 2 ** max(0, attempts - 1))

    def enqueue(self, key, title, msg, priority, channels, ts=None):
        """True gdy wpisano; False gdy klucz już istnieje (dedup)."""
        ts = time.time() if ts is None else ts
        with self._lock:
            cur = self.db.execute(
                "INSERT OR IGNORE INTO notifications VALUES"
                "(?,?,?,?,?,?,?,?,?,?,?)",
                (key, title, msg, priority, json.dumps(list(channels)),
                 "[]", 0, ts, ts, "pending", None))
            self.db.commit()
            return cur.rowcount == 1

    @staticmethod
    def _row(r):
        keys = ("idempotency_key", "title", "msg", "priority",
                "pending_channels", "sent_channels", "attempts",
                "next_attempt_at", "created_at", "status", "last_error")
        d = dict(zip(keys, r))
        d["pending_channels"] = json.loads(d["pending_channels"] or "[]")
        d["sent_channels"] = json.loads(d["sent_channels"] or "[]")
        return d

    def get(self, key):
        with self._lock:
            r = self.db.execute(
                "SELECT * FROM notifications WHERE idempotency_key=?",
                (key,)).fetchone()
        return self._row(r) if r else None

    def due_rows(self, ts, limit=20):
        with self._lock:
            rows = self.db.execute(
                "SELECT * FROM notifications WHERE status='pending'"
                " AND next_attempt_at<=? ORDER BY created_at LIMIT ?",
                (ts, int(limit))).fetchall()
        return [self._row(r) for r in rows]

    def update(self, key, pending_channels, sent_channels, attempts,
               next_attempt_at, status, last_error=None):
        with self._lock:
            self.db.execute(
                "UPDATE notifications SET pending_channels=?,"
                " sent_channels=?, attempts=?, next_attempt_at=?,"
                " status=?, last_error=? WHERE idempotency_key=?",
                (json.dumps(list(pending_channels)),
                 json.dumps(list(sent_channels)), int(attempts),
                 float(next_attempt_at), status, last_error, key))
            self.db.commit()

    def counts(self):
        with self._lock:
            rows = dict(self.db.execute(
                "SELECT status, COUNT(*) FROM notifications"
                " GROUP BY status").fetchall())
        return {s: rows.get(s, 0)
                for s in ("pending", "sent", "unavailable", "dead")}

    def get_cooldowns(self):
        with self._lock:
            return dict(self.db.execute(
                "SELECT kind, ts FROM notify_cooldown").fetchall())

    def set_cooldown(self, kind, ts):
        with self._lock:
            self.db.execute(
                "INSERT INTO notify_cooldown(kind, ts) VALUES(?,?)"
                " ON CONFLICT(kind) DO UPDATE SET ts=excluded.ts",
                (kind, float(ts)))
            self.db.commit()


class Monitor:
    """Reguły zdarzeń: priorytety, deduplikacja/cooldown, powiadomienia.

    Powiadomienia idą przez trwałą NotificationQueue (domyślnie ten sam
    plik SQLite co EventStore): emit próbuje od razu, nieudane kanały
    ponawia flush_notifications() z backoffem (woła też check_status,
    throttlowane). Po restarcie zaległe wpisy czekają w kolejce.
    """

    def __init__(self, store, notifier=None, rules=None, queue=None,
                 flush_interval_s=5.0):
        self.store, self.notifier = store, notifier or Notifier()
        self.rules = rules or RULES
        self.flush_interval_s = float(flush_interval_s)
        self._lock = threading.RLock()
        self._last_flush = -1e18
        if queue is None and getattr(store, "path", None):
            queue = NotificationQueue(store.path)
        self.queue = queue
        self._last_notify = queue.get_cooldowns() if queue else {}

    def emit(self, kind, msg, ts=None, payload=None, client_id=None):
        ts = time.time() if ts is None else ts
        priority, cooldown, notify = self.rules.get(kind, ("info", 0, False))
        with self._lock:
            if client_id:
                existing = self.store.get_by_client_id(client_id)
                if existing:  # resync offline: bez duplikatu i bez re-notify
                    return {"id": existing["id"], "kind": existing["kind"],
                            "priority": existing["priority"],
                            "notified": existing["notified"],
                            "suppressed": False, "queued": False,
                            "delivery": {}, "duplicate": True}
            due = notify and ts - self._last_notify.get(kind, -1e18) >= cooldown
            eid = self.store.add(kind, msg, priority, ts=ts, notified=False,
                                 payload=payload, client_id=client_id)
            out = {"id": eid, "kind": kind, "priority": priority,
                   "notified": False, "suppressed": bool(notify and not due),
                   "queued": False, "delivery": {}}
            if not due:
                return out
            key = f"evt-{eid}"
            channels = self._configured_channels()
            # Cooldown liczy się od zakolejkowania: offline nie spamuje
            # kolejki kolejnymi wpisami tego samego rodzaju.
            self._last_notify[kind] = ts
            if self.queue is not None:
                self.queue.set_cooldown(kind, ts)
                self.queue.enqueue(key, f"UGV {kind}", msg, priority,
                                   channels, ts=ts)
                delivery = self._flush_locked(ts)
                row = self.queue.get(key) or {}
                out["notified"] = bool(row.get("sent_channels"))
                out["queued"] = row.get("status") == "pending"
                out["delivery"] = delivery.get(key, {})
            else:  # store bez ścieżki: wysyłka bezpośrednia, bez retry
                res = self._send(f"UGV {kind}", msg, priority, channels, key)
                out["notified"] = any(v == "sent" for v in res.values())
                out["delivery"] = res
            out["idempotency_key"] = key
            if out["notified"]:
                self.store.set_notified(eid, True)
            return out

    def _configured_channels(self):
        channels_fn = getattr(self.notifier, "channels", None)
        if callable(channels_fn):
            configured = [c for c in CHANNELS if channels_fn().get(c)]
            if configured:
                return configured
        # Brak konfiguracji: jedna próba bezpośrednia zamknie wpis jako
        # unavailable (nie udajemy wysyłki, nie ponawiamy w nieskończoność).
        return list(CHANNELS)

    def _send(self, title, msg, priority, channels, key):
        try:
            return self.notifier.send(title, msg, priority,
                                      channels=channels,
                                      idempotency_key=key)
        except TypeError:
            # Notifier o starym interfejsie send(title, msg, priority).
            return self.notifier.send(title, msg, priority)

    def flush_notifications(self, ts=None, force=False):
        """Ponów zaległe powiadomienia (retry/backoff). Zwraca
        {klucz_idempotencji: {kanał: wynik, status: ...}}."""
        ts = time.time() if ts is None else ts
        with self._lock:
            if not force and ts - self._last_flush < self.flush_interval_s:
                return {}
            return self._flush_locked(ts)

    def _flush_locked(self, ts):
        self._last_flush = ts
        if self.queue is None:
            return {}
        delivery = {}
        for row in self.queue.due_rows(ts):
            pending = list(row["pending_channels"])
            res = self._send(row["title"], row["msg"], row["priority"],
                             pending, row["idempotency_key"])
            sent = [c for c in pending if res.get(c) == "sent"]
            failed = [c for c in pending
                      if str(res.get(c, "")).startswith("error")]
            # 'unavailable'/brak wyniku: kanał zdejmujemy bez retry.
            sent_channels = list(row["sent_channels"]) + \
                [c for c in sent if c not in row["sent_channels"]]
            attempts = row["attempts"]
            last_error = "; ".join(f"{c}: {res[c]}" for c in failed) or None
            if failed:
                attempts += 1
                if attempts >= self.queue.max_attempts:
                    status, next_at, pending_after = "dead", ts, []
                else:
                    status = "pending"
                    next_at = ts + self.queue.backoff_delay(attempts)
                    pending_after = failed
            else:
                status = "sent" if sent_channels else "unavailable"
                next_at, pending_after = ts, []
            self.queue.update(row["idempotency_key"], pending_after,
                              sent_channels, attempts, next_at, status,
                              last_error)
            delivery[row["idempotency_key"]] = {**res, "status": status}
        return delivery

    def status(self):
        return {"channels": self.notifier.status(),
                "queue": self.queue.counts() if self.queue else None}

    def check_status(self, st, ts=None):
        """Reguły ze statusu pojazdu; zwraca listę wyemitowanych zdarzeń.
        Przy okazji ponawia zaległe powiadomienia (throttling flush)."""
        ts = time.time() if ts is None else ts
        out = []
        if not isinstance(st, dict):
            return out
        batt = st.get("battery_pct")
        if isinstance(batt, (int, float)) and not isinstance(batt, bool):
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
        self.flush_notifications(ts=ts)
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
    """Harmonogramy patroli cron-like; bez samowznowienia po fault.

    Bramka telemetrii: due tylko przy available is True, state=ARMED,
    armed i AUTO (auto=True albo mode=AUTO), rc_ok=True, bez zatrzasku
    STOP i baterii >= min_battery. DISARMED/brak danych => [].
    Zablokowany termin nie jest konsumowany. Wykonane terminy są trwałe
    przy state_path (plik SQLite; może być ten sam co events.db) albo
    env UGV_SCHEDULER_DB; zapis następuje przed zwróceniem due
    (at-most-once start także po restarcie w tej samej minucie).
    """

    def __init__(self, min_battery=30.0, state_path=None):
        self.min_battery = min_battery
        self._lock = threading.RLock()
        self._fired = set()  # (nazwa, data, godzina) — raz na termin
        state_path = state_path or os.environ.get("UGV_SCHEDULER_DB")
        self.db = None
        if state_path:
            self.db = _connect(state_path)
            with self._lock:
                self.db.execute(
                    "CREATE TABLE IF NOT EXISTS scheduler_fired("
                    "key TEXT PRIMARY KEY, fired_at REAL)")
                self.db.commit()
                for (key,) in self.db.execute(
                        "SELECT key FROM scheduler_fired"):
                    parts = key.rsplit("|", 2)
                    if len(parts) == 3:
                        self._fired.add(tuple(parts))

    def _telemetry_ok(self, status):
        if not isinstance(status, dict) or not status:
            return False
        if status.get("available") is not True:
            return False
        if status.get("stop_latch"):
            return False  # harmonogram nie odblokowuje zatrzasku STOP
        if status.get("armed") is not True or status.get("rc_ok") is not True:
            return False
        if status.get("auto") is not True and \
                str(status.get("mode", "")).upper() != "AUTO":
            return False
        batt = status.get("battery_pct")
        if not isinstance(batt, (int, float)) or isinstance(batt, bool) \
                or not math.isfinite(batt) or batt < self.min_battery:
            return False  # brak telemetrii baterii = nie startujemy
        if status.get("state") != "ARMED":
            return False  # DISARMED/FAULT/ESTOP: start tylko operator
        return True

    def _mark_fired(self, key, now):
        """True gdy termin zapisano teraz; False gdy był już wykonany."""
        with self._lock:
            if key in self._fired:
                return False
            if self.db is not None:
                cur = self.db.execute(
                    "INSERT OR IGNORE INTO scheduler_fired(key, fired_at)"
                    " VALUES(?,?)", ("|".join(key), now.timestamp()))
                self.db.commit()
                if cur.rowcount != 1:
                    self._fired.add(key)
                    return False
            self._fired.add(key)
            return True

    def due(self, schedules, now, status):
        """Lista harmonogramów do startu teraz; [] bez pełnej telemetrii."""
        if not self._telemetry_ok(status):
            return []
        out = []
        for raw in schedules or []:
            try:
                s = validate_schedule(raw)
            except (ValueError, AttributeError):
                continue
            if not s["enabled"] or now.weekday() not in s["days"]:
                continue
            if now.strftime("%H:%M") != s["time"]:
                continue
            key = (s["name"], now.strftime("%Y-%m-%d"), s["time"])
            if self._mark_fired(key, now):
                out.append(s)
        return out
