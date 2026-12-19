#!/usr/bin/env python3
"""Generuje syntetyczną mapę i maskę keepout (PGM P2, tekst).

Mapa: x[-2,10], y[-3,3], rozdzielczość 0.05, cała wolna.
Keepout/geofence: dozwolony prostokąt (-1,-2)-(7,2); poza nim
maska = keepout. Cel testu (3,0) leży wewnątrz obszaru.
Użycie: generate_maps.py <katalog_wyjściowy>
"""
import os
import sys

RES = 0.05
ORIGIN_X, ORIGIN_Y = -2.0, -3.0
WIDTH = int(12.0 / RES)   # 240
HEIGHT = int(6.0 / RES)   # 120
GEOFENCE = (-1.0, -2.0, 7.0, 2.0)  # xmin, ymin, xmax, ymax


def write_pgm(path, pixel):
    """pixel(x_m, y_m) -> 0..255; wiersze PGM od góry (max y)."""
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


def main(outdir):
    os.makedirs(outdir, exist_ok=True)
    xmin, ymin, xmax, ymax = GEOFENCE
    write_pgm(os.path.join(outdir, "map.pgm"), lambda x, y: 254)
    write_yaml(os.path.join(outdir, "map.yaml"), "map.pgm")
    # Keepout: piksel 254 = occupancy 0 (wolne), 0 = 100 (keepout).
    write_pgm(os.path.join(outdir, "keepout_mask.pgm"),
              lambda x, y: 254 if xmin <= x <= xmax and ymin <= y <= ymax
              else 0)
    write_yaml(os.path.join(outdir, "keepout_mask.yaml"),
               "keepout_mask.pgm",
               extra=f"polygon: [{xmin}, {ymin}, {xmax}, {ymin}, "
                     f"{xmax}, {ymax}, {xmin}, {ymax}]\n")
    print(f"Mapy syntetyczne w {outdir}: map.yaml, keepout_mask.yaml")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/nav2_e2e_maps")
