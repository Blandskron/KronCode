"""Regenerar `packaging/windows/kroncode.ico` con la geometría de `kroncode-icon.svg`.

    python packaging/make_icon.py

Rasteriza el isotipo sin dependencias externas: un cuadrado redondeado y una K
formada por segmentos con extremos redondos.
"""

import struct
import zlib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "packaging" / "windows" / "kroncode.ico"
SIZES = (16, 24, 32, 48, 64, 128, 256)
SAMPLES = 4
VIEWBOX, RADIUS, HALF_STROKE = 64, 14, 3
BACKGROUND = (0x4F, 0x46, 0xE5)
SEGMENTS = (((19, 17), (19, 47)), ((42, 17), (23, 32)), ((23, 32), (42, 47)))


def _inside_square(x, y):
    dx = max(RADIUS - x, x - (VIEWBOX - RADIUS), 0)
    dy = max(RADIUS - y, y - (VIEWBOX - RADIUS), 0)
    return dx * dx + dy * dy <= RADIUS * RADIUS


def _inside_letter(x, y):
    for (ax, ay), (bx, by) in SEGMENTS:
        vx, vy = bx - ax, by - ay
        position = max(0, min(1, ((x - ax) * vx + (y - ay) * vy) / (vx * vx + vy * vy)))
        if (x - ax - position * vx) ** 2 + (y - ay - position * vy) ** 2 <= HALF_STROKE ** 2:
            return True
    return False


def _pixel(column, row, scale):
    covered = white = 0
    for i in range(SAMPLES):
        for j in range(SAMPLES):
            x = (column + (i + 0.5) / SAMPLES) * scale
            y = (row + (j + 0.5) / SAMPLES) * scale
            if _inside_square(x, y):
                covered += 1
                white += _inside_letter(x, y)
    if not covered:
        return bytes(4)
    ratio = white / covered
    color = (round(channel + (255 - channel) * ratio) for channel in BACKGROUND)
    return bytes((*color, round(255 * covered / SAMPLES ** 2)))


def _png(size):
    scale = VIEWBOX / size
    raw = b"".join(b"\0" + b"".join(_pixel(x, y, scale) for x in range(size)) for y in range(size))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def main():
    images = [_png(size) for size in SIZES]
    offset = 6 + 16 * len(images)
    directory = struct.pack("<HHH", 0, 1, len(images))
    for size, image in zip(SIZES, images):
        directory += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(image), offset)
        offset += len(image)
    TARGET.write_bytes(directory + b"".join(images))


if __name__ == "__main__":
    main()
