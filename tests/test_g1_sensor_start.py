import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / 'nav2_e2e'))
from sensor_start import StartupWindow


def test_window():
    window = StartupWindow()
    tick = 100_000_000
    for i in range(11):
        t = i * tick
        window.observe('odom', t, t)
        assert not window.ready(t)
        window.observe('scan', t, t)
        assert window.ready(t) == (i == 10)
    assert not window.ready(t + 3*tick)
    window.observe('scan', t, t)
    assert not window.ready(t)
    for i in range(12, 30):
        window.observe('odom', i*tick, i*tick)
    assert not window.ready(29*tick)
    window.observe('scan', 30*tick, 29*tick)
    assert not window.ready(29*tick)


if __name__ == '__main__':
    test_window()
