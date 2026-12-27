; ROM Bank $004 — Screen/dialogue RLE graphics and command streams (pure data)
; Separated into executable code and external binary data assets.

SECTION "ROM Bank $004", ROMX[$4000], BANK[$4]

; $4000-$41FC (509 bytes, shared JP/EN)
Bank4CommandStreams::
    INCBIN "assets/common/bank4_cmd_streams.bin"

; $41FD-$7899 (13981 bytes, localized JP/EN)
Bank4ScreenGraphics::
    INCBIN "assets/{ASSET_LANG}/bank4_screen_gfx.bin"

; $789A-$7FFF (1894 bytes, shared JP/EN)
    INCBIN "assets/common/bank4_tail.bin"
