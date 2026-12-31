/*
 * Cave Noire TI-84 Plus / SE — 96x64 1-Bit Framebuffer HAL (ti84/include/ti84_lcd.h)
 *
 * Portable freestanding C99 interface matching the TI-84 Plus T6A04 LCD
 * (`plotSScreen`, 96x64 px, row-major 12 bytes/row = 768 bytes, MSB = leftmost pixel,
 * bit 1 = dark LCD ink, bit 0 = light LCD background).
 *
 * Shared cleanly between Z80 builds (SDCC -mz80) and native desktop C unit tests.
 */

#ifndef CN_TI84_LCD_H
#define CN_TI84_LCD_H

#include <stdint.h>
#include <stddef.h>

#define TI84_LCD_W       96u
#define TI84_LCD_H       64u
#define TI84_LCD_STRIDE  12u
#define TI84_FB_BYTES    768u

/* Dungeon viewport (left 80x64 = 10x8 cells of 8x8) + right-hand 16x64 HUD */
#define TI84_ROOM_COLS   10u
#define TI84_ROOM_ROWS   8u
#define TI84_CELL_PX     8u
#define TI84_HUD_X       80u
#define TI84_HUD_W       16u

typedef struct Ti84FrameBuffer {
    uint8_t bytes[TI84_FB_BYTES];
} Ti84FrameBuffer;

/* Basic framebuffer operations */
void ti84_fb_clear(Ti84FrameBuffer *fb, uint8_t fill_byte);
void ti84_fb_set_px(Ti84FrameBuffer *fb, uint8_t x, uint8_t y, uint8_t ink);
uint8_t ti84_fb_get_px(const Ti84FrameBuffer *fb, uint8_t x, uint8_t y);

void ti84_fb_hline(Ti84FrameBuffer *fb, uint8_t x, uint8_t y, uint8_t len, uint8_t ink);
void ti84_fb_vline(Ti84FrameBuffer *fb, uint8_t x, uint8_t y, uint8_t len, uint8_t ink);
void ti84_fb_fill_rect(Ti84FrameBuffer *fb, uint8_t x, uint8_t y, uint8_t w, uint8_t h, uint8_t ink);
void ti84_fb_stroke_rect(Ti84FrameBuffer *fb, uint8_t x, uint8_t y, uint8_t w, uint8_t h, uint8_t ink);
void ti84_fb_draw_box(Ti84FrameBuffer *fb, uint8_t x, uint8_t y, uint8_t w, uint8_t h);

/* Fast byte-aligned 8x8 tile blit (tile_col in 0..11, tile_row in 0..7) */
void ti84_fb_blit_tile8x8(
    Ti84FrameBuffer *fb,
    uint8_t tile_col,
    uint8_t tile_row,
    const uint8_t tile_8b[8]
);

/* General 1bpp sprite blit at arbitrary pixel coordinates (row-major, ceil(w/8) bytes/row) */
void ti84_fb_blit_1bpp(
    Ti84FrameBuffer *fb,
    int16_t dx,
    int16_t dy,
    const uint8_t *src,
    uint8_t w,
    uint8_t h,
    uint8_t or_mode
);

/* Platform-specific flush hook (implemented by Z80 fastCopy or native test capture) */
void ti84_lcd_present(const Ti84FrameBuffer *fb);

#endif /* CN_TI84_LCD_H */
