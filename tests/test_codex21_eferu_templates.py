#!/usr/bin/env python3
"""Codex 21: szablony makr USART EFeru zgodne z przypiętą rewizją.

Upstream EFeru/hoverboard-firmware-hack-FOC
4f141cbc97b297e194fd58e56444bd0322f902ac (Inc/config.h, sekcja
VARIANT_USART; Src/util.c): CONTROL_SERIAL_USART2/3 to makro
z wartością priorytetu wejścia (0 = główne) używane w #if i w
porównaniu `inIdx == CONTROL_SERIAL_USARTx` — puste makro nie
kompiluje się. FEEDBACK_SERIAL_USART2/3 to flaga bez wartości.
SPD_MODE to stała trybu (2) wybierana przez CTRL_MOD_REQ, nie flaga.

Test: (1) aktywne #define szablonów dokładnie jak upstream,
(2) przypięta rewizja i TBD sprzętowe w dokumentacji,
(3) składnia preprocesora/kompilacji na atrapie odtwarzającej
użycia upstream (gcc -E i gcc -fsyntax-only -Werror), o ile gcc
jest dostępny. Nie buduje prawdziwego firmware EFeru.
"""
import pathlib
import re
import shutil
import subprocess
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SHA = "4f141cbc97b297e194fd58e56444bd0322f902ac"
TEMPLATES = {2: ROOT / "hardware/eferu/config_usart2.h.txt",
             3: ROOT / "hardware/eferu/config_usart3.h.txt"}


def active_defines(text):
    """Aktywne (niezakomentowane) #define: nazwa -> wartość."""
    out = {}
    for line in text.splitlines():
        m = re.match(r"\s*#define\s+([A-Z0-9_]+)(?:\s+(.*?))?\s*$", line)
        if m:
            assert m.group(1) not in out, f"duplikat #define {m.group(1)}"
            out[m.group(1)] = (m.group(2) or "").strip()
    return out


def check_template(n, text):
    other = 3 if n == 2 else 2
    assert SHA in text, "brak przypiętej rewizji EFeru w szablonie"
    assert "TBD" in text and "BOARD_VARIANT" in text, \
        "piny/wariant płyty muszą zostać oznaczone TBD"
    for token in ("VARIANT_USART", "CTRL_MOD_REQ", "SERIAL_TIMEOUT",
                  "ENABLE_ODOMETRY", f"USART{n}_BAUD"):
        assert token in text, f"brak instrukcji {token}"
    defines = active_defines(text)
    expected = {
        f"CONTROL_SERIAL_USART{n}": "0",   # priorytet, nie puste makro
        f"FEEDBACK_SERIAL_USART{n}": "",   # flaga #ifdef
        "PRI_INPUT1": "3, -1000, 0, 1000, 0",
        "PRI_INPUT2": "3, -1000, 0, 1000, 0",
    }
    assert defines == expected, f"USART{n}: aktywne #define {defines}"
    # Te ustawienia edytuje się w istniejących liniach config.h;
    # aktywny #define w szablonie byłby redefinicją albo błędem.
    for forbidden in (f"CONTROL_SERIAL_USART{other}",
                      f"FEEDBACK_SERIAL_USART{other}",
                      f"SIDEBOARD_SERIAL_USART{n}", "DUAL_INPUTS",
                      "TANK_STEERING", "ENABLE_ODOMETRY", "SPD_MODE",
                      "CTRL_MOD_REQ", "SERIAL_TIMEOUT", f"USART{n}_BAUD",
                      "I_MOT_MAX", "I_DC_MAX", "N_MOT_MAX", "BAT_CELLS"):
        assert forbidden not in defines, forbidden
    return defines


def check_gcc_stub(n, text):
    """Atrapa użyć upstream z przypiętej rewizji (config.h/util.c)."""
    gcc = shutil.which("gcc") or shutil.which("cc")
    if gcc is None:
        print(f"USART{n}: brak gcc, pomijam atrapę preprocesora")
        return
    stub = f"""
#define VARIANT_USART
#define SPD_MODE 2
#define VLT_MODE 1
#define CTRL_MOD_REQ VLT_MODE
#include "template.h"
#if !(defined(CONTROL_SERIAL_USART{n}) && CONTROL_SERIAL_USART{n} == 0)
#error CONTROL_SERIAL_USART{n} musi miec wartosc 0
#endif
#ifndef FEEDBACK_SERIAL_USART{n}
#error brak FEEDBACK_SERIAL_USART{n}
#endif
#ifdef ENABLE_ODOMETRY
#error ENABLE_ODOMETRY musi byc wylaczone (ramka 18 B)
#endif
static const int pri1[] = {{ PRI_INPUT1 }};
static const int pri2[] = {{ PRI_INPUT2 }};
int codex21_probe(int inIdx) {{
    if (inIdx == CONTROL_SERIAL_USART{n}) return pri1[0] + pri2[0];
    return 0;
}}
"""
    with tempfile.TemporaryDirectory() as td:
        td = pathlib.Path(td)
        (td / "template.h").write_text(text)
        (td / "stub.c").write_text(stub)
        for args in (["-E"], ["-fsyntax-only", "-Wall", "-Werror"]):
            r = subprocess.run([gcc, *args, str(td / "stub.c")],
                               capture_output=True, text=True)
            assert r.returncode == 0, \
                f"USART{n} gcc {args}: {r.stderr.strip()}"


def main():
    for n, path in TEMPLATES.items():
        text = path.read_text()
        check_template(n, text)
        check_gcc_stub(n, text)
        print(f"config_usart{n}.h.txt OK")
    readme = (ROOT / "hardware/eferu/README.md").read_text()
    assert SHA in readme, "README bez przypiętej rewizji EFeru"
    assert "TBD" in readme
    print("test_codex21_eferu_templates OK")


if __name__ == "__main__":
    main()
