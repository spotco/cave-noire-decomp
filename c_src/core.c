/*
 * Cave Noire — Core Hardware & Input Runtime (ROM Bank 0)
 *
 * Ports core boot/LCD/palette/VRAM/joypad helpers from src/bank_000.asm
 * ($0269-$02A0, $0E01-$0E7C, $02CD).
 */

#include <gb/gb.h>
#include <stdint.h>
#include "core.h"

uint8_t g_joy_held = 0;
uint8_t g_joy_pressed = 0;

void core_lcd_off(void) {
    if (LCDC_REG & LCDCF_ON) {
        wait_vbl_done();
        LCDC_REG &= (uint8_t)~LCDCF_ON;
    }
}

void core_lcd_on(void) {
    LCDC_REG = CAVE_NOIRE_LCDC;
}

void core_clear_vram(void) {
    uint8_t *p = (uint8_t *)0x8000u;
    uint16_t n = 0x2000u;
    while (n--) {
        *p++ = 0x00u;
    }
}

void core_clear_oam(void) {
    uint8_t i;
    for (i = 0; i < 40u; i++) {
        move_sprite(i, 0u, 0u);
    }
}

void core_set_palettes(uint8_t bgp, uint8_t obp0, uint8_t obp1) {
    BGP_REG = bgp;
    OBP0_REG = obp0;
    OBP1_REG = obp1;
}

void core_set_scroll(uint8_t scx, uint8_t scy, uint8_t wx, uint8_t wy) {
    SCX_REG = scx;
    SCY_REG = scy;
    WX_REG = wx;
    WY_REG = wy;
}

void core_poll_joypad(void) {
    uint8_t now = joypad();
    g_joy_pressed = (uint8_t)(now & (uint8_t)~g_joy_held);
    g_joy_held = now;
}
