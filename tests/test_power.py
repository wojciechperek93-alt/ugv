"""Testy POWER (Issue #3): automat stanów, kontroler domowy,
integracja panelu, demo/real separation. Wykonywane, nie statyczne:
python3 tests/test_power.py
"""
import json
import math
import sys
import tempfile
import threading
import time
import urllib.request
import urllib.error
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "operator"))

from power.power_controller import (  # noqa: E402
    BOOTING, FAULT, READY_DISARMED, SHUTTING_DOWN, STANDBY, UNKNOWN,
    CommandAck, DemoPowerAdapter, PhysicalSnapshot, PowerController,
    PowerError, create_adapter)
from power import home_controller as home  # noqa: E402


class FakeClock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


def make_controller(**adapter_kw):
    clock = FakeClock()
    adapter = DemoPowerAdapter(boot_delay_s=5, shutdown_delay_s=5,
                               **adapter_kw)
    ctl = PowerController(adapter, clock=clock, boot_timeout_s=30,
                          shutdown_timeout_s=30, stale_after_s=15)
    return ctl, adapter, clock


def expect_power_error(fn, code=None):
    try:
        fn()
    except PowerError as exc:
        if code:
            assert exc.code == code, (exc.code, exc.message)
        return exc
    raise AssertionError("oczekiwano PowerError")


class ScriptedAdapter:
    """Adapter REAL (domyślnie) o skryptowanym sygnale zwrotnym:
    ACK bez przejścia stanu, odmowa ACK, zły observed_at itd."""
    mode = "real"
    active = True
    inactive_reason = ""
    allow_zero_observed_at = False

    def __init__(self, state=READY_DISARMED, armed=False, boot_id=1,
                 observed_at="now", ack_accepted=True,
                 ack_id_override=None, on_wake=None, on_shutdown=None):
        self.state, self.armed, self.boot_id = state, armed, boot_id
        self.observed_at = observed_at
        self.ack_accepted = ack_accepted
        self.ack_id_override = ack_id_override
        self.on_wake, self.on_shutdown = on_wake, on_shutdown
        self.wake_calls = self.shutdown_calls = 0
        self.force_cut_calls = 0

    def probe(self, now):
        obs = now if self.observed_at == "now" else self.observed_at
        return PhysicalSnapshot(
            reachable=True, physical_state=self.state,
            armed=self.armed, moving=False, speed_ms=0.0,
            safe_stopped_confirmed=True, services_ready_to_stop=True,
            observed_at=obs, boot_id=self.boot_id)

    def _ack(self, command_id):
        return CommandAck(self.ack_accepted,
                          self.ack_id_override or command_id,
                          "scripted ACK")

    def request_wake(self, command_id, now):
        self.wake_calls += 1
        if self.ack_accepted and self.on_wake:
            self.on_wake(self)
        return self._ack(command_id)

    def request_shutdown(self, command_id, restart, now):
        self.shutdown_calls += 1
        if self.ack_accepted and self.on_shutdown:
            self.on_shutdown(self, restart)
        return self._ack(command_id)


def scripted_controller(adapter, clock=None):
    clock = clock or FakeClock(100.0)
    ctl = PowerController(adapter, clock=clock, boot_timeout_s=30,
                          shutdown_timeout_s=30, stale_after_s=15)
    return ctl, clock


def boot_ready(ctl, clock):
    ctl.wake(actor="test")
    clock.advance(6)
    st = ctl.refresh()
    assert st["state"] == READY_DISARMED, st
    return st


def test_wake_and_no_arm_after_boot():
    ctl, adapter, clock = make_controller()
    st = ctl.refresh()
    assert st["state"] == STANDBY and st["online"] and not st["stale"]
    assert st["armed"] is False
    st = ctl.wake(actor="test")
    # komenda przyjęta != potwierdzony stan fizyczny
    assert st["state"] == BOOTING, st
    assert st["command"]["ack_accepted"] is True
    assert st["command"]["confirmed"] is None
    # duplikat wake w BOOTING: bez drugiej komendy do adaptera
    st = ctl.wake(actor="test")
    assert st.get("duplicate") and adapter.wake_calls == 1
    clock.advance(6)
    st = ctl.refresh()
    assert st["state"] == READY_DISARMED, st
    assert st["command"]["confirmed"] is True
    assert st["armed"] is False, "po boot zawsze DISARMED"
    assert not hasattr(ctl, "arm"), "wake/kontroler nie uzbraja"
    assert st["is_estop"] is False


def test_armed_after_boot_is_fault():
    ctl, adapter, clock = make_controller()
    adapter.arm_after_boot = True
    ctl.wake()
    clock.advance(6)
    st = ctl.refresh()
    assert st["state"] == FAULT and "UZBROJONY" in st["fault"], st
    assert st["command"]["confirmed"] is False
    # audyt: drugie refresh NIE kasuje zatrzasku FAULT
    st = ctl.refresh()
    assert st["state"] == FAULT and st["fault_latched"], st
    # reset przy nadal uzbrojonym napędzie odrzucony
    expect_power_error(lambda: ctl.reset_fault(actor="operator"),
                       "fault_reset_not_allowed")
    assert ctl.refresh()["state"] == FAULT
    # potwierdzone rozbrojenie samo nie zwalnia zatrzasku...
    adapter.armed = False
    st = ctl.refresh()
    assert st["state"] == FAULT and st["fault_reset_ready"], st
    assert ctl.refresh()["state"] == FAULT
    # ...dopiero świadomy reset operatora
    st = ctl.reset_fault(actor="operator")
    assert st["state"] == READY_DISARMED and st["armed"] is False, st
    assert st["fault"] is None and not st["fault_latched"]


def test_restart_ack_without_transition_not_confirmed():
    # audyt P1: ACK + nadal READY (bez SHUTTING_DOWN/BOOTING i bez
    # zmiany boot_id) != potwierdzony restart
    adapter = ScriptedAdapter()   # READY, boot_id=1, ACK bez efektu
    ctl, clock = scripted_controller(adapter)
    assert ctl.refresh()["state"] == READY_DISARMED
    st = ctl.restart(actor="test")
    assert adapter.shutdown_calls == 1
    assert st["command"]["ack_accepted"] is True
    assert st["command"]["confirmed"] is None, st
    assert st["command"]["sequence_confirmed"] is False
    assert ctl.refresh()["command"]["confirmed"] is None
    # po deadline: jawny brak potwierdzenia, bez ponownej komendy
    # i bez odcięcia zasilania; późny READY też nie potwierdza
    clock.advance(31)
    st = ctl.refresh()
    assert st["state"] == FAULT, st
    assert st["command"]["confirmed"] is False
    assert st["command"]["timed_out"] is True
    assert adapter.shutdown_calls == 1 and adapter.force_cut_calls == 0
    st = ctl.refresh()
    assert st["command"]["confirmed"] is False, st
    assert adapter.shutdown_calls == 1
    # zmiana boot_id po komendzie potwierdza restart mimo
    # przegapionej sekwencji przejść
    adapter = ScriptedAdapter(
        on_shutdown=lambda a, restart: setattr(a, "boot_id", 2))
    ctl, clock = scripted_controller(adapter)
    ctl.refresh()
    st = ctl.restart(actor="test")
    assert st["state"] == READY_DISARMED, st
    assert st["command"]["confirmed"] is True, st
    assert st["command"]["sequence_confirmed"] is True
    # odmowa ACK != sukces: jawny błąd + confirmed=False
    adapter = ScriptedAdapter(ack_accepted=False)
    ctl, clock = scripted_controller(adapter)
    ctl.refresh()
    expect_power_error(lambda: ctl.restart(actor="test"),
                       "ack_refused")
    st = ctl.status()
    assert st["command"]["ack_accepted"] is False
    assert st["command"]["confirmed"] is False, st
    assert adapter.shutdown_calls == 1
    clock.advance(31)
    assert ctl.refresh()["command"]["confirmed"] is False
    assert adapter.shutdown_calls == 1, "brak automatycznej ponownej"
    # ACK z innym id komendy też nie jest sukcesem
    adapter = ScriptedAdapter(ack_id_override="pow-obce-id")
    ctl, clock = scripted_controller(adapter)
    ctl.refresh()
    expect_power_error(lambda: ctl.shutdown(actor="test"),
                       "ack_id_mismatch")
    assert ctl.status()["command"]["confirmed"] is False


def test_observed_at_invalid_real_fail_closed():
    # audyt P1: observed_at=0 przy clock=100 w REAL != online
    for obs in (None, 0.0, math.inf, -math.inf, math.nan, 101.0,
                80.0, -5.0, "100"):
        adapter = ScriptedAdapter(observed_at=obs)
        ctl, clock = scripted_controller(adapter)   # clock=100
        st = ctl.refresh()
        assert st["online"] is False and st["state"] == UNKNOWN, \
            (obs, st)
        assert st["armed"] is None
        expect_power_error(ctl.shutdown, "shutdown_not_allowed")
        assert adapter.shutdown_calls == 0, obs
    # _last_observed_at = czas pomiaru snapshotu, nie odbioru
    adapter = ScriptedAdapter(observed_at=95.0)
    ctl, clock = scripted_controller(adapter)       # clock=100
    st = ctl.refresh()
    assert st["online"] is True and st["age_s"] == 5.0, st
    assert ctl._last_observed_at == 95.0
    clock.advance(10)
    assert ctl.status()["online"] is True    # wiek pomiaru 15 s
    clock.advance(1)
    st = ctl.status()
    assert st["online"] is False and st["state"] == UNKNOWN, st
    assert st["age_s"] == 16.0
    # czas 0 tylko jawnie w symulacji (flaga mocka), nie w REAL
    adapter = ScriptedAdapter(observed_at=0.0)
    adapter.mode = "demo"
    ctl, clock = scripted_controller(adapter, FakeClock(0.0))
    assert ctl.refresh()["online"] is False, "zero bez flagi mocka"
    adapter.allow_zero_observed_at = True
    st = ctl.refresh()
    assert st["online"] is True and st["age_s"] == 0.0, st
    clock.advance(100)   # zero jako stary pomiar nadal jest stale
    assert ctl.refresh()["online"] is False


def test_armed_missed_booting_and_unknown_not_confirmed():
    # przegapione BOOTING: STANDBY -> READY armed=True po wake
    def jump_ready_armed(a):
        a.state, a.armed, a.boot_id = READY_DISARMED, True, 1
    adapter = ScriptedAdapter(state=STANDBY, boot_id=0,
                              on_wake=jump_ready_armed)
    ctl, clock = scripted_controller(adapter)
    ctl.refresh()
    st = ctl.wake(actor="test")
    assert st["state"] == FAULT and st["fault_latched"], st
    assert st["command"]["confirmed"] is False
    assert ctl.refresh()["state"] == FAULT
    adapter.armed = None     # brak danych != rozbrojony
    assert ctl.refresh()["state"] == FAULT
    expect_power_error(lambda: ctl.reset_fault(actor="operator"),
                       "fault_reset_not_allowed")
    adapter.armed = False
    assert ctl.refresh()["state"] == FAULT
    assert ctl.reset_fault(actor="operator")["state"] == \
        READY_DISARMED
    # armed nieznane po boot: wake/READY niepotwierdzone do armed=False
    adapter = ScriptedAdapter(
        state=STANDBY, boot_id=0,
        on_wake=lambda a: setattr(a, "state", BOOTING))
    ctl, clock = scripted_controller(adapter)
    ctl.refresh()
    assert ctl.wake()["state"] == BOOTING
    adapter.state, adapter.armed, adapter.boot_id = \
        READY_DISARMED, None, 1
    st = ctl.refresh()
    assert st["state"] == UNKNOWN and st["online"] is True, st
    assert st["command"]["confirmed"] is None, st
    adapter.armed = False
    st = ctl.refresh()
    assert st["state"] == READY_DISARMED, st
    assert st["command"]["confirmed"] is True
    # restart: sekwencja widziana, ale armed nieznane != potwierdzenie
    def to_booting(a, restart):
        a.state, a.boot_id = BOOTING, 2
    adapter = ScriptedAdapter(on_shutdown=to_booting)
    ctl, clock = scripted_controller(adapter)
    ctl.refresh()
    st = ctl.restart()
    assert st["state"] == BOOTING
    assert st["command"]["sequence_confirmed"] is True
    adapter.state, adapter.armed = READY_DISARMED, None
    st = ctl.refresh()
    assert st["state"] == UNKNOWN, st
    assert st["command"]["confirmed"] is None
    adapter.armed = False
    st = ctl.refresh()
    assert st["state"] == READY_DISARMED
    assert st["command"]["confirmed"] is True
    # utrata łącza i powrót READY+armed: reconnect wymaga DISARMED
    ctl, adapter, clock = make_controller()
    boot_ready(ctl, clock)
    adapter.link_down = True
    assert ctl.refresh()["state"] == UNKNOWN
    adapter.armed = True
    adapter.link_down = False
    st = ctl.refresh()
    assert st["state"] == FAULT and st["fault_latched"], st
    adapter.armed = False
    assert ctl.refresh()["state"] == FAULT
    assert ctl.reset_fault(actor="operator")["state"] == \
        READY_DISARMED


def test_link_loss_pending_timeout_and_late_return():
    ctl, adapter, clock = make_controller()
    ctl.wake(actor="test")
    assert adapter.wake_calls == 1
    adapter.link_down = True
    clock.advance(31)        # deadline mija przy zerwanym łączu
    st = ctl.refresh()       # refresh bez łączności sprawdza deadline
    assert st["state"] == UNKNOWN and st["online"] is False, st
    assert st["command"]["confirmed"] is False, st
    assert st["command"]["timed_out"] is True
    assert adapter.wake_calls == 1 and adapter.force_cut_calls == 0
    assert ctl.refresh()["command"]["confirmed"] is False
    # powrót łącza po timeout: późny odczyt READY nie potwierdza
    # komendy wstecz i nie wysyła jej ponownie
    adapter.link_down = False
    st = ctl.refresh()
    assert st["state"] == READY_DISARMED and st["armed"] is False, st
    assert st["command"]["confirmed"] is False, st
    assert st["command"]["timed_out"] is True
    assert adapter.wake_calls == 1 and adapter.force_cut_calls == 0


def test_shutdown_restart_happy_and_gates():
    ctl, adapter, clock = make_controller()
    boot_ready(ctl, clock)
    # usługi niegotowe -> odmowa, adapter nietknięty
    adapter.services_ready_to_stop = False
    expect_power_error(ctl.shutdown, "not_safe_to_shutdown")
    assert adapter.shutdown_calls == 0
    adapter.services_ready_to_stop = True
    # ruch/uzbrojenie -> shutdown i restart odrzucone
    adapter.set_moving(True)
    expect_power_error(ctl.shutdown, "not_safe_to_shutdown")
    expect_power_error(ctl.restart, "not_safe_to_shutdown")
    assert adapter.shutdown_calls == 0
    assert ctl.refresh()["state"] == READY_DISARMED
    adapter.set_moving(False)
    adapter.armed = False
    st = ctl.restart(actor="test")
    assert st["state"] == SHUTTING_DOWN
    assert st["command"]["confirmed"] is None
    clock.advance(6)
    st = ctl.refresh()   # STANDBY -> BOOTING (restart)
    assert st["state"] == BOOTING, st
    clock.advance(6)
    st = ctl.refresh()
    assert st["state"] == READY_DISARMED
    assert st["command"]["confirmed"] is True
    assert st["armed"] is False, "po restart zawsze DISARMED"
    st = ctl.shutdown(actor="test")
    assert st["state"] == SHUTTING_DOWN
    clock.advance(6)
    st = ctl.refresh()
    assert st["state"] == STANDBY
    assert st["command"]["confirmed"] is True
    # shutdown w STANDBY = duplikat/no-op
    assert ctl.shutdown().get("duplicate")


def test_timeouts_never_cut_power():
    ctl, adapter, clock = make_controller()
    adapter.fail_boot = True
    ctl.wake()
    clock.advance(31)
    st = ctl.refresh()
    assert st["state"] == FAULT and "timeout startu" in st["fault"], st
    assert st["command"]["confirmed"] is False
    assert st["command"]["timed_out"] is True
    assert adapter.force_cut_calls == 0
    assert not hasattr(adapter, "force_cut")
    # timeout shutdown: brak potwierdzenia nie odcina zasilania
    ctl, adapter, clock = make_controller()
    boot_ready(ctl, clock)
    adapter.fail_shutdown = True
    ctl.shutdown()
    clock.advance(31)
    st = ctl.refresh()
    assert st["state"] == FAULT and "timeout wyłączania" in st["fault"]
    assert "NIE zostało odcięte" in st["fault"]
    assert adapter.force_cut_calls == 0
    assert adapter.physical_state == SHUTTING_DOWN


def test_link_break_and_stale_no_false_online():
    ctl, adapter, clock = make_controller()
    boot_ready(ctl, clock)
    adapter.link_down = True
    st = ctl.refresh()
    assert st["state"] == UNKNOWN and st["online"] is False, st
    assert st["stale"] is True
    assert st["last_known_state"] == READY_DISARMED
    assert st["armed"] is None, "brak danych != rozbrojony"
    expect_power_error(ctl.wake, "wake_not_allowed")
    expect_power_error(ctl.shutdown, "shutdown_not_allowed")
    adapter.link_down = False
    st = ctl.refresh()
    assert st["state"] == READY_DISARMED and st["armed"] is False
    # przeterminowany status bez refresh też nie jest online
    clock.advance(16)
    st = ctl.status()
    assert st["state"] == UNKNOWN and st["online"] is False
    assert st["age_s"] >= 16


def test_low_voltage_blocks_wake():
    ctl, adapter, clock = make_controller()
    adapter.low_voltage = True
    adapter.battery_v = 30.0
    st = ctl.refresh()
    assert st["state"] == STANDBY and st["low_voltage"] is True
    expect_power_error(ctl.wake, "low_voltage")
    assert adapter.wake_calls == 0


def test_power_cut_restore_no_autostart():
    ctl, adapter, clock = make_controller()
    boot_ready(ctl, clock)
    adapter.power_cut()
    st = ctl.refresh()
    assert st["state"] == UNKNOWN and st["online"] is False, st
    adapter.power_restore()
    st = ctl.refresh()
    assert st["state"] == STANDBY, "po power restore STANDBY, nie BOOTING"
    assert adapter.wake_calls == 1, "brak niezamierzonego startu"
    assert st["armed"] is False


def test_schedule_wake_in_standby_no_arm():
    ctl, adapter, clock = make_controller()
    ctl.set_schedule([{"id": "rano", "time": "07:00",
                       "days": list(range(7)), "enabled": True}])
    st = ctl.tick(datetime(2026, 12, 21, 6, 59))
    assert st["state"] == STANDBY and adapter.wake_calls == 0
    st = ctl.tick(datetime(2026, 12, 21, 7, 0))
    assert st["state"] == BOOTING and adapter.wake_calls == 1, st
    # ta sama minuta drugi raz: bez duplikatu
    ctl.tick(datetime(2026, 12, 21, 7, 0, 30))
    assert adapter.wake_calls == 1
    clock.advance(6)
    st = ctl.refresh()
    assert st["state"] == READY_DISARMED and st["armed"] is False


TOKENS = {"view": "view-token-test", "wake": "wake-token-test",
          "shutdown": "shutdown-token-test",
          "admin": "admin-token-test"}


def cmd(nonce, key=None, ts=None):
    return {"nonce": nonce, "idempotency_key": key or (nonce + "-key"),
            "ts": time.time() if ts is None else ts}


def make_home(tmp=None):
    clock = FakeClock()
    adapter = DemoPowerAdapter(boot_delay_s=5, shutdown_delay_s=5)
    ctl = PowerController(adapter, clock=clock)
    app = home.HomeControllerApp(
        controller=ctl, demo=False, tokens=dict(TOKENS),
        state_path=(Path(tmp) / "power-state.json") if tmp else None,
        security_log_path=(Path(tmp) / "power-security.jsonl")
        if tmp else None)
    return app, ctl, adapter, clock


def hdr(role):
    return {"X-UGV-Power-Token": TOKENS[role]}


def test_home_roles_replay_duplicate():
    with tempfile.TemporaryDirectory() as tmp:
        app, ctl, adapter, clock = make_home(tmp)
        # view: tylko status
        code, body = app.handle("GET", "/api/power/status", hdr("view"))
        assert code == 200 and body["power"]["state"] == STANDBY
        code, _ = app.handle("POST", "/api/power/wake", hdr("view"),
                             cmd("nonce-view-1"))
        assert code == 403 and adapter.wake_calls == 0
        # shutdown nie daje wake; wake nie daje shutdown
        code, _ = app.handle("POST", "/api/power/wake",
                             hdr("shutdown"), cmd("nonce-shut-1"))
        assert code == 403
        # wake działa; duplikat idempotency = zapisany wynik
        code, body = app.handle("POST", "/api/power/wake", hdr("wake"),
                                cmd("nonce-wake-1", "key-wake-1"))
        assert code == 200 and body["power"]["state"] == BOOTING
        assert adapter.wake_calls == 1
        code, body = app.handle("POST", "/api/power/wake", hdr("wake"),
                                cmd("nonce-wake-1", "key-wake-1"))
        assert code == 200 and body.get("duplicate")
        assert adapter.wake_calls == 1, "duplikat bez ponownego wake"
        # replay tego samego nonce z innym kluczem = 409
        code, body = app.handle("POST", "/api/power/wake", hdr("wake"),
                                cmd("nonce-wake-1", "key-inny-1"))
        assert code == 409 and body["code"] == "replay", body
        # stara komenda poza oknem czasu = odrzucona
        code, body = app.handle(
            "POST", "/api/power/shutdown", hdr("shutdown"),
            cmd("nonce-old-1", ts=time.time() - 1000))
        assert code == 409 and body["code"] == "stale_command"
        # wake nie może shutdown; shutdown może po boot i bramkach
        code, _ = app.handle("POST", "/api/power/shutdown",
                             hdr("wake"), cmd("nonce-wake-2"))
        assert code == 403
        clock.advance(6)
        code, body = app.handle("POST", "/api/power/shutdown",
                                hdr("shutdown"), cmd("nonce-shut-2"))
        assert code == 200 and body["power"]["state"] == SHUTTING_DOWN
        # harmonogram: tylko admin
        sched = {"schedule": [{"id": "rano", "time": "07:00",
                               "days": [0, 1, 2, 3, 4, 5, 6]}],
                 **cmd("nonce-sched-1")}
        code, _ = app.handle("POST", "/api/power/schedule",
                             hdr("wake"), sched)
        assert code == 403
        code, body = app.handle("POST", "/api/power/schedule",
                                hdr("admin"), sched)
        assert code == 200, body
        assert (Path(tmp) / "power-state.json").exists()
        # dziennik bez sekretów
        code, body = app.handle("GET", "/api/power/events", hdr("view"))
        assert code == 200
        blob = json.dumps(body) + \
            (Path(tmp) / "power-security.jsonl").read_text()
        for token in TOKENS.values():
            assert token not in blob, "sekret w dzienniku POWER"


def test_home_sessions_revoke_rate_limit_allowlist():
    app, ctl, adapter, clock = make_home()
    # sesja z tokenu wake, potem odwołanie własnej sesji
    code, body = app.handle("POST", "/api/session", hdr("wake"), {})
    assert code == 200 and body["role"] == "wake"
    sess = {"X-UGV-Power-Session": body["session_id"]}
    code, _ = app.handle("GET", "/api/power/status", sess)
    assert code == 200
    code, _ = app.handle("DELETE", "/api/session", sess)
    assert code == 200
    code, _ = app.handle("GET", "/api/power/status", sess)
    assert code == 403, "odwołana sesja nie działa"
    # admin odwołuje sesje roli i wyłącza jej klucz
    code, body = app.handle("POST", "/api/session", hdr("wake"), {})
    sess = {"X-UGV-Power-Session": body["session_id"]}
    code, body = app.handle(
        "POST", "/api/admin/revoke", hdr("admin"),
        {"role": "wake", "disable_token": True, **cmd("nonce-rev-1")})
    assert code == 200 and body["power"]["token_disabled"], body
    code, _ = app.handle("GET", "/api/power/status", sess)
    assert code == 403
    code, _ = app.handle("GET", "/api/power/status", hdr("wake"))
    assert code == 403, "wyłączony klucz nie działa"
    # limit prób logowania
    app2, *_ = make_home()
    app2.login_limiter.max_failures = 3
    for i in range(3):
        code, _ = app2.handle(
            "POST", "/api/session",
            {"X-UGV-Power-Token": f"zly-{i}"}, {})
        assert code == 403
    code, _ = app2.handle("POST", "/api/session",
                          {"X-UGV-Power-Token": "zly-3"}, {})
    assert code == 429
    # allowlist: publiczne IP odrzucone, VPN/prywatne ok
    code, _ = app.handle("GET", "/api/power/status", hdr("view"),
                         client_ip="8.8.8.8")
    assert code == 403
    code, _ = app.handle("GET", "/api/power/status", hdr("view"),
                         client_ip="10.8.0.5")
    assert code == 200
    # bind: publiczny/0.0.0.0 bez jawnej zgody+allowlisty odrzucony
    for host in ("0.0.0.0", "8.8.8.8"):
        try:
            home.resolve_bind(host, 8091, has_token=True)
            raise AssertionError(f"bind {host} powinien być odrzucony")
        except ValueError:
            pass
    assert home.resolve_bind("10.8.0.1", 8091, has_token=True) == \
        ("10.8.0.1", 8091)
    try:
        home.resolve_bind("10.8.0.1", 8091, has_token=False)
        raise AssertionError("bind poza loopback bez tokenu")
    except ValueError:
        pass


def test_home_reset_fault_admin_only_after_disarm():
    app, ctl, adapter, clock = make_home()
    adapter.arm_after_boot = True
    code, body = app.handle("POST", "/api/power/wake", hdr("admin"),
                            cmd("nonce-rst-1"))
    assert code == 200 and body["power"]["state"] == BOOTING
    clock.advance(6)
    code, body = app.handle("GET", "/api/power/status", hdr("view"))
    assert body["power"]["state"] == FAULT, body
    assert body["power"]["fault_latched"] is True
    # reset tylko admin; wake/shutdown nie wystarczą
    for role in ("view", "wake", "shutdown"):
        code, _ = app.handle("POST", "/api/power/reset-fault",
                             hdr(role), cmd(f"nonce-rst-{role}"))
        assert code == 403, role
    # admin, ale napęd nadal uzbrojony: 409, zatrzask zostaje
    code, body = app.handle("POST", "/api/power/reset-fault",
                            hdr("admin"), cmd("nonce-rst-2"))
    assert code == 409 and body["code"] == \
        "fault_reset_not_allowed", body
    assert body["power"]["state"] == FAULT
    # po potwierdzonym rozbrojeniu admin resetuje świadomie
    adapter.armed = False
    code, body = app.handle("GET", "/api/power/status", hdr("view"))
    assert body["power"]["state"] == FAULT
    assert body["power"]["fault_reset_ready"] is True
    code, body = app.handle("POST", "/api/power/reset-fault",
                            hdr("admin"), cmd("nonce-rst-3"))
    assert code == 200, body
    assert body["power"]["state"] == READY_DISARMED
    assert body["power"]["armed"] is False


def test_demo_real_separation():
    # REAL bez konfiguracji: jawnie nieaktywny
    adapter = create_adapter("real")
    assert adapter.active is False and adapter.mode == "real"
    ctl = PowerController(adapter)
    st = ctl.refresh()
    assert st["state"] == UNKNOWN and st["online"] is False
    assert st["real_active"] is False and st["inactive_reason"]
    exc = expect_power_error(ctl.wake, "real_not_configured")
    assert exc.http_status == 503
    # kompletna konfiguracja, ale brak transportu sprzętowego
    cfg = {"enabled": True, "interface": "router-oc-tbd",
           "device_id": "ugv-1", "feedback_source": "feedback-tbd",
           "hardware_params_confirmed": True}
    adapter = create_adapter("real", config=cfg)
    assert adapter.active is False
    assert "transportu" in adapter.inactive_reason
    # z transportem (fake) REAL działa przez ten sam kontrakt
    class FakeTransport:
        def probe(self, now):
            return PhysicalSnapshot(
                reachable=True, physical_state=STANDBY, armed=False,
                moving=False, safe_stopped_confirmed=True,
                services_ready_to_stop=True, observed_at=now)
        def request_wake(self, command_id, now):
            return {"accepted": True, "detail": "fake transport"}
        def request_shutdown(self, command_id, restart, now):
            return {"accepted": True}
    adapter = create_adapter("real", config=cfg,
                             transport=FakeTransport())
    assert adapter.active is True
    # DEMO to mock i nie udaje REAL
    demo = create_adapter("demo")
    assert demo.mode == "demo" and demo.active is True


def test_home_http_demo_page_and_wake():
    app = home.HomeControllerApp(demo=True, tokens={})
    srv = home.make_server("127.0.0.1", 0, app)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(base + "/", timeout=5) as r:
            page = r.read().decode()
        assert "UGV POWER" in page and "viewport" in page
        assert "nie jest" in page and "E-stopem" in page
        req = urllib.request.Request(
            base + "/api/power/wake",
            data=json.dumps(cmd("nonce-http-1")).encode(),
            headers={"Content-Type": "application/json"},
            method="POST")
        with urllib.request.urlopen(req, timeout=5) as r:
            body = json.loads(r.read())
        assert body["power"]["state"] == BOOTING, body
        assert body["power"]["demo"] is True
    finally:
        srv.shutdown()
        app.close()


def test_operator_integration_demo_and_real_inactive():
    import server as op_server
    with tempfile.TemporaryDirectory() as tmp:
        app = op_server.App(
            real=False, token="", viewer_token="", admin_token="",
            data_path=Path(tmp) / "data.json",
            events_path=Path(tmp) / "events.db")
        st = app.status()
        assert st["power"]["state"] == STANDBY, st["power"]
        assert st["power"]["demo"] is True
        result = app.power_command("wake", cmd("nonce-op-1"),
                                   actor="operator")
        assert result["power"]["state"] == BOOTING
        # duplikat idempotency w panelu
        dup = app.power_command(
            "wake", cmd("nonce-op-1", "nonce-op-1-key"),
            actor="operator")
        assert dup.get("duplicate")
        # replay nonce z innym kluczem
        try:
            app.power_command("wake", cmd("nonce-op-1", "inny-klucz-1"),
                              actor="operator")
            raise AssertionError("replay w panelu powinien być 409")
        except op_server.ApiError as exc:
            assert exc.code == 409
        # harmonogram wake przez panel
        result = app.power_command(
            "schedule",
            {"schedule": [{"id": "rano", "time": "07:00",
                           "days": [0, 1, 2, 3, 4, 5, 6]}],
             **cmd("nonce-op-2")}, actor="operator")
        assert result["schedule"][0]["time"] == "07:00"
        app.close()
        # REAL: POWER jawnie nieaktywny, wake = 503, status UNKNOWN
        class FakeAdapter:
            stop_latch = False
            def status(self):
                return {"available": False, "demo": False}
        app = op_server.App(
            real=True, adapter=FakeAdapter(), token="sekret-test",
            viewer_token="", admin_token="",
            data_path=Path(tmp) / "real-data.json",
            events_path=Path(tmp) / "real-events.db")
        st = app.status()
        assert st["power"]["state"] == UNKNOWN, st["power"]
        assert st["power"]["real_active"] is False
        assert st["power"]["inactive_reason"]
        try:
            app.power_command("wake", cmd("nonce-op-3"),
                              actor="operator")
            raise AssertionError("REAL wake bez konfiguracji = 503")
        except op_server.ApiError as exc:
            assert exc.code == 503, exc.code
        app.close()


if __name__ == "__main__":
    tests = [(name, fn) for name, fn in sorted(globals().items())
             if name.startswith("test_") and callable(fn)]
    for name, fn in tests:
        fn()
        print(f"OK {name}")
    print(f"test_power: {len(tests)} testów OK")
