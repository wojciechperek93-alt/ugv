"""POWER: automat stanów zasilania SBC UGV (wake / shutdown / restart).

Kontrakt (Issue #3, POWER):
- Stany: OFF / STANDBY / BOOTING / READY/DISARMED / SHUTTING_DOWN /
  FAULT / UNKNOWN. OFF = fizyczne odłączenie (zdalnie nieosiągalny).
- Komenda != potwierdzenie: adapter zwraca tylko przyjęcie komendy
  (ack); stan jest potwierdzony dopiero, gdy świeży odczyt fizyczny
  (sygnał zwrotny) pokaże docelowy stan. Status rozróżnia
  ``command.confirmed`` od ``physical_state``.
- Brak fałszywego online: ``online`` tylko przy świeżym, osiągalnym
  odczycie; po zerwaniu łącza / przeterminowaniu stan efektywny to
  UNKNOWN (ostatni znany stan osobno, z wiekiem danych).
- Po odzyskaniu zasilania: STANDBY, nigdy samoczynne BOOTING.
- Wake wyłącznie uruchamia elektronikę: nie uzbraja napędu (brak
  metody arm), nie omija RC / E-stop / ładowania / precharge.
  Po boot/reconnect/restart zawsze DISARMED; uzbrojenie po boot
  zgłoszone przez sygnał zwrotny = FAULT.
- Shutdown/restart tylko po potwierdzonym bezpiecznym zatrzymaniu
  i rozbrojeniu oraz gotowości usług do zamknięcia (jawne True w
  świeżym odczycie; brak danych = odmowa). Timeout / brak
  potwierdzenia NIGDY nie odcina zasilania (adapter nie ma metody
  force-cut) i nie jest E-stopem.
- REAL nieaktywny bez jawnej konfiguracji i potwierdzonych
  parametrów sprzętowych: jawny błąd, zero udawania kompatybilności.
"""
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime

OFF = "OFF"
STANDBY = "STANDBY"
BOOTING = "BOOTING"
READY_DISARMED = "READY/DISARMED"
SHUTTING_DOWN = "SHUTTING_DOWN"
FAULT = "FAULT"
UNKNOWN = "UNKNOWN"
STATES = (OFF, STANDBY, BOOTING, READY_DISARMED, SHUTTING_DOWN,
          FAULT, UNKNOWN)
STATE_LABELS_PL = {
    OFF: "Wyłączony fizycznie (OFF)",
    STANDBY: "Czuwanie (STANDBY) — SBC i napęd wyłączone",
    BOOTING: "Uruchamianie SBC (BOOTING)",
    READY_DISARMED: "Gotowy, rozbrojony (READY/DISARMED)",
    SHUTTING_DOWN: "Kontrolowane wyłączanie (SHUTTING_DOWN)",
    FAULT: "Błąd zasilania (FAULT)",
    UNKNOWN: "Stan nieznany (UNKNOWN) — brak świeżego potwierdzenia",
}
_TRANSITIONAL = (BOOTING, SHUTTING_DOWN)


class PowerError(Exception):
    """Odmowa/błąd POWER z kodem maszynowym i statusem HTTP."""

    def __init__(self, code, message, http_status=409):
        super().__init__(message)
        self.code, self.message = code, message
        self.http_status = http_status


class PowerNotConfiguredError(PowerError):
    def __init__(self, message):
        super().__init__("real_not_configured", message, 503)


class PowerLinkError(PowerError):
    def __init__(self, message="brak łączności z modułem zasilania"):
        super().__init__("link_down", message, 503)


@dataclass
class PhysicalSnapshot:
    """Odczyt fizyczny z sygnału zwrotnego (nie komenda)."""
    reachable: bool
    physical_state: str = UNKNOWN
    armed: object = None            # True/False/None=brak danych
    moving: object = None
    speed_ms: object = None
    safe_stopped_confirmed: object = None
    services_ready_to_stop: object = None
    low_voltage: bool = False
    battery_v: object = None
    charging: object = None
    observed_at: float = 0.0        # zegar monotoniczny kontrolera
    detail: str = ""


@dataclass
class CommandAck:
    """Przyjęcie komendy przez adapter — NIE jest potwierdzeniem
    stanu fizycznego."""
    accepted: bool
    command_id: str
    detail: str = ""


class PowerAdapter:
    """Interfejs adaptera. Implementacja REAL musi dostarczyć
    prawdziwy sygnał zwrotny; samo wysłanie komendy nie wystarcza."""
    mode = "real"
    active = False
    inactive_reason = "adapter nieaktywny"

    def probe(self, now):
        raise NotImplementedError

    def request_wake(self, command_id, now):
        raise NotImplementedError

    def request_shutdown(self, command_id, restart, now):
        raise NotImplementedError
    # Celowo brak force_cut()/power_off_hard(): timeout ani brak
    # potwierdzenia nie mogą odcinać zasilania, zwłaszcza w ruchu.


class DemoPowerAdapter(PowerAdapter):
    """Mock fizyki POWER (DEMO): przejścia w czasie, awarie łącza,
    niskie napięcie, zanik/odzyskanie prądu. Nie dotyka sprzętu."""
    mode = "demo"
    active = True
    inactive_reason = ""

    def __init__(self, initial_state=STANDBY, boot_delay_s=2.0,
                 shutdown_delay_s=2.0):
        if initial_state not in STATES:
            raise ValueError(f"nieznany stan demo: {initial_state}")
        self.physical_state = initial_state
        self.boot_delay_s = float(boot_delay_s)
        self.shutdown_delay_s = float(shutdown_delay_s)
        self._transition_at = None
        self._next_state = None
        self._restart_pending = False
        # wstrzykiwanie usterek / warunków (testy, symulacja UI)
        self.link_down = False
        self.fail_boot = False
        self.fail_shutdown = False
        self.low_voltage = False
        self.battery_v = 39.0
        self.charging = False
        self.armed = False
        self.moving = False
        self.speed_ms = 0.0
        self.safe_stopped_confirmed = True
        self.services_ready_to_stop = True
        self.arm_after_boot = False   # usterka: uzbrojenie po boot
        self.wake_calls = 0
        self.shutdown_calls = 0
        self.force_cut_calls = 0      # nigdy nie rośnie (brak metody)

    def _advance(self, now):
        if self._transition_at is None or now < self._transition_at:
            return
        if self.physical_state == BOOTING and self.fail_boot:
            return  # zawieszony boot -> timeout kontrolera = FAULT
        if self.physical_state == SHUTTING_DOWN and self.fail_shutdown:
            return
        self.physical_state = self._next_state
        self._transition_at = None
        self._next_state = None
        if self.physical_state == READY_DISARMED:
            self.armed = bool(self.arm_after_boot)
            self.moving, self.speed_ms = False, 0.0
            self.safe_stopped_confirmed = True
        if self.physical_state == STANDBY:
            self.armed = self.moving = False
            self.speed_ms = 0.0
            if self._restart_pending:
                self._restart_pending = False
                self.physical_state = BOOTING
                self._next_state = READY_DISARMED
                self._transition_at = now + self.boot_delay_s

    def probe(self, now):
        if self.link_down or self.physical_state == OFF:
            raise PowerLinkError(
                "moduł zasilania nieosiągalny (DEMO: łącze zerwane "
                "albo fizyczne OFF)")
        self._advance(now)
        return PhysicalSnapshot(
            reachable=True, physical_state=self.physical_state,
            armed=self.armed, moving=self.moving,
            speed_ms=self.speed_ms,
            safe_stopped_confirmed=self.safe_stopped_confirmed,
            services_ready_to_stop=self.services_ready_to_stop,
            low_voltage=self.low_voltage, battery_v=self.battery_v,
            charging=self.charging, observed_at=now,
            detail="mock DEMO")

    def request_wake(self, command_id, now):
        if self.link_down:
            raise PowerLinkError()
        self.wake_calls += 1
        if self.physical_state == STANDBY:
            self.physical_state = BOOTING
            self._next_state = READY_DISARMED
            self._transition_at = now + self.boot_delay_s
            self.armed = False  # wake nigdy nie uzbraja
        return CommandAck(True, command_id, "komenda wake przyjęta "
                          "(DEMO); czekam na sygnał zwrotny")

    def request_shutdown(self, command_id, restart, now):
        if self.link_down:
            raise PowerLinkError()
        self.shutdown_calls += 1
        if self.physical_state == READY_DISARMED:
            self.physical_state = SHUTTING_DOWN
            self._next_state = STANDBY
            self._transition_at = now + self.shutdown_delay_s
            self._restart_pending = bool(restart)
        return CommandAck(True, command_id,
                          "komenda shutdown/restart przyjęta (DEMO); "
                          "czekam na sygnał zwrotny")

    # -- symulacja fizyki dla testów/UI demo -------------------------
    def set_moving(self, moving=True, speed_ms=1.2):
        self.moving = bool(moving)
        self.speed_ms = float(speed_ms) if moving else 0.0
        self.safe_stopped_confirmed = not moving
        if moving:
            self.armed = True

    def power_cut(self):
        """Zanik zasilania gałęzi czuwania: fizyczne OFF."""
        self.physical_state = OFF
        self._transition_at = self._next_state = None
        self._restart_pending = False
        self.armed = self.moving = False
        self.speed_ms = 0.0

    def power_restore(self):
        """Powrót zasilania: wyłącznie STANDBY, bez autostartu SBC."""
        self.physical_state = STANDBY
        self._transition_at = self._next_state = None
        self._restart_pending = False
        self.armed = self.moving = False
        self.speed_ms = 0.0


@dataclass
class RealPowerConfig:
    """Jawna konfiguracja REAL. Wszystkie pola wymagane; parametry
    sprzętowe muszą być potwierdzone na sprzęcie (TBD w
    hardware/PYTANIA_I_POMIARY_TBD.md), inaczej REAL nieaktywny."""
    enabled: bool = False
    interface: str = ""             # np. interfejs routera/modułu
    device_id: str = ""
    feedback_source: str = ""       # źródło sygnału zwrotnego
    hardware_params_confirmed: bool = False

    def missing(self):
        out = []
        if not self.enabled:
            out.append("enabled != true (jawne włączenie)")
        if not str(self.interface).strip():
            out.append("interface")
        if not str(self.device_id).strip():
            out.append("device_id")
        if not str(self.feedback_source).strip():
            out.append("feedback_source (sygnał zwrotny)")
        if not self.hardware_params_confirmed:
            out.append("hardware_params_confirmed (pomiary TBD)")
        return out

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        return cls(
            enabled=data.get("enabled") is True,
            interface=str(data.get("interface") or ""),
            device_id=str(data.get("device_id") or ""),
            feedback_source=str(data.get("feedback_source") or ""),
            hardware_params_confirmed=(
                data.get("hardware_params_confirmed") is True))


class InactiveRealAdapter(PowerAdapter):
    """REAL bez kompletnej konfiguracji/transportu: jawnie
    nieaktywny, każda komenda = błąd, status bez fałszywego online."""
    mode = "real"
    active = False

    def __init__(self, reason):
        self.inactive_reason = reason

    def probe(self, now):
        return PhysicalSnapshot(
            reachable=False, physical_state=UNKNOWN, observed_at=0.0,
            detail=self.inactive_reason)

    def request_wake(self, command_id, now):
        raise PowerNotConfiguredError(self.inactive_reason)

    def request_shutdown(self, command_id, restart, now):
        raise PowerNotConfiguredError(self.inactive_reason)


class RealPowerAdapter(PowerAdapter):
    """Adapter REAL na wstrzykniętym transporcie sprzętowym.

    Transport (do dostarczenia po potwierdzeniu interfejsu routera
    na sprzęcie, TBD) musi mieć probe(now) -> PhysicalSnapshot|dict,
    request_wake(command_id, now), request_shutdown(command_id,
    restart, now) -> CommandAck|dict. Bez transportu albo bez
    kompletnej konfiguracji adapter jest nieaktywny — patrz
    create_adapter()."""
    mode = "real"

    def __init__(self, config, transport):
        missing = config.missing() if config else ["konfiguracja"]
        if missing:
            raise PowerNotConfiguredError(
                "REAL POWER nieaktywny — brak: " + ", ".join(missing))
        if transport is None:
            raise PowerNotConfiguredError(
                "REAL POWER nieaktywny — brak transportu sprzętowego "
                "(interfejs routera TBD, patrz hardware/POWER_SCHEMAT.md)")
        self.config, self.transport = config, transport
        self.active = True
        self.inactive_reason = ""

    def probe(self, now):
        snap = self.transport.probe(now)
        if isinstance(snap, dict):
            snap = PhysicalSnapshot(**snap)
        if snap.physical_state not in STATES:
            raise PowerLinkError(
                f"sygnał zwrotny: nieznany stan {snap.physical_state!r}")
        return snap

    def request_wake(self, command_id, now):
        ack = self.transport.request_wake(command_id, now)
        return ack if isinstance(ack, CommandAck) else CommandAck(
            bool((ack or {}).get("accepted")), command_id,
            str((ack or {}).get("detail") or ""))

    def request_shutdown(self, command_id, restart, now):
        ack = self.transport.request_shutdown(command_id, restart, now)
        return ack if isinstance(ack, CommandAck) else CommandAck(
            bool((ack or {}).get("accepted")), command_id,
            str((ack or {}).get("detail") or ""))


def create_adapter(mode="demo", config=None, transport=None, **demo_kw):
    """DEMO = mock; REAL = aktywny tylko z kompletną jawną
    konfiguracją i transportem, inaczej InactiveRealAdapter."""
    mode = str(mode or "demo").lower()
    if mode == "demo":
        return DemoPowerAdapter(**demo_kw)
    if mode != "real":
        raise ValueError(f"nieznany tryb POWER: {mode!r} (demo|real)")
    cfg = config if isinstance(config, RealPowerConfig) \
        else RealPowerConfig.from_dict(config)
    missing = cfg.missing()
    if missing:
        return InactiveRealAdapter(
            "REAL POWER nieaktywny bez jawnej konfiguracji — brak: "
            + ", ".join(missing) +
            ". Skonfiguruj wg power/README.md; sprzęt TBD.")
    if transport is None:
        return InactiveRealAdapter(
            "REAL POWER nieaktywny — konfiguracja kompletna, ale brak "
            "transportu sprzętowego (interfejs routera/modułu TBD, "
            "patrz hardware/POWER_SCHEMAT.md).")
    return RealPowerAdapter(cfg, transport)


_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def validate_wake_schedule(entries):
    """Harmonogram wake: [{id?, time HH:MM, days [0=pon..6=niedz],
    enabled}]. Wake z harmonogramu nie jest uzbrojeniem."""
    if not isinstance(entries, list) or len(entries) > 32:
        raise ValueError("harmonogram wake: lista maks. 32 pozycji")
    out = []
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            raise ValueError("harmonogram wake: pozycja musi być obiektem")
        t = str(e.get("time") or "")
        if not _TIME_RE.match(t):
            raise ValueError(f"harmonogram wake: zła godzina {t!r} "
                             "(oczekiwano HH:MM)")
        days = e.get("days", list(range(7)))
        if not isinstance(days, list) or not days or any(
                not isinstance(d, int) or isinstance(d, bool)
                or d < 0 or d > 6 for d in days):
            raise ValueError("harmonogram wake: days = lista 0..6 "
                             "(0=poniedziałek)")
        out.append({"id": str(e.get("id") or f"wake-{i + 1}")[:40],
                    "time": t, "days": sorted(set(days)),
                    "enabled": e.get("enabled", True) is not False})
    ids = [e["id"] for e in out]
    if len(set(ids)) != len(ids):
        raise ValueError("harmonogram wake: zduplikowane id")
    return out


class ReplayGuard:
    """Ochrona replay/duplikat komend: nonce jednorazowy + okno
    czasu + idempotency_key (powtórka tej samej komendy zwraca
    zapisany wynik bez ponownego wykonania)."""

    def __init__(self, window_s=120, clock=time.time, max_entries=512):
        self.window_s = max(5, int(window_s))
        self._clock = clock
        self.max_entries = max_entries
        self._nonces = {}       # nonce -> (actor, action, expires)
        self._results = {}      # idem key -> (actor, action, result, exp)
        self._lock = threading.Lock()

    def check(self, actor, action, nonce, ts, idempotency_key=None):
        """Zwraca ("ok", None) albo ("duplicate", zapisany wynik).
        Rzuca PowerError przy replay / złym oknie czasu."""
        now = float(self._clock())
        try:
            ts = float(ts)
        except (TypeError, ValueError):
            raise PowerError("bad_timestamp",
                             "komenda wymaga ts (czas klienta, s)", 400)
        if abs(now - ts) > self.window_s:
            raise PowerError(
                "stale_command",
                f"komenda poza oknem czasu ±{self.window_s} s "
                "(replay/stary zegar) — odrzucona", 409)
        nonce = str(nonce or "")
        if not 8 <= len(nonce) <= 128:
            raise PowerError("bad_nonce",
                             "komenda wymaga nonce 8–128 znaków", 400)
        key = str(idempotency_key or "")
        if key and not 8 <= len(key) <= 128:
            raise PowerError("bad_idempotency_key",
                             "idempotency_key 8–128 znaków", 400)
        with self._lock:
            self._purge(now)
            if key and key in self._results:
                r_actor, r_action, result, _ = self._results[key]
                if r_actor != actor or r_action != action:
                    raise PowerError(
                        "idempotency_conflict",
                        "idempotency_key użyty dla innej komendy", 409)
                return "duplicate", result
            if nonce in self._nonces:
                raise PowerError(
                    "replay", "nonce już użyty — replay odrzucony", 409)
            self._nonces[nonce] = (actor, action, now + self.window_s)
            return "ok", None

    def record_result(self, actor, action, idempotency_key, result):
        if not idempotency_key:
            return
        with self._lock:
            self._purge(float(self._clock()))
            self._results[str(idempotency_key)] = (
                actor, action, result,
                float(self._clock()) + self.window_s)

    def _purge(self, now):
        self._nonces = {k: v for k, v in self._nonces.items()
                        if v[2] > now}
        self._results = {k: v for k, v in self._results.items()
                         if v[3] > now}
        while len(self._nonces) > self.max_entries:
            self._nonces.pop(next(iter(self._nonces)))
        while len(self._results) > self.max_entries:
            self._results.pop(next(iter(self._results)))


class PowerController:
    """Automat stanów POWER nad adapterem (demo mock / REAL)."""

    def __init__(self, adapter, clock=time.monotonic,
                 wall_clock=time.time, boot_timeout_s=180,
                 shutdown_timeout_s=180, stale_after_s=15,
                 schedule=None, on_event=None):
        self.adapter = adapter
        self._clock, self._wall = clock, wall_clock
        self.boot_timeout_s = float(boot_timeout_s)
        self.shutdown_timeout_s = float(shutdown_timeout_s)
        self.stale_after_s = float(stale_after_s)
        self.state = UNKNOWN
        self.last_known_state = UNKNOWN
        self._snapshot = None
        self._last_observed_at = None
        self._reachable = False
        self._pending = None        # oczekiwana komenda + deadline
        self._command = None        # ostatnia komenda (ack vs confirmed)
        self._fault = ""
        self._transition_since = None
        self._prev_physical = UNKNOWN
        self.schedule = validate_wake_schedule(schedule or [])
        self._schedule_fired = set()
        self.events = []
        self._on_event = on_event
        self._lock = threading.RLock()

    # -- pomocnicze ---------------------------------------------------
    def _now(self):
        return float(self._clock())

    def _event(self, kind, detail="", actor=""):
        rec = {"t": datetime.fromtimestamp(
                   float(self._wall())).isoformat(timespec="seconds"),
               "kind": kind, "detail": str(detail)[:200],
               "actor": str(actor or "")[:40], "state": self.state}
        self.events.append(rec)
        del self.events[:-200]
        if self._on_event:
            try:
                self._on_event(rec)
            except Exception:
                pass
        return rec

    def _require_active(self):
        if not getattr(self.adapter, "active", False):
            raise PowerNotConfiguredError(
                getattr(self.adapter, "inactive_reason", "")
                or "REAL POWER nieaktywny bez jawnej konfiguracji")

    # -- odczyt fizyczny / potwierdzenia / timeouty -------------------
    def refresh(self):
        """Świeży odczyt sygnału zwrotnego; aktualizuje stan,
        potwierdzenia komend i timeouty. Zwraca status()."""
        with self._lock:
            now = self._now()
            try:
                snap = self.adapter.probe(now)
            except PowerError as exc:
                snap = PhysicalSnapshot(
                    reachable=False, physical_state=UNKNOWN,
                    observed_at=0.0, detail=exc.message)
            if snap.reachable and snap.observed_at and \
                    now - snap.observed_at > self.stale_after_s:
                snap = PhysicalSnapshot(
                    reachable=False, physical_state=UNKNOWN,
                    observed_at=snap.observed_at,
                    detail="sygnał zwrotny przeterminowany "
                           f"(>{self.stale_after_s:g} s)")
            if not snap.reachable:
                self._reachable = False
                self.state = UNKNOWN   # brak fałszywego online
                return self.status()
            self._reachable = True
            self._snapshot = snap
            self._last_observed_at = now
            physical = snap.physical_state
            prev = self._prev_physical
            self._prev_physical = physical
            self.last_known_state = physical
            if physical in _TRANSITIONAL:
                if prev != physical or self._transition_since is None:
                    self._transition_since = now
            else:
                self._transition_since = None
            # uzbrojenie zgłoszone zaraz po boot = naruszenie kontraktu
            if prev == BOOTING and physical == READY_DISARMED \
                    and snap.armed is True:
                self._fault = ("napęd zgłoszony jako UZBROJONY po boot "
                               "— wymagane DISARMED; FAULT, brak "
                               "automatycznego działania")
                self.state = FAULT
                self._event("fault", self._fault)
                return self.status()
            self._confirm_pending(physical, now)
            if self._check_timeout(physical, now):
                return self.status()
            if physical in (STANDBY, READY_DISARMED, OFF):
                if self._fault and not self._pending:
                    self._event("fault_cleared",
                                f"stan fizyczny {physical}")
                self._fault = ""
            self.state = FAULT if (self._fault and
                                   physical in _TRANSITIONAL) \
                else physical
            return self.status()

    def _confirm_pending(self, physical, now):
        p = self._pending
        if not p:
            return
        if p["action"] == "wake" and physical == READY_DISARMED:
            self._finish_command(True, "sygnał zwrotny: "
                                 "READY/DISARMED")
        elif p["action"] == "shutdown" and physical == STANDBY:
            self._finish_command(True, "sygnał zwrotny: STANDBY "
                                 "(SBC wyłączony)")
        elif p["action"] == "restart" and physical == BOOTING \
                and p.get("stage") == "shutdown":
            p["stage"] = "boot"
            p["deadline"] = now + self.boot_timeout_s
            if self._command:
                self._command["detail"] = (
                    "shutdown potwierdzony sygnałem zwrotnym; "
                    "SBC startuje ponownie (po boot DISARMED)")
        elif p["action"] == "restart" and physical == READY_DISARMED:
            self._finish_command(True, "sygnał zwrotny po restarcie: "
                                 "READY/DISARMED")

    def _finish_command(self, confirmed, detail):
        if self._command:
            self._command["confirmed"] = confirmed
            self._command["detail"] = detail
            self._command["timed_out"] = not confirmed
        action = (self._pending or {}).get("action", "")
        self._pending = None
        self._event("command_confirmed" if confirmed
                    else "command_timeout", f"{action}: {detail}")

    def _check_timeout(self, physical, now):
        """Timeout przejścia = FAULT + alarm; NIGDY odcięcie
        zasilania (adapter nie ma takiej operacji)."""
        if self._fault and physical in _TRANSITIONAL \
                and not self._pending:
            self.state = FAULT  # zatrzask do stabilnego stanu fizycznego
            return True
        deadline = None
        if self._pending:
            deadline = self._pending["deadline"]
        elif physical in _TRANSITIONAL and self._transition_since:
            limit = self.boot_timeout_s if physical == BOOTING \
                else self.shutdown_timeout_s
            deadline = self._transition_since + limit
        if deadline is None or now <= deadline:
            return False
        if physical == BOOTING:
            self._fault = ("timeout startu SBC — brak potwierdzenia "
                           "READY/DISARMED; zasilanie NIE zostało "
                           "odcięte, sprawdź SBC lokalnie")
        elif physical == SHUTTING_DOWN:
            self._fault = ("timeout wyłączania — brak potwierdzenia "
                           "STANDBY; zasilanie NIE zostało odcięte "
                           "(zwłaszcza nie w ruchu), sprawdź SBC")
        else:
            self._fault = ("brak potwierdzenia komendy w czasie; "
                           "zasilanie NIE zostało odcięte")
        if self._pending:
            self._finish_command(False, self._fault)
        self.state = FAULT
        self._event("fault", self._fault)
        return True

    # -- komendy --------------------------------------------------------
    def _send(self, action, send_fn, timeout_s, actor, restart=False):
        command_id = "pow-" + secrets.token_urlsafe(9)
        ack = send_fn(command_id)
        now = self._now()
        self._command = {
            "id": command_id, "action": action, "actor": actor,
            "ack_accepted": bool(ack.accepted),
            "confirmed": None,   # None = oczekiwanie na sygnał zwrotny
            "timed_out": False,
            "detail": ack.detail or "komenda wysłana; brak jeszcze "
                                    "potwierdzenia fizycznego",
            "sent_at": datetime.fromtimestamp(
                float(self._wall())).isoformat(timespec="seconds")}
        self._pending = {"action": action, "command_id": command_id,
                         "deadline": now + timeout_s,
                         "stage": "shutdown" if restart else action}
        self._event("command_sent", f"{action} ({command_id})", actor)
        self.refresh()
        return self.status()

    def wake(self, actor=""):
        """Wybudź SBC ze STANDBY. Nie uzbraja; duplikat w BOOTING/
        READY = no-op bez drugiej komendy do adaptera."""
        with self._lock:
            self._require_active()
            self.refresh()
            if self.state in (BOOTING, READY_DISARMED):
                return {**self.status(), "duplicate": True,
                        "note": "SBC już startuje/gotowy — duplikat "
                                "wake zignorowany"}
            if self.state != STANDBY:
                raise PowerError(
                    "wake_not_allowed",
                    f"wake dozwolony tylko ze STANDBY, stan: "
                    f"{self.state} (OFF jest zdalnie nieosiągalny; "
                    "UNKNOWN/FAULT wymaga diagnozy)")
            snap = self._snapshot
            if snap is not None and snap.low_voltage:
                raise PowerError(
                    "low_voltage",
                    "niskie napięcie pakietu — wake zablokowany do "
                    "naładowania / ustąpienia nadzoru niskiego "
                    "napięcia (rezerwa energii)")
            return self._send(
                "wake",
                lambda cid: self.adapter.request_wake(cid, self._now()),
                self.boot_timeout_s, actor)

    def _require_safe_shutdown_gate(self, action):
        self.refresh()
        if self.state == STANDBY and action == "shutdown":
            return False  # już wyłączony: no-op
        if self.state != READY_DISARMED:
            raise PowerError(
                "shutdown_not_allowed",
                f"{action} dozwolony tylko z READY/DISARMED po "
                f"potwierdzonym zatrzymaniu; stan: {self.state}. "
                "Wyłączenie nie jest E-stopem.")
        snap = self._snapshot
        problems = []
        if snap is None or snap.armed is not False:
            problems.append("brak potwierdzenia rozbrojenia "
                            "(armed != false)")
        if snap is None or snap.moving is not False:
            problems.append("brak potwierdzenia postoju (moving)")
        if snap is not None and snap.speed_ms not in (None, 0, 0.0):
            problems.append(f"prędkość {snap.speed_ms} m/s != 0")
        if snap is None or snap.safe_stopped_confirmed is not True:
            problems.append("brak potwierdzenia bezpiecznego "
                            "zatrzymania")
        if snap is None or snap.services_ready_to_stop is not True:
            problems.append("usługi/zapis danych niegotowe do "
                            "zamknięcia")
        if problems:
            raise PowerError(
                "not_safe_to_shutdown",
                f"{action} odrzucony — " + "; ".join(problems) +
                ". Zasilanie nie zostało odcięte.")
        return True

    def shutdown(self, actor=""):
        with self._lock:
            self._require_active()
            if not self._require_safe_shutdown_gate("shutdown"):
                return {**self.status(), "duplicate": True,
                        "note": "SBC już w STANDBY"}
            return self._send(
                "shutdown",
                lambda cid: self.adapter.request_shutdown(
                    cid, False, self._now()),
                self.shutdown_timeout_s, actor)

    def restart(self, actor=""):
        """Restart = kontrolowany shutdown + boot; te same bramki
        co shutdown, po boot zawsze DISARMED. W ruchu odrzucany."""
        with self._lock:
            self._require_active()
            self.refresh()
            if self.state == STANDBY:
                return self.wake(actor=actor)
            if not self._require_safe_shutdown_gate("restart"):
                return self.status()
            return self._send(
                "restart",
                lambda cid: self.adapter.request_shutdown(
                    cid, True, self._now()),
                self.shutdown_timeout_s, actor, restart=True)

    # -- harmonogram wake (nie arm) -------------------------------------
    def set_schedule(self, entries):
        with self._lock:
            self.schedule = validate_wake_schedule(entries)
            self._schedule_fired = set()
            self._event("schedule_change",
                        f"{len(self.schedule)} pozycji wake")
            return list(self.schedule)

    def tick(self, now_dt=None):
        """Odśwież stan i wykonaj harmonogram wake (tylko ze
        STANDBY, raz na minutę pozycji, bez nadrabiania po czasie
        i bez uzbrajania)."""
        with self._lock:
            self.refresh()
            now_dt = now_dt or datetime.fromtimestamp(
                float(self._wall()))
            hhmm = now_dt.strftime("%H:%M")
            for entry in self.schedule:
                if not entry["enabled"] or entry["time"] != hhmm \
                        or now_dt.weekday() not in entry["days"]:
                    continue
                key = (entry["id"], now_dt.date().isoformat(), hhmm)
                if key in self._schedule_fired:
                    continue
                if self.state == READY_DISARMED:
                    self._schedule_fired.add(key)  # już działa
                    continue
                if self.state != STANDBY:
                    continue  # UNKNOWN/OFF/FAULT: retry w tej minucie
                self._schedule_fired.add(key)
                try:
                    self.wake(actor=f"schedule:{entry['id']}")
                    self._event("schedule_wake",
                                f"{entry['id']} {hhmm} (wake, nie arm)")
                except PowerError as exc:
                    self._event("schedule_wake_rejected",
                                f"{entry['id']}: {exc.message}")
            return self.status()

    # -- status -----------------------------------------------------------
    def status(self):
        with self._lock:
            now = self._now()
            age = None if self._last_observed_at is None else \
                max(0.0, now - self._last_observed_at)
            fresh = bool(self._reachable and age is not None
                         and age <= self.stale_after_s)
            snap = self._snapshot if fresh else None
            effective = self.state if fresh else UNKNOWN
            if not getattr(self.adapter, "active", False):
                effective = UNKNOWN
            return {
                "state": effective,
                "state_label_pl": STATE_LABELS_PL[effective],
                "last_known_state": self.last_known_state,
                "physical_state": snap.physical_state if snap
                else None,
                "online": fresh,
                "stale": not fresh,
                "age_s": round(age, 1) if age is not None else None,
                "mode": getattr(self.adapter, "mode", "real"),
                "demo": getattr(self.adapter, "mode", "") == "demo",
                "real_active": bool(
                    getattr(self.adapter, "active", False)
                    and getattr(self.adapter, "mode", "") == "real"),
                "inactive_reason": getattr(
                    self.adapter, "inactive_reason", "") or None,
                "armed": snap.armed if snap else None,
                "moving": snap.moving if snap else None,
                "speed_ms": snap.speed_ms if snap else None,
                "safe_stopped_confirmed":
                    snap.safe_stopped_confirmed if snap else None,
                "low_voltage": snap.low_voltage if snap else None,
                "battery_v": snap.battery_v if snap else None,
                "charging": snap.charging if snap else None,
                "fault": self._fault or None,
                "command": dict(self._command) if self._command
                else None,
                "schedule": list(self.schedule),
                "is_estop": False,
                "note": "Wake nie uzbraja napędu; po boot zawsze "
                        "DISARMED. Wyłączenie POWER nie jest "
                        "E-stopem — niezależny E-stop i RC pozostają.",
            }
