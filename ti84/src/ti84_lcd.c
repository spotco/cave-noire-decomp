/*
 * Cave Noire TI-84 Plus / SE — Portable 96x64 1-Bit Framebuffer Implementation
 *
 * Zero platform or libc dependencies: compiles cleanly for Z80 (SDCC -mz80)
 * and native desktop C99 unit tests (GCC/Clang -std=c99 -Wall -Wextra -Werror).
 */

#include "ti84_lcd.h"

void ti84_fb_clear(Ti84FrameBuffer *fb, uint8_t fill_byte) {
    uint16_t i;
    if (fb == NULL) {
        return;
    }
    for (i = 0u; i < TI84_FB_BYTES; i++) {
        fb->bytes[i] = fill_byte;
    }
}

void ti84_fb_set_px(Ti84FrameBuffer *fb, uint8_t x, uint8_t y, uint8_t ink) {
    uint16_t off;
    uint8_t mask;
    if (fb == NULL || x >= TI84_LCD_W || y >= TI84_LCD_H) {
        return;
    }
    off = (uint16_t)y * TI84_LCD_STRIDE + (uint16_t)(x >> 3);
    mask = (uint8_t)(0x80u >> (x & 7u));
    if (ink != 0u) {
        fb->bytes[off] |= mask;
    } else {
        fb->bytes[off] &= (uint8_t)(~mask);
    }
}

uint8_t ti84_fb_get_px(const Ti84FrameBuffer *fb, uint8_t x, uint8_t y) {
    uint16_t off;
    uint8_t mask;
    if (fb == NULL || x >= TI84_LCD_W || y >= TI84_LCD_H) {
        return 0u;
    }
    off = (uint16_t)y * TI84_LCD_STRIDE + (uint16_t)(x >> 3);
    mask = (uint8_t)(0x80u >> (x & 7u));
    return (fb->bytes[off] & mask) != 0u ? 1u : 0u;
}

void ti84_fb_hline(Ti84FrameBuffer *fb, uint8_t x, uint8_t y, uint8_t len, uint8_t ink) {
    uint8_t i;
    if (fb == NULL || y >= TI84_LCD_H) {
        return;
    }
    for (i = 0u; i < len; i++) {
        uint8_t px = (uint8_t)(x + i);
        if (px >= TI84_LCD_W) {
            break;
        }
        ti84_fb_set_px(fb, px, y, ink);
    }
}

void ti84_fb_vline(Ti84FrameBuffer *fb, uint8_t x, uint8_t y, uint8_t len, uint8_t ink) {
    uint8_t i;
    if (fb == NULL || x >= TI84_LCD_W) {
        return;
    }
    for (i = 0u; i < len; i++) {
        uint8_t py = (uint8_t)(y + i);
        if (py >= TI84_LCD_H) {
            break;
        }
        ti84_fb_set_px(fb, x, py, ink);
    }
}

void ti84_fb_fill_rect(Ti84FrameBuffer *fb, uint8_t x, uint8_t y, uint8_t w, uint8_t h, uint8_t ink) {
    uint8_t r;
    for (r = 0u; r < h; r++) {
        uint8_t py = (uint8_t)(y + r);
        if (py >= TI84_LCD_H) {
            break;
        }
        ti84_fb_hline(fb, x, py, w, ink);
    }
}

void ti84_fb_stroke_rect(Ti84FrameBuffer *fb, uint8_t x, uint8_t y, uint8_t w, uint8_t h, uint8_t ink) {
    if (w == 0u || h == 0u) {
        return;
    }
    ti84_fb_hline(fb, x, y, w, ink);
    ti84_fb_hline(fb, x, (uint8_t)(y + h - 1u), w, ink);
    ti84_fb_vline(fb, x, y, h, ink);
    ti84_fb_vline(fb, (uint8_t)(x + w - 1u), y, h, ink);
}

void ti84_fb_draw_box(Ti84FrameBuffer *fb, uint8_t x, uint8_t y, uint8_t w, uint8_t h) {
    if (w < 3u || h < 3u) {
        return;
    }
    ti84_fb_fill_rect(fb, (uint8_t)(x + 1u), (uint8_t)(y + 1u), (uint8_t)(w - 2u), (uint8_t)(h - 2u), 0u);
    ti84_fb_hline(fb, (uint8_t)(x + 1u), y, (uint8_t)(w - 2u), 1u);
    ti84_fb_hline(fb, (uint8_t)(x + 1u), (uint8_t)(y + h - 1u), (uint8_t)(w - 2u), 1u);
    ti84_fb_vline(fb, x, (uint8_t)(y + 1u), (uint8_t)(h - 2u), 1u);
    ti84_fb_vline(fb, (uint8_t)(x + w - 1u), (uint8_t)(y + 1u), (uint8_t)(h - 2u), 1u);
}

void ti84_fb_blit_tile8x8(
    Ti84FrameBuffer *fb,
    uint8_t tile_col,
    uint8_t tile_row,
    const uint8_t tile_8b[8]
) {
    uint16_t off;
    uint8_t r;
    if (fb == NULL || tile_8b == NULL || tile_col >= TI84_LCD_STRIDE || tile_row >= TI84_ROOM_ROWS) {
        return;
    }
    off = (uint16_t)tile_row * 8u * TI84_LCD_STRIDE + (uint16_t)tile_col;
    for (r = 0u; r < 8u; r++) {
        fb->bytes[off] = tile_8b[r];
        off = (uint16_t)(off + TI84_LCD_STRIDE);
    }
}

void ti84_fb_blit_1bpp(
    Ti84FrameBuffer *fb,
    int16_t dx,
    int16_t dy,
    const uint8_t *src,
    uint8_t w,
    uint8_t h,
    uint8_t or_mode
) {
    uint8_t row_stride;
    uint8_t r, c;
    if (fb == NULL || src == NULL || w == 0u || h == 0u) {
        return;
    }
    row_stride = (uint8_t)((w + 7u) >> 3);
    for (r = 0u; r < h; r++) {
        int16_t py = (int16_t)(dy + (int16_t)r);
        if (py < 0 || py >= (int16_t)TI84_LCD_H) {
            continue;
        }
        for (c = 0u; c < w; c++) {
            int16_t px = (int16_t)(dx + (int16_t)c);
            uint8_t bit;
            if (px < 0 || px >= (int16_t)TI84_LCD_W) {
                continue;
            }
            bit = (uint8_t)((src[(uint16_t)r * row_stride + (c >> 3)] >> (7u - (c & 7u))) & 1u);
            if (or_mode != 0u) {
                if (bit != 0u) {
                    ti84_fb_set_px(fb, (uint8_t)px, (uint8_t)py, 1u);
                }
            } else {
                ti84_fb_set_px(fb, (uint8_t)px, (uint8_t)py, bit);
            }
        }
    }
}
