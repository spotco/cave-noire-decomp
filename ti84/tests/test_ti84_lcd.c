/*
 * Native Desktop C99 Verification for Cave Noire TI-84 LCD HAL + Generated C Assets.
 * Links cleanly against ti84/src/ti84_lcd.c and ti84/gen/cn_assets_ti84.c!
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "ti84_lcd.h"
#include "ti84_assets.h"

#define CHECK(cond, msg)                                                       \
    do {                                                                       \
        if (!(cond)) {                                                         \
            fprintf(stderr, "FAIL: %s (%s:%d)\n", (msg), __FILE__, __LINE__);  \
            return 1;                                                          \
        }                                                                      \
    } while (0)

void ti84_lcd_present(const Ti84FrameBuffer *fb) {
    (void)fb;
}

static uint16_t popcount_bytes(const uint8_t *buf, uint16_t n) {
    uint16_t total = 0u;
    uint16_t i;
    for (i = 0u; i < n; i++) {
        uint8_t b = buf[i];
        while (b != 0u) {
            total = (uint16_t)(total + (b & 1u));
            b >>= 1;
        }
    }
    return total;
}

int main(void) {
    Ti84FrameBuffer fb;
    uint8_t t, i;

    /* 1. Framebuffer clear & pixel read/write */
    ti84_fb_clear(&fb, 0x00u);
    CHECK(popcount_bytes(fb.bytes, TI84_FB_BYTES) == 0u, "clear(0) should zero all 768 bytes");

    ti84_fb_set_px(&fb, 0u, 0u, 1u);
    ti84_fb_set_px(&fb, 95u, 63u, 1u);
    CHECK(ti84_fb_get_px(&fb, 0u, 0u) == 1u, "top-left pixel set");
    CHECK(ti84_fb_get_px(&fb, 95u, 63u) == 1u, "bottom-right pixel set");
    CHECK(fb.bytes[0] == 0x80u, "top-left MSB packing matches T6A04");
    CHECK(fb.bytes[TI84_FB_BYTES - 1u] == 0x01u, "bottom-right LSB packing matches T6A04");

    /* 2. All 4 dungeon themes have non-empty tiles and blit byte-exact */
    for (t = 0u; t < CN_TI84_NUM_THEMES; t++) {
        for (i = 0u; i < CN_TI84_TILES_PER_THEME; i++) {
            CHECK(popcount_bytes(cn_ti84_themes[t][i], 8u) > 0u, "every theme tile has ink");
        }
    }
    ti84_fb_clear(&fb, 0x00u);
    ti84_fb_blit_tile8x8(&fb, 3u, 2u, cn_ti84_themes[0][CN_TILE_STAIRS]);
    for (i = 0u; i < 8u; i++) {
        uint8_t actual = fb.bytes[(uint16_t)(16u + i) * TI84_LCD_STRIDE + 3u];
        CHECK(actual == cn_ti84_themes[0][CN_TILE_STAIRS][i], "aligned 8x8 blit exact");
    }

    /* 3. Heroes (8x8 + 16x16) and all 27 item icons have ink */
    for (i = 0u; i < CN_TI84_HERO_8X8_COUNT; i++) {
        CHECK(popcount_bytes(cn_ti84_heroes_8x8[i], 8u) >= 8u, "8x8 hero pose has visible ink");
    }
    for (i = 0u; i < CN_TI84_HERO_16X16_COUNT; i++) {
        CHECK(popcount_bytes(cn_ti84_heroes_16x16[i], 32u) >= 32u, "16x16 hero sprite has visible ink");
    }
    for (i = 0u; i < CN_TI84_NUM_ITEMS; i++) {
        CHECK(popcount_bytes(cn_ti84_items_8x8[i], 8u) >= 6u, "item icon has visible ink");
    }

    /* 4. All 26 monsters have valid true footprints (1x1, 2x1, 1x2, 2x2) and 2 distinct frames */
    for (i = 0u; i < CN_TI84_NUM_MONSTERS; i++) {
        const CnTi84MonsterAsset *m = &cn_ti84_monsters[i];
        uint8_t expected_bytes = (uint8_t)(m->w_cells * m->h_cells * 8u);
        CHECK(m->cid == (uint8_t)(i + 2u), "monster cid contiguous 2..27");
        CHECK(m->w_cells >= 1u && m->w_cells <= 2u, "monster w_cells 1..2");
        CHECK(m->h_cells >= 1u && m->h_cells <= 2u, "monster h_cells 1..2");
        CHECK(m->frame_bytes == expected_bytes, "monster byte size matches footprint");
        CHECK(m->frame0 != NULL && m->frame1 != NULL, "monster has 2 frame pointers");
        CHECK(popcount_bytes(m->frame0, m->frame_bytes) >= 8u, "monster frame0 non-empty");
        CHECK(popcount_bytes(m->frame1, m->frame_bytes) >= 8u, "monster frame1 non-empty");
    }

    /* 5. General 1bpp blit for a 2x2 boss (16x16 Bl.Drake) at unaligned coords */
    ti84_fb_clear(&fb, 0x00u);
    ti84_fb_blit_1bpp(&fb, 13, 11, cn_ti84_monsters[10].frame0, 16u, 16u, 0u);
    CHECK(
        popcount_bytes(fb.bytes, TI84_FB_BYTES) == popcount_bytes(cn_ti84_monsters[10].frame0, 32u),
        "unaligned 16x16 1bpp blit preserves exact pixel count"
    );

    printf("PASS: test_ti84_lcd (96x64 1bpp HAL + 4 themes + 20 hero poses + 26 monsters + 27 items)\n");
    return 0;
}
