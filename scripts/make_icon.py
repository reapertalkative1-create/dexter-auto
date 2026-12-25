"""Draw the DEXTER tray icon (login/control/dexter.ico) with no image library.

An orange rounded tile with a white D, built from simple shapes and averaged
over sub-pixel samples. Sizes up to 128 are 32-bit DIBs with the legacy AND
mask Windows still expects; 256 is PNG-compressed RGBA. Run from the repo:

    python scripts/make_icon.py
"""
import math
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "login" / "control" / "dexter.ico"

SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
# Vertical gradient of the tile: --tone-2 at the top to --tone at the bottom.
TOP = (0xEE, 0x79, 0x48)
BOTTOM = (0xEC, 0x5B, 0x2B)

# The D sits on a 1x1 canvas: a flat stem joined to a round bowl, with the
# counter (hole) following the same outline one stroke width inside.
STEM_LEFT, STEM_RIGHT = 0.265, 0.385
TOP_Y, BOTTOM_Y = 0.245, 0.755
BOWL_X, BOWL_Y, BOWL_R = 0.485, 0.5, 0.255
HOLE_R = 0.135
TILE_INSET, TILE_RADIUS = 0.02, 0.20


def in_tile(px, py):
    """Signed distance to the rounded square, negative inside."""
    half = 0.5 - TILE_INSET
    dx = abs(px - 0.5) - half + TILE_RADIUS
    dy = abs(py - 0.5) - half + TILE_RADIUS
    return math.hypot(max(dx, 0.0), max(dy, 0.0)) + min(max(dx, dy), 0.0) - TILE_RADIUS


def in_glyph(px, py):
    """True when the point falls inside the white D.

    Both circles are right halves only (px >= BOWL_X): a full circle would
    bulge past the stem on the left and cut into it at the counter.
    """
    right = px >= BOWL_X
    bowl = right and (px - BOWL_X) ** 2 + (py - BOWL_Y) ** 2 <= BOWL_R ** 2
    if not (stem := STEM_LEFT <= px <= BOWL_X and TOP_Y <= py <= BOTTOM_Y) and not bowl:
        return False
    counter = STEM_RIGHT <= px <= BOWL_X and BOWL_Y - HOLE_R <= py <= BOWL_Y + HOLE_R
    if right and (px - BOWL_X) ** 2 + (py - BOWL_Y) ** 2 <= HOLE_R ** 2:
        counter = True
    return not counter


def render(n, samples):
    """Top-down rows of straight-alpha BGRA bytes."""
    total = samples * samples
    rows = []
    for y in range(n):
        row = bytearray()
        for x in range(n):
            tile = glyph = 0
            for sy in range(samples):
                py = (y + (sy + 0.5) / samples) / n
                for sx in range(samples):
                    px = (x + (sx + 0.5) / samples) / n
                    if in_tile(px, py) <= 0:
                        tile += 1
                        if in_glyph(px, py):
                            glyph += 1
            alpha = round(255 * tile / total)
            if alpha == 0:
                row += b"\x00\x00\x00\x00"
                continue
            t = min(max(((y + 0.5) / n - TILE_INSET) / (1 - 2 * TILE_INSET), 0.0), 1.0)
            bg = [TOP[i] + (BOTTOM[i] - TOP[i]) * t for i in range(3)]
            share = glyph / tile
            red, green, blue = (round(bg[i] * (1 - share) + 255 * share) for i in range(3))
            row += bytes((blue, green, red, alpha))
        rows.append(bytes(row))
    return rows


def dib(n, rows):
    """BITMAPINFOHEADER + bottom-up BGRA pixels + empty AND mask."""
    header = struct.pack("<IiiHHIIiiII", 40, n, n * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    mask = b"\x00" * (((n + 31) // 32) * 4 * n)
    return header + b"".join(reversed(rows)) + mask


def png(n, rows):
    raw = bytearray()
    for row in rows:
        raw.append(0)
        for i in range(0, len(row), 4):
            blue, green, red, alpha = row[i:i + 4]
            raw += bytes((red, green, blue, alpha))

    def chunk(tag, data):
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    header = struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def build(sizes=SIZES):
    images = []
    for n in sizes:
        rows = render(n, 4 if n >= 128 else 6)
        images.append((n, png(n, rows) if n >= 256 else dib(n, rows)))
    directory = bytearray(struct.pack("<HHH", 0, 1, len(images)))
    offset = 6 + 16 * len(images)
    blobs = bytearray()
    for n, blob in images:
        side = 0 if n >= 256 else n
        directory += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(blob), offset)
        blobs += blob
        offset += len(blob)
    return bytes(directory + blobs)


def main():
    data = build()
    OUT.write_bytes(data)
    print(f"Wrote {OUT} ({len(data)} bytes)")


if __name__ == "__main__":
    main()
