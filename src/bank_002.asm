; ROM Bank $002 — Game tables, 8x16 RLE font, and PCM voice playback routine
; Separated into executable code and external binary data assets.

SECTION "ROM Bank $002", ROMX[$4000], BANK[$2]

; $4000-$44A5 (1190 bytes, shared JP/EN)
    INCBIN "assets/common/bank2_tables_pre_font.bin"

; $44A6-$47C4 (799 bytes, localized JP/EN)
Font8x16Rle::
    INCBIN "assets/{ASSET_LANG}/bank2_font_8x16.rle"

; $47C5-$792A (12646 bytes, shared JP/EN)
    INCBIN "assets/common/bank2_tables_post_font.bin"

; $792B-$798C (98 bytes, executable code)
PlayPcmVoiceSample::
    ld c, $26                                     ; $792b: $0e $26
    ld a, $8f                                     ; $792d: $3e $8f
    ldh [c], a                                    ; $792f: $e2
    dec c                                         ; $7930: $0d
    ld a, $ff                                     ; $7931: $3e $ff
    ldh [c], a                                    ; $7933: $e2
    dec c                                         ; $7934: $0d
    ld a, $77                                     ; $7935: $3e $77
    ldh [c], a                                    ; $7937: $e2
    ld c, $1a                                     ; $7938: $0e $1a
    ld a, $00                                     ; $793a: $3e $00
    ldh [c], a                                    ; $793c: $e2
    ld hl, $798d                                  ; $793d: $21 $8d $79
    ld b, $10                                     ; $7940: $06 $10
    ld c, $30                                     ; $7942: $0e $30
jr_002_7944:
    ld a, [hl+]                                   ; $7944: $2a
    ldh [c], a                                    ; $7945: $e2
    inc c                                         ; $7946: $0c
    dec b                                         ; $7947: $05
    jr nz, jr_002_7944                            ; $7948: $20 $fa
    ld c, $1a                                     ; $794a: $0e $1a
    ld a, $80                                     ; $794c: $3e $80
    ldh [c], a                                    ; $794e: $e2
    inc c                                         ; $794f: $0c
    ld a, $00                                     ; $7950: $3e $00
    ldh [c], a                                    ; $7952: $e2
    inc c                                         ; $7953: $0c
    ld a, $20                                     ; $7954: $3e $20
    ldh [c], a                                    ; $7956: $e2
    inc c                                         ; $7957: $0c
    ld a, $00                                     ; $7958: $3e $00
    ldh [c], a                                    ; $795a: $e2
    inc c                                         ; $795b: $0c
    ld a, $80                                     ; $795c: $3e $80
    ldh [c], a                                    ; $795e: $e2
    ld hl, $799d                                  ; $795f: $21 $9d $79
    ld b, $08                                     ; $7962: $06 $08
    ld c, $1c                                     ; $7964: $0e $1c
    ld e, $33                                     ; $7966: $1e $33
    ld a, [hl+]                                   ; $7968: $2a
    ld d, a                                       ; $7969: $57
    di                                            ; $796a: $f3
jr_002_796b:
    xor a                                         ; $796b: $af
    rl d                                          ; $796c: $cb $12
    rra                                           ; $796e: $1f
    rra                                           ; $796f: $1f
    rra                                           ; $7970: $1f
    ldh [c], a                                    ; $7971: $e2
    dec b                                         ; $7972: $05
    jr z, jr_002_7982                             ; $7973: $28 $0d
    xor a                                         ; $7975: $af
jr_002_7976:
    inc a                                         ; $7976: $3c
    cp $03                                        ; $7977: $fe $03
    jr nz, jr_002_7976                            ; $7979: $20 $fb
    nop                                           ; $797b: $00
    nop                                           ; $797c: $00
    nop                                           ; $797d: $00
    nop                                           ; $797e: $00
    nop                                           ; $797f: $00
    jr jr_002_796b                                ; $7980: $18 $e9
jr_002_7982:
    ld a, [hl+]                                   ; $7982: $2a
    ld d, a                                       ; $7983: $57
    cp e                                          ; $7984: $bb
    jr z, jr_002_798b                             ; $7985: $28 $04
    ld b, $08                                     ; $7987: $06 $08
    jr jr_002_796b                                ; $7989: $18 $e0
jr_002_798b:
    ei                                            ; $798b: $fb
    ret                                           ; $798c: $c9

; $798D-$7FFF (1651 bytes, shared JP/EN)
PcmVoiceData::
    INCBIN "assets/common/bank2_pcm_voice_data.bin"
