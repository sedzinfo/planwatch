"""Draws the icon of the app: the waves of a network with a dot, which is red when a device needs you.

It is drawn here, and not kept as a picture, so that every size is sharp and no other package is needed.
build_exe.ps1 writes the icon of the .exe with `python -m planwatch.icon planwatch.ico`.
"""

import math
import struct
import sys
import zlib
from pathlib import Path

BACK = (37, 42, 54)
WAVE = (236, 238, 244)
CALM = (99, 210, 151)
ALERT = (255, 107, 107)
# The sizes in the file, in pixels.
SIZES = (16, 20, 24, 32, 48, 64, 256)


def get_color(x, y, dot):
    """Returns the color of the icon at a point, from 0 to 1 each way from the top left, or None outside it."""
    # How far the point is from the middle part without corners: the corners are round.
    if math.hypot(max(abs(x - 0.5) - 0.28, 0), max(abs(y - 0.5) - 0.28, 0)) > 0.2:
        return None
    dx, dy = x - 0.5, 0.74 - y
    reach = math.hypot(dx, dy)
    if reach < 0.11:
        return dot
    if dy > abs(dx) and (abs(reach - 0.28) < 0.05 or abs(reach - 0.48) < 0.05):
        return WAVE
    return BACK


def draw_icon(size, alert=False):
    """Returns the pixels of the icon, row by row from the top, each as red, green, blue and how solid it is."""
    dot = ALERT if alert else CALM
    steps = 3 if size > 64 else 5
    pixels = []
    for row in range(size):
        for column in range(size):
            # A pixel is the mean of a few points in it, so that round lines look smooth.
            colors = [get_color((column + (i + 0.5) / steps) / size, (row + (j + 0.5) / steps) / size, dot)
                      for i in range(steps) for j in range(steps)]
            inside = [color for color in colors if color]
            mean = [round(sum(color[part] for color in inside) / len(inside)) for part in range(3)] if inside else [0] * 3
            pixels.append((*mean, round(255 * len(inside) / len(colors))))
    return pixels


def make_png(size, alert=False):
    """Returns the icon as a PNG picture, for the window."""
    def make_chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    pixels = draw_icon(size, alert)
    rows = b"".join(b"\0" + bytes(part for pixel in pixels[row * size:(row + 1) * size] for part in pixel)
                    for row in range(size))
    return (b"\x89PNG\r\n\x1a\n" + make_chunk(b"IHDR", struct.pack(">2I5B", size, size, 8, 6, 0, 0, 0))
            + make_chunk(b"IDAT", zlib.compress(rows, 9)) + make_chunk(b"IEND", b""))


def make_bitmap(size, alert=False):
    """Returns the icon as Windows keeps it in memory and in the small sizes of an .ico file."""
    pixels = draw_icon(size, alert)
    # The rows come from the bottom, as blue, green, red and how solid. The mask after them is not used.
    rows = b"".join(bytes((blue, green, red, solid)) for row in reversed(range(size))
                    for red, green, blue, solid in pixels[row * size:(row + 1) * size])
    mask = bytes((size + 31) // 32 * 4 * size)
    return struct.pack("<3I2H6I", 40, size, 2 * size, 1, 32, 0, len(rows) + len(mask), 0, 0, 0, 0) + rows + mask


def make_ico():
    """Returns an .ico file with the icon in all sizes."""
    images = [make_png(size) if size == 256 else make_bitmap(size) for size in SIZES]
    at = 6 + 16 * len(images)
    entries = b""
    for size, image in zip(SIZES, images):
        # 256 is written as 0.
        entries += struct.pack("<4B2H2I", size % 256, size % 256, 0, 0, 1, 32, len(image), at)
        at += len(image)
    return struct.pack("<3H", 0, 1, len(images)) + entries + b"".join(images)


if __name__ == "__main__":
    Path(sys.argv[1]).write_bytes(make_ico())
