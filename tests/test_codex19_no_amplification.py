"""Regresja audytu Codex, ustalenie 19 P0 (próba S2).

Most nie może podnosić małego niezerowego polecenia prędkości do
0,051 (deadband+0,001): to przekracza żądaną prędkość także po
ograniczniku Nav2 i zmienia krzywiznę toru. Składowa poniżej
martwej strefy firmware ma być zatrzymana (0), nigdy wzmocniona;
składowa wykonalna przechodzi bez zmiany wartości.
"""
import math
import pathlib

src = (pathlib.Path(__file__).parent.parent
       / "ros2_ws/src/ugv_bridge/ugv_bridge/ugv_bridge.py").read_text()
ns = {"math": math}
exec(src[src.index("TELEMETRY_STATES"):src.index("class UgvBridge")], ns)
twist_to_cmd = ns["twist_to_cmd"]

MAX_SPEED, TRACK = 5.5, 0.55
EFFECTIVE = MAX_SPEED * 0.40  # PATROL_LIMIT; efektywne maksimum AUTO


def test_s2_small_command_not_amplified():
    # Dokładny przypadek S2 z raportu Codex: (0,05 m/s, 0,01 rad/s)
    # dawało (0,051, 0,051). Obie składowe są poniżej martwej strefy
    # (0,0227 i 0,00125), więc wynikiem ma być zatrzymanie.
    assert twist_to_cmd(0.05, 0.01, MAX_SPEED, TRACK) == (0.0, 0.0)


def test_below_deadband_component_stops_not_boosts():
    for v, omega in [(0.01, 0.0), (-0.01, 0.0), (0.05, 0.0),
                     (0.0, 0.1), (0.0, -0.1), (-0.05, -0.01)]:
        assert twist_to_cmd(v, omega, MAX_SPEED, TRACK) == (0.0, 0.0), \
            (v, omega)


def test_mixed_command_keeps_feasible_component_faithful():
    # Małe v + wykonalne omega: v zatrzymane, omega bez wzmocnienia
    # (0,8 * 0,55 / (2 * 2,2) = 0,1), żadna oś nie przekracza żądania.
    t, s = twist_to_cmd(0.05, 0.8, MAX_SPEED, TRACK)
    assert t == 0.0 and abs(s - 0.1) < 1e-9
    # Wykonalne v + małe omega: analogicznie.
    t, s = twist_to_cmd(0.5, 0.01, MAX_SPEED, TRACK)
    assert abs(t - 0.5 / EFFECTIVE) < 1e-9 and s == 0.0


def test_deadband_boundary():
    # Próg wykonalności: throttle 0,05, czyli v = 0,11 m/s przy
    # maks. efektywnym 2,2 m/s (firmware zeruje < 0,05). Tuż powyżej
    # progu wartość przechodzi bez zmiany, tuż poniżej jest zero,
    # nie 0,051. (Samo 0,11/2,2 to w float 0,04999..., więc most
    # zeruje je tak, jak zrobiłby to firmware.)
    t, _ = twist_to_cmd(0.111, 0.0, MAX_SPEED, TRACK)
    assert abs(t - 0.111 / EFFECTIVE) < 1e-9
    t, _ = twist_to_cmd(0.109, 0.0, MAX_SPEED, TRACK)
    assert t == 0.0


def test_grid_never_amplifies_and_preserves_sign():
    values = [0.0, 0.001, 0.01, 0.05, 0.109, 0.11, 0.2, 0.5, 1.0, 2.2]
    for v in values + [-x for x in values]:
        for omega in values + [-x for x in values]:
            t, s = twist_to_cmd(v, omega, MAX_SPEED, TRACK)
            req_t = max(-1.0, min(1.0, v / EFFECTIVE))
            req_s = max(-1.0, min(1.0, omega * TRACK / (2.0 * EFFECTIVE)))
            assert abs(t) <= abs(req_t) + 1e-12, (v, omega, t, req_t)
            assert abs(s) <= abs(req_s) + 1e-12, (v, omega, s, req_s)
            assert t == 0.0 or (t > 0) == (v > 0), (v, omega, t)
            assert s == 0.0 or (s > 0) == (omega > 0), (v, omega, s)
            # Wyjście jest albo zerem, albo co najmniej martwą strefą:
            # most nie wysyła ramki, którą firmware i tak by wyzerował.
            assert t == 0.0 or abs(t) >= 0.05, (v, omega, t)
            assert s == 0.0 or abs(s) >= 0.05, (v, omega, s)


def test_zero_and_nan_unchanged():
    assert twist_to_cmd(0.0, 0.0, MAX_SPEED, TRACK) == (0.0, 0.0)
    assert twist_to_cmd(float("nan"), 0.0, MAX_SPEED, TRACK) is None
    assert twist_to_cmd(0.0, float("inf"), MAX_SPEED, TRACK) is None

if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print(name, "OK")
