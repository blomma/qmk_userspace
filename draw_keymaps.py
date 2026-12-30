#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["fpdf2>=2.8", "hjson>=3.1"]
# ///
"""Draws the layers of every keymap in qmk.json, as keymap.md and keymap.pdf
in the keymap's own folder.

Usage: ./draw_keymaps.py    (or: uv run draw_keymaps.py)

Nothing about a keymap is configured here. The keys come from its keymap.c, or
keymap.json if that holds the layers, their positions from the keyboard's
info.json, and their labels from:

- QMK's keycode tables, including the ones for the host language, which is the
  keymap_<language>.h the keymap includes
- "label" on the keycodes in a community module's qmk_module.json
- the tap dance table, in the keymap's folder or one of its modules
- SHORT_LABELS below, for keys whose QMK label is too long for a keycap

A keycode without a label is drawn with its own name. Encoder maps, combos and
key overrides are not drawn.
"""

import json
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from math import cos, inf, radians, sin
from pathlib import Path

import hjson
from fpdf import FPDF

USERSPACE = Path(__file__).resolve().parent
OUTPUT_NAME = 'keymap'

# By the full name of the keycode, not its alias
SHORT_LABELS = {
    'KC_ENTER': 'ent',
    'KC_BACKSPACE': 'bspc',
    'KC_SPACE': 'spc',
    'KC_CAPS_LOCK': 'caps',
    'KC_PRINT_SCREEN': 'pscr',
    'KC_SCROLL_LOCK': 'scrl',
    'KC_NUM_LOCK': 'num',
    'KC_INSERT': 'ins',
    'KC_DELETE': 'del',
    'KC_PAGE_UP': 'pgup',
    'KC_PAGE_DOWN': 'pgdn',
    'KC_RIGHT': 'rght',
    'KC_LEFT_CTRL': 'lctl',
    'KC_LEFT_SHIFT': 'lsft',
    'KC_LEFT_ALT': 'lalt',
    'KC_LEFT_GUI': 'lgui',
    'KC_RIGHT_CTRL': 'rctl',
    'KC_RIGHT_SHIFT': 'rsft',
    'KC_RIGHT_ALT': 'ralt',
    'KC_RIGHT_GUI': 'rgui',
    'KC_AUDIO_VOL_UP': 'vol+',
    'KC_AUDIO_VOL_DOWN': 'vol-',
    'KC_MEDIA_PREV_TRACK': 'prev',
    'KC_MEDIA_PLAY_PAUSE': 'play',
    'KC_BRIGHTNESS_UP': 'bri+',
    'KC_BRIGHTNESS_DOWN': 'bri-',
    'QK_BOOTLOADER': 'boot',
    'QK_RGB_MATRIX_TOGGLE': 'rgb togg',
    'QK_RGB_MATRIX_MODE_NEXT': 'rgb mod+',
    'QK_RGB_MATRIX_MODE_PREVIOUS': 'rgb mod-',
    'QK_RGB_MATRIX_HUE_UP': 'rgb hue+',
    'QK_RGB_MATRIX_HUE_DOWN': 'rgb hue-',
    'QK_RGB_MATRIX_SATURATION_UP': 'rgb sat+',
    'QK_RGB_MATRIX_SATURATION_DOWN': 'rgb sat-',
    'QK_RGB_MATRIX_VALUE_UP': 'rgb val+',
    'QK_RGB_MATRIX_VALUE_DOWN': 'rgb val-',
    'QK_RGB_MATRIX_SPEED_UP': 'rgb spd+',
    'QK_RGB_MATRIX_SPEED_DOWN': 'rgb spd-',
}

TRANSPARENT = {'KC_TRANSPARENT', 'KC_TRNS', '_______'}
NOTHING = {'KC_NO', 'XXXXXXX'}
NOTHING_LABEL = '×'

# Keycodes that take a layer, and what goes in front of the layer's name
LAYER_KEYS = {'MO': '', 'TG': 'tg ', 'TO': 'to ', 'TT': 'tt ', 'OSL': 'osl ', 'DF': 'df ', 'PDF': 'pdf '}


def modifier_functions():
    """The modifiers held by each of QMK's modifier functions, such as LCTL"""
    names = {'C': 'ctl', 'S': 'sft', 'A': 'alt', 'G': 'gui'}
    functions = {'C': 'LC', 'S': 'LS', 'A': 'LA', 'G': 'LG', 'ALGR': 'RA', 'MEH': 'LCSA', 'HYPR': 'LCSAG'}
    for side in 'LR':
        for name, letter in {'CTL': 'C', 'SFT': 'S', 'ALT': 'A', 'OPT': 'A', 'GUI': 'G', 'CMD': 'G', 'WIN': 'G'}.items():
            functions[side + name] = side + letter
        for letters in ('CS', 'CA', 'CG', 'SA', 'SG', 'AG', 'CSG', 'CAG', 'SAG'):
            functions[side + letters] = side + letters
    return {name: [mods[0].lower() + names[letter] for letter in mods[1:]] for name, mods in functions.items()}


MODIFIERS = modifier_functions()
# The mod taps, which also have names without a side: CTL_T is LCTL_T
MOD_TAPS = {f'{name}_T': modifiers for name, modifiers in MODIFIERS.items() if len(name) > 1}
MOD_TAPS |= {f'{name}_T': MODIFIERS[f'L{name}'] for name in ('CTL', 'SFT', 'ALT', 'OPT', 'GUI', 'CMD', 'WIN')}


def join_modifiers(modifiers):
    """Modifiers as text, in the order of QMK's own names, such as LCSG"""
    order = [side + name for side in 'lr' for name in ('ctl', 'sft', 'alt', 'gui')]
    ordered = sorted(modifiers, key=lambda name: order.index(name) if name in order else len(order))
    for name in ('HYPR', 'MEH'):
        if ordered == MODIFIERS[name]:
            return name.lower()
    return '+'.join(ordered)


class KeymapError(Exception):
    """A keymap that can't be drawn"""


@dataclass(frozen=True)
class Key:
    """What one key does on one layer"""

    tap: str = ''
    hold: str = ''
    double: str = ''  # Double tap
    layer: str = ''  # The layer the key switches to
    transparent: bool = False

    @property
    def blank(self):
        return self.transparent or (self.tap == NOTHING_LABEL and not self.hold)

    def __str__(self):
        text = f'{self.tap}/{self.hold}' if self.hold else self.tap
        return f'{text} {self.double}' if self.double else text


@dataclass(frozen=True)
class Place:
    """Where a key is on the keyboard, in key units"""

    x: float
    y: float
    w: float = 1
    h: float = 1
    r: float = 0  # Clockwise degrees around rx, ry, or the middle of the key without them
    rx: float | None = None
    ry: float | None = None

    @property
    def pivot(self):
        return (
            self.x + self.w / 2 if self.rx is None else self.rx,
            self.y + self.h / 2 if self.ry is None else self.ry,
        )

    @property
    def corners(self):
        c, s = cos(radians(self.r)), sin(radians(self.r))
        pivot_x, pivot_y = self.pivot
        for x in (self.x, self.x + self.w):
            for y in (self.y, self.y + self.h):
                dx, dy = x - pivot_x, y - pivot_y
                yield pivot_x + dx * c - dy * s, pivot_y + dx * s + dy * c

    @property
    def centre(self):
        corners = list(self.corners)
        return sum(x for x, _ in corners) / 4, sum(y for _, y in corners) / 4


@dataclass
class Drawing:
    """Everything needed to draw a keymap"""

    folder: Path
    title: str
    keyboards: list
    places: list
    layers: dict  # The keys of each layer, by its name


# Reading


def qmk(*arguments):
    result = subprocess.run(['qmk', *arguments], cwd=USERSPACE, capture_output=True, text=True)
    if result.returncode:
        raise KeymapError(f'qmk {" ".join(arguments)} failed:\n{result.stdout}{result.stderr}'.rstrip())
    return result.stdout


def split_call(code):
    """'LT(NAV, KC_A)' as ('LT', ['NAV', 'KC_A']), a plain name without arguments"""
    match = re.fullmatch(r'\s*(\w+)\s*(?:\((.*)\))?\s*', code, re.DOTALL)
    if not match:
        return code.strip(), []
    name, inside = match.groups()
    if inside is None:
        return name, []

    arguments = ['']
    depth = 0
    for char in inside:
        depth += (char == '(') - (char == ')')
        if char == ',' and depth == 0:
            arguments.append('')
        else:
            arguments[-1] += char
    return name, [argument.strip() for argument in arguments]


def balanced(text, start):
    """The text from the bracket at start up to and including the one that closes it"""
    depth = 0
    for end in range(start, len(text)):
        depth += (text[end] in '({[') - (text[end] in ')}]')
        if depth == 0:
            return text[start : end + 1]
    raise KeymapError('Unbalanced brackets')


def read_c(path):
    """A C file without its comments"""
    pattern = r'("(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\')|//[^\n]*|/\*.*?\*/'
    return re.sub(pattern, lambda match: match[1] or ' ', path.read_text(encoding='utf-8'), flags=re.DOTALL)


class Keycodes:
    """The labels of QMK's keycodes, for one host language"""

    def __init__(self, firmware, language):
        self.names = {}  # Full name of a keycode, by each of its names
        self.labels = {}
        self.chords = {}  # What the name of a symbol stands for, S(KC_1) for KC_EXLM
        self.symbols = {}  # What a (modifiers, key) types in the host language

        tables = firmware / 'data/constants/keycodes'
        self._add_keycodes(self._load(tables, 'keycodes')['keycodes'])
        # The US names always exist, but type whatever the host language has
        # in their place
        for name in dict.fromkeys(['us', language]):
            self.symbols = {}
            self._add_language(self._load(tables / 'extras', f'keycodes_{name}')['aliases'])

    @staticmethod
    def _load(folder, prefix):
        """A keycode table, with each newer version applied on top of the older ones"""
        versions = {}
        for path in folder.glob(f'{prefix}_*.hjson'):
            match = re.fullmatch(rf'{re.escape(prefix)}_(\d+)\.(\d+)\.(\d+)(?:_[a-z_]+)?', path.stem)
            if match:
                versions.setdefault(tuple(map(int, match.groups())), []).append(path)
        if not versions:
            raise KeymapError(f'No {prefix} table in {folder}')

        table = {'keycodes': {}, 'aliases': {}}
        for _, paths in sorted(versions.items()):
            for path in sorted(paths):
                content = hjson.loads(path.read_text(encoding='utf-8'))
                for section, entries in table.items():
                    for code, entry in content.get(section, {}).items():
                        if entry == '!delete!':
                            entries.pop(code, None)
                        elif isinstance(entry, dict):
                            entries[code] = {**entries.get(code, {}), **entry}
        return table

    def _add_keycodes(self, entries):
        for entry in entries.values():
            self.add(entry)

    def add(self, entry):
        key = entry['key']
        for name in [key, *entry.get('aliases', [])]:
            self.names[name] = key
        if 'label' in entry:
            self.labels[key] = entry['label']

    def _add_language(self, entries):
        # Names are defined in terms of each other, SE_LPRN is S(SE_8) and
        # SE_8 is KC_8, so all of them have to be known before resolving any
        definitions = {}
        for code, entry in entries.items():
            for name in [entry['key'], *entry.get('aliases', [])]:
                if name not in self.names:
                    definitions[name] = code
        self.chords |= definitions
        for code, entry in entries.items():
            self.symbols[self.chord(code)] = entry['label'].removesuffix(' (dead)')

    def chord(self, code):
        """The modifiers and the key a keycode presses"""
        name, arguments = split_call(code)
        if name in MODIFIERS and len(arguments) == 1:
            modifiers, key = self.chord(arguments[0])
            return modifiers | frozenset(MODIFIERS[name]), key
        if name in self.chords:
            return self.chord(self.chords[name])
        if arguments:
            # Not a function known here, so it is shown as it is
            return frozenset(), code.strip()
        return frozenset(), self.names.get(name, name)

    def label(self, code):
        modifiers, key = self.chord(code)
        if key in NOTHING:
            return NOTHING_LABEL
        if (modifiers, key) in self.symbols:
            return self.symbols[modifiers, key].lower()
        text = SHORT_LABELS.get(key) or self.symbols.get((frozenset(), key)) or self.labels.get(key, key)
        return f'{join_modifiers(modifiers)}+{text.lower()}' if modifiers else text.lower()


class Keymap:
    """The sources of a keymap: its keys, and what is needed to explain them"""

    def __init__(self, keyboard, name, folder, info, firmware):
        self.keyboard = keyboard
        self.folder = folder
        config = json.loads((folder / 'keymap.json').read_text(encoding='utf-8')) if (folder / 'keymap.json').exists() else {}

        modules = [self._module_folder(module, firmware) for module in config.get('modules', [])]
        sources = [read_c(path) for source in (folder, *modules) for path in sorted(source.glob('*.[ch]'))]
        text = '\n'.join(sources)

        language = re.search(r'#\s*include\s+"keymap_(\w+)\.h"', text)
        self.keycodes = Keycodes(firmware, config.get('host_language') or (language[1] if language else 'us'))
        for entry in info.get('keycodes', []):
            self.keycodes.add(entry)
        for module in modules:
            for entry in json.loads((module / 'qmk_module.json').read_text(encoding='utf-8')).get('keycodes', []):
                self.keycodes.add(entry)

        self.defines = dict(re.findall(r'^[ \t]*#[ \t]*define[ \t]+(\w+)[ \t]+(\S.*?)[ \t]*$', text, re.MULTILINE))
        self.tap_dances = {}
        for match in re.finditer(r'\[\s*(\w+)\s*\]\s*=\s*(ACTION_TAP_DANCE_\w+)\s*(?=\()', text):
            self.tap_dances[match[1]] = split_call(match[2] + balanced(text, match.end()))

        if 'layers' in config:
            self.layout = config['layout']
            self.codes = config['layers']
            self.names = [str(index) for index in range(len(self.codes))]
        else:
            parsed = json.loads(qmk('c2json', '--no-cpp', '-kb', keyboard, '-km', name, str(folder / 'keymap.c')))
            self.layout = parsed['layout']
            self.codes = parsed['layers']
            self.names = self._layer_names(read_c(folder / 'keymap.c'))
            if len(self.names) != len(self.codes):
                raise KeymapError(f'Found {len(self.names)} layer names for {len(self.codes)} layers in keymap.c')

    @staticmethod
    def _module_folder(module, firmware):
        for root in (USERSPACE, firmware):
            if (root / 'modules' / module / 'qmk_module.json').exists():
                return root / 'modules' / module
        raise KeymapError(f'Community module {module} not found')

    @staticmethod
    def _layer_names(text):
        """The layer names in keymap.c, which qmk c2json leaves out, in the order it lists the layers"""
        start = re.search(r'\bkeymaps\s*\[[^=]*=\s*(?=\{)', text)
        if not start:
            raise KeymapError('No keymaps array in keymap.c')
        layers = re.finditer(r'(?:\[\s*(\w+)\s*\]\s*=\s*)?\bLAYOUT\w*\s*\(', balanced(text, start.end()))
        return [match[1] or str(index) for index, match in enumerate(layers)]

    def layers(self):
        return {self.layer_name(name): [self.key(code) for code in codes] for name, codes in zip(self.names, self.codes)}

    @staticmethod
    def layer_name(name):
        return f'L{name}' if name.isdigit() else name.strip('_')

    def key(self, code):
        name, arguments = split_call(code)
        if name in TRANSPARENT:
            return Key(transparent=True)
        if name in NOTHING:
            return Key(NOTHING_LABEL)

        if name in LAYER_KEYS and len(arguments) == 1:
            layer = self.layer_name(arguments[0])
            return Key(LAYER_KEYS[name] + layer.lower(), layer=layer)
        if name == 'LT':
            layer = self.layer_name(arguments[0])
            return Key(self.label(arguments[1]), hold=layer.lower(), layer=layer)
        if name == 'LM':
            layer = self.layer_name(arguments[0])
            return Key(f'{layer.lower()}+{self._mod_mask(arguments[1])}', layer=layer)

        if name == 'MT':
            return Key(self.label(arguments[1]), hold=self._mod_mask(arguments[0]))
        if name in MOD_TAPS and len(arguments) == 1:
            return Key(self.label(arguments[0]), hold=join_modifiers(MOD_TAPS[name]))
        if name == 'SH_T':
            return Key(self.label(arguments[0]), hold='swap')
        if name == 'OSM':
            return Key(f'osm {self._mod_mask(arguments[0])}')

        if name == 'TD':
            return self._tap_dance(arguments[0])
        if self._is_alias(name) and not arguments:
            return self.key(self.defines[name])
        return Key(self.label(code))

    def label(self, code):
        """The label of a keycode that is part of another one, or that has no hold or layer"""
        name, arguments = split_call(code)
        if self._is_alias(name) and not arguments:
            return self.label(self.defines[name])
        return self.keycodes.label(code)

    def _is_alias(self, name):
        return name in self.defines and name not in self.keycodes.names and name not in self.keycodes.chords

    @staticmethod
    def _mod_mask(mask):
        """'MOD_LCTL | MOD_LSFT' as 'lctl+lsft'"""
        names = [name.strip().removeprefix('MOD_') for name in mask.split('|')]
        return join_modifiers([modifier for name in names for modifier in MODIFIERS.get(name, [name.lower()])])

    def _tap_dance(self, name):
        action, arguments = self.tap_dances.get(name, ('', []))
        if action.endswith('_DOUBLE') and len(arguments) == 2:
            return Key(self.label(arguments[0]), double=self.label(arguments[1]))
        if action.endswith(('_LAYER_MOVE', '_LAYER_TOGGLE')) and len(arguments) == 2:
            layer = self.layer_name(arguments[1])
            return Key(self.label(arguments[0]), double=layer.lower(), layer=layer)
        # A tap dance with its own functions, which only its name describes
        return Key(name.removeprefix('TD_').lower())


def find_keymap(keyboard, name):
    """The folder of a keymap in this userspace. Like QMK, the most specific one wins."""
    root = USERSPACE / 'keyboards'
    folder = root / keyboard
    while folder != root:
        keymap = folder / 'keymaps' / name
        if (keymap / 'keymap.c').exists() or (keymap / 'keymap.json').exists():
            return keymap
        folder = folder.parent
    raise KeymapError('No such keymap in the keyboards folder of this userspace')


def read_drawing(keyboard, name, folder, firmware):
    info = json.loads(qmk('info', '-kb', keyboard, '-f', 'json'))
    keymap = Keymap(keyboard, name, folder, info, firmware)

    layout = info.get('layout_aliases', {}).get(keymap.layout, keymap.layout)
    if layout not in info['layouts']:
        raise KeymapError(f'{keyboard} has no layout {layout}')
    fields = Place.__dataclass_fields__
    places = [Place(**{field: value for field, value in key.items() if field in fields}) for key in info['layouts'][layout]['layout']]

    layers = keymap.layers()
    if len(layers) != len(keymap.codes):
        raise KeymapError('Two layers have the same name')
    for layer, keys in layers.items():
        if len(keys) != len(places):
            raise KeymapError(f'Layer {layer} has {len(keys)} keys, but {layout} has {len(places)}')
    return Drawing(folder, f'{info["keyboard_name"]} — {name}', [keyboard], places, layers)


# Markdown

UP, DOWN, LEFT, RIGHT = 1, 2, 4, 8
BOX = {
    UP | DOWN: '│',
    LEFT | RIGHT: '─',
    DOWN | RIGHT: '┌',
    DOWN | LEFT: '┐',
    UP | RIGHT: '└',
    UP | LEFT: '┘',
    UP | DOWN | RIGHT: '├',
    UP | DOWN | LEFT: '┤',
    LEFT | RIGHT | DOWN: '┬',
    LEFT | RIGHT | UP: '┴',
    UP | DOWN | LEFT | RIGHT: '┼',
}
GAP = 3  # Characters between the halves


def text_grid(places):
    """The row and column of each key when the keyboard is drawn as a table, and
    the horizontal centre of each column.

    A new row starts wherever a layout goes back to the left. The longest row
    sets the columns and the keys of the other rows go in the nearest ones, or
    the ones towards the middle of the keyboard if two are as near, which keeps
    thumb keys together.
    """
    rows = [[]]
    for index, place in enumerate(places):
        x = place.centre[0]
        if rows[-1] and x <= rows[-1][-1][1]:
            rows.append([])
        rows[-1].append((index, x))

    columns = [x for _, x in max(rows, key=len)]
    middle = (min(columns) + max(columns)) / 2

    cells = [None] * len(places)
    for row, keys in enumerate(rows):
        # best[n] is the cheapest way to put the keys so far in the first n
        # columns, as (distance, distance to the middle, columns used)
        best = [(0, 0, ())] * (len(columns) + 1)
        for _, x in keys:
            previous, best = best, [(inf, inf, ())]
            for column, at in enumerate(columns):
                distance, to_middle, used = previous[column]
                placed = (round(distance + abs(x - at), 6), round(to_middle + abs(at - middle), 6), (*used, column))
                best.append(min(best[-1], placed))
        for (index, _), column in zip(keys, best[-1][2]):
            cells[index] = (row, column)
    return cells, columns


def draw_text(places, keys):
    """A layer drawn with box characters"""
    cells, columns = text_grid(places)
    widths = [3] * len(columns)
    for (_, column), key in zip(cells, keys):
        widths[column] = max(widths[column], len(str(key)))

    # The left border of each column, which is also the right border of the
    # column before it, unless there is a gap between the two
    left = [0]
    for column in range(1, len(columns)):
        gap = GAP + 1 if columns[column] - columns[column - 1] > 1.25 else 0
        left.append(left[-1] + widths[column - 1] + 3 + gap)

    lines = {}
    labels = {}
    for (row, column), key in zip(cells, keys):
        x1, x2 = left[column], left[column] + widths[column] + 3
        y1, y2 = row * 2, row * 2 + 2
        for y in (y1, y2):
            for x in range(x1, x2 + 1):
                lines[x, y] = lines.get((x, y), 0) | (LEFT if x > x1 else 0) | (RIGHT if x < x2 else 0)
        for x in (x1, x2):
            for y in range(y1, y2 + 1):
                lines[x, y] = lines.get((x, y), 0) | (UP if y > y1 else 0) | (DOWN if y < y2 else 0)
        text = str(key)
        start = x1 + 2 + (widths[column] - len(text)) // 2
        labels |= {(start + offset, y1 + 1): char for offset, char in enumerate(text)}

    canvas = {position: BOX[line] for position, line in lines.items()} | labels
    width = max(x for x, _ in canvas) + 1
    height = max(y for _, y in canvas) + 1
    return '\n'.join(''.join(canvas.get((x, y), ' ') for x in range(width)).rstrip() for y in range(height))


def legend(drawing):
    """How to read the keys that are more than a single label, as (Markdown, PDF) sentences"""
    keys = [key for layer in drawing.layers.values() for key in layer]
    entries = []
    if any(key.hold for key in keys):
        entries.append(('`a/b` is `a` when tapped and `b` when held.', 'below: when held'))
    if any(key.double for key in keys):
        entries.append(('`a b` on a tap dance key is `a` when tapped and `b` when tapped twice.', 'top right: when tapped twice'))
    if any(key.transparent for key in keys):
        entries.append(('A blank key does the same as on the layer below, if there is one.', 'blank: same as the layer below'))
    if any(key.tap == NOTHING_LABEL for key in keys):
        entries.append((f'`{NOTHING_LABEL}` does nothing.', f'{NOTHING_LABEL}: does nothing'))
    return entries


def write_markdown(drawing, path):
    parts = [
        f'<!-- Generated by {Path(__file__).name} from the keymap, do not edit -->',
        f'# {drawing.title}',
        f'For {", ".join(f"`{keyboard}`" for keyboard in drawing.keyboards)}. Also as [PDF]({OUTPUT_NAME}.pdf).',
    ]
    if entries := legend(drawing):
        parts.append('\n'.join(f'- {markdown}' for markdown, _ in entries))
    for name, keys in drawing.layers.items():
        parts += [f'## {name}', f'```text\n{draw_text(drawing.places, keys)}\n```']
    path.write_text('\n\n'.join(parts) + '\n', encoding='utf-8')


# PDF, in millimetres

PAGE_WIDTH, PAGE_HEIGHT = 297, 210
MARGIN = 10
HEADER = 11  # Height of the title
LAYER_HEADER = 7  # Height of a layer's name
LAYER_GAP = 7
# Fonts for characters the PDF's built-in font lacks, the first one found is used
FALLBACK_FONTS = [
    '/System/Library/Fonts/Supplemental/Arial Unicode.ttf',
    '/Library/Fonts/Arial Unicode.ttf',
    '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
    '/usr/share/fonts/TTF/DejaVuSans.ttf',
    '/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf',
]
MIN_UNIT = 7  # Smallest size of a key before the layers go on to another page
MAX_UNIT = 19  # The size of a real key
POINT = 25.4 / 72
CORE_ENCODING = 'windows-1252'  # The characters of the built-in font

INK = (38, 42, 51)
MUTED = (110, 116, 128)
KEY_FILL = (255, 255, 255)
KEY_LINE = (150, 156, 168)
BLANK_FILL = (246, 247, 249)
BLANK_LINE = (222, 225, 230)
# A colour for each layer, shared by its name and the keys that lead to it
LAYER_COLOURS = [(75, 85, 99), (29, 98, 184), (176, 72, 16), (22, 120, 74), (134, 58, 168), (180, 35, 84), (14, 116, 134), (133, 100, 4)]


def page_grid(count, width, height):
    """The columns, the rows and the size of a key that fit the layers on as few pages as possible"""
    for per_page in range(count, 0, -1):
        grids = []
        for columns in range(1, per_page + 1):
            rows = -(-per_page // columns)
            across = (PAGE_WIDTH - 2 * MARGIN - (columns - 1) * LAYER_GAP) / columns
            down = (PAGE_HEIGHT - 2 * MARGIN - HEADER - (rows - 1) * LAYER_GAP) / rows - LAYER_HEADER
            grids.append((min(across / width, down / height, MAX_UNIT), columns, rows))
        unit, columns, rows = max(grids)
        if unit >= MIN_UNIT or per_page == 1:
            return columns, rows, unit


class Pdf(FPDF):
    def __init__(self):
        super().__init__(orientation='landscape', format='A4')
        self.set_auto_page_break(False)
        self.set_margin(0)
        self.core_fonts_encoding = CORE_ENCODING

    def use_font(self, text, size, bold):
        """Selects the built-in font, or an embedded one if it lacks a character of the text"""
        try:
            text.encode(CORE_ENCODING)
            self.set_font('helvetica', 'B' if bold else '', size)
        except UnicodeEncodeError:
            if 'fallback' not in self.fonts:
                path = next((path for path in FALLBACK_FONTS if Path(path).exists()), None)
                if not path:
                    raise KeymapError(f'No font for "{text}" in the PDF, add one to FALLBACK_FONTS') from None
                self.add_font('fallback', fname=path)
            self.set_font('fallback', size=size)

    def write_at(self, x, y, text, size, colour, bold=False, align='centre', max_width=None):
        """Writes a line of text with the middle of its height at y, shrunk to fit max_width"""
        self.use_font(text, size, bold)
        width = self.get_string_width(text)
        if max_width and width > max_width:
            size *= max_width / width
            self.use_font(text, size, bold)
            width = max_width
        self.set_text_color(*colour)
        # 0.35 of the size is half the height of a capital
        self.text(x - {'left': 0, 'centre': width / 2, 'right': width}[align], y + 0.35 * size * POINT, text)

    def draw_key(self, place, key, x, y, unit, colours):
        """Draws a key on a keyboard whose top left corner is at x, y"""
        colour = colours.get(key.layer, INK)
        inset = 0.04 * unit
        left, top = x + place.x * unit + inset, y + place.y * unit + inset
        width, height = place.w * unit - 2 * inset, place.h * unit - 2 * inset
        middle = left + width / 2
        inside = width - 0.12 * unit
        points = unit / POINT  # The size of a key in points, the unit of font sizes

        pivot_x, pivot_y = place.pivot
        with self.rotation(-place.r, x + pivot_x * unit, y + pivot_y * unit):
            self.set_line_width(0.4 if key.layer else 0.2)
            self.set_draw_color(*(BLANK_LINE if key.blank else colour if key.layer else KEY_LINE))
            self.set_fill_color(*(BLANK_FILL if key.blank else KEY_FILL))
            self.rect(left, top, width, height, style='DF', round_corners=True, corner_radius=0.12 * unit)

            words = key.tap.split(' ') if len(key.tap) > 1 else [key.tap]
            # At most two lines of text over a hold label, or three without one
            size = points * (0.36 if len(key.tap) == 1 else min(0.26, (0.52 if key.hold else 0.78) / len(words)))
            centre = top + height * (0.4 if key.hold else 0.56 if key.double else 0.5)
            tap_colour = MUTED if key.blank else colour if key.layer and not (key.hold or key.double) else INK
            for index, word in enumerate(words):
                offset = (index - (len(words) - 1) / 2) * size * 1.1 * POINT
                self.write_at(middle, centre + offset, word, size, tap_colour, max_width=inside)
            if key.hold:
                self.write_at(middle, top + height * 0.79, key.hold, points * 0.22, colour if key.layer else MUTED, bold=bool(key.layer), max_width=inside)
            if key.double:
                size = points * (0.27 if len(key.double) == 1 else 0.2)
                self.write_at(left + width - 0.1 * unit, top + height * 0.24, key.double, size, colour if key.layer else MUTED, align='right', max_width=inside)


def write_pdf(drawing, path):
    corners = [corner for place in drawing.places for corner in place.corners]
    x_min, y_min = (min(corner[axis] for corner in corners) for axis in (0, 1))
    width, height = (max(corner[axis] for corner in corners) - low for axis, low in ((0, x_min), (1, y_min)))

    colours = {name: LAYER_COLOURS[index % len(LAYER_COLOURS)] for index, name in enumerate(drawing.layers)}
    columns, rows, unit = page_grid(len(drawing.layers), width, height)
    across = (PAGE_WIDTH - 2 * MARGIN + LAYER_GAP) / columns
    down = (PAGE_HEIGHT - 2 * MARGIN - HEADER + LAYER_GAP) / rows

    pdf = Pdf()
    # A fixed date, so the file only changes when the keymap does
    pdf.set_creation_date(datetime(2000, 1, 1, tzinfo=timezone.utc))
    pdf.set_title(drawing.title)
    for index, (name, keys) in enumerate(drawing.layers.items()):
        row, column = divmod(index % (columns * rows), columns)
        if row == column == 0:
            pdf.add_page()
            pdf.write_at(MARGIN, MARGIN + 3, drawing.title, 15, INK, bold=True, align='left')
            notes = '   ·   '.join(note for _, note in legend(drawing))
            pdf.write_at(PAGE_WIDTH - MARGIN, MARGIN + 3, notes, 8, MUTED, align='right')

        x = MARGIN + column * across + (across - LAYER_GAP - width * unit) / 2
        y = MARGIN + HEADER + row * down
        pdf.write_at(x, y + 2.5, name, 11, colours[name], bold=True, align='left')
        for place, key in zip(drawing.places, keys):
            pdf.draw_key(place, key, x - x_min * unit, y + LAYER_HEADER - y_min * unit, unit, colours)
    pdf.output(str(path))


def main():
    targets = json.loads((USERSPACE / 'qmk.json').read_text(encoding='utf-8'))['build_targets']
    firmware = Path(qmk('env', 'QMK_FIRMWARE').strip())

    drawings = {}
    failed = False
    for target in targets:
        try:
            if isinstance(target, str):
                raise KeymapError('Only targets with a keyboard and a keymap can be drawn, not a path to a JSON file')
            keyboard, name = target[:2]
            folder = find_keymap(keyboard, name)
            if folder not in drawings:
                drawings[folder] = read_drawing(keyboard, name, folder, firmware)
            elif keyboard not in drawings[folder].keyboards:
                # Revisions of a keyboard that share the keymap, drawn as the first one
                drawings[folder].keyboards.append(keyboard)
        except KeymapError as error:
            print(f'{target if isinstance(target, str) else ":".join(target[:2])}: {error}', file=sys.stderr)
            failed = True

    for drawing in drawings.values():
        for suffix, write in (('.md', write_markdown), ('.pdf', write_pdf)):
            path = drawing.folder / (OUTPUT_NAME + suffix)
            try:
                write(drawing, path)
                print(f'Wrote {path.relative_to(USERSPACE)}')
            except KeymapError as error:
                print(f'{path.relative_to(USERSPACE)}: {error}', file=sys.stderr)
                failed = True
    return failed


if __name__ == '__main__':
    sys.exit(main())
