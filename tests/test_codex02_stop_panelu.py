"""Codex 02 (P0): przycisk STOP panelu nie może udawać E-STOP.

Przycisk wysyła tylko wiadomości ROS (zero teleop, /ugv/stop_cmd,
pauza misji — operator/ros_adapter.py), więc działa wyłącznie przez
sieć na AUTO/teleop. Nie zatrzymuje jazdy RC w MANUAL (firmware
czyta wtedy RC, sbcStop działa w AUTO) i bez łączności nie robi nic.
Test statyczny: nazwa, aria-label, widoczna nota zakresu, komunikaty
i dokumentacja muszą mówić to wprost, a samo działanie STOP ma
pozostać natychmiastowe (bez potwierdzenia dialogowego).
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX = (ROOT / "operator" / "index.html").read_text(encoding="utf-8")
README = (ROOT / "operator" / "README.md").read_text(encoding="utf-8")
GUIDE = (ROOT / "docs" / "PRZEWODNIK_PL.md").read_text(encoding="utf-8")


def _stop_button():
    m = re.search(r'<button id="stop"[^>]*>(.*?)</button>', INDEX, re.S)
    assert m, "brak przycisku #stop w panelu"
    return m.group(0), m.group(1)


def test_panel_nie_nazywa_przycisku_stopem_awaryjnym():
    assert "STOP awaryjny" not in INDEX, \
        "panel nadal nazywa programowy STOP „STOP awaryjny”"


def test_przycisk_ma_uczciwa_nazwe_i_zakres_w_aria():
    tag, label = _stop_button()
    assert "STOP panelu" in label, f"etykieta przycisku: {label!r}"
    aria = re.search(r'aria-label="([^"]*)"', tag).group(1)
    assert "STOP panelu" in aria
    assert "nie jest E-STOP" in aria, aria
    assert "MANUAL" in aria, aria
    assert "łączności" in aria, aria


def test_widoczna_nota_zakresu_przy_przycisku():
    m = re.search(r'id="stop-scope"[^>]*>(.*?)</div>', INDEX, re.S)
    assert m, "brak widocznej noty zakresu STOP panelu"
    note = m.group(1)
    assert "E-STOP" in note and "MANUAL" in note, note
    assert "sieć" in note or "łączności" in note, note


def test_stan_estop_nie_jest_nazwany_stopem_awaryjnym_panelu():
    m = re.search(r'ESTOP:"([^"]*)"', INDEX)
    assert m, "brak STATE_PL.ESTOP"
    assert "awaryjny" not in m.group(1), m.group(1)
    assert "grzybek" in m.group(1) or "CH3" in m.group(1), m.group(1)


def test_stop_dziala_od_razu_i_komunikat_mowi_o_zakresie():
    start = INDEX.index('$("#stop").onclick')
    handler = INDEX[start:INDEX.index("queueWrite", start)]
    assert 'api("/api/stop","POST",{})' in handler
    assert "confirm(" not in handler, "STOP nie może czekać na potwierdzenie"
    assert "E-STOP" in handler and "MANUAL" in handler, \
        "komunikat po STOP musi przypominać zakres (nie E-STOP, MANUAL jedzie)"


def test_dokumentacja_operatora_mowi_o_zakresie():
    assert "STOP panelu" in README
    assert "nie zastępuje" in README and "E-STOP" in README
    assert "MANUAL" in README


def test_przewodnik_mowi_o_zakresie():
    assert "STOP panelu" in GUIDE
    assert "nie zastępuje" in GUIDE and "E-STOP" in GUIDE
    assert "MANUAL" in GUIDE


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(name, "OK")
    print("test_codex02_stop_panelu OK")
