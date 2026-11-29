#!/usr/bin/env python3
"""Generates layer_icons.h, the icons on the layer screen, from the pictures
in icons/.

Each theme has a picture for every layer, at icons/<theme>/<layer>.png, for
example icons/interface/base.png. Pictures are WIDTH by HEIGHT pixels. A pixel is
lit when it is opaque and light, so draw white on a transparent or black
background.

PNGs may be 8-bit RGB, RGBA, grey or grey with alpha, or 1, 2, 4 or 8-bit grey
or palette, not interlaced. Only the Python standard library is used.

Run from this directory:

    python3 make_icons.py                       write layer_icons.h
    python3 make_icons.py --preview icons.png   draw every icon into one picture

To change the icon size:

1. Set WIDTH and HEIGHT below to the new size.
2. Redraw or resize every picture in icons/ to WIDTH by HEIGHT. The script
   rejects any other size.
3. Run python3 make_icons.py to regenerate layer_icons.h.
4. Update the size in README.md.

display.c needs no changes. WIDTH must be a multiple of 8, because the header
packs 8 pixels into each byte, and at most 64, the screen width. HEIGHT can be
any size. The build fails if the icon would overlap the SETTING readout or the
host name.
"""

import struct
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'layer_icons.h'
ICONS_DIR = HERE / 'icons'

# Pictures are WIDTH pixels wide and HEIGHT pixels high. WIDTH must be a
# multiple of 8.
WIDTH = 48
HEIGHT = 48

# The layers, in the order of enum layers in layers.h
LAYERS = ['BASE', 'SYM', 'NAV', 'GAME', 'SETTING']

# The themes, the first one is the default
THEMES = ['INTERFACE', 'WEATHER', 'SPACE']

# Channels per pixel for each PNG colour type
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


def unfilter(raw, height, stride, bpp):
    """The scanlines of a PNG with their filters undone"""
    lines = []
    prev = bytearray(stride)
    pos = 0
    for _ in range(height):
        kind = raw[pos]
        line = bytearray(raw[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if kind == 0:
                predicted = 0
            elif kind == 1:
                predicted = a
            elif kind == 2:
                predicted = b
            elif kind == 3:
                predicted = (a + b) // 2
            elif kind == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                predicted = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
            else:
                raise ValueError(f'unknown PNG filter {kind}')
            line[i] = (line[i] + predicted) & 0xFF
        lines.append(line)
        prev = line
    return lines


def read_png(path):
    """The pixels of a PNG as HEIGHT rows of WIDTH booleans, lit when opaque and light"""
    data = path.read_bytes()
    if data[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError(f'{path}: not a PNG file')

    header, palette, alphas, idat = None, [], [], []
    pos = 8
    while pos < len(data):
        length, = struct.unpack('>I', data[pos:pos + 4])
        kind, body = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b'IHDR':
            header = struct.unpack('>IIBBBBB', body)
        elif kind == b'PLTE':
            palette = [tuple(body[i:i + 3]) for i in range(0, len(body), 3)]
        elif kind == b'tRNS':
            alphas = list(body)
        elif kind == b'IDAT':
            idat.append(body)
        elif kind == b'IEND':
            break
    if header is None:
        raise ValueError(f'{path}: no IHDR chunk')

    width, height, depth, colour, _, _, interlace = header
    if (width, height) != (WIDTH, HEIGHT):
        raise ValueError(f'{path}: is {width}x{height}, it has to be {WIDTH}x{HEIGHT}')
    if colour not in CHANNELS or interlace or (depth not in (1, 2, 4, 8) if colour in (0, 3) else depth != 8):
        raise ValueError(f'{path}: needs 8-bit RGB, RGBA, grey or grey with alpha, '
                         'or 1, 2, 4 or 8-bit grey or palette, not interlaced')
    if colour == 3 and not palette:
        raise ValueError(f'{path}: palette PNG without a PLTE chunk')

    channels = CHANNELS[colour]
    max_value = (1 << depth) - 1
    stride = (width * channels * depth + 7) // 8
    lines = unfilter(zlib.decompress(b''.join(idat)), height, stride, max(1, channels * depth // 8))

    pixels = []
    for line in lines:
        if depth == 8:
            values = line
        else:
            per_byte = 8 // depth
            values = [(byte >> (8 - depth * (k + 1))) & max_value for byte in line for k in range(per_byte)]
        row = []
        for x in range(width):
            px = values[x * channels:(x + 1) * channels]
            if colour == 3:
                red, green, blue = palette[px[0]]
                alpha = alphas[px[0]] if px[0] < len(alphas) else 255
            elif colour in (0, 4):
                red = green = blue = px[0] * 255 // max_value
                alpha = px[1] * 255 // max_value if colour == 4 else 255
            else:
                red, green, blue = px[0], px[1], px[2]
                alpha = px[3] if colour == 6 else 255
            row.append(alpha >= 128 and (red + green + blue) // 3 >= 128)
        pixels.append(row)
    return pixels


def icon_path(theme, layer):
    return ICONS_DIR / theme.lower() / f'{layer.lower()}.png'


def load_icons():
    """The pixels of every icon, by theme, in the order of LAYERS"""
    if WIDTH % 8:
        sys.exit(f'WIDTH is {WIDTH}, it has to be a multiple of 8')
    icons = {}
    for theme in THEMES:
        icons[theme] = []
        for layer in LAYERS:
            path = icon_path(theme, layer)
            if not path.exists():
                sys.exit(f'missing {path}')
            icons[theme].append(read_png(path))
    return icons


def row_bytes(row):
    return [sum(row[i + b] << (7 - b) for b in range(8)) for i in range(0, WIDTH, 8)]


def write_header(icons):
    lines = [
        '// Generated by make_icons.py from the pictures in icons/, do not edit.',
        '',
        '#pragma once',
        '',
        '#include <stdint.h>',
        '#include "progmem.h"',
        '#include "layers.h"',
        '',
        f'#define LAYER_ICON_WIDTH {WIDTH}',
        f'#define LAYER_ICON_HEIGHT {HEIGHT}',
        '',
        '// The themes LAYER_ICONS can pick from in config.h',
    ]
    lines += [f'#define LAYER_ICONS_{theme} {i}' for i, theme in enumerate(THEMES, 1)]
    lines += [
        '',
        '#ifndef LAYER_ICONS',
        f'#    define LAYER_ICONS LAYER_ICONS_{THEMES[0]}',
        '#endif',
        '',
        '// An icon is LAYER_ICON_HEIGHT rows from the top, each row LAYER_ICON_WIDTH / 8',
        '// bytes from the left, the most significant bit of a byte its leftmost pixel.',
        '// clang-format off',
    ]
    for i, theme in enumerate(THEMES):
        lines += [
            f'#{"el" if i else ""}if LAYER_ICONS == LAYER_ICONS_{theme}',
            'static const uint8_t PROGMEM layer_icons[LAYER_COUNT][LAYER_ICON_WIDTH * LAYER_ICON_HEIGHT / 8] = {',
        ]
        for layer, pixels in zip(LAYERS, icons[theme]):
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
    path.write_bytes(png)


def write_preview(path, icons, scale=4, gap=4):
    """Every icon, a theme per row, scaled up with a gap between them"""
    cell_w, cell_h = WIDTH + gap, HEIGHT + gap
    rows = [[False] * (gap + cell_w * len(LAYERS)) for _ in range(gap + cell_h * len(THEMES))]
    for t, theme in enumerate(THEMES):
        for i, pixels in enumerate(icons[theme]):
            for y, row in enumerate(pixels):
                for x, p in enumerate(row):
                    rows[gap + t * cell_h + y][gap + i * cell_w + x] = p
    write_png(path, [[p for p in row for _ in range(scale)] for row in rows for _ in range(scale)])


def main():
    args = sys.argv[1:]
    if not args:
        write_header(load_icons())
        print(f'wrote {OUTPUT.name}')
    elif len(args) == 2 and args[0] == '--preview':
        write_preview(Path(args[1]), load_icons())
        print(f'wrote {args[1]}')
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
