# Elora rev1 — `fourth` keymap

Swedish layout for an Elora rev1 with OLED displays, used on both Windows and
macOS. The layout is the same as the Halcyon Elora `fourth` keymap.

## Layout

[`keymap.md`](keymap.md) and [`keymap.pdf`](keymap.pdf) show every layer. After
changing the keymap, run [`./draw_keymaps.py`](../../../../../draw_keymaps.py) in the
root of this repository to draw them again. It does so for every keymap in
`qmk.json`.

## Building

```sh
qmk compile -kb splitkb/elora/rev1 -km fourth
```

Flash by double-tapping the reset button (or pressing `QK_BOOT` on the
SETTING layer) and copying the `.uf2` file onto the `RPI-RP2` drive.

## Displays

The half plugged into USB shows a sunflower in a geometric style, drawn as it
animates rather than from premade frames (`plant.c`): a sunburst head,
half-moon leaves and symmetric roots. Over 800 key presses it grows from a
seed: roots, stem and leaves, then a bud that opens into the sunburst. Then
the spikes drop off, the plant sinks back into the ground and a new seed
starts over. It sways in the wind and every key press gives it a nudge, while
the sun's rays slowly turn.

Sending a change turns the display on and pushes its timeout back, so a plant
that never stops moving would keep the display on for good. Once the keyboard
has been idle for `OLED_TIMEOUT`, the plant stops and turns the display off
itself.

The other half shows an icon for the current layer at the top and the host
selected with `XP_MODE` (`Win` or `Mac`) in the bottom right corner. On the
SETTING layer it also shows the RGB mode (`MM`), brightness (`MV`) and speed
(`MS`) under the icon.

The icons come in three themes, picked with `LAYER_ICONS` in `config.h`:

| Theme                   | BASE     | SYM           | NAV        | GAME    | SETTING   |
| ----------------------- | -------- | ------------- | ---------- | ------- | --------- |
| `LAYER_ICONS_INTERFACE` | keyboard | `{*}`         | arrow keys | gamepad | sliders   |
| `LAYER_ICONS_WEATHER`   | sun      | moon, stars   | wind       | storm   | snowflake |
| `LAYER_ICONS_SPACE`     | planet   | constellation | rocket     | UFO     | satellite |

Each icon is a 48×48 picture in `icons/<theme>/<layer>.png`, such as
`icons/interface/base.png`. To change one, open it in any pixel editor (white
pixels are lit, transparent or black ones are off), save it as a PNG of the
same size, then run `python3 make_icons.py` in this directory to regenerate
`layer_icons.h`. Run it with `--preview icons.png` to see all the icons in one
picture. Every layer of every theme needs its picture.

Pressing `QK_BOOT` replaces the plant with `Boot`, which stays on the display
while the keyboard is in the bootloader.

## Windows and macOS

A few Swedish symbols need different key combinations on Windows and macOS.
`XP_MODE` on the SETTING layer toggles between them, starting on macOS, and
the layer screen shows the current choice (`Win` or `Mac`). The
[`fourth/cross_platform` module](../../../../../modules/fourth/cross_platform/README.md) has the
details.

## macOS: set the keyboard type to ISO

The keymap assumes macOS treats the keyboard as ISO, otherwise `<` and `>`
come out as `§` and `°`. The
[`fourth/cross_platform` module](../../../../../modules/fourth/cross_platform/README.md#macos-set-the-keyboard-type-to-iso)
explains why and how.

For the Elora rev1 (vendor `0x8D1D`, product `0x9D9D`) the key is `40349-36125-0`.
Both halves use the same IDs, so one entry covers whichever half is plugged
in:

```sh
defaults read /Library/Preferences/com.apple.keyboardtype   # look for "40349-36125-0" = 41;
sudo defaults write /Library/Preferences/com.apple.keyboardtype keyboardtype -dict-add "40349-36125-0" -int 41
```

Unplug and replug the keyboard afterwards so macOS picks up the change.

## Shared code

This keymap and the other `fourth` keymap share code through the community
modules in `modules/fourth`, enabled in `keymap.json`:

- [`fourth/cross_platform`](../../../../../modules/fourth/cross_platform/README.md): the `XP_`
  keycodes, the Windows/macOS toggle and `ACTION_TAP_DANCE_XP_DOUBLE`
- [`fourth/layout`](../../../../../modules/fourth/layout/README.md): the layer list and names, the
  tap dances, and the tapping and RGB timeout settings
