"""Regresje audytu PR #4 (7866603789): kontrakt STOP/łączności.

1. bridge on_stop_cmd: zła ramka nie zwalnia zatrzasku, reset kasuje
   stare komendy i nie wznawia misji; adapter: potwierdzenie polecenia
   vs fizycznego zatrzymania, świeży ważny status po żądaniu, znana
   prędkość i misja, wygasanie baterii/odom, blokada planowania.
2. Nav2 late acceptance -> cancel bez zgłaszania bez potwierdzenia;
   watchdog łączności; zatrzask stop do mostu.
3. Scheduler: tylko armed+AUTO+RC+available, nie odblokowuje STOP.
"""
import json, math, sys, pathlib, time
from datetime import datetime
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "operator"))
sys.path.insert(0, str(ROOT / "ros2_ws/src/ugv_missions"))
from ros_adapter import RosAdapter          # noqa: E402
from monitoring import Scheduler            # noqa: E402
from ugv_missions.mission_logic import (    # noqa: E402
    LinkWatchdog, goal_response_action)

# czysta logika mostu ze źródła (bez rclpy)
src = (ROOT / "ros2_ws/src/ugv_bridge/ugv_bridge/ugv_bridge.py").read_text()
ns = {"math": math, "json": json}
exec(src[src.index("TELEMETRY_STATES"):src.index("class UgvBridge")], ns)
parse_stop_cmd, StopLatches = ns["parse_stop_cmd"], ns["StopLatches"]
arbitrate = ns["arbitrate"]


def test_bridge_bad_frames_do_not_release_latch():
    lat = StopLatches()
    assert lat.apply('{"stop": true, "source": "operator_panel"}')
    assert lat.active
    for bad in ("{}", '{"stop":null}', "garbage", '{"foo":1}',
                '{"stop":1}', '{"stop":"false"}', "", "false", "0",
                '{"stop":false,"source":"obcy"}', "[]", "null"):
        assert lat.apply(bad) is False, bad
        assert lat.active, bad  # zatrzask trzyma
    # reset innego źródła nie zwalnia panelu
    assert lat.apply('{"stop":false,"source":"mission"}')
    assert lat.active
    # jawny poprawny reset zwalnia
    assert lat.apply('{"stop":false,"source":"operator_panel"}')
    assert not lat.active
    # plain-text tylko stop/reset
    assert parse_stop_cmd("stop") == (True, "panel")
    assert parse_stop_cmd("reset") == (False, "panel")
    assert parse_stop_cmd("true") is None
    print("bridge stop frames: OK")


def test_bridge_reset_clears_stale_commands():
    # Po resecie stare cmd/teleop są kasowane w on_stop_cmd; arbitraż bez
    # świeżych komend = STOP, stara misja nie wraca sama.
    cmd, stop, source = arbitrate(100.0, None, 0, None, 0)
    assert (cmd, stop) == ((0.0, 0.0), 1) and source == "stop"
    print("bridge reset stale cmd: OK")


class FakePub:
    def __init__(self): self.msgs = []
    def publish(self, msg): self.msgs.append(msg)


class FakeNode:
    def __init__(self): self.pubs, self.subs = {}, {}
    def create_publisher(self, _t, topic, _q):
        return self.pubs.setdefault(topic, FakePub())
    def create_subscription(self, _t, topic, cb, _q):
        self.subs[topic] = cb
    def send(self, topic, payload):
        data = payload if isinstance(payload, str) else json.dumps(payload)
        self.subs[topic](SimpleNamespace(data=data))


def _adapter():
    node = FakeNode()
    clock = [1000.0]
    return node, RosAdapter(node=node, clock=lambda: clock[0]), clock


def _status(node, **kw):
    base = {"state": "ESTOP", "source": "stop_panel",
            "stop_reason": "STOP operatora", "telemetry_valid": True,
            "armed": False, "auto": True, "rc_ok": True}
    node.send("/ugv/status", {**base, **kw})


def _odom(node, speed, yaw_rate=0.0):
    # None = pola brak w wiadomości (nieznana oś, NIE zero).
    twist = SimpleNamespace()
    if speed is not None:
        twist.linear = SimpleNamespace(x=speed)
    if yaw_rate is not None:
        twist.angular = SimpleNamespace(z=yaw_rate)
    node.subs["/odom"](SimpleNamespace(
        header=SimpleNamespace(frame_id="odom", stamp=time.time()),
        pose=SimpleNamespace(pose=SimpleNamespace(
            position=SimpleNamespace(x=1.0, y=2.0),
            orientation=SimpleNamespace(x=0, y=0, z=0, w=1))),
        twist=SimpleNamespace(twist=twist)))


def test_adapter_stop_confirmation_split():
    node, ad, clock = _adapter()
    _status(node)                       # status PRZED żądaniem
    _odom(node, 0.0)
    r = ad.stop()
    assert r["published"] and not r["command_confirmed"], r
    assert not r["physically_confirmed"], r
    # dowolny stop_reason nie potwierdza naszego STOP
    clock[0] += 0.1
    _status(node, source="nav", stop_reason="brak RC", state="ARMED")
    assert not ad.status()["stop_command_confirmed"]
    # nieznana prędkość: polecenie tak, fizyczne zatrzymanie nie
    clock[0] += 3.0                     # odom wygasł
    _status(node)
    st = ad.status()
    assert st["stop_command_confirmed"], st
    assert not st["stop_physically_confirmed"], st
    assert not ad.reset_stop()["ok"]    # reset zablokowany
    # znana prędkość ~0 + znana świeża misja -> reset przechodzi
    _odom(node, 0.0)
    node.send("/ugv/mission_status", {"state": "paused"})
    st = ad.status()
    assert st["stop_physically_confirmed"], st
    assert ad.reset_stop()["ok"]
    print("adapter stop confirmation: OK")


def test_adapter_stop_rotation_freshness_and_revocation():
    # Codex 01 (P0) + 20: obrót w miejscu (vx=0, wz!=0) NIE potwierdza
    # fizycznego STOP; obie osie muszą być znane i świeże; potwierdzenie
    # jest bieżące, nie historyczne — ruch / brak danych / zmiana źródła
    # je cofają.
    node, ad, clock = _adapter()
    ad.stop()
    clock[0] += 0.1
    _status(node)                       # most potwierdził polecenie STOP
    node.send("/ugv/mission_status", {"state": "paused"})
    _odom(node, 0.0, yaw_rate=1.0)      # obrót 1 rad/s przy vx=0
    st = ad.status()
    assert st["stop_command_confirmed"], st
    assert not st["stop_confirmed"], st
    assert not st["stop_physically_confirmed"], st
    assert not ad.reset_stop()["ok"]    # reset przy obrocie zablokowany
    assert ad.status()["stop_latch"]
    _odom(node, 0.0, yaw_rate=-1.0)     # obrót w drugą stronę też nie
    assert not ad.status()["stop_physically_confirmed"]
    _odom(node, 0.0, yaw_rate=0.051)    # tuż nad progiem obrotu
    assert not ad.status()["stop_physically_confirmed"]
    # obie osie ~0 i świeże -> potwierdzenie
    _odom(node, 0.0, yaw_rate=0.0)
    st = ad.status()
    assert st["stop_confirmed"] and st["stop_physically_confirmed"], st
    # ruch PO potwierdzeniu cofa je (20), osobno obrót i jazda
    _odom(node, 0.0, yaw_rate=1.0)
    assert not ad.status()["stop_physically_confirmed"]
    _odom(node, 0.0, yaw_rate=0.0)
    assert ad.status()["stop_physically_confirmed"]
    _odom(node, 0.5, yaw_rate=0.0)
    assert not ad.status()["stop_physically_confirmed"]
    # brak/nieprawidłowa oś = nieznana, nigdy zero (20)
    for speed, yaw_rate in ((0.0, None), (None, 0.0),
                            (0.0, float("nan")), (float("inf"), 0.0),
                            (0.0, "0"), (True, 0.0)):
        _odom(node, 0.0, yaw_rate=0.0)
        assert ad.status()["stop_physically_confirmed"]
        _odom(node, speed, yaw_rate=yaw_rate)
        assert not ad.status()["stop_physically_confirmed"], \
            (speed, yaw_rate)
    # cisza odometrii: po wygaśnięciu świeżości potwierdzenie znika,
    # także gdy status mostu jest świeży (świeżość obu osi wymagana)
    _odom(node, 0.0, yaw_rate=0.0)
    assert ad.status()["stop_physically_confirmed"]
    clock[0] += 2.1                     # > ODOM_FRESH_S i STATUS_FRESH_S
    assert not ad.status()["stop_physically_confirmed"]
    _status(node)                       # świeży status, stara odometria
    st = ad.status()
    assert st["stop_command_confirmed"], st
    assert not st["stop_physically_confirmed"], st
    # świeża tylko jedna oś nie wystarcza
    _odom(node, 0.0, yaw_rate=None)
    assert not ad.status()["stop_physically_confirmed"]
    _odom(node, None, yaw_rate=0.0)
    assert not ad.status()["stop_physically_confirmed"]
    _odom(node, 0.0, yaw_rate=0.0)
    assert ad.status()["stop_physically_confirmed"]
    # zmiana źródła na aktywne cofa potwierdzenie polecenia i fizyczne
    _status(node, source="nav", state="ARMED", stop_reason=None)
    st = ad.status()
    assert not st["stop_command_confirmed"], st
    assert not st["stop_physically_confirmed"], st
    _status(node)
    assert ad.status()["stop_physically_confirmed"]
    print("adapter stop rotation/freshness/revocation: OK")


def test_adapter_stop_requires_odom_after_request():
    # Codex (PR #28): odometria 100 ms PRZED żądaniem STOP + świeży
    # status mostu, bez nowej odometrii, NIE potwierdza fizycznego
    # zatrzymania — postój sprzed STOP nie dowodzi postoju po STOP.
    # Wymagana odometria po żądaniu, obie osie, świeża.
    node, ad, clock = _adapter()
    _odom(node, 0.0, yaw_rate=0.0)      # obie osie ~0, przed STOP
    clock[0] += 0.1                     # 100 ms później żądanie STOP
    r = ad.stop()
    assert not r["physically_confirmed"], r
    clock[0] += 0.1
    _status(node)                       # świeży status, brak nowej odom.
    node.send("/ugv/mission_status", {"state": "paused"})
    st = ad.status()
    assert st["stop_command_confirmed"], st
    assert not st["stop_confirmed"], st
    assert not st["stop_physically_confirmed"], st
    assert not ad.reset_stop()["ok"]    # reset też zablokowany
    assert ad.status()["stop_latch"]
    # po żądaniu, ale tylko jedna oś znana: nadal nie potwierdza
    _odom(node, 0.0, yaw_rate=None)
    assert not ad.status()["stop_physically_confirmed"]
    _odom(node, None, yaw_rate=0.0)
    assert not ad.status()["stop_physically_confirmed"]
    # odometria po żądaniu, obie osie ~0 i świeże: potwierdza
    _odom(node, 0.0, yaw_rate=0.0)
    st = ad.status()
    assert st["stop_confirmed"] and st["stop_physically_confirmed"], st
    assert ad.reset_stop()["ok"]
    print("adapter stop requires odom after request: OK")


def test_adapter_unknown_mission_blocks_reset():
    node, ad, clock = _adapter()
    ad.stop()
    clock[0] += 0.1
    _status(node); _odom(node, 0.0)
    assert ad.status()["stop_physically_confirmed"]
    assert not ad.reset_stop()["ok"]    # misja nieznana
    node.send("/ugv/mission_status", {"state": "unavailable"})
    assert not ad.reset_stop()["ok"]
    clock[0] += 3.0                     # mission_status wygasł
    node.send("/ugv/mission_status", {"state": "paused"})
    _status(node); _odom(node, 0.0)
    clock[0] += 3.0
    _status(node); _odom(node, 0.0)     # misja znów nieświeża
    assert not ad.reset_stop()["ok"]
    print("adapter unknown mission: OK")


def test_adapter_battery_nan_and_expiry():
    node, ad, clock = _adapter()
    node.subs["/battery_state"](SimpleNamespace(percentage=float("nan")))
    assert ad.status()["battery_pct"] is None
    node.subs["/battery_state"](SimpleNamespace(percentage=0.8))
    assert ad.status()["battery_pct"] == 80.0
    _odom(node, 0.5)
    assert ad.status()["x"] == 1.0
    clock[0] += 10.0                    # bateria i odom wygasają
    st = ad.status()
    assert st["battery_pct"] is None and st["x"] is None, st
    assert st["speed_ms"] is None, st
    print("adapter battery/odom expiry: OK")


def test_adapter_planning_blocked_without_fresh_status():
    node, ad, clock = _adapter()
    for action in ("start", "resume", "waypoints"):
        try:
            ad.mission(action, [[1, 2]] if action == "waypoints" else None)
            assert False, action
        except PermissionError:
            pass
    _status(node, state="ARMED", source="stop", stop_reason=None)
    assert ad.mission("waypoints", [[1, 2]])["published"]
    print("adapter planning gate: OK")


def test_nav2_late_acceptance_and_watchdog():
    # seq=1 przy _goal_seq=2, future zaakceptowany -> MUSI cancel
    assert goal_response_action(1, 2, True, True) == "cancel"
    assert goal_response_action(2, 2, False, True) == "cancel"  # pauza
    assert goal_response_action(2, 2, True, True) == "accept"
    assert goal_response_action(1, 2, True, False) == "ignore"
    wd = LinkWatchdog(timeout_s=2.0, start_t=0.0)
    assert wd.check(1.0) is None        # okres łaski
    assert wd.check(3.0) == "lost"      # brak statusu od startu
    wd.feed(4.0)
    assert wd.check(4.1) == "ok"
    assert wd.check(5.0) is None
    assert wd.check(6.5) == "lost"      # utrata świeżości
    wd.feed(7.0, valid=False)           # zła telemetria nie odświeża
    assert wd.check(7.1) is None
    print("nav2 late acceptance + watchdog: OK")


def test_mission_node_stop_latch_contract():
    # Kontrakt węzła: _publish_stop zatrzaskuje stop do mostu, cancel
    # late acceptance, watchdog w tick — sprawdzane na źródle, bo host
    # nie ma rclpy/Nav2 (runtime NIEWYKONANO, patrz raport PR).
    src = (ROOT / "ros2_ws/src/ugv_missions/ugv_missions"
           / "mission_node.py").read_text()
    assert '"/ugv/stop_cmd"' in src and '"source": "mission"' in src
    assert "goal_response_action" in src and "_request_cancel" in src
    assert "LinkWatchdog" in src and '"/ugv/status"' in src
    assert "cancel_pending" in src and "cancel_confirmed" in src
    bridge = (ROOT / "ros2_ws/src/ugv_bridge/ugv_bridge"
              / "ugv_bridge.py").read_text()
    assert '"/ugv/link_status"' in bridge  # watchdog mostu publikuje
    print("mission node stop contract: OK")


def test_scheduler_gate_armed_auto_rc():
    now = datetime(2026, 12, 19, 22, 0)
    s = [{"name": "nocny", "time": "22:00", "days": [5]}]
    ok = {"available": True, "battery_pct": 80, "state": "ARMED",
          "armed": True, "auto": True, "rc_ok": True}
    assert len(Scheduler().due(s, now, ok)) == 1
    for bad in ({**ok, "state": "DISARMED"}, {**ok, "armed": False},
                {**ok, "auto": False}, {**ok, "mode": "MANUAL",
                                        "auto": False},
                {**ok, "available": "yes"}, {**ok, "available": 1},
                {**ok, "stop_latch": True}, {**ok, "rc_ok": False}):
        assert Scheduler().due(s, now, bad) == [], bad
    # mode=AUTO bez pola auto też przechodzi
    assert len(Scheduler().due(
        s, now, {k: v for k, v in ok.items() if k != "auto"} |
        {"mode": "AUTO"})) == 1
    print("scheduler gate: OK")


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
    print("test_stop_contracts OK")
