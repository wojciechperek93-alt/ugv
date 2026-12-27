#!/usr/bin/env python3
"""Codex 08 (P1): sleep(1) reconnectu pod ser_lock blokował zapis > 0,5 s.

Na main c883cd5 `_reconnect_locked()` spał 1,0 s pod `ser_lock`, a zapis
komendy (20 Hz) brał ten sam zamek: próba zapisu blokowała się ~1 s, czyli
dłużej niż failsafe SBC w ESP32 (SBC_FAILSAFE_MS=500). Po poprawce backoff
reconnectu jest poza zamkiem, zapis przy niedostępnym porcie kończy się
fail-fast i ramka jest porzucana (nie kolejkowana), a po powrocie łącza
pierwsza dostarczona ramka to STOP/zero — stara komenda nie wznawia napędu.

Test napędza prawdziwe `send_cmd()`/`reconnect()` ze źródła mostu
pakietowego na atrapie portu (bez ROS/pyserial), więc te same asercje
czasowe działają na main (FAIL) i po poprawce (PASS). Dodatkowo testy
jednostkowe SerialLink i dymny test na prawdziwym PTY (fd).
"""
import json
import math
import os
import pathlib
import threading
import time
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).parent.parent
SRC = (ROOT / "ros2_ws/src/ugv_bridge/ugv_bridge/ugv_bridge.py").read_text()

# Limit z ustalenia: failsafe SBC ESP32 = 500 ms; zapis ma być wyraźnie
# poniżej, z zapasem na obciążony host CI.
WRITE_LIMIT_S = 0.5


class FakePort:
    """Atrapa portu szeregowego: zapis/odczyt/zamknięcie, awarie sterowane."""

    def __init__(self, name="fake"):
        self.name = name
        self.written = []
        self.closed = False
        self.fail_write = False
        self.fail_read = False
        self._lock = threading.Lock()

    def write(self, data):
        if self.closed or self.fail_write:
            raise OSError(f"{self.name}: port niedostępny (write)")
        with self._lock:
            self.written.append(bytes(data))
        return len(data)

    def readline(self, size=4096):
        if self.closed or self.fail_read:
            raise OSError(f"{self.name}: port niedostępny (read)")
        time.sleep(0.01)
        return b""

    def close(self):
        self.closed = True

    def frames(self):
        with self._lock:
            return [json.loads(b) for b in self.written]


class _Logger:
    def warn(self, *a, **k):
        pass

    def info(self, *a, **k):
        pass


class _Gate:
    reason = "ok"

    def is_ok(self, now):
        return True

    def clearance(self, now):
        # Kontrakt po integracji Codex 05: zgoda kierunkowa strefy STOP.
        # Atrapa = wolny tor, jak is_ok=True powyżej.
        return {"forward": True, "reverse": True, "rotate": True}


def _load_bridge(opener):
    """Wykonaj źródło mostu z atrapami ROS; serial.Serial = opener testu."""
    ns = {
        "math": math, "json": json, "threading": threading, "time": time,
        "Node": object, "Twist": object, "Odometry": object,
        "DiagnosticArray": object, "DiagnosticStatus": object,
        "KeyValue": object, "BatteryState": object, "String": object,
        "rclpy": SimpleNamespace(ok=lambda: True),
        "serial": SimpleNamespace(Serial=lambda *a, **k: opener()),
    }
    exec(SRC[SRC.index("TELEMETRY_STATES"):], ns)
    return ns


def _make_node(ns, first_port, opener):
    """Węzeł bez __init__ (bez ROS), z polami, których używa send_cmd.

    Na main: ser + ser_lock (stary tor). Po poprawce: SerialLink.
    Asercje scenariusza są identyczne dla obu wersji.
    """
    node = object.__new__(ns["UgvBridge"])
    node.cmd = (0.5, 0.0)
    node.cmd_time = time.monotonic()
    node.teleop = None
    node.teleop_time = 0.0
    node.teleop_stop = False
    node.stop_latches = ns["StopLatches"]()
    node.zero_gate = ns["ZeroAfterStopGate"]()
    node.spin_rise_limit = None  # domyślny profil mostu
    # Jak po jawnym resecie operatora (D3: świeży most startuje
    # z zatrzaskiem zezwolenia) i dostarczonej zerowej ramce.
    node.zero_gate.operator_reset()
    node.zero_gate.need_zero = False
    node.auto_gate = _Gate()
    node.source = "nav"
    params = {"cmd_timeout": 0.4, "teleop_timeout": 0.5,
              "port": "/dev/fake", "baud": 115200}
    node.get_parameter = lambda name: SimpleNamespace(value=params[name])
    node.get_logger = lambda: _Logger()
    if "SerialLink" in ns:
        pending = [first_port]

        def link_opener():
            return pending.pop(0) if pending else opener()

        node.link = ns["SerialLink"](link_opener, backoff_s=1.0)
        node.link.open_initial()
        node._link_generation_seen = node.link.generation
    else:  # main c883cd5
        node.ser = first_port
        node.ser_lock = threading.Lock()
        node.need_reconnect = False
    return node


def test_write_not_blocked_during_failed_reconnect_and_no_stale_after():
    """Scenariusz ustalenia: wielokrotny nieudany reconnect (backoff 1 s)
    nie blokuje zapisu > 0,5 s, a po powrocie portu stara/świeżo
    podstawiona komenda nie jest pierwszą dostarczoną ramką."""
    state = {"mode": "ok", "ports": []}

    def opener():
        if state["mode"] == "fail":
            raise OSError("brak urządzenia")
        port = FakePort(f"port{len(state['ports'])}")
        state["ports"].append(port)
        return port

    first = opener()
    ns = _load_bridge(opener)
    node = _make_node(ns, first, opener)

    # Tor sprawny: niezerowa komenda dochodzi.
    node.cmd_time = time.monotonic()
    node.send_cmd()
    assert first.frames()[-1] == {"throttle": 0.5, "steer": 0.0, "stop": 0}

    # Port znika; wątek odczytu reconnectuje w pętli (jak read_telemetry),
    # otwarcie ciągle się nie udaje => backoff 1 s na próbę.
    state["mode"] = "fail"
    stop_reader = threading.Event()

    def reader():
        while not stop_reader.is_set():
            node.reconnect()

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    try:
        time.sleep(0.15)  # jesteśmy wewnątrz backoffu reconnectu
        for _ in range(3):
            node.cmd = (0.5, 0.0)
            node.cmd_time = time.monotonic()
            start = time.monotonic()
            node.send_cmd()
            elapsed = time.monotonic() - start
            assert elapsed < WRITE_LIMIT_S, (
                f"zapis zablokowany {elapsed:.2f} s podczas reconnectu "
                f"(limit SBC 0,5 s) — sleep pod zamkiem zapisu")
            time.sleep(0.05)
    finally:
        state["mode"] = "ok"

    # Port wraca: poczekaj na udany reconnect wątku odczytu.
    deadline = time.monotonic() + 4.0
    while len(state["ports"]) < 2 and time.monotonic() < deadline:
        time.sleep(0.02)
    stop_reader.set()
    thread.join(timeout=4.0)
    assert len(state["ports"]) >= 2, "reconnect nie odzyskał portu"
    new_port = state["ports"][-1]
    assert new_port.frames() == [], "ramka wysłana sama po reconnect"

    # Komenda podstawiona jak sprzed awarii: pierwsza dostarczona ramka
    # po powrocie łącza musi być STOP albo zero, nigdy ruch.
    node.cmd = (0.5, 0.0)
    node.cmd_time = time.monotonic()
    node.send_cmd()
    first_frame = new_port.frames()[0]
    assert first_frame["stop"] == 1 or (
        first_frame["throttle"] == 0.0 and first_frame["steer"] == 0.0), \
        f"pierwsza ramka po reconnect to ruch: {first_frame}"

    # Świeży strumień po powrocie: najpierw zerowa ramka stop=0
    # (kontrakt autoReady ESP32), dopiero potem ruch.
    delivered = []
    for _ in range(3):
        node.cmd = (0.5, 0.0)
        node.cmd_time = time.monotonic()
        node.send_cmd()
        delivered.append(new_port.frames()[-1])
    assert {"throttle": 0.0, "steer": 0.0, "stop": 0} in delivered, delivered
    zero_idx = delivered.index({"throttle": 0.0, "steer": 0.0, "stop": 0})
    assert all(f["throttle"] == 0.0 for f in delivered[:zero_idx]), delivered


def _serial_link(ns_opener, backoff_s=1.0):
    ns = _load_bridge(ns_opener)
    assert "SerialLink" in ns, "brak SerialLink (main: sleep pod ser_lock)"
    return ns["SerialLink"]


def test_link_write_fail_fast_across_repeated_reconnects():
    state = {"mode": "ok", "ports": []}

    def opener():
        if state["mode"] == "fail":
            raise OSError("brak urządzenia")
        port = FakePort()
        state["ports"].append(port)
        return port

    link = _serial_link(opener)(opener, backoff_s=1.0)
    link.open_initial()
    assert link.write(b'{"throttle":0.5}\n')

    state["mode"] = "fail"
    stop = threading.Event()

    def reconnect_loop():
        while not stop.is_set():
            assert not link.reconnect()

    thread = threading.Thread(target=reconnect_loop, daemon=True)
    thread.start()
    try:
        time.sleep(0.15)
        for _ in range(5):  # kilka prób zapisu w trakcie backoffów
            start = time.monotonic()
            assert not link.write(b'{"throttle":0.5}\n')
            assert time.monotonic() - start < WRITE_LIMIT_S
            assert link.down and link.need_reconnect
            time.sleep(0.3)  # łącznie > 1 backoff: kolejna próba reconnect
    finally:
        stop.set()
        thread.join(timeout=4.0)
    # Żadna porzucona ramka nie została zakolejkowana do wysyłki później.
    assert len(state["ports"][0].frames()) == 1


def test_link_no_stale_resend_and_generation_changes():
    ports = []

    def opener():
        port = FakePort(f"p{len(ports)}")
        ports.append(port)
        return port

    link = _serial_link(opener)(opener, backoff_s=0.05)
    link.open_initial()
    gen0 = link.generation
    assert link.write(b"A\n")
    ports[0].fail_write = True
    assert not link.write(b"B\n")  # porzucona, nie do ponownej wysyłki
    assert link.down and link.need_reconnect
    assert link.generation != gen0
    assert link.reconnect()
    assert not link.down and not link.need_reconnect
    assert ports[1].written == [], "stara ramka wysłana po reconnect"
    assert ports[0].closed, "stary port nie zamknięty przy reconnect"
    assert link.write(b"C\n")
    assert ports[1].written == [b"C\n"]


def test_link_read_error_marks_down():
    ports = []

    def opener():
        port = FakePort()
        ports.append(port)
        return port

    link = _serial_link(opener)(opener, backoff_s=0.05)
    link.open_initial()
    ports[0].fail_read = True
    try:
        link.readline()
        raise AssertionError("readline powinien zgłosić awarię portu")
    except OSError:
        pass
    assert link.down and link.need_reconnect
    start = time.monotonic()
    assert not link.write(b"X\n")  # fail-fast, bez czekania na reconnect
    assert time.monotonic() - start < WRITE_LIMIT_S
    assert link.reconnect()
    assert ports[0].closed


def test_no_sleep_under_write_lock_in_source():
    # Regresja statyczna: stary mechanizm (sleep w _reconnect_locked pod
    # ser_lock) nie może wrócić; zachowanie czasowe dowodzą testy wyżej.
    assert "_reconnect_locked" not in SRC
    assert "with self.ser_lock" not in SRC


def test_link_over_real_pty_fd():
    """Dymny test na prawdziwym PTY: zapis dochodzi do mastera, po jego
    zamknięciu zapis/odczyt nie blokują się ponad limit."""
    if not hasattr(os, "openpty"):
        print("PTY niedostępne na tej platformie — pominięto")
        return
    master, slave = os.openpty()

    class FdPort:
        def write(self, data):
            return os.write(slave, data)

        def readline(self, size=4096):
            return os.read(slave, size)

        def close(self):
            os.close(slave)

    link = _serial_link(lambda: FdPort())(lambda: FdPort(), backoff_s=0.05)
    link.open_initial()
    assert link.write(b'{"throttle":0.0,"steer":0.0,"stop":1}\n')
    os.set_blocking(master, False)
    time.sleep(0.05)
    assert b'"stop":1' in os.read(master, 4096)
    os.close(master)
    start = time.monotonic()
    link.write(b"X\n")  # może się udać raz albo rzucić — nie może wisieć
    assert time.monotonic() - start < WRITE_LIMIT_S


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(name, "OK")
    print("test_codex08_reconnect_lock OK")
