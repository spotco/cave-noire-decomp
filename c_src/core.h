#ifndef CAVE_NOIRE_CORE_H
#define CAVE_NOIRE_CORE_H

#include <stdint.h>

/* Cave Noire LCDC default ($0287 table: rLCDC = $E7):
 *   bit 7: LCD ON
 *   bit 6: Window map $9C00
 *   bit 5: Window ON (parked off-screen at WY=$90 unless scrolled in)
 *   bit 4: BG/Win tile data $8800-$97FF (signed indexing)
 *   bit 3: BG map $9800
 *   bit 2: 8x16 sprites
 *   bit 1: OBJ ON
 *   bit 0: BG ON
 */
#define CAVE_NOIRE_LCDC 0xE7u

extern uint8_t g_joy_held;
extern uint8_t g_joy_pressed;

void core_lcd_off(void);
void core_lcd_on(void);
void core_clear_vram(void);
void core_clear_oam(void);
void core_set_palettes(uint8_t bgp, uint8_t obp0, uint8_t obp1);
void core_set_scroll(uint8_t scx, uint8_t scy, uint8_t wx, uint8_t wy);
void core_poll_joypad(void);

#endif /* CAVE_NOIRE_CORE_H */
