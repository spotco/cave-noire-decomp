; ROM Bank $005 — Screen/menu RLE graphics and tilemaps (pure data)
; Separated into executable code and external binary data assets.

SECTION "ROM Bank $005", ROMX[$4000], BANK[$5]

; $4000-$5506 (5383 bytes, shared JP/EN)
    INCBIN "assets/common/bank5_head.bin"

; $5507-$6671 (4459 bytes, localized JP/EN)
Bank5ScreenGraphics::
    INCBIN "assets/{ASSET_LANG}/bank5_screen_gfx.bin"

; $6672-$7FFF (6542 bytes, shared JP/EN)
    INCBIN "assets/common/bank5_tail.bin"
