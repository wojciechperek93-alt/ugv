#!/usr/bin/env python3
"""Host/replay przejścia controller -> recovery (BackUp/Spin).

Regresja recovery_reroute E2E #10: BackUp timeout, cmd_v<0, ale
drive_v nigdy ujemne. Replay odtwarza tor produkcyjny bez ROS:
arbitraż mostu (gated_arbitrate + ZeroAfterStopGate, 20 Hz) ->
ramki JSON -> MockEsp32 (kontrakt firmware: stop=1 kasuje
autoReady, odzyskuje je tylko świeża zerowa ramka stop=0).

Sekwencja recovery: ruch do przodu, luka /cmd_vel (Wait/clear
costmap w BT, dłuższa niż cmd_timeout mostu i timeouty
smoothera/monitora), potem od razu ujemna komenda BackUp.
Bez zerowej ramki po stop=1 mock odrzuca BackUp w nieskończoność.
"""
import json
import math
import pathlib
import sys

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "sim"))
from mock_esp32 import MockEsp32  # noqa: E402

_src = (ROOT / "ros2_ws/src/ugv_bridge/ugv_bridge/ugv_bridge.py").read_text()
_ns = {"math": math, "json": json}
exec(_src[_src.index("TELEMETRY_STATES"):_src.index("class UgvBridge")], _ns)
twist_to_cmd = _ns["twist_to_cmd"]
gated_arbitrate = _ns["gated_arbitrate"]
ZeroAfterStopGate = _ns["ZeroAfterStopGate"]
StopLatches = _ns["StopLatches"]


def replay(segments, gate_ok=True, panel_stop=False):
    """segments: [(czas_s, twist|None)]; zwraca (ramki, prędkości).

    Ramka: (t, throttle, steer, stop, source, auto_ready, stop_latch).
    panel_stop=True odwzorowuje aktywny zatrzask panel/mission:
    most wysyła stop=1 w każdym cyklu niezależnie od /cmd_vel.
    """
    mock = MockEsp32()
    mock.arm()
    mock.set_auto(True, 0.0)
    zero_gate = ZeroAfterStopGate()
    t, nav, nav_t = 0.0, None, -9.0
    frames, drives = [], []
    for duration, twist in segments:
        for _ in range(int(duration / 0.05)):
            if twist is not None:
                nav = twist_to_cmd(twist[0], twist[1], 5.5, 0.55)
                nav_t = t
            if panel_stop:
                cmd, stop, source = (0.0, 0.0), 1, "stop_panel"
            else:
                cmd, stop, source = gated_arbitrate(
                    t, None, 0.0, nav, nav_t, auto_gate_ok=gate_ok)
            cmd, stop, source = zero_gate.apply(cmd, stop, source)
            line = json.dumps(
                {"throttle": cmd[0], "steer": cmd[1], "stop": stop},
                separators=(",", ":"))
            assert mock.feed(line, t), line
            v, _omega = mock.step(t, 0.05)
            frames.append((round(t, 2), cmd[0], cmd[1], stop, source,
                           mock.auto_ready, mock.stop_latch))
            drives.append(v)
            t += 0.05
    return frames, drives


RECOVERY = [(0.5, (0.0, 0.0)), (1.0, (0.5, 0.0)),
            (1.0, None), (2.0, (-0.045, 0.0))]


def test_backup_after_cmd_gap_reverses():
    frames, drives = replay(RECOVERY)
    assert max(drives) > 0.4                     # ruch do przodu działał
    assert any(f[3] == 1 for f in frames)        # luka = ramki stop=1
    assert any(f[4] == "zero_after_stop" for f in frames)
    assert min(drives) < -0.1                    # BackUp naprawdę cofa


def test_spin_after_cmd_gap_rotates():
    _frames, drives = replay(
        [(0.5, (0.0, 0.0)), (1.0, (0.5, 0.0)),
         (1.0, None), (1.0, (0.0, 0.8))])
    assert max(drives) > 0.4
    # Obrót w miejscu: v=0, ale autoReady odzyskane zerową ramką.
    assert _frames[-1][5] is True


def test_alarm_latch_never_releases_by_zero_gate():
    # Aktywny zatrzask panel/mission: zero_gate nie zwalnia STOP,
    # niezerowa komenda Nav2 nie rusza napędu (brak auto-resume).
    frames, drives = replay(RECOVERY, panel_stop=True)
    assert all(f[3] == 1 for f in frames)
    assert all(v == 0.0 for v in drives)


def test_closed_auto_gate_never_drives():
    frames, drives = replay(RECOVERY, gate_ok=False)
    assert all(v == 0.0 for v in drives)
    assert any(f[4] == "stop_auto_gate" for f in frames)


def test_zero_gate_single_cycle_and_rearm_on_next_stop():
    gate = ZeroAfterStopGate()
    # Start: pierwsza niezerowa komenda poprzedzona zerem.
    assert gate.apply((-0.051, 0.0), 0, "nav")[2] == "zero_after_stop"
    assert gate.apply((-0.051, 0.0), 0, "nav") == ((-0.051, 0.0), 0, "nav")
    # Kolejny STOP znów wymaga zerowej ramki.
    assert gate.apply((0.0, 0.0), 1, "stop")[1] == 1
    assert gate.apply((0.2, 0.0), 0, "nav")[2] == "zero_after_stop"
    # Zerowa komenda źródła sama spełnia kontrakt (bez wstawki).
    gate.apply((0.0, 0.0), 1, "stop")
    assert gate.apply((0.0, 0.0), 0, "nav") == ((0.0, 0.0), 0, "nav")
    assert gate.apply((0.2, 0.0), 0, "nav") == ((0.2, 0.0), 0, "nav")


def test_mission_latch_reset_is_operator_only():
    latches = StopLatches()
    assert latches.apply('{"stop":true,"source":"mission"}')
    assert latches.active
    # Garbage ani reset innego źródła nie zwalnia zatrzasku misji.
    assert not latches.apply('{"stop":null}')
    assert latches.apply('{"stop":false,"source":"panel"}')
    assert latches.active
    assert latches.apply('{"stop":false,"source":"mission"}')
    assert not latches.active
