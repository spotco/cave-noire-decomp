; ============================================================================
; ti84/src/ov_entry.s — Fixed Entry Trampoline for Swappable Z80 Overlays
; Linked at OV_BASE (0xAD00..0xBFFF, strictly < 0xC000 Port $25 limit!).
; Every overlay exposes: uint8_t ov_entry(uint8_t cmd);  [A = cmd -> A = ret]
; ============================================================================
        .module ov_entry
        .globl  _ov_entry

        .area   _HEADER (ABS)
        .org    0xAF80

        jp      _ov_entry

        .area   _CODE
        .area   _GSINIT
        .area   _GSFINAL
        .area   _CONST
        .area   _DATA
        .area   _BSS
