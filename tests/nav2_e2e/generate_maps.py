#!/usr/bin/env python3
"""Generuje syntetyczna mape i maske keepout (PGM P2, tekst).

Mapa: x[-2,10], y[-3,3], rozdzielczosc 0.05. Bez scenariusza jest
cala wolna (historyczny test prosty); scenariusz rozszerzony dodaje
przeszkody statyczne z scenarios.py — ta sama geometria trafia do
raycastu /scan syntetycznego pojazdu.
Keepout: wolny prostokat maski KEEPOUT_FREE_BOUNDS, odsuniety od
geofence (-1,-2.4)-(7,2.4) o margines bramki (+ zapas sledzenia
w y); poza nim maska = keepout, wiec twarda granica planowania
srodka lezy wewnatrz bramki geofence.
Uzycie: generate_maps.py <katalog_wyjściowy> [scenario_id]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scenarios import KEEPOUT_FREE_BOUNDS, SCENARIOS, point_in_rect  # noqa: E402

RES = 0.05
ORIGIN_X, ORIGIN_Y = -2.0, -3.0
WIDTH = int(12.0 / RES)   # 240
HEIGHT = int(6.0 / RES)   # 120


def write_pgm(path, pixel):
    """pixel(x_m, y_m) -> 0..255; wiersze PGM od gory (max y)."""
    rows = []
    for row in range(HEIGHT):
        y = ORIGIN_Y + (HEIGHT - 1 - row + 0.5) * RES
        rows.append(" ".join(
            str(pixel(ORIGIN_X + (col + 0.5) * RES, y))
            for col in range(WIDTH)))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(f"P2\n{WIDTH} {HEIGHT}\n255\n" + "\n".join(rows) + "\n")


def write_yaml(path, image, extra=""):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(
            f"image: {image}\nresolution: {RES}\n"
            f"origin: [{ORIGIN_X}, {ORIGIN_Y}, 0.0]\n"
            "negate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.196\n"
            + extra)


def main(outdir, scenario_id=None):
    obstacles = []
    if scenario_id:
        if scenario_id not in SCENARIOS:
            raise SystemExit(f"nieznany scenariusz: {scenario_id}")
        obstacles = SCENARIOS[scenario_id]["static_obstacles"]
    os.makedirs(outdir, exist_ok=True)
    xmin, ymin, xmax, ymax = KEEPOUT_FREE_BOUNDS

    def map_pixel(x, y):
        return 0 if any(point_in_rect(x, y, rect)
                        for rect in obstacles) else 254

    write_pgm(os.path.join(outdir, "map.pgm"), map_pixel)
    write_yaml(os.path.join(outdir, "map.yaml"), "map.pgm")
    # Keepout: piksel 254 = occupancy 0 (wolne), 0 = 100 (keepout).
    write_pgm(os.path.join(outdir, "keepout_mask.pgm"),
              lambda x, y: 254 if xmin <= x <= xmax and ymin <= y <= ymax
              else 0)
    write_yaml(os.path.join(outdir, "keepout_mask.yaml"),
               "keepout_mask.pgm",
               extra=f"polygon: [{xmin}, {ymin}, {xmax}, {ymin}, "
                     f"{xmax}, {ymax}, {xmin}, {ymax}]\n")
    print(f"Mapy syntetyczne w {outdir}: map.yaml, keepout_mask.yaml, "
          f"scenariusz={scenario_id or 'straight'}, "
          f"przeszkody_statyczne={obstacles}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/nav2_e2e_maps",
         sys.argv[2] if len(sys.argv) > 2 else None)
