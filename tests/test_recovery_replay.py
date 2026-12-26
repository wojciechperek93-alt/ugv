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
AutoGateState = _ns["AutoGateState"]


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
    zero_gate.operator_reset()  # D3: decyzja startu operatora już zapadła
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
                # Codex 05: replay zakłada wolną strefę STOP (zgoda
                # geometrii); blokada kolizji ma własny test regresji.
                cmd, stop, source = gated_arbitrate(
                    t, None, 0.0, nav, nav_t, auto_gate_ok=gate_ok,
                    clearance={"forward": True, "reverse": True,
                               "rotate": True})
            cmd, stop, source = zero_gate.apply(
                cmd, stop, source, auto_gate_ok=gate_ok)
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


# BackUp -0.15 m/s: powyzej minimalnej wykonalnej predkosci AUTO
# (martwa strefa 0.05 * maks. efektywne 2.2 = 0.11 m/s). Dawne
# -0.045 dzialalo tylko dzieki podbijaniu komendy przez most,
# usunietemu jako ustalenie 19 P0 audytu Codex (proba S2).
RECOVERY = [(0.5, (0.0, 0.0)), (1.0, (0.5, 0.0)),
            (1.0, None), (2.0, (-0.15, 0.0))]


def test_backup_below_feasible_minimum_stops():
    # BackUp ponizej progu ruszenia nie jest wzmacniany: pojazd
    # stoi (fail-safe), zamiast cofac szybciej, niz zadano.
    _frames, drives = replay(
        [(0.5, (0.0, 0.0)), (1.0, (0.5, 0.0)),
         (1.0, None), (2.0, (-0.045, 0.0))])
    assert max(drives) > 0.4
    assert min(drives) == 0.0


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
    gate.operator_reset()  # D3: po decyzji startu operatora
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


def replay_gate_schedule(steps, operator_started=True):
    """steps: [(gate_ok, twist|None, operator_reset)] co 0,05 s.

    Aktywny strumień /cmd_vel odświeżany w każdym kroku z twistem.
    Zwraca ramki jak replay()."""
    mock = MockEsp32()
    mock.arm()
    mock.set_auto(True, 0.0)
    zero_gate = ZeroAfterStopGate()
    if operator_started:
        zero_gate.operator_reset()  # D3: start operatora już nastąpił
    frames = []
    t = 0.0
    for gate_ok, twist, reset in steps:
        if reset:
            zero_gate.operator_reset()
        nav = twist_to_cmd(twist[0], twist[1], 5.5, 0.55) \
            if twist is not None else None
        cmd, stop, source = gated_arbitrate(
            t, None, 0.0, nav, t, auto_gate_ok=gate_ok,
            clearance={"forward": True, "reverse": True,
                       "rotate": True})  # wolna strefa STOP (Codex 05)
        cmd, stop, source = zero_gate.apply(
            cmd, stop, source, auto_gate_ok=gate_ok)
        line = json.dumps(
            {"throttle": cmd[0], "steer": cmd[1], "stop": stop},
            separators=(",", ":"))
        assert mock.feed(line, t), line
        v, _omega = mock.step(t, 0.05)
        frames.append((round(t, 2), cmd[0], stop, source, v))
        t += 0.05
    return frames


def test_gate_loss_return_no_auto_resume_active_stream():
    # Reprodukcja ChatGPT E2E #11: świeży cmd_v=0.5, gate
    # True->False->True bez zatrzasku misji i bez operatora.
    steps = [(True, (0.0, 0.0), False)] \
        + [(True, (0.5, 0.0), False)] * 4 \
        + [(False, (0.5, 0.0), False)] \
        + [(True, (0.5, 0.0), False)] * 10
    frames = replay_gate_schedule(steps)
    assert max(f[4] for f in frames[:5]) > 0.4    # jechał przed utratą
    assert frames[5][3] == "stop_auto_gate" and frames[5][4] == 0.0
    # Powrót bramki przy aktywnym strumieniu: brak auto-resume.
    assert all(f[2] == 1 and f[3] == "stop_permission_latch"
               and f[4] == 0.0 for f in frames[6:])


def test_gate_loss_resume_only_after_operator_reset():
    steps = [(True, (0.0, 0.0), False)] \
        + [(True, (0.5, 0.0), False)] * 4 \
        + [(False, (0.5, 0.0), False)] \
        + [(True, (0.5, 0.0), False)] * 4 \
        + [(True, (0.5, 0.0), True)] \
        + [(True, (0.5, 0.0), False)] * 4
    frames = replay_gate_schedule(steps)
    assert all(f[4] == 0.0 for f in frames[5:10])  # do resetu stoi
    assert frames[10][3] == "zero_after_stop"       # zero przed ruchem
    assert frames[-1][4] > 0.4                      # po resecie jedzie


def test_stale_gate_state_latches_permission():
    # Świeżość stanu: brak nowych ramek bramki = utrata zezwolenia,
    # a późniejsza świeża ramka ok nie wznawia ruchu bez operatora.
    gate_state = AutoGateState(timeout_s=2.0)
    frame = {"ok": True, "source": "mission_gates", "stamp": 100.0,
             "reason": ""}
    assert gate_state.update(frame, 0.0, now_stamp=100.0)
    assert gate_state.is_ok(0.05)
    assert not gate_state.is_ok(3.0)                # nieświeży stan
    steps = [(True, (0.0, 0.0), False), (True, (0.5, 0.0), False),
             (gate_state.is_ok(3.0), (0.5, 0.0), False),
             (True, (0.5, 0.0), False), (True, (0.5, 0.0), False)]
    frames = replay_gate_schedule(steps)
    assert frames[2][3] == "stop_auto_gate"
    assert all(f[3] == "stop_permission_latch" and f[4] == 0.0
               for f in frames[3:])


def test_explicit_stop_latches_until_operator_reset():
    gate = ZeroAfterStopGate()
    gate.operator_reset()  # D3: po decyzji startu operatora
    assert gate.apply((0.0, 0.0), 0, "nav") == ((0.0, 0.0), 0, "nav")
    assert gate.apply((0.2, 0.0), 0, "nav")[0] == (0.2, 0.0)
    # Jawny STOP panel/mission, potem aktywny strumień bez resetu.
    assert gate.apply((0.0, 0.0), 1, "stop_panel")[1] == 1
    assert gate.apply((0.2, 0.0), 0, "nav") == \
        ((0.0, 0.0), 1, "stop_permission_latch")
    # Świeży teleop nie zwalnia jawnego STOP ani utraty bramki.
    assert not gate.operator_reset(source="stop_teleop_latch")
    assert gate.apply((0.2, 0.0), 0, "nav")[2] == "stop_permission_latch"
    # Reset operatora: zero, potem ruch.
    assert gate.operator_reset()
    assert gate.apply((0.2, 0.0), 0, "nav")[2] == "zero_after_stop"
    assert gate.apply((0.2, 0.0), 0, "nav")[0] == (0.2, 0.0)


def test_teleop_latch_released_only_by_fresh_teleop():
    gate = ZeroAfterStopGate()
    gate.operator_reset()  # D3: po decyzji startu operatora
    gate.apply((0.0, 0.0), 0, "nav")
    assert gate.apply((0.0, 0.0), 1, "stop_teleop_latch")[1] == 1
    # Nav2 sam nie wznawia po zatrzasku teleopa.
    assert gate.apply((0.2, 0.0), 0, "nav")[2] == "stop_permission_latch"
    assert gate.operator_reset(source="stop_teleop_latch")
    assert gate.apply((0.2, 0.0), 0, "teleop")[2] == "zero_after_stop"


def test_gate_loss_during_zero_cmd_no_auto_resume():
    # Reprodukcja ChatGPT (odbiór częściowy bc8df33): utrata bramki
    # podczas postoju (komenda zerowa) też zatrzaskuje zezwolenie.
    steps = [(True, (0, 0), False), (True, (.5, 0), False),
             (False, (0, 0), False), (True, (.5, 0), False),
             (True, (.5, 0), False)]
    frames = replay_gate_schedule(steps)
    assert [round(f[4], 3) for f in frames] == [0, 0.5, 0, 0, 0]
    assert frames[2][2] == 1 and frames[2][3] == "stop_auto_gate"
    assert all(f[3] == "stop_permission_latch" for f in frames[3:])


def test_gate_loss_during_cmd_gap_no_auto_resume():
    # Ta sama reprodukcja z luką /cmd_vel zamiast komendy zerowej.
    steps = [(True, (0, 0), False), (True, (.5, 0), False),
             (False, None, False), (True, (.5, 0), False),
             (True, (.5, 0), False)]
    frames = replay_gate_schedule(steps)
    assert [round(f[4], 3) for f in frames] == [0, 0.5, 0, 0, 0]
    assert frames[2][2] == 1 and frames[2][3] == "stop_auto_gate"
    assert all(f[3] == "stop_permission_latch" for f in frames[3:])


def test_gate_loss_at_standstill_resume_only_after_reset():
    steps = [(True, (0.0, 0.0), False), (True, (0.5, 0.0), False),
             (False, (0.0, 0.0), False), (False, None, False),
             (True, (0.5, 0.0), False), (True, (0.5, 0.0), True),
             (True, (0.5, 0.0), False), (True, (0.5, 0.0), False)]
    frames = replay_gate_schedule(steps)
    assert all(f[4] == 0.0 for f in frames[2:6])   # do resetu stoi
    assert frames[5][3] == "zero_after_stop"        # zero przed ruchem
    assert frames[-1][4] > 0.4                      # po resecie jedzie


def test_reset_while_gate_closed_does_not_enable_resume():
    # Reset przy nadal zamkniętej bramce: kolejny cykl utraty
    # zatrzaskuje ponownie; skuteczny reset po powrocie bramki.
    steps = [(True, (0.0, 0.0), False), (True, (0.5, 0.0), False),
             (False, (0.5, 0.0), False), (False, (0.0, 0.0), True),
             (True, (0.5, 0.0), False), (True, (0.5, 0.0), False),
             (True, (0.5, 0.0), True), (True, (0.5, 0.0), False),
             (True, (0.5, 0.0), False)]
    frames = replay_gate_schedule(steps)
    assert all(f[4] == 0.0 for f in frames[2:7])
    assert frames[6][3] == "zero_after_stop"
    assert frames[-1][4] > 0.4


def test_closed_gate_before_first_grant_no_latch():
    # D3 (zmiana kontraktu): świeży most startuje z zatrzaskiem
    # restartu — samo otwarcie bramki AUTO nie wznawia ruchu,
    # potrzebna jawna decyzja operatora (start misji/reset panelu),
    # potem zerowa ramka i dopiero ruch.
    steps = [(False, (0.0, 0.0), False), (False, None, False),
             (False, (0.5, 0.0), False), (True, (0.0, 0.0), False),
             (True, (0.5, 0.0), False), (True, (0.5, 0.0), True),
             (True, (0.5, 0.0), False)]
    frames = replay_gate_schedule(steps, operator_started=False)
    assert all(f[4] == 0.0 for f in frames[:6])
    assert frames[5][3] == "zero_after_stop"
    assert frames[-1][4] > 0.4


def test_teleop_latch_upgraded_by_gate_loss_not_released_by_teleop():
    # Nakładające się przyczyny: zatrzask teleopa, potem utrata
    # bramki podczas postoju — silniejszy zatrzask wygrywa, świeży
    # teleop go nie zwalnia.
    gate = ZeroAfterStopGate()
    gate.operator_reset()  # D3: po decyzji startu operatora
    gate.apply((0.0, 0.0), 0, "nav", auto_gate_ok=True)
    gate.apply((0.0, 0.0), 1, "stop_teleop_latch", auto_gate_ok=True)
    assert gate.latch_source == "stop_teleop_latch"
    gate.apply((0.0, 0.0), 0, "nav", auto_gate_ok=False)
    assert gate.latch_source == "stop_auto_gate"
    assert not gate.operator_reset(source="stop_teleop_latch")
    assert gate.apply((0.2, 0.0), 0, "teleop",
                      auto_gate_ok=True)[2] == "stop_permission_latch"
    assert gate.operator_reset()
    assert gate.apply((0.2, 0.0), 0, "teleop",
                      auto_gate_ok=True)[2] == "zero_after_stop"


def test_stronger_latch_not_downgraded_by_teleop():
    # Odwrotna kolejność: najpierw utrata bramki, potem zatrzask
    # teleopa przy otwartej bramce — latch_source bez zmian.
    gate = ZeroAfterStopGate()
    gate.operator_reset()  # D3: po decyzji startu operatora
    gate.apply((0.0, 0.0), 0, "nav", auto_gate_ok=True)
    gate.apply((0.2, 0.0), 1, "stop_auto_gate", auto_gate_ok=False)
    assert gate.latch_source == "stop_auto_gate"
    gate.apply((0.0, 0.0), 1, "stop_teleop_latch", auto_gate_ok=True)
    assert gate.latch_source == "stop_auto_gate"
    assert not gate.operator_reset(source="stop_teleop_latch")
    assert gate.apply((0.2, 0.0), 0, "nav",
                      auto_gate_ok=True)[2] == "stop_permission_latch"


def test_panel_stop_overlapping_gate_loss_latches():
    # Jawny STOP panelu + utrata bramki w trakcie: po resecie przy
    # zamkniętej bramce zatrzask wraca; ruch dopiero po powrocie
    # bramki i kolejnym jawnym resecie.
    gate = ZeroAfterStopGate()
    gate.operator_reset()  # D3: po decyzji startu operatora
    gate.apply((0.0, 0.0), 0, "nav", auto_gate_ok=True)
    gate.apply((0.0, 0.0), 1, "stop_panel", auto_gate_ok=True)
    gate.apply((0.0, 0.0), 1, "stop_panel", auto_gate_ok=False)
    assert gate.permission_latch
    assert gate.operator_reset()
    gate.apply((0.0, 0.0), 0, "nav", auto_gate_ok=False)
    assert gate.permission_latch
    assert gate.apply((0.2, 0.0), 0, "nav",
                      auto_gate_ok=True)[2] == "stop_permission_latch"
    assert gate.operator_reset()
    assert gate.apply((0.2, 0.0), 0, "nav",
                      auto_gate_ok=True)[2] == "zero_after_stop"
