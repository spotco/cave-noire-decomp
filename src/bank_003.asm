; ROM Bank $003 — Monster names, OAM templates, UI tiles, and OAM/name helper code
; Separated into executable code and external binary data assets.

SECTION "ROM Bank $003", ROMX[$4000], BANK[$3]

; $4000-$6AF4 (10997 bytes, shared JP/EN)
    INCBIN "assets/common/bank3_pre_names.bin"

; $6AF5-$6BC4 (208 bytes, localized JP/EN)
MonsterNames::
    INCBIN "assets/{ASSET_LANG}/bank3_monster_names.bin"

; $6BC5-$6C46 (130 bytes, shared JP/EN)
    INCBIN "assets/common/bank3_post_monster_names.bin"

; $6C47-$6C68 (34 bytes, executable code)
CopyScreenOamToDa00::
    ld c, $40                                     ; $6c47: $0e $40
    ld hl, $6c69                                  ; $6c49: $21 $69 $6c
    jr jr_003_6c61                                ; $6c4c: $18 $13
CopyScreenOamToDa00_Variant1::
    ld c, $3c                                     ; $6c4e: $0e $3c
    ld hl, $6ca9                                  ; $6c50: $21 $a9 $6c
    jr jr_003_6c61                                ; $6c53: $18 $0c
CopyScreenOamToDa00_Variant2::
    ld c, $34                                     ; $6c55: $0e $34
    ld hl, $6ce5                                  ; $6c57: $21 $e5 $6c
    jr jr_003_6c61                                ; $6c5a: $18 $05
CopyScreenOamToDa00_Variant3::
    ld c, $34                                     ; $6c5c: $0e $34
    ld hl, $6d19                                  ; $6c5e: $21 $19 $6d
jr_003_6c61:
    ld b, $00                                     ; $6c61: $06 $00
    ld de, $da00                                  ; $6c63: $11 $00 $da
jr_003_6c66:
    jp Jump_003_6ecf                              ; $6c66: $c3 $cf $6e

; $6C69-$6DD0 (360 bytes, localized JP/EN)
Bank3OamTemplates1::
    INCBIN "assets/{ASSET_LANG}/bank3_oam_templates_1.bin"

; $6DD1-$6ED7 (263 bytes, executable code)
DrawPlayerNameAndHudOam::
jr_003_6dd1:
    call Call_003_6dfa                            ; $6dd1: $cd $fa $6d
    ld hl, $c138                                  ; $6dd4: $21 $38 $c1
    ld a, b                                       ; $6dd7: $78
    rst RST_30                                    ; $6dd8: $f7
    ld a, $08                                     ; $6dd9: $3e $08
jr_003_6ddb:
    sub b                                         ; $6ddb: $90
    ld b, a                                       ; $6ddc: $47
jr_003_6ddd:
    ld a, [hl+]                                   ; $6ddd: $2a
    cp $3a                                        ; $6dde: $fe $3a
    jr nz, jr_003_6de5                            ; $6de0: $20 $03
    xor a                                         ; $6de2: $af
    jr jr_003_6de8                                ; $6de3: $18 $03
jr_003_6de5:
    add a                                         ; $6de5: $87
    add $80                                       ; $6de6: $c6 $80
jr_003_6de8:
    ld [de], a                                    ; $6de8: $12
    push af                                       ; $6de9: $f5
    ld a, $20                                     ; $6dea: $3e $20
    rst RST_30                                    ; $6dec: $f7
    pop af                                        ; $6ded: $f1
    or a                                          ; $6dee: $b7
    jr z, jr_003_6df2                             ; $6def: $28 $01
    inc a                                         ; $6df1: $3c
jr_003_6df2:
    ld [de], a                                    ; $6df2: $12
    ld a, $1f                                     ; $6df3: $3e $1f
    rst RST_18                                    ; $6df5: $df
    dec b                                         ; $6df6: $05
    jr nz, jr_003_6ddd                            ; $6df7: $20 $e4
    ret                                           ; $6df9: $c9
Call_003_6dfa:
    ld hl, $c13f                                  ; $6dfa: $21 $3f $c1
    ld bc, $0008                                  ; $6dfd: $01 $08 $00
jr_003_6e00:
    ld a, [hl-]                                   ; $6e00: $3a
    cp $3a                                        ; $6e01: $fe $3a
    jr nz, jr_003_6e09                            ; $6e03: $20 $04
    inc b                                         ; $6e05: $04
    dec c                                         ; $6e06: $0d
    jr nz, jr_003_6e00                            ; $6e07: $20 $f7
jr_003_6e09:
    srl b                                         ; $6e09: $cb $38
    ret                                           ; $6e0b: $c9
Bank3_6E0C_ToggleC02bAndRedraw::
    ld hl, $c02b                                  ; $6e0c: $21 $2b $c0
    ld a, [hl]                                    ; $6e0f: $7e
    xor $01                                       ; $6e10: $ee $01
    ld [hl], a                                    ; $6e12: $77
    ld hl, $da09                                  ; $6e13: $21 $09 $da
    ld b, $20                                     ; $6e16: $06 $20
    or a                                          ; $6e18: $b7
    jr z, jr_003_6e1d                             ; $6e19: $28 $02
    ld b, $60                                     ; $6e1b: $06 $60
jr_003_6e1d:
    ld a, b                                       ; $6e1d: $78
    ld [hl+], a                                   ; $6e1e: $22
    inc hl                                        ; $6e1f: $23
    inc hl                                        ; $6e20: $23
    inc hl                                        ; $6e21: $23
    add $08                                       ; $6e22: $c6 $08
    ld [hl], a                                    ; $6e24: $77
    ret                                           ; $6e25: $c9
Bank3_6E26_DrawFloorBannerByLevel::
    ld de, $6f38                                  ; $6e26: $11 $38 $6f
    ld a, [$c102]                                 ; $6e29: $fa $02 $c1
    cp $06                                        ; $6e2c: $fe $06
    jr z, jr_003_6e33                             ; $6e2e: $28 $03
    ld de, $6f42                                  ; $6e30: $11 $42 $6f
jr_003_6e33:
    ld hl, $9c42                                  ; $6e33: $21 $42 $9c
    ld c, $0a                                     ; $6e36: $0e $0a
jr_003_6e38:
    ld a, [de]                                    ; $6e38: $1a
    inc de                                        ; $6e39: $13
    ld [hl+], a                                   ; $6e3a: $22
    ld a, c                                       ; $6e3b: $79
    cp $06                                        ; $6e3c: $fe $06
    jr nz, jr_003_6e43                            ; $6e3e: $20 $03
    ld a, $1b                                     ; $6e40: $3e $1b
    rst RST_28                                    ; $6e42: $ef
jr_003_6e43:
    dec c                                         ; $6e43: $0d
    jr nz, jr_003_6e38                            ; $6e44: $20 $f2
    ret                                           ; $6e46: $c9
Bank3_6E47_WriteSpriteRow::
    add a                                         ; $6e47: $87
    add a                                         ; $6e48: $87
    add a                                         ; $6e49: $87
    ld b, a                                       ; $6e4a: $47
    ld c, $08                                     ; $6e4b: $0e $08
    ld hl, $da4d                                  ; $6e4d: $21 $4d $da
jr_003_6e50:
    ld a, [hl]                                    ; $6e50: $7e
    add b                                         ; $6e51: $80
    ld [hl], a                                    ; $6e52: $77
    ld a, $04                                     ; $6e53: $3e $04
    rst RST_28                                    ; $6e55: $ef
    dec c                                         ; $6e56: $0d
    jr nz, jr_003_6e50                            ; $6e57: $20 $f7
    ret                                           ; $6e59: $c9
Bank3_6E5A_AnimateCursorOam::
    ld a, [$c039]                                 ; $6e5a: $fa $39 $c0
    and $3f                                       ; $6e5d: $e6 $3f
    jr z, jr_003_6e73                             ; $6e5f: $28 $12
    cp $20                                        ; $6e61: $fe $20
    ret nz                                        ; $6e63: $c0
    ld hl, $da0a                                  ; $6e64: $21 $0a $da
    ld a, [hl]                                    ; $6e67: $7e
    add $04                                       ; $6e68: $c6 $04
    ld [hl], a                                    ; $6e6a: $77
    ld hl, $da0e                                  ; $6e6b: $21 $0e $da
    ld a, [hl]                                    ; $6e6e: $7e
    add $04                                       ; $6e6f: $c6 $04
    ld [hl], a                                    ; $6e71: $77
    ret                                           ; $6e72: $c9
jr_003_6e73:
    ld hl, $da0a                                  ; $6e73: $21 $0a $da
    ld a, [hl]                                    ; $6e76: $7e
    sub $04                                       ; $6e77: $d6 $04
    ld [hl], a                                    ; $6e79: $77
    ld hl, $da0e                                  ; $6e7a: $21 $0e $da
    ld a, [hl]                                    ; $6e7d: $7e
    sub $04                                       ; $6e7e: $d6 $04
    ld [hl], a                                    ; $6e80: $77
    ret                                           ; $6e81: $c9
Bank3_6E82_LoadQuestObjectiveHudOam::
    ld a, [$c101]                                 ; $6e82: $fa $01 $c1
    dec a                                         ; $6e85: $3d
    rst RST_00                                    ; $6e86: $c7
    adc a                                         ; $6e87: $8f
    ld l, [hl]                                    ; $6e88: $6e
    sbc a                                         ; $6e89: $9f
    ld l, [hl]                                    ; $6e8a: $6e
    xor a                                         ; $6e8b: $af
    ld l, [hl]                                    ; $6e8c: $6e
    cp a                                          ; $6e8d: $bf
    ld l, [hl]                                    ; $6e8e: $6e
    ld hl, $6d6d                                  ; $6e8f: $21 $6d $6d
    ld de, $da00                                  ; $6e92: $11 $00 $da
    ld bc, $0008                                  ; $6e95: $01 $08 $00
    call Call_003_6ecf                            ; $6e98: $cd $cf $6e
    ld a, [$c16a]                                 ; $6e9b: $fa $6a $c1
    ret                                           ; $6e9e: $c9
    ld hl, $6d75                                  ; $6e9f: $21 $75 $6d
    ld de, $da00                                  ; $6ea2: $11 $00 $da
    ld bc, $0008                                  ; $6ea5: $01 $08 $00
    call Call_003_6ecf                            ; $6ea8: $cd $cf $6e
    ld a, [$c128]                                 ; $6eab: $fa $28 $c1
    ret                                           ; $6eae: $c9
    ld hl, $6d7d                                  ; $6eaf: $21 $7d $6d
    ld de, $da00                                  ; $6eb2: $11 $00 $da
    ld bc, $0008                                  ; $6eb5: $01 $08 $00
    call Call_003_6ecf                            ; $6eb8: $cd $cf $6e
    ld a, [$c16c]                                 ; $6ebb: $fa $6c $c1
    ret                                           ; $6ebe: $c9
    ld hl, $6d85                                  ; $6ebf: $21 $85 $6d
    ld de, $da00                                  ; $6ec2: $11 $00 $da
    ld bc, $0008                                  ; $6ec5: $01 $08 $00
    call Call_003_6ecf                            ; $6ec8: $cd $cf $6e
    ld a, [$c16f]                                 ; $6ecb: $fa $6f $c1
    ret                                           ; $6ece: $c9
Call_003_6ecf:
Jump_003_6ecf:
jr_003_6ecf:
    ld a, [hl+]                                   ; $6ecf: $2a
    ld [de], a                                    ; $6ed0: $12
    inc de                                        ; $6ed1: $13
    dec bc                                        ; $6ed2: $0b
    ld a, c                                       ; $6ed3: $79
    or b                                          ; $6ed4: $b0
    jr nz, jr_003_6ecf                            ; $6ed5: $20 $f8
    ret                                           ; $6ed7: $c9

; $6ED8-$6F27 (80 bytes, shared JP/EN)
    INCBIN "assets/common/bank3_post_hud_code.bin"

; $6F28-$6F4B (36 bytes, localized JP/EN)
Bank3TilemapRow9922::
    INCBIN "assets/{ASSET_LANG}/bank3_tilemap_row_9922.bin"

; $6F4C-$6FE4 (153 bytes, shared JP/EN)
    INCBIN "assets/common/bank3_mid_tables.bin"

; $6FE5-$70D3 (239 bytes, localized JP/EN)
Bank3OamTemplates2::
    INCBIN "assets/{ASSET_LANG}/bank3_oam_templates_2.bin"

; $70D4-$76E8 (1557 bytes, shared JP/EN)
    INCBIN "assets/common/bank3_pre_tiles.bin"

; $76E9-$77E9 (257 bytes, localized JP/EN)
Bank3UiTiles::
    INCBIN "assets/{ASSET_LANG}/bank3_ui_tiles.bin"

; $77EA-$7FFF (2070 bytes, shared JP/EN)
    INCBIN "assets/common/bank3_tail.bin"
