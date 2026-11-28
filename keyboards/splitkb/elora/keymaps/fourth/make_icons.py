#!/usr/bin/env python3
"""Generates layer_icons.h, the icons on the layer screen.

Each theme has an icon for every layer, drawn here from geometric shapes in
the same style as the sunflower on the other half. A shape is a test of
whether a point is inside it, and an icon lights the pixels whose centres
are inside its shape. Shapes combine with | (union), & (intersection) and
- (difference).

Run from this directory:

    python3 make_icons.py

To see the icons, pass a file to draw them into, a theme per row:

    python3 make_icons.py --preview icons.png
"""

import math
import struct
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'layer_icons.h'

# Icons are SIZE by SIZE pixels, with the centre at C
SIZE = 48
C = SIZE / 2

# The layers, in the order of enum layers in layers.h
LAYERS = ['BASE', 'SYM', 'NAV', 'GAME', 'SETTING']


class Shape:
    def __init__(self, inside):
        self.inside = inside

    def __call__(self, x, y):
        return self.inside(x, y)

    def __or__(self, other):
        return Shape(lambda x, y: self(x, y) or other(x, y))

    def __and__(self, other):
        return Shape(lambda x, y: self(x, y) and other(x, y))

    def __sub__(self, other):
        return Shape(lambda x, y: self(x, y) and not other(x, y))


def union(*shapes):
    return Shape(lambda x, y: any(s(x, y) for s in shapes))


def disc(cx, cy, r):
    return Shape(lambda x, y: (x - cx) ** 2 + (y - cy) ** 2 <= r * r)


def ring(cx, cy, r, width):
    return disc(cx, cy, r + width / 2) - disc(cx, cy, r - width / 2)


def ellipse(cx, cy, rx, ry):
    return Shape(lambda x, y: ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1)


def rect(x0, y0, x1, y1):
    return Shape(lambda x, y: x0 <= x <= x1 and y0 <= y <= y1)


def rounded_rect(x0, y0, x1, y1, r):
    def inside(x, y):
        dx = max(x0 + r - x, 0, x - (x1 - r))
        dy = max(y0 + r - y, 0, y - (y1 - r))
        return x0 <= x <= x1 and y0 <= y <= y1 and dx * dx + dy * dy <= r * r

    return Shape(inside)


def half_plane(nx, ny, d):
    """The points p with p . (nx, ny) <= d"""
    return Shape(lambda x, y: x * nx + y * ny <= d)


def segment_distance(x, y, x0, y0, x1, y1):
    dx, dy = x1 - x0, y1 - y0
    length = dx * dx + dy * dy
    t = 0 if length == 0 else max(0, min(1, ((x - x0) * dx + (y - y0) * dy) / length))
    return math.hypot(x - (x0 + t * dx), y - (y0 + t * dy))


def line(x0, y0, x1, y1, width):
    """A stroke with round ends"""
    return Shape(lambda x, y: segment_distance(x, y, x0, y0, x1, y1) <= width / 2)


def polyline(points, width):
    return union(*(line(*a, *b, width) for a, b in zip(points, points[1:])))


def polygon(points, grow=0):
    """A filled polygon, grown by grow pixels on every side"""
    edges = list(zip(points, points[1:] + points[:1]))

    def inside(x, y):
        crossings = 0
        for (x0, y0), (x1, y1) in edges:
            if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
                crossings += 1
        if crossings % 2:
            return True
        return grow > 0 and any(segment_distance(x, y, *a, *b) <= grow for a, b in edges)

    return Shape(inside)


def arc(cx, cy, r, width, start, end):
    """A stroke along a circle from angle start to end, in degrees clockwise
    from pointing right as y grows downwards"""
    sweep = (end - start) % 360 or 360

    def inside(x, y):
        angle = math.degrees(math.atan2(y - cy, x - cx))
        return (angle - start) % 360 <= sweep and abs(math.hypot(x - cx, y - cy) - r) <= width / 2

    return Shape(inside)


def rotated(shape, degrees, cx=C, cy=C):
    """shape turned clockwise by degrees around (cx, cy)"""
    a = math.radians(degrees)
    cos, sin = math.cos(a), math.sin(a)

    def inside(x, y):
        dx, dy = x - cx, y - cy
        return shape(cx + dx * cos + dy * sin, cy - dx * sin + dy * cos)

    return Shape(inside)


def mirrored(shape):
    """shape flipped left to right"""
    return Shape(lambda x, y: shape(SIZE - x, y))


def symmetric(shape):
    return shape | mirrored(shape)


def turns(shape, count, cx=C, cy=C, offset=0):
    """count copies of shape spread evenly around (cx, cy)"""
    return union(*(rotated(shape, offset + i * 360 / count, cx, cy) for i in range(count)))


def sparkle(cx, cy, r, waist=0.22):
    """A four pointed star"""
    w = r * waist
    return polygon([(cx, cy - r), (cx + w, cy - w), (cx + r, cy), (cx + w, cy + w),
                    (cx, cy + r), (cx - w, cy + w), (cx - r, cy), (cx - w, cy - w)])


# Interface: what each layer is for, as the symbol a computer would use

def keyboard():
    case = rounded_rect(1, 10, 47, 38, 5) - rounded_rect(4, 13, 44, 35, 2)
    columns = [7 + 6 * i for i in range(6)]
    keys = union(*(rect(x, y, x + 4, y + 4) for x in columns for y in (16, 22)))
    bottom = rect(7, 28, 11, 32) | rect(13, 28, 35, 32) | rect(37, 28, 41, 32)
    return case | keys | bottom


def braces():
    left = polyline([(19, 6), (15, 8), (14, 12), (14, 19), (12, 22.5), (9, 24),
                     (12, 25.5), (14, 29), (14, 36), (15, 40), (19, 42)], 4)
    asterisk = turns(line(C, C, C, C - 7, 3), 6, offset=30)
    return symmetric(left) | asterisk


def arrow_keys():
    def key(left, top, turn):
        cx, cy = left + 7, top + 7
        arrow = rotated(polygon([(cx, cy - 4), (cx + 5, cy + 3), (cx - 5, cy + 3)]), turn, cx, cy)
        return rounded_rect(left, top, left + 14, top + 14, 3) - arrow

    return key(17, 9, 0) | key(1, 25, -90) | key(17, 25, 180) | key(33, 25, 90)


def gamepad():
    body = rounded_rect(6, 12, 42, 30, 8) | disc(13, 30, 8) | disc(35, 30, 8)
    dpad = rect(12, 16, 16, 28) | rect(8, 20, 20, 24)
    buttons = disc(32, 25, 2.6) | disc(37, 20, 2.6)
    return body - dpad - buttons


def sliders():
    def slider(y, knob):
        track = line(4, y, 44, y, 3) - rect(knob - 6, y - 3, knob + 6, y + 3)
        return track | rounded_rect(knob - 3.5, y - 6, knob + 3.5, y + 6, 2)

    return slider(9.5, 31) | slider(24.5, 14) | slider(39.5, 36)


# Weather: the sky, to go with the sunflower

def sun():
    ray = line(C, 4, C, 10, 4)
    return disc(C, C, 10) | turns(ray, 8)


def moon():
    crescent = disc(21, 27, 17) - disc(30, 20, 14)
    return crescent | sparkle(38, 9, 7) | sparkle(42, 30, 4) | sparkle(29, 42, 3)


def wind():
    top = line(4, 15, 30, 15, 3) | arc(30, 9.5, 5.5, 3, 180, 90)
    middle = line(4, 25, 42, 25, 3)
    bottom = line(10, 35, 28, 35, 3) | arc(28, 40.5, 5.5, 3, 270, 180)
    return top | middle | bottom | disc(42, 25, 1.5)


def storm():
    cloud = (disc(14, 20, 7) | disc(26, 15, 10) | disc(36, 21, 7)
             | rounded_rect(7, 18, 43, 28, 5))
    bolt = [(25, 17), (15, 33), (22, 33), (17, 47), (35, 27), (27, 27), (32, 17)]
    return (cloud - polygon(bolt, grow=2)) | polygon(bolt)


def snowflake():
    arm = (line(C, C, C, 3, 3) | line(C, 12, 18, 6, 3) | line(C, 12, 30, 6, 3)
           | line(C, 20, 20, 15, 2.5) | line(C, 20, 28, 15, 2.5))
    return turns(arm, 6) - disc(C, C, 2)


# Space: further out

def planet():
    tilt = -20
    outer, inner = ellipse(C, C, 23, 8), ellipse(C, C, 18, 4.5)
    band = rotated(outer - inner, tilt)
    gap = rotated(ellipse(C, C, 25, 10) - ellipse(C, C, 16, 3), tilt)
    front = rotated(Shape(lambda x, y: y >= C), tilt)
    body = disc(C, C, 12.5)
    return (body - (gap & front)) | (band - body) | (band & front)


def constellation():
    stars = [(5, 13), (14, 8), (22, 14), (29, 22), (27, 36), (41, 40), (43, 26)]
    lines = polyline(stars + [stars[3]], 1.5)
    gaps = union(*(disc(x, y, 4.5) for x, y in stars))
    dots = union(*(disc(x, y, 2.6) for x, y in stars))
    bright = sparkle(29, 22, 7.5) | sparkle(41, 40, 6)
    return (lines - gaps) | dots | bright


def rocket():
    lens = disc(C + 12.6, 18, 19.6) & disc(C - 12.6, 18, 19.6)
    body = lens | rect(17, 18, 31, 33)
    window = ring(C, 18, 3, 2)
    fin = polygon([(17, 23), (9, 32), (9, 39), (17, 33)])
    nozzle = rect(20, 33, 28, 36)
    flame = (disc(C, 38, 4) | polygon([(20, 39), (28, 39), (C, 47)])) & rect(0, 38, SIZE, SIZE)
    return (body - window) | symmetric(fin) | nozzle | flame


def ufo():
    dome = disc(C, 21, 10) & rect(0, 0, SIZE, 20)
    saucer = ellipse(C, 26, 22, 6.5)
    lights = union(*(disc(x, 26, 1.6) for x in (11, 18, C, 30, 37)))
    beam = polygon([(18, 33), (30, 33), (38, 47), (10, 47)])
    stripes = Shape(lambda x, y: int(y) % 4 == 1)
    return dome | (saucer - lights) | (beam & stripes)


def satellite():
    body = rect(18, 24, 30, 40) - rect(21, 27, 27, 37)
    panel = rect(1, 27, 14, 38) - rect(5, 27, 6, 38) - rect(9, 27, 10, 38) - rect(1, 32, 14, 33)
    arm = rect(14, 31, 18, 34)
    dish = arc(C, -6, 20, 3, 55, 125)
    feed = line(C, 14, C, 6, 2) | disc(C, 5, 2.5)
    mast = rect(22, 14, 26, 24)
    return body | symmetric(panel | arm) | dish | feed | mast


THEMES = {
    'INTERFACE': [keyboard, braces, arrow_keys, gamepad, sliders],
    'WEATHER': [sun, moon, wind, storm, snowflake],
    'SPACE': [planet, constellation, rocket, ufo, satellite],
}


def render(shape):
    """The pixels of shape as SIZE rows of SIZE booleans"""
    return [[bool(shape(x + 0.5, y + 0.5)) for x in range(SIZE)] for y in range(SIZE)]


def row_bytes(row):
    return [sum(row[i + b] << (7 - b) for b in range(8)) for i in range(0, SIZE, 8)]


def write_header(icons):
    lines = [
        '// Generated by make_icons.py, do not edit.',
        '',
        '#pragma once',
        '',
        '#include <stdint.h>',
        '#include "progmem.h"',
        '#include "layers.h"',
        '',
        f'#define LAYER_ICON_SIZE {SIZE}',
        '',
        '// The themes LAYER_ICONS can pick from in config.h',
    ]
    for i, theme in enumerate(THEMES, 1):
        lines.append(f'#define LAYER_ICONS_{theme} {i}')
    lines += [
        '',
        '#ifndef LAYER_ICONS',
        f'#    define LAYER_ICONS LAYER_ICONS_{next(iter(THEMES))}',
        '#endif',
        '',
        '// An icon is LAYER_ICON_SIZE rows from the top, each row LAYER_ICON_SIZE / 8',
        '// bytes from the left, the most significant bit of a byte its leftmost pixel.',
        '// clang-format off',
    ]
    for i, (theme, shapes) in enumerate(icons.items()):
        lines += [
            f'#{"el" if i else ""}if LAYER_ICONS == LAYER_ICONS_{theme}',
            'static const uint8_t PROGMEM layer_icons[LAYER_COUNT][LAYER_ICON_SIZE * LAYER_ICON_SIZE / 8] = {',
        ]
        for layer, (name, pixels) in zip(LAYERS, shapes):
            lines.append(f'    // {name}')
            lines.append(f'    [{layer}] = {{')
            for row in pixels:
                lines.append('        ' + ' '.join(f'0x{b:02X},' for b in row_bytes(row)))
            lines.append('    },')
        lines.append('};')
    lines += [
        '#else',
        '#    error "LAYER_ICONS is not one of the LAYER_ICONS_ themes"',
        '#endif',
        '// clang-format on',
        '',
    ]
    OUTPUT.write_text('\n'.join(lines))


def write_png(path, rows):
    """A black and white PNG of rows of booleans, lit pixels white"""
    width = len(rows[0])
    raw = b''.join(b'\x00' + bytes(255 if p else 0 for p in row) for row in rows)

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))

    png = (b'\x89PNG\r\n\x1a\n'
           + chunk(b'IHDR', struct.pack('>IIBBBBB', width, len(rows), 8, 0, 0, 0, 0))
           + chunk(b'IDAT', zlib.compress(raw))
           + chunk(b'IEND', b''))
    Path(path).write_bytes(png)


def write_preview(path, icons, scale=4, gap=4):
    """The icons a theme per row, scaled up, with a gap between them"""
    cell = SIZE + gap
    rows = [[False] * (gap + cell * len(LAYERS)) for _ in range(gap + cell * len(icons))]
    for t, shapes in enumerate(icons.values()):
        for i, (_, pixels) in enumerate(shapes):
            for y, row in enumerate(pixels):
                for x, p in enumerate(row):
                    rows[gap + t * cell + y][gap + i * cell + x] = p
    scaled = [[p for p in row for _ in range(scale)] for row in rows for _ in range(scale)]
    write_png(path, scaled)


def main():
    if len(THEMES) and any(len(s) != len(LAYERS) for s in THEMES.values()):
        sys.exit(f'every theme needs an icon for each of {", ".join(LAYERS)}')

    icons = {theme: [(f.__name__, render(f())) for f in shapes] for theme, shapes in THEMES.items()}

    if len(sys.argv) == 3 and sys.argv[1] == '--preview':
        write_preview(sys.argv[2], icons)
        print(f'wrote {sys.argv[2]}')
        return
    if len(sys.argv) != 1:
        sys.exit(__doc__)

    write_header(icons)
    print(f'wrote {OUTPUT.name}: {len(THEMES)} themes of {len(LAYERS)} {SIZE}x{SIZE} icons')


if __name__ == '__main__':
    main()
