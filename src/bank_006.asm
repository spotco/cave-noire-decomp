; ROM Bank $006 — Item names and screen/menu RLE graphics & tilemaps (pure data)
; Separated into executable code and external binary data assets.

SECTION "ROM Bank $006", ROMX[$4000], BANK[$6]

; $4000-$448D (1166 bytes, shared JP/EN)
    INCBIN "assets/common/bank6_head.bin"

; $448E-$4F12 (2693 bytes, localized JP/EN)
Bank6ScreenGraphics1::
    INCBIN "assets/{ASSET_LANG}/bank6_screen_gfx_1.bin"

; $4F13-$5012 (256 bytes, localized JP/EN)
ItemNames::
    INCBIN "assets/{ASSET_LANG}/bank6_item_names.bin"

; $5013-$592B (2329 bytes, shared JP/EN)
    INCBIN "assets/common/bank6_mid.bin"

; $592C-$7F83 (9816 bytes, localized JP/EN)
Bank6ScreenGraphics2::
    INCBIN "assets/{ASSET_LANG}/bank6_screen_gfx_2.bin"

; $7F84-$7FFF (124 bytes, shared JP/EN)
    INCBIN "assets/common/bank6_tail.bin"
