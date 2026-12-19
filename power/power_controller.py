"""POWER: automat stanów zasilania SBC UGV (wake / shutdown / restart).

Kontrakt (Issue #3, POWER):
- Stany: OFF / STANDBY / BOOTING / READY/DISARMED / SHUTTING_DOWN /
  FAULT / UNKNOWN. OFF = fizyczne odłączenie (zdalnie nieosiągalny).
- Komenda != potwierdzenie: adapter zwraca tylko przyjęcie komendy
  (ack); stan jest potwierdzony dopiero, gdy świeży odczyt fizyczny
  (sygnał zwrotny) pokaże docelowy stan. Restart wymaga ponadto
  zaobserwowanej po komendzie sekwencji SHUTTING_DOWN/STANDBY/
  BOOTING albo zmiany ``boot_id`` względem stanu sprzed komendy —
  sam ACK i ponowny odczyt READY nie wystarczą. Odmowa ACK (albo
  ACK z innym id) to jawny błąd i ``command.confirmed=False``.
  Status rozróżnia ``command.confirmed`` od ``physical_state``.
- Brak fałszywego online: ``online`` tylko przy świeżym, osiągalnym
  odczycie z poprawnym ``observed_at`` (czas pomiaru snapshotu, nie
  odbioru); brak/zero/przyszły/nieskończony/przeterminowany czas
  pomiaru = fail-closed (UNKNOWN, shutdown odrzucony). Czas 0 jest
  dozwolony wyłącznie przy jawnej fladze mocka DEMO
  (``allow_zero_observed_at``), nigdy w REAL. Po zerwaniu łącza /
  przeterminowaniu stan efektywny to UNKNOWN (ostatni znany stan
  osobno, z wiekiem danych), a deadline oczekującej komendy działa
  także bez łączności; późny odczyt po deadline nie potwierdza
  komendy i nie powoduje automatycznej ponownej komendy.
- Po odzyskaniu zasilania: STANDBY, nigdy samoczynne BOOTING.
- Wake wyłącznie uruchamia elektronikę: nie uzbraja napędu (brak
  metody arm), nie omija RC / E-stop / ładowania / precharge.
  Po boot/reconnect/restart zawsze DISARMED; uzbrojenie po boot
  zgłoszone przez sygnał zwrotny = zatrzask FAULT, także gdy
  BOOTING przegapiono albo łącze było zerwane. Zatrzask zwalnia
  dopiero świeże potwierdzenie rozbrojenia (``armed is False``)
  i świadomy reset operatora (``reset_fault``). READY/wake/restart
  nie są potwierdzane przy ``armed`` nieznanym albo True.
- Shutdown/restart tylko po potwierdzonym bezpiecznym zatrzymaniu
  i rozbrojeniu oraz gotowości usług do zamknięcia (jawne True w
  świeżym odczycie; brak danych = odmowa). Timeout / brak
  potwierdzenia NIGDY nie odcina zasilania (adapter nie ma metody
  force-cut) i nie jest E-stopem.
- REAL nieaktywny bez jawnej konfiguracji i potwierdzonych
  parametrów sprzętowych: jawny błąd, zero udawania kompatybilności.
"""
import math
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
    # Czas POMIARU snapshotu (zegar monotoniczny kontrolera).
    # None = brak danych; 0 to w REAL sentinel braku, nie pomiar.
    observed_at: object = None
    boot_id: object = None          # id bootu SBC, jeśli transport je zna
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
                 shutdown_delay_s=2.0, allow_zero_observed_at=False):
        if initial_state not in STATES:
            raise ValueError(f"nieznany stan demo: {initial_state}")
        self.physical_state = initial_state
        # Jawna flaga symulacji: mock emituje observed_at=0 (zegar
        # symulacji od zera). Bez niej snapshot ma czas pomiaru=now;
        # w REAL zero jest zawsze odrzucane przez kontroler.
        self.allow_zero_observed_at = bool(allow_zero_observed_at)
        self.boot_id = 1 if initial_state == READY_DISARMED else 0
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
                self.boot_id += 1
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
            charging=self.charging,
            observed_at=0.0 if self.allow_zero_observed_at else now,
            boot_id=self.boot_id, detail="mock DEMO")

    def request_wake(self, command_id, now):
        if self.link_down:
            raise PowerLinkError()
        self.wake_calls += 1
        if self.physical_state == STANDBY:
            self.physical_state = BOOTING
            self.boot_id += 1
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
            reachable=False, physical_state=UNKNOWN, observed_at=None,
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
        self._fault_latched = False       # zatrzask arm-after-boot
        self._fault_disarm_confirmed = False
        self._transition_since = None
        self._prev_physical = UNKNOWN
        self._prev_armed = None
        self._last_boot_id = None
        self._continuity_lost = False     # łącze/invalid od ostatniego odczytu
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
    def _invalid_snapshot_reason(self, snap, now):
        """Fail-closed walidacja snapshotu; None = poprawny i świeży.

        ``observed_at`` to czas pomiaru, nie odbioru. Brak/zero (poza
        jawną flagą mocka DEMO)/przyszły/nieskończony/przeterminowany
        czas pomiaru nigdy nie daje online ani potwierdzenia."""
        if snap.physical_state not in STATES:
            return f"sygnał zwrotny: nieznany stan {snap.physical_state!r}"
        obs = snap.observed_at
        if isinstance(obs, bool) or not isinstance(obs, (int, float)):
            return "sygnał zwrotny bez observed_at (czasu pomiaru)"
        obs = float(obs)
        if not math.isfinite(obs):
            return "sygnał zwrotny z nieskończonym observed_at"
        if obs == 0.0 and not (
                getattr(self.adapter, "mode", "") == "demo"
                and getattr(self.adapter, "allow_zero_observed_at",
                            False) is True):
            return ("sygnał zwrotny z observed_at=0 (brak czasu "
                    "pomiaru; zero dozwolone tylko jawnie w DEMO)")
        if obs < 0.0:
            return "sygnał zwrotny z ujemnym observed_at"
        if obs > now:
            return "sygnał zwrotny z przyszłym observed_at"
        if now - obs > self.stale_after_s:
            return ("sygnał zwrotny przeterminowany "
                    f"(pomiar sprzed {now - obs:g} s > "
                    f"{self.stale_after_s:g} s)")
        return None

    def _handle_unreachable(self, now, detail=""):
        """Zerwane łącze / niepoprawny snapshot: UNKNOWN, brak
        fałszywego online, ale deadline pending działa dalej.
        Żadnej automatycznej ponownej komendy ani odcięcia zasilania."""
        self._reachable = False
        self._continuity_lost = True
        self._check_timeout(None, now)
        self.state = UNKNOWN   # brak fałszywego online
        return self.status()

    def refresh(self):
        """Świeży odczyt sygnału zwrotnego; aktualizuje stan,
        potwierdzenia komend i timeouty. Zwraca status()."""
        with self._lock:
            now = self._now()
            try:
                snap = self.adapter.probe(now)
            except PowerError as exc:
                return self._handle_unreachable(now, exc.message)
            except Exception as exc:  # transport padł = brak łącza
                return self._handle_unreachable(
                    now, f"błąd transportu sygnału zwrotnego: {exc}")
            if isinstance(snap, dict):
                try:
                    snap = PhysicalSnapshot(**snap)
                except Exception:
                    return self._handle_unreachable(
                        now, "sygnał zwrotny w nieznanym formacie")
            if not isinstance(snap, PhysicalSnapshot) \
                    or snap.reachable is not True:
                return self._handle_unreachable(
                    now, getattr(snap, "detail", "")
                    or "moduł zasilania nieosiągalny")
            reason = self._invalid_snapshot_reason(snap, now)
            if reason:
                return self._handle_unreachable(now, reason)
            self._reachable = True
            self._snapshot = snap
            # czas pomiaru snapshotu, NIE czas odbioru
            self._last_observed_at = float(snap.observed_at)
            physical = snap.physical_state
            prev = self._prev_physical
            prev_boot_id = self._last_boot_id
            continuity_lost = self._continuity_lost
            self._continuity_lost = False
            self._prev_physical = physical
            self._prev_armed = snap.armed
            if snap.boot_id is not None:
                self._last_boot_id = snap.boot_id
            self.last_known_state = physical
            if physical in _TRANSITIONAL:
                if prev != physical or self._transition_since is None:
                    self._transition_since = now
            else:
                self._transition_since = None
            # Zatrzask arm-after-boot: trwa mimo kolejnych refresh;
            # zwalnia go dopiero świeże armed=False + reset operatora.
            if self._fault_latched:
                self._fault_disarm_confirmed = snap.armed is False
                self.state = FAULT
                return self.status()
            # Uzbrojenie po boot = naruszenie kontraktu, także przy
            # przegapionym BOOTING / utracie łącza / zmianie boot_id:
            # po reconnect zawsze DISARMED, więc READY+armed po
            # przerwie w łączu też zatrzaskuje FAULT.
            if physical == READY_DISARMED and snap.armed is True \
                    and self._is_boot_context(snap, prev, prev_boot_id,
                                              continuity_lost):
                self._fault = ("napęd zgłoszony jako UZBROJONY po boot "
                               "— wymagane DISARMED; FAULT zatrzask do "
                               "potwierdzonego rozbrojenia i resetu "
                               "operatora, brak automatycznego działania")
                self._fault_latched = True
                self._fault_disarm_confirmed = False
                if self._pending:
                    self._finish_command(False, self._fault)
                self.state = FAULT
                self._event("fault", self._fault)
                return self.status()
            # Deadline PRZED potwierdzeniem: późny odczyt po deadline
            # nie potwierdza komendy.
            if self._check_timeout(physical, now):
                return self.status()
            self._confirm_pending(snap, now)
            if physical in (STANDBY, READY_DISARMED, OFF) \
                    and not self._pending:
                if self._fault:
                    self._event("fault_cleared",
                                f"stan fizyczny {physical}")
                self._fault = ""
            if physical == READY_DISARMED and snap.armed is not False \
                    and snap.armed is not True:
                # armed nieznane: READY/DISARMED niepotwierdzone
                self.state = UNKNOWN
            elif self._fault and physical in _TRANSITIONAL:
                self.state = FAULT
            else:
                self.state = physical
            return self.status()

    def _is_boot_context(self, snap, prev, prev_boot_id,
                         continuity_lost):
        """Czy READY+armed należy traktować jako uzbrojenie po boot,
        a nie zwykłe uzbrojenie RC w trakcie pracy."""
        if self._pending and self._pending["action"] in (
                "wake", "restart"):
            return True
        if prev in (BOOTING, STANDBY, SHUTTING_DOWN, UNKNOWN):
            return True
        if snap.boot_id is not None and prev_boot_id is not None \
                and snap.boot_id != prev_boot_id:
            return True   # przegapiony restart/boot
        if continuity_lost:
            return True   # reconnect: wymagane DISARMED
        return False

    def _confirm_pending(self, snap, now):
        p = self._pending
        if not p:
            return
        if float(snap.observed_at) < p["sent_at"]:
            return   # pomiar sprzed komendy niczego nie potwierdza
        physical = snap.physical_state
        boot_changed = snap.boot_id is not None \
            and p.get("baseline_boot_id") is not None \
            and snap.boot_id != p["baseline_boot_id"]
        if boot_changed:
            p["sequence_seen"] = True
        if p["action"] == "wake":
            if physical == BOOTING:
                p["sequence_seen"] = True
            if physical == READY_DISARMED and snap.armed is False \
                    and (p["sequence_seen"]
                         or p.get("baseline_state") != READY_DISARMED):
                self._finish_command(True, "sygnał zwrotny: "
                                     "READY/DISARMED")
        elif p["action"] == "shutdown":
            if physical == SHUTTING_DOWN:
                p["sequence_seen"] = True
            if physical == STANDBY and (p["sequence_seen"]
                                        or p.get("baseline_state")
                                        != STANDBY):
                self._finish_command(True, "sygnał zwrotny: STANDBY "
                                     "(SBC wyłączony)")
        elif p["action"] == "restart":
            if physical in (SHUTTING_DOWN, STANDBY, BOOTING):
                # udokumentowana sekwencja restartu po komendzie
                if not p["sequence_seen"]:
                    p["sequence_seen"] = True
                    if self._command:
                        self._command["sequence_confirmed"] = True
                if physical in (STANDBY, BOOTING) \
                        and p.get("stage") == "shutdown":
                    p["stage"] = "boot"
                    p["deadline"] = max(p["deadline"],
                                        now + self.boot_timeout_s)
                    if self._command:
                        self._command["detail"] = (
                            "shutdown potwierdzony sygnałem zwrotnym; "
                            "SBC startuje ponownie (po boot DISARMED)")
            # Sam ACK + READY bez sekwencji/zmiany boot_id != sukces;
            # armed True/nieznane też nie potwierdza restartu.
            if physical == READY_DISARMED and snap.armed is False \
                    and p["sequence_seen"]:
                self._finish_command(True, "sygnał zwrotny po "
                                     "sekwencji restartu: "
                                     "READY/DISARMED")
        if self._pending and p["sequence_seen"] and self._command:
            self._command["sequence_confirmed"] = True

    def _finish_command(self, confirmed, detail, timed_out=False):
        if self._command:
            self._command["confirmed"] = confirmed
            self._command["detail"] = detail
            self._command["timed_out"] = bool(timed_out)
            if confirmed:
                self._command["sequence_confirmed"] = True
        action = (self._pending or {}).get("action", "")
        self._pending = None
        kind = "command_confirmed" if confirmed else (
            "command_timeout" if timed_out else "command_failed")
        self._event(kind, f"{action}: {detail}")

    def _check_timeout(self, physical, now):
        """Timeout przejścia/komendy = FAULT + alarm; NIGDY odcięcie
        zasilania ani ponowna komenda (adapter nie ma takiej
        operacji). Działa też przy zerwanym łączu (physical=None)."""
        if self._fault_latched:
            return False
        effective = physical if physical is not None \
            else self._prev_physical
        if self._fault and effective in _TRANSITIONAL \
                and not self._pending:
            if physical is not None:
                self.state = FAULT  # zatrzask do stabilnego stanu
            return True
        deadline = None
        if self._pending:
            deadline = self._pending["deadline"]
        elif effective in _TRANSITIONAL and self._transition_since:
            limit = self.boot_timeout_s if effective == BOOTING \
                else self.shutdown_timeout_s
            deadline = self._transition_since + limit
        if deadline is None or now <= deadline:
            return False
        if effective == BOOTING or (self._pending and self._pending[
                "action"] in ("wake", "restart")
                and self._pending.get("stage") == "boot"):
            self._fault = ("timeout startu SBC — brak potwierdzenia "
                           "READY/DISARMED; zasilanie NIE zostało "
                           "odcięte, sprawdź SBC lokalnie")
        elif effective == SHUTTING_DOWN or (self._pending and
                                            self._pending["action"]
                                            in ("shutdown",
                                                "restart")):
            self._fault = ("timeout wyłączania — brak potwierdzenia "
                           "STANDBY; zasilanie NIE zostało odcięte "
                           "(zwłaszcza nie w ruchu), sprawdź SBC")
        else:
            self._fault = ("brak potwierdzenia komendy w czasie; "
                           "zasilanie NIE zostało odcięte")
        if self._pending:
            self._finish_command(False, self._fault, timed_out=True)
        if physical is not None:
            self.state = FAULT
        self._event("fault", self._fault)
        return True

    # -- komendy --------------------------------------------------------
    def _send(self, action, send_fn, timeout_s, actor, restart=False):
        command_id = "pow-" + secrets.token_urlsafe(9)
        # Baseline sprzed komendy: potwierdzenie restartu wymaga
        # sekwencji po komendzie albo zmiany boot_id względem niego.
        baseline = self._snapshot if self._reachable else None
        sent_at = self._now()
        ack = send_fn(command_id)
        now = self._now()
        if isinstance(ack, dict):
            accepted = bool(ack.get("accepted"))
            ack_id = ack.get("command_id", command_id)
            ack_detail = str(ack.get("detail") or "")
        else:
            accepted = bool(getattr(ack, "accepted", False))
            ack_id = getattr(ack, "command_id", None)
            ack_detail = str(getattr(ack, "detail", "") or "")
        self._command = {
            "id": command_id, "action": action, "actor": actor,
            "ack_accepted": accepted,
            "confirmed": None,   # None = oczekiwanie na sygnał zwrotny
            "timed_out": False,
            "sequence_confirmed": False,
            "detail": ack_detail or "komenda wysłana; brak jeszcze "
                                    "potwierdzenia fizycznego",
            "sent_at": datetime.fromtimestamp(
                float(self._wall())).isoformat(timespec="seconds")}
        if not accepted or ack_id != command_id:
            # Odmowa ACK / ACK innej komendy != sukces: jawny błąd,
            # confirmed=False, brak pending (nic się nie potwierdzi
            # późniejszym odczytem) i brak ponownej komendy.
            code = "ack_refused" if not accepted else "ack_id_mismatch"
            detail = (
                f"adapter odrzucił komendę {action} (ACK odmowa)"
                if not accepted else
                f"ACK komendy {action} ma inne id ({ack_id!r}) niż "
                f"wysłane ({command_id!r})")
            if ack_detail:
                detail += f": {ack_detail}"
            detail += "; stan fizyczny NIE potwierdzony"
            self._command["confirmed"] = False
            self._command["detail"] = detail
            self._pending = None
            self._event("command_rejected", f"{action}: {detail}",
                        actor)
            raise PowerError(code, detail)
        self._pending = {
            "action": action, "command_id": command_id,
            "deadline": now + timeout_s,
            "stage": "shutdown" if restart else action,
            "sent_at": sent_at, "sequence_seen": False,
            "baseline_state": baseline.physical_state if baseline
            else self.state,
            "baseline_boot_id": baseline.boot_id if baseline else None}
        self._event("command_sent", f"{action} ({command_id})", actor)
        self.refresh()
        return self.status()

    def reset_fault(self, actor=""):
        """Świadomy reset operatora zatrzasku FAULT (arm-after-boot).

        Dozwolony dopiero po świeżym potwierdzeniu rozbrojenia
        (``armed is False``); sam upływ czasu / kolejne refresh
        zatrzasku nie zwalniają."""
        with self._lock:
            self._require_active()
            self.refresh()
            if not self._fault_latched:
                raise PowerError(
                    "no_latched_fault",
                    "brak zatrzasku FAULT do zresetowania")
            snap = self._snapshot if self._reachable else None
            if not self._fault_disarm_confirmed or snap is None \
                    or snap.armed is not False:
                raise PowerError(
                    "fault_reset_not_allowed",
                    "reset FAULT odrzucony — brak świeżego "
                    "potwierdzenia rozbrojenia (armed=false); "
                    "zatrzask FAULT pozostaje")
            self._fault = ""
            self._fault_latched = False
            self._fault_disarm_confirmed = False
            self.state = snap.physical_state
            self._event("fault_reset",
                        "operator zresetował zatrzask FAULT po "
                        "potwierdzonym rozbrojeniu", actor)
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
                "fault_latched": self._fault_latched,
                "fault_reset_ready": bool(
                    self._fault_latched
                    and self._fault_disarm_confirmed and fresh
                    and snap is not None and snap.armed is False),
                "boot_id": snap.boot_id if snap else None,
                "command": dict(self._command) if self._command
                else None,
                "schedule": list(self.schedule),
                "is_estop": False,
                "note": "Wake nie uzbraja napędu; po boot zawsze "
                        "DISARMED. Wyłączenie POWER nie jest "
                        "E-stopem — niezależny E-stop i RC pozostają.",
            }
