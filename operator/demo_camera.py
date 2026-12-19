"""Symulowane klatki kamer DEMO (jawna symulacja, nie prawdziwa kamera).

Generuje PNG (stdlib: zlib/struct) ze sceną: niebo, plac/droga z pasami,
płot, poruszająca się sylwetka osoby, znacznik czasu i duży napis DEMO.
Używane wyłącznie w trybie demo panelu; tryb real bez kamery nadal
pokazuje „brak obrazu" i nigdy nie dostaje tego feedu.
"""
import math, struct, time, zlib
from datetime import datetime

W, H = 640, 360

# Mini font 5x7 (tylko znaki potrzebne do DEMO/KAMERA/cyfr czasu).
_FONT = {
    "D": ["####.", "#...#", "#...#", "#...#", "#...#", "#...#", "####."],
    "E": ["#####", "#....", "#....", "####.", "#....", "#....", "#####"],
    "M": ["#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"],
    "O": [".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "K": ["#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"],
    "A": [".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "R": ["####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"],
    "S": [".####", "#....", "#....", ".###.", "....#", "....#", "####."],
    "Y": ["#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."],
    "L": ["#....", "#....", "#....", "#....", "#....", "#....", "#####"],
    "C": [".####", "#....", "#....", "#....", "#....", "#....", ".####"],
    "J": ["..###", "...#.", "...#.", "...#.", "...#.", "#..#.", ".##.."],
    "0": [".###.", "#..##", "#.#.#", "##..#", "#...#", "#...#", ".###."],
    "1": ["..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."],
    "2": [".###.", "#...#", "....#", "...#.", "..#..", ".#...", "#####"],
    "3": ["#####", "...#.", "..#..", "...#.", "....#", "#...#", ".###."],
    "4": ["...#.", "..##.", ".#.#.", "#..#.", "#####", "...#.", "...#."],
    "5": ["#####", "#....", "####.", "....#", "....#", "#...#", ".###."],
    "6": [".###.", "#....", "#....", "####.", "#...#", "#...#", ".###."],
    "7": ["#####", "....#", "...#.", "..#..", "..#..", "..#..", "..#.."],
    "8": [".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."],
    "9": [".###.", "#...#", "#...#", ".####", "....#", "....#", ".###."],
    ":": [".....", "..#..", "..#..", ".....", "..#..", "..#..", "....."],
    "-": [".....", ".....", ".....", "#####", ".....", ".....", "....."],
    "B": ["####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."],
    "F": ["#####", "#....", "#....", "####.", "#....", "#....", "#...."],
    "G": [".####", "#....", "#....", "#.###", "#...#", "#...#", ".###."],
    "H": ["#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "I": [".###.", "..#..", "..#..", "..#..", "..#..", "..#..", ".###."],
    "N": ["#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#", "#...#"],
    "P": ["####.", "#...#", "#...#", "####.", "#....", "#....", "#...."],
    "T": ["#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."],
    "U": ["#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "W": ["#...#", "#...#", "#...#", "#.#.#", "#.#.#", "##.##", "#...#"],
    "Z": ["#####", "....#", "...#.", "..#..", ".#...", "#....", "#####"],
    " ": ["....."] * 7,
}


class _Canvas:
    def __init__(self, w=W, h=H):
        self.w, self.h = w, h
        self.px = bytearray(w * h * 3)

    def set(self, x, y, rgb):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 3
            self.px[i:i + 3] = bytes(rgb)

    def rect(self, x0, y0, x1, y1, rgb):
        for y in range(max(0, y0), min(self.h, y1)):
            row = y * self.w * 3
            for x in range(max(0, x0), min(self.w, x1)):
                i = row + x * 3
                self.px[i:i + 3] = bytes(rgb)

    def circle(self, cx, cy, r, rgb):
        for y in range(cy - r, cy + r + 1):
            for x in range(cx - r, cx + r + 1):
                if (x - cx) ** 2 + (y - cy) ** 2 <= r * r:
                    self.set(x, y, rgb)

    def line(self, x0, y0, x1, y1, rgb, thick=3):
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        for s in range(steps + 1):
            x = round(x0 + (x1 - x0) * s / steps)
            y = round(y0 + (y1 - y0) * s / steps)
            self.circle(x, y, thick // 2, rgb)

    def text(self, x, y, s, rgb, scale=2):
        cx = x
        for ch in s.upper():
            glyph = _FONT.get(ch, _FONT[" "])
            for gy, row in enumerate(glyph):
                for gx, bit in enumerate(row):
                    if bit == "#":
                        self.rect(cx + gx * scale, y + gy * scale,
                                  cx + (gx + 1) * scale,
                                  y + (gy + 1) * scale, rgb)
            cx += 6 * scale
        return cx

    def png(self):
        raw = b"".join(b"\x00" + bytes(self.px[y * self.w * 3:(y + 1) * self.w * 3])
                       for y in range(self.h))

        def chunk(tag, data):
            return (struct.pack(">I", len(data)) + tag + data +
                    struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

        ihdr = struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0)
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
                chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def render_frame(camera=1, t=None):
    """Klatka PNG kamery demo 1 (przód) albo 2 (tył/bok); osoba chodzi
    w poprzek kadru, więc kolejne klatki MJPEG pokazują ruch."""
    t = time.time() if t is None else t
    c = _Canvas()
    horizon = 150
    # niebo (gradient) i plac
    for y in range(horizon):
        f = y / horizon
        c.rect(0, y, W, y + 1,
               (int(90 + 70 * f), int(140 + 60 * f), int(200 + 40 * f)))
    c.rect(0, horizon, W, H, (105, 105, 108))            # asfalt/kostka
    for y in range(horizon + 18, H, 42):                  # spoiny kostki
        c.rect(0, y, W, y + 2, (88, 88, 92))
    # droga z pasem środkowym w perspektywie
    for y in range(horizon, H):
        f = (y - horizon) / (H - horizon)
        half = int(40 + 230 * f)
        c.rect(W // 2 - half, y, W // 2 + half, y + 1, (70, 70, 74))
        if (y // 26) % 2 == 0:
            c.rect(W // 2 - 4, y, W // 2 + 4, y + 1, (240, 220, 90))
    # płot i budynki na horyzoncie
    for x in range(0, W, 46):
        c.rect(x, horizon - 46, x + 5, horizon, (80, 84, 90))
    c.rect(0, horizon - 46, W, horizon - 42, (80, 84, 90))
    c.rect(30, horizon - 105, 150, horizon - 46, (150, 145, 140))
    c.rect(480, horizon - 90, 610, horizon - 46, (140, 150, 155))
    for bx, by in [(50, horizon - 90), (85, horizon - 90), (120, horizon - 90),
                   (500, horizon - 75), (540, horizon - 75), (575, horizon - 75)]:
        c.rect(bx, by, bx + 20, by + 24, (210, 225, 235))
    # sylwetka osoby: kamera 1 idzie w prawo, kamera 2 w lewo i dalej
    phase = (t % 24) / 24.0
    if camera == 1:
        px, scale = int(60 + phase * (W - 120)), 1.0
    else:
        px, scale = int(W - 60 - phase * (W - 120)), 0.72
    ground = int(300 if camera == 1 else 262)
    swing = int(16 * scale * math.sin(t * 5))
    dark, skin = (35, 40, 70), (225, 185, 150)
    head_r = int(15 * scale)
    hip_y = ground - int(72 * scale)
    shoulder_y = ground - int(118 * scale)
    c.line(px, hip_y, px + swing, ground, dark, thick=int(11 * scale))       # nogi
    c.line(px, hip_y, px - swing, ground, dark, thick=int(11 * scale))
    c.line(px, hip_y, px, shoulder_y, (180, 60, 50), thick=int(20 * scale))  # tułów
    c.line(px, shoulder_y + 6, px - swing, hip_y, (180, 60, 50),
           thick=int(8 * scale))                                             # ręce
    c.line(px, shoulder_y + 6, px + swing, hip_y, (180, 60, 50),
           thick=int(8 * scale))
    c.circle(px, shoulder_y - head_r - 4, head_r, skin)                      # głowa
    # ramka detekcji wokół osoby (jak YOLO, jawnie demo)
    bx0, bx1 = px - int(34 * scale), px + int(34 * scale)
    by0, by1 = shoulder_y - 2 * head_r - 10, ground + 4
    for x in range(bx0, bx1):
        c.rect(x, by0, x + 1, by0 + 3, (60, 230, 90))
        c.rect(x, by1 - 3, x + 1, by1, (60, 230, 90))
    for y in range(by0, by1):
        c.rect(bx0, y, bx0 + 3, y + 1, (60, 230, 90))
        c.rect(bx1 - 3, y, bx1, y + 1, (60, 230, 90))
    # napisy: DEMO + kamera + czas (nie da się pomylić z realnym obrazem)
    c.rect(0, 0, W, 44, (20, 20, 24))
    c.text(14, 8, "DEMO", (255, 210, 60), scale=4)
    c.text(150, 14, f"KAMERA {camera} - SYMULACJA", (240, 240, 240), scale=2)
    stamp = datetime.fromtimestamp(t).strftime("%H:%M:%S")
    c.text(W - 130, 14, stamp, (240, 240, 240), scale=2)
    c.rect(0, H - 30, W, H, (20, 20, 24))
    c.text(14, H - 22, "OBRAZ SYMULOWANY - TO NIE PRAWDZIWA KAMERA",
           (255, 210, 60), scale=2)
    return c.png()
