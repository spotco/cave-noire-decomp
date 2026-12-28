; Disassembly of "Cave Noire" (Konami, Game Boy, 1991)
; Originally created with mgbdis v3.0, refactored to separate code from JP/EN assets.
;
; Build language selection (default: English):
;   rgbasm -o game.o game.asm            -> English (assets/en/)
;   rgbasm -D LANG_JP -o game_jp.o ...   -> Japanese (assets/jp/)

IF DEF(LANG_JP)
DEF ASSET_LANG EQUS "jp"
ELSE
DEF ASSET_LANG EQUS "en"
ENDC

IF DEF(DETERMINISTIC_RNG)
IF !DEF(DETERMINISTIC_SEED)
DEF DETERMINISTIC_SEED EQU $1991
ENDC
ENDC

INCLUDE "hardware.inc"
INCLUDE "bank_000.asm"
INCLUDE "bank_001.asm"
INCLUDE "bank_002.asm"
INCLUDE "bank_003.asm"
INCLUDE "bank_004.asm"
INCLUDE "bank_005.asm"
INCLUDE "bank_006.asm"
INCLUDE "bank_007.asm"
