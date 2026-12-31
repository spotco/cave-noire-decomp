/*
 * Cave Noire TI-84 Plus / SE — Keypad Input Mapping (ti84/include/ti84_input.h)
 *
 * Maps TI-84 Plus hardware keypad bits (port $01 matrix) onto Cave Noire's
 * platform-independent button bitmask (matching c_src/menu_logic.h / game_model.h).
 */

#ifndef CN_TI84_INPUT_H
#define CN_TI84_INPUT_H

#include <stdint.h>

/* Canonical TI-84 Plus -> Cave Noire action bits */
#define TI84_KEY_DOWN    (1u << 0)  /* Arrow Down  (group $FE bit 0) */
#define TI84_KEY_LEFT    (1u << 1)  /* Arrow Left  (group $FE bit 1) */
#define TI84_KEY_RIGHT   (1u << 2)  /* Arrow Right (group $FE bit 2) */
#define TI84_KEY_UP      (1u << 3)  /* Arrow Up    (group $FE bit 3) */
#define TI84_KEY_A       (1u << 4)  /* 2ND         (group $BF bit 5) -> Confirm / Attack */
#define TI84_KEY_B       (1u << 5)  /* ALPHA       (group $DF bit 7) -> Cancel / Item Menu */
#define TI84_KEY_START   (1u << 6)  /* ENTER       (group $FD bit 0) -> Pause / Start */
#define TI84_KEY_SELECT  (1u << 7)  /* MODE / DEL  (group $BF bit 6) -> Select / Exit */

typedef struct Ti84InputState {
    uint8_t held;
    uint8_t pressed;  /* rising edge: newly pressed this frame */
    uint8_t exit_req; /* CLEAR pressed -> return cleanly to TI-OS */
} Ti84InputState;

/* Platform-specific keypad poll (implemented by Z80 port $01 driver or native test harness) */
void ti84_input_poll(Ti84InputState *in);

#endif /* CN_TI84_INPUT_H */
