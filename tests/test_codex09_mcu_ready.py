"""Codex 09: gotowość AUTO/modeHold z MCU, nie deklaracja mostu (host)."""
import importlib.util, math, pathlib
ROOT = pathlib.Path(__file__).parent.parent
src = (ROOT / "ros2_ws/src/ugv_bridge/ugv_bridge/ugv_bridge.py").read_text()
ns = {"math": math}
exec(src[src.index("TELEMETRY_STATES"):src.index("class UgvBridge")], ns)
valid_telemetry, stop_reason, auto_ready = (ns["valid_telemetry"],
                                            ns["stop_reason"], ns["auto_ready"])
GOOD = {"state": "ARMED", "armed": 1, "auto": 1, "rc_ok": 1, "fault": 0,
        "estop": 0, "fs_guard": 0, "fb_f": 1, "fb_r": 1,
        "auto_ready": 1, "mode_hold": 0,
        "rpm_fl": 0, "rpm_fr": 0, "rpm_rl": 0, "rpm_rr": 0,
        "vbat_f": 42.0, "vbat_r": 42.0}


def test_old_frame_without_mcu_fields_rejected():
    old = {k: v for k, v in GOOD.items()
           if k not in ("auto_ready", "mode_hold")}
    assert not valid_telemetry(old)
    assert not auto_ready(old, 0.1, "nav")
    for key in ("auto_ready", "mode_hold"):
        bad = {k: v for k, v in GOOD.items() if k != key}
        assert not valid_telemetry(bad), key
        assert stop_reason(bad, 0.1, "nav") is not None, key


def test_mcu_not_ready_blocks_bridge_readiness():
    tel = {**GOOD, "auto_ready": 0}  # np. restart / brak zerowej ramki
    assert valid_telemetry(tel)
    assert not auto_ready(tel, 0.1, "nav")
    assert "auto_ready" in stop_reason(tel, 0.1, "nav")


def test_mode_hold_blocks_even_when_auto_ready():
    # Przełączenie trybu przy wychylonym drążku: MCU trzyma napęd.
    tel = {**GOOD, "mode_hold": 1}
    assert valid_telemetry(tel)
    assert not auto_ready(tel, 0.1, "nav")
    assert "mode_hold" in stop_reason(tel, 0.1, "nav")


def test_mcu_ready_and_no_hold_is_ready():
    assert valid_telemetry(GOOD)
    assert auto_ready(GOOD, 0.1, "nav")
    assert stop_reason(GOOD, 0.1, "nav") is None


def test_contradictory_or_typed_mcu_fields_rejected():
    assert not valid_telemetry({**GOOD, "armed": 0, "state": "DISARMED"})
    assert not valid_telemetry({**GOOD, "armed": 0, "state": "DISARMED",
                                "auto_ready": 0, "mode_hold": 1})
    for key in ("auto_ready", "mode_hold"):
        for val in (True, 1.0, "1", 2, -1, None):
            assert not valid_telemetry({**GOOD, key: val}), (key, val)


def test_stale_mcu_frame_not_ready():
    assert not auto_ready(GOOD, 5.0, "nav")
    assert stop_reason(GOOD, 5.0, "nav") is not None


def test_mock_telemetry_carries_mcu_fields():
    spec = importlib.util.spec_from_file_location(
        "mock_esp32", ROOT / "sim/mock_esp32.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    mock = mod.MockEsp32(); mock.arm(); mock.set_auto(True, 0.0)
    tel = mock.telemetry()
    assert tel["auto_ready"] == 0 and tel["mode_hold"] in (0, 1)
    assert valid_telemetry(tel) and not auto_ready(tel, 0.1, "nav")
    assert mock.feed('{"throttle":0,"steer":0,"stop":0}', 0.1)
    tel = mock.telemetry()
    assert tel["auto_ready"] == 1 and tel["mode_hold"] == 0
    assert valid_telemetry(tel) and auto_ready(tel, 0.1, "nav")


def test_firmware_telemetry_emits_mcu_fields():
    ino = (ROOT / "firmware/ugv_hoverboard_esp32.ino").read_text()
    assert '\\"auto_ready\\":%d' in ino and '\\"mode_hold\\":%d' in ino
    assert "autoReady, modeHold" in ino


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print(name, "OK")
