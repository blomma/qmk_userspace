#include QMK_KEYBOARD_H
#include <stdio.h>
#include <string.h>
#include "cross_platform.h"
#include "layer_icons.h"
#include "canvas.h"
#include "layers.h"
#include "plant.h"

// The 6x8 font the OLED driver writes text with. The driver keeps its copy to
// itself, so the layer screen includes its own to draw text at any pixel.
#include OLED_FONT_H

// The half plugged into USB shows a plant that grows as you type, the other
// half shows the layer screen.

// The layer's icon sits centred at the top, as far from the top as from the
// sides
#define ICON_X ((SCREEN_WIDTH - LAYER_ICON_WIDTH) / 2)
#define ICON_TOP ICON_X

// Text in the 6x8 font: the host sits in the bottom right corner, the RGB
// readout centred under the icon. TEXT_MARGIN is the space to the edges: the
// font leaves its own last column and row blank, which adds one more pixel.
#define TEXT_MARGIN 2
#define RGB_LINES 3
#define RGB_CHARS 6
#define RGB_LINE_PITCH 12
#define RGB_HEIGHT ((RGB_LINES - 1) * RGB_LINE_PITCH + OLED_FONT_HEIGHT)
#define RGB_X ((SCREEN_WIDTH - RGB_CHARS * OLED_FONT_WIDTH) / 2)
#define HOST_TOP (SCREEN_HEIGHT - TEXT_MARGIN - OLED_FONT_HEIGHT)
#define ICON_BOTTOM (ICON_TOP + LAYER_ICON_HEIGHT)
#define RGB_TOP (ICON_BOTTOM + (HOST_TOP - ICON_BOTTOM - RGB_HEIGHT) / 2)
_Static_assert(LAYER_ICON_WIDTH <= SCREEN_WIDTH, "the icon is wider than the screen");
_Static_assert(ICON_BOTTOM < RGB_TOP, "the RGB readout overlaps the icon");
_Static_assert(RGB_TOP + RGB_HEIGHT <= HOST_TOP, "the RGB readout overlaps the host");

static const char *boot = "Boot";

// Writes str centred on the given line and blanks the rest of the line
static void write_centered(uint8_t line, const char *str) {
    const uint8_t width = oled_max_chars();
    const size_t  len   = strlen(str);

    oled_set_cursor(0, line);
    for (uint8_t i = 0; len < width && i < (width - len) / 2; i++) {
        oled_write_char(' ', false);
    }
    oled_write_ln(str, false);
}

// Lights a column of pixels, bit n of bits at row top + n
static void draw_column(int16_t x, int16_t top, uint8_t bits) {
    for (int16_t y = top; bits != 0; y++, bits >>= 1) {
        if (bits & 1) {
            canvas_set_pixel(x, y, true);
        }
    }
}

// The 6x8 font glyph for c, NULL for a character the font doesn't have
static const uint8_t *small_glyph(char c) {
    const uint8_t code = (uint8_t)c;
    if (code < OLED_FONT_START || code > OLED_FONT_END) {
        return NULL;
    }
    return &font[(code - OLED_FONT_START) * OLED_FONT_WIDTH];
}

// Draws str in the 6x8 font with its top left corner at (x, top). Like the
// OLED driver, characters the font doesn't have are left blank.
static void draw_text(int16_t x, int16_t top, const char *str) {
    for (const char *c = str; *c != '\0'; c++, x += OLED_FONT_WIDTH) {
        const uint8_t *glyph = small_glyph(*c);
        for (uint8_t i = 0; glyph != NULL && i < OLED_FONT_WIDTH; i++) {
            draw_column(x + i, top, pgm_read_byte(&glyph[i]));
        }
    }
}

// Draws the icon for layer with its top left corner at (left, top). A layer
// without an icon shows a '?' in its place.
static void draw_icon(uint8_t layer, int16_t left, int16_t top) {
    if (layer >= LAYER_COUNT) {
        draw_text(left + (LAYER_ICON_WIDTH - OLED_FONT_WIDTH) / 2,
                  top + (LAYER_ICON_HEIGHT - OLED_FONT_HEIGHT) / 2, "?");
        return;
    }

    const uint8_t *row = layer_icons[layer];
    for (uint8_t y = 0; y < LAYER_ICON_HEIGHT; y++) {
        for (uint8_t x = 0; x < LAYER_ICON_WIDTH; x += 8) {
            const uint8_t bits = pgm_read_byte(row++);
            for (uint8_t b = 0; b < 8; b++) {
                if (bits & (0x80 >> b)) {
                    canvas_set_pixel(left + x + b, top + y, true);
                }
            }
        }
    }
}

static void render_layer_screen(void) {
    const uint8_t layer = get_highest_layer(layer_state | default_layer_state);

    canvas_clear();

    draw_icon(layer, ICON_X, ICON_TOP);

    if (layer == SETTING) {
        const char   *labels[RGB_LINES] = {"MM:", "MV:", "MS:"};
        const uint8_t values[RGB_LINES] = {rgb_matrix_get_mode(),
                                           rgb_matrix_get_val(),
                                           rgb_matrix_get_speed()};
        for (uint8_t i = 0; i < RGB_LINES; i++) {
            char line[RGB_CHARS + 1];
            snprintf(line, sizeof(line), "%s%3u", labels[i], values[i]);
            draw_text(RGB_X, RGB_TOP + i * RGB_LINE_PITCH, line);
        }
    }

    const char *host = xp_host_name(xp_host());
    draw_text(SCREEN_WIDTH - TEXT_MARGIN - strlen(host) * OLED_FONT_WIDTH,
              HOST_TOP, host);

    canvas_show();
}

bool oled_task_user(void) {
    if (is_keyboard_master()) {
        plant_render();
    } else {
        render_layer_screen();
    }

    return false;
}

// QK_BOOT: replace the plant with a boot message before the jump to the
// bootloader. The display keeps showing it while in the bootloader. QK_BOOT
// runs on the half plugged into USB, which is the half showing the plant.
bool shutdown_user(bool jump_to_bootloader) {
    if (jump_to_bootloader) {
        oled_clear();
        write_centered(oled_max_lines() / 2, boot);
        // There is no next OLED pass once we jump, so render everything now.
        // This also turns on a display that has timed out.
        oled_render_dirty(true);
    }

    return true;
}
