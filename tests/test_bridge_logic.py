"""Testy logiki mostu ROS 2 bez ROS-a: python3 -m pytest tests/ albo wprost."""
import math, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "ros2_ws/src/ugv_bridge/ugv_bridge"))
# ugv_bridge importuje rclpy; wycinamy czystą logikę ze źródła
src = (pathlib.Path(__file__).parent.parent / "ros2_ws/src/ugv_bridge/ugv_bridge/ugv_bridge.py").read_text()
ns = {"math": math}
exec(src[src.index("TELEMETRY_STATES"):src.index("class UgvBridge")], ns)
arbitrate = ns["arbitrate"]
auto_ready = ns["auto_ready"]
battery_percentage = ns["battery_percentage"]
stop_reason = ns["stop_reason"]
twist_to_cmd = ns["twist_to_cmd"]
valid_telemetry = ns["valid_telemetry"]

GOOD = {"state": "ARMED", "armed": 1, "auto": 1, "rc_ok": 1, "fault": 0,
        "estop": 0, "fs_guard": 0, "fb_f": 1, "fb_r": 1,
        "auto_ready": 1, "mode_hold": 0,
        "rpm_fl": 0, "rpm_fr": 1.5, "rpm_rl": 0, "rpm_rr": 0,
        "vbat_f": 42.0, "vbat_r": 42.0}

def test_forward():
    # Efektywne maksimum AUTO = 5.5 * PATROL_LIMIT 0.40 = 2.2 m/s.
    assert twist_to_cmd(2.2, 0.0, 5.5, 0.55) == (1.0, 0.0)
    t, _ = twist_to_cmd(0.5, 0.0, 5.5, 0.55)
    assert abs(t - 0.5 / 2.2) < 1e-9
def test_turn_in_place():
    t, s = twist_to_cmd(0.0, 1.0, 5.5, 0.55)
    assert t == 0.0 and abs(s - 0.55 / 4.4) < 1e-9
def test_small_commands_not_amplified():
    # Audyt Codex 19 P0 / S2: dawna kompensacja martwej strefy
    # podnosila male komendy RPP do 0.051, przekraczajac zadana
    # predkosc po ograniczniku. Teraz skladowa ponizej martwej
    # strefy (v < 0.11 m/s przy maks. efektywnym 2.2) jest zerowana.
    for v in (0.05, 0.1):
        t, _ = twist_to_cmd(v, 0.0, 5.5, 0.55)
        assert t == 0.0, (v, t)
    t, _ = twist_to_cmd(0.2, 0.0, 5.5, 0.55)  # wykonalna: bez zmiany
    assert abs(t - 0.2 / 2.2) < 1e-9
    _, s = twist_to_cmd(0.0, 0.8, 5.5, 0.55)  # rotate_to_heading
    assert s >= 0.05 and abs(s - 0.8 * 0.55 / 4.4) < 1e-9
def test_zero_crossing():
    assert twist_to_cmd(0.0, 0.0, 5.5, 0.55) == (0.0, 0.0)
    assert twist_to_cmd(0.01, 0.0, 5.5, 0.55) == (0.0, 0.0)
    assert twist_to_cmd(-0.01, 0.0, 5.5, 0.55) == (0.0, 0.0)
    assert twist_to_cmd(0.0, -0.1, 5.5, 0.55) == (0.0, 0.0)
def test_nan_rejected():
    assert twist_to_cmd(float("nan"), 0.0, 5.5, 0.55) is None
    assert twist_to_cmd(0.0, float("inf"), 5.5, 0.55) is None
def test_clamp():
    assert twist_to_cmd(99.0, 99.0, 5.5, 0.55) == (1.0, 1.0)

def test_valid_telemetry():
    assert valid_telemetry(GOOD)
    assert valid_telemetry({**GOOD, "state": "DISARMED", "armed": 0,
                            "auto_ready": 0})
    assert valid_telemetry({**GOOD, "state": "FAULT", "armed": 0, "fault": 1,
                            "auto_ready": 0})
    assert valid_telemetry({**GOOD, "state": "ESTOP", "armed": 0, "estop": 1,
                            "auto_ready": 0})
    assert not valid_telemetry({**GOOD, "rpm_fl": "x"})
    assert not valid_telemetry({**GOOD, "rpm_fl": None})
    assert not valid_telemetry({**GOOD, "vbat_f": float("nan")})
    assert not valid_telemetry("nie-dict")

def test_valid_telemetry_required_state_fields():
    # Każde pole stanu jest wymagane; typy muszą być int 0/1.
    for key in ("state", "armed", "auto", "rc_ok", "fault", "estop",
                "fs_guard", "fb_f", "fb_r"):
        bad = {k: v for k, v in GOOD.items() if k != key}
        assert not valid_telemetry(bad), key
    for key in ("armed", "auto", "rc_ok", "fault", "estop", "fs_guard"):
        for val in (True, 1.0, "1", 2, -1, None):
            assert not valid_telemetry({**GOOD, key: val}), (key, val)
    assert not valid_telemetry({**GOOD, "state": "READY"})
    assert not valid_telemetry({**GOOD, "rpm_fl": 40000})
    assert not valid_telemetry({**GOOD, "vbat_f": 61.0})

def test_valid_telemetry_contradictions():
    # Regresja audytu: FAULT przy armed/auto=1 bez fault.
    assert not valid_telemetry({**GOOD, "state": "FAULT"})
    assert not valid_telemetry({**GOOD, "state": "FAULT", "armed": 0})
    assert not valid_telemetry({**GOOD, "fault": 1})            # armed+fault
    assert not valid_telemetry({**GOOD, "estop": 1})            # armed+estop
    assert not valid_telemetry({**GOOD, "state": "ESTOP", "armed": 0})
    assert not valid_telemetry({**GOOD, "state": "DISARMED"})   # armed=1
    assert not valid_telemetry({**GOOD, "armed": 0})            # state ARMED
    assert not valid_telemetry({**GOOD, "rc_ok": 0})            # armed/auto bez RC
    assert not valid_telemetry({**GOOD, "fs_guard": 1})         # armed+fs_guard

def test_arbitrate():
    assert arbitrate(10.0, (0.5, 0), 9.8, (0.2, 0), 9.9)[2] == "teleop"
    assert arbitrate(10.0, None, 0, (0.2, 0), 9.9)[2] == "nav"
    cmd, stop, src = arbitrate(10.0, None, 0, None, 0)
    assert stop == 1 and cmd == (0.0, 0.0) and src == "stop"

def test_arbitrate_teleop_loss_latches_stop():
    # Regresja audytu 7866136612: teleop aktywny do 9.0, zniknął;
    # świeży Nav2 (9.9) NIE przejmuje napędu — zatrzask STOP.
    cmd, stop, src = arbitrate(10.0, (0.5, 0), 9.0, (0.2, 0), 9.9)
    assert cmd == (0.0, 0.0) and stop == 1 and src == "stop_teleop_latch"
    # Zatrzask trzyma też później, dopóki wywołujący nie wyczyści teleopa
    # (nowa sesja Nav2 po przerwie) albo nie przyjdzie nowy teleop.
    assert arbitrate(20.0, (0.5, 0), 9.0, (0.2, 0), 19.9)[1] == 1
    assert arbitrate(20.0, None, 0, (0.2, 0), 19.9)[2] == "nav"
    assert arbitrate(20.0, (0.1, 0), 19.9, (0.2, 0), 19.9)[2] == "teleop"

def test_arbitrate_teleop_nan_is_explicit_stop():
    # NaN teleop (teleop_stop=True): jawny STOP, nie zerowa komenda
    # stop=0 i nie powrót do Nav2, także po upływie teleop_timeout.
    for now, teleop_t in ((10.0, 9.9), (20.0, 9.9)):
        cmd, stop, src = arbitrate(now, (0.0, 0.0), teleop_t,
                                   (0.2, 0), now - 0.1, teleop_stop=True)
        assert cmd == (0.0, 0.0) and stop == 1
        assert src == "stop_teleop_latch"

def test_stop_reason():
    assert stop_reason(GOOD, 0.1, "nav") is None
    assert auto_ready(GOOD, 0.1, "nav")
    assert stop_reason({**GOOD, "auto": 0}, 0.1, "nav") is not None
    assert stop_reason(None, 999, "nav") is not None
    assert stop_reason({**GOOD, "estop": 1, "armed": 0, "auto_ready": 0,
                        "state": "ESTOP"}, 0.1, "nav") == "E-STOP"
    assert stop_reason(GOOD, 0.1, "stop_teleop_latch") is not None
    assert not auto_ready(GOOD, 0.1, "stop")

def test_stop_reason_never_none_on_fault_or_incomplete():
    fault = {**GOOD, "state": "FAULT", "armed": 0, "fault": 1}
    assert stop_reason(fault, 0.1, "nav") is not None
    assert not auto_ready(fault, 0.1, "nav")
    # Sprzeczny FAULT (armed/auto=1, fault=0) też nigdy nie jest "dostępny".
    assert stop_reason({**GOOD, "state": "FAULT"}, 0.1, "nav") is not None
    for key in ("state", "armed", "auto", "rc_ok", "fault", "estop",
                "fs_guard"):
        bad = {k: v for k, v in GOOD.items() if k != key}
        assert stop_reason(bad, 0.1, "nav") is not None, key
        assert not auto_ready(bad, 0.1, "nav"), key
    assert stop_reason(GOOD, 5.0, "nav") is not None      # nieświeża
    assert stop_reason({**GOOD, "fs_guard": 1, "armed": 0,
                        "state": "DISARMED"}, 0.1, "nav") is not None

def test_battery_percentage_profiles():
    assert battery_percentage(42.0, "10S") == 1.0
    assert battery_percentage(30.0, "10S") == 0.0
    assert abs(battery_percentage(36.0, "10S") - 0.5) < 1e-9
    assert battery_percentage(50.4, "12S") == 1.0
    assert battery_percentage(36.0, "12S") == 0.0
    assert abs(battery_percentage(43.2, "12S") - 0.5) < 1e-9
    # Ten sam woltaż, inny profil = inny procent (36 V: 10S pół, 12S pusto).
    assert battery_percentage(36.0, "10S") != battery_percentage(36.0, "12S")

def test_battery_percentage_unknown_or_stale():
    # Nieznany profil / brak / niewiarygodne napięcie = brak procentu.
    for profile in ("unknown", "", None, "8S"):
        assert battery_percentage(42.0, profile) is None, profile
    for voltage in (None, float("nan"), float("inf"), "42", True):
        assert battery_percentage(voltage, "10S") is None, voltage
    assert battery_percentage(50.4, "10S") is None   # 12S na profilu 10S
    assert battery_percentage(30.0, "12S") is None   # poniżej wiarygodnego
    assert battery_percentage(0.0, "10S") is None    # brak płyty != 0%

def test_nav_spin_rise_after_collision_monitor():
    limit = ns["NavSpinRiseLimit"](0.125)  # 1.0 rad/s² in SIL
    assert limit.apply(0., 0., -0.1, 0, "nav") == 0.
    samples = [limit.apply(i * 0.05, 0., -0.1, 0, "nav")
               for i in range(1, 21)]
    first = next(v for v in samples if v)
    assert 0.05 <= abs(first) <= 0.05625
    assert math.isclose(samples[-1], -0.1)
    assert limit.apply(1.05, 0., -0.06, 0, "nav") == -0.06
    assert limit.apply(1.10, 0., 0., 1, "stop_panel") == 0.
    assert limit.apply(5.00, 0., -0.1, 0, "nav") == 0.
    assert limit.apply(5.05, 0., -0.1, 0, "nav") == 0.
    assert limit.apply(5.10, 0.2, -0.1, 0, "nav") == -0.1
    assert limit.apply(5.15, 0., -0.1, 0, "teleop") == -0.1
    assert limit.apply(5.20, 0., 0.1, 0, "nav") == 0.
    assert limit.apply(5.25, 0., 0.1, 0, "nav") == 0.
    assert limit.apply(5.30, 0., 0., 0, "nav") == 0.
    assert limit.apply(5.35, 0., 0.1, 0, "nav") == 0.


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print(name, "OK")
