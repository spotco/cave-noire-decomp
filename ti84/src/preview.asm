; ============================================================================
; CAVE NOIRE TI-84 Plus / SE — Real-Hardware Asset Downscale Previewer (.8xp)
;
; Displays all 10 core 96x64 1bpp Cave Noire TI-84 screens directly on real
; TI-84 Plus / SE LCD hardware or in ti84asm's cycle-accurate Z80 emulator:
;   LEFT / RIGHT : Step through all 10 scenes
;                  (Title, Guild, Quest Map, 4-Item Tree, Dungeons T0-T3,
;                   Item Menu, Pause Menu)
;   CLEAR / MODE : Exit cleanly back to TI-OS
; ============================================================================

.nolist
#include "ti83plus.inc"
.list

sceneIdx    = saveSScreen + 0
prevKeys    = saveSScreen + 1

.org userMem - 2
    .db t2ByteTok, tAsmCmp

Start:
    di
    res apdAble, (iy+apdFlags)
    res apdRunning, (iy+apdFlags)

    ; Enable 15 MHz on TI-83+ SE / TI-84+ / TI-84+ SE
    in a, ($02)
    rla
    jr nc, noFast
    ld a, 1
    out ($20), a
noFast:
    xor a
    ld (sceneIdx), a
    ld (prevKeys), a

MainLoop:
    ; Check CLEAR ($FD bit 6) or MODE ($BF bit 6)
    ld a, $FF
    out ($01), a
    ld a, $FD
    out ($01), a
    ex (sp), hl
    ex (sp), hl
    in a, ($01)
    bit 6, a
    jp z, ExitClean

    ld a, $FF
    out ($01), a
    ld a, $BF
    out ($01), a
    ex (sp), hl
    ex (sp), hl
    in a, ($01)
    bit 6, a
    jp z, ExitClean

    ; Poll arrows ($FE: bit 1 = LEFT, bit 2 = RIGHT)
    ld a, $FF
    out ($01), a
    ld a, $FE
    out ($01), a
    ex (sp), hl
    ex (sp), hl
    in a, ($01)
    cpl
    and $06
    ld b, a
    ld a, (prevKeys)
    cpl
    and b
    ld d, a
    ld a, b
    ld (prevKeys), a

    bit 2, d                    ; RIGHT -> next scene
    jr z, chkLeft
    ld a, (sceneIdx)
    inc a
    cp CN_PREVIEW_COUNT
    jr c, storeIdx
    xor a
    jr storeIdx
chkLeft:
    bit 1, d                    ; LEFT -> prev scene
    jr z, renderScene
    ld a, (sceneIdx)
    or a
    jr nz, decIdx
    ld a, CN_PREVIEW_COUNT
decIdx:
    dec a
storeIdx:
    ld (sceneIdx), a

renderScene:
    ld a, (sceneIdx)
    add a, a
    ld e, a
    ld d, 0
    ld hl, cnPreviewTable
    add hl, de
    ld e, (hl)
    inc hl
    ld d, (hl)
    ex de, hl
    ld de, plotSScreen
    ld bc, 768
    ldir
    call fastCopy

    ld bc, 4000
waitLoop:
    dec bc
    ld a, b
    or c
    jr nz, waitLoop
    jp MainLoop

ExitClean:
    ; Wait for CLEAR release
    ld a, $FF
    out ($01), a
    ld a, $FD
    out ($01), a
    ex (sp), hl
    ex (sp), hl
    in a, ($01)
    bit 6, a
    jr z, ExitClean

    ; Restore 6 MHz & interrupts
    in a, ($02)
    rla
    jr nc, noRestoreSpeed
    xor a
    out ($20), a
noRestoreSpeed:
    set apdAble, (iy+apdFlags)
    ei
    ret

fastCopy:
    call lcdWait
    ld a, $05
    out ($10), a
    ld hl, plotSScreen
    ld c, $20
fcCol:
    call lcdWait
    ld a, $80
    out ($10), a
    call lcdWait
    ld a, c
    out ($10), a
    push hl
    ld b, 64
fcRow:
    call lcdWait
    ld a, (hl)
    out ($11), a
    ld de, 12
    add hl, de
    djnz fcRow
    pop hl
    inc hl
    inc c
    ld a, c
    cp $2C
    jr nz, fcCol
    ret

lcdWait:
    push af
lcdWaitLoop:
    in a, ($10)
    rla
    jr c, lcdWaitLoop
    pop af
    ret

#include "cn_preview_scenes.inc"
