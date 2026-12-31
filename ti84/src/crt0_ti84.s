; ============================================================================
; ti84/src/crt0_ti84.s — Real TI-84 Plus / SE Z80 Startup, LCD, Keypad & AppVar HAL
;
; Assembled with SDCC's `sdasz80` and linked at userMem ($9D95) via `sdldz80`.
; Strictly compliant with real TI-84 Plus / TI-84 Plus SE hardware:
;   - Executable code stays strictly < $C000 (Port $25 RAM execution protection!)
;   - Enables 15 MHz on TI-83+ SE / TI-84+ / TI-84+ SE; restores 6 MHz on exit
;   - Disables APD during play; restores apdAble & EI cleanly on exit
;   - 15 MHz-safe T6A04 LCD fastCopy (`_ti84_lcd_present`)
;   - Direct Port $01 keypad matrix scanner (`_ti84_hw_poll_raw`)
;   - Real TI-OS AppVar loader (`_ti84_cndata_read`) using bcall(_ChkFindSym) +
;     bcall(_FlashToRam) — works seamlessly whether CNDATA is in Flash Archive or RAM!
;   - Real TI-OS Save AppVar load/save (`_ti84_save_load`, `_ti84_save_store`)
;   - Optional 1-bit link-port audio click/tone (`_ti84_beep`) on Port $00
; ============================================================================

        .module crt0_ti84
        .globl  _main
        .globl  _ti84_lcd_present
        .globl  _ti84_hw_poll_raw
        .globl  _ti84_cndata_init
        .globl  _ti84_cndata_read
        .globl  _ti84_save_load
        .globl  _ti84_save_store
        .globl  _ti84_beep
        .globl  _ti84_delay_ms
        .globl  _ti84_entropy16
        .globl  _ti84_xorshift16
        .globl  _memset
        .globl  _memcpy
        .globl  _k_fb_set_px
        .globl  _k_fb_blit_tile
        .globl  _ti84_blit_bytes
        .globl  l__BSS
        .globl  s__BSS
        .globl  l__DATA
        .globl  s__DATA

; --- TI-83+/84+ System RAM & ROM Equates ---
plotSScreen     = 0x9340        ; 768 B LCD framebuffer
OP1             = 0x8478        ; 11 B TI-OS variable name register
iyFlags         = 0x89F0
apdFlags        = 0x08
apdAble         = 2
apdRunning      = 3

; TI-OS bcall IDs (invoked via RST 0x28 + .dw id)
_ChkFindSym     = 0x42F1
_InsertMem      = 0x42F7
_EnoughMem      = 0x42FD
_DelMem         = 0x4357
_CreateAppVar   = 0x4E6A
_DelVarArc      = 0x4FC6
_Arc_Unarc      = 0x4FD8
_FlashToRam     = 0x5017

; Scratch bytes at end of textShadow ($8578..$857F) for AppVar handle + saved SP
cndataPage      = 0x8578        ; 1 B: 0 = RAM, >0 = Flash page
cndataPtr       = 0x8579        ; 2 B: pointer to first payload byte (past 2B length)
savedSP         = 0x857B        ; 2 B: TI-OS SP saved at entry
ovAllocFlag     = 0x857D        ; 1 B: 1 if _InsertMem reserved $AF80..$BFFF
rfPage          = 0x857E        ; 1 B: active Flash page during Port $06 LDIR read

        .area   _HEADER (ABS)
        .org    0x9D95

start:
        di
        ld      (savedSP), sp
        ld      iy, #iyFlags
        res     apdAble, apdFlags(iy)
        res     apdRunning, apdFlags(iy)

        ; Switch to 15 MHz on TI-83+ SE / TI-84+ / TI-84+ SE
        in      a, (0x02)
        rla
        jr      nc, skip_fast
        ld      a, #0x01
        out     (0x20), a
skip_fast:

        ; Zero _DATA and _BSS areas (SDCC places uninitialized globals in _DATA!)
        ld      bc, #l__DATA
        ld      hl, #s__DATA
        call    zero_area
        ld      bc, #l__BSS
        ld      hl, #s__BSS
        call    zero_area
        jr      bss_done
zero_area:
        ld      a, b
        or      c
        ret     z
        ld      (hl), #0x00
        dec     bc
        ld      a, b
        or      c
        ret     z
        ld      d, h
        ld      e, l
        inc     de
        ldir
        ret
bss_done:

        call    alloc_ov_mem
        jr      c, exit_clean
        call    _main

exit_clean:
        call    free_ov_mem
        ; Wait for CLEAR ($FD bit 6) release so TI-OS doesn't eat a stray CLEAR
wait_clear_rel:
        ld      a, #0xFD
        call    key_read_grp
        bit     6, a
        jr      z, wait_clear_rel

        ; Restore 6 MHz on SE hardware
        in      a, (0x02)
        rla
        jr      nc, skip_slow
        xor     a
        out     (0x20), a
skip_slow:

        ld      iy, #iyFlags
        set     apdAble, apdFlags(iy)
        ld      sp, (savedSP)
        ei
        ret

; ============================================================================
; void ti84_lcd_present(const Ti84FrameBuffer *fb)   [SDCC __sdcccall(1): HL = fb]
; 15 MHz-safe T6A04 fastCopy (96x64 = 12 cols x 64 rows)
; ============================================================================
        .area   _CODE

; Reserve 4,224 B ($1080) at $AF80..$BFFF via TI-OS _EnoughMem + _InsertMem
; so CAVENOIR.8xp stays ~4.5 KB (well under TI-OS 8,192 B Asm() limit!) and
; never overwrites user RAM variables above $AF80!
alloc_ov_mem:
        xor     a
        ld      (ovAllocFlag), a
        ld      hl, #0x1080             ; 4,224 B overlay window ($AF80..$BFFF)
        rst     0x28
        .dw     _EnoughMem
        ret     c                       ; Carry set = insufficient free RAM
        ld      hl, #0x1080
        ld      de, #0xAF80
        rst     0x28
        .dw     _InsertMem
        ld      a, #1
        ld      (ovAllocFlag), a
        or      a                       ; clear carry
        ret

free_ov_mem:
        ld      a, (ovAllocFlag)
        or      a
        ret     z
        xor     a
        ld      (ovAllocFlag), a
        ld      iy, #iyFlags
        ld      hl, #0xAF80             ; _DelMem: HL = addr, DE = size!
        ld      de, #0x1080
        rst     0x28
        .dw     _DelMem
        ret

_ti84_lcd_present::
        call    lcd_wait
        ld      a, #0x05                ; X auto-increment down column
        out     (0x10), a
        ld      c, #0x20                ; LCD column 0 ($20..$2B)
fc_col:
        call    lcd_wait
        ld      a, #0x80                ; row 0
        out     (0x10), a
        call    lcd_wait
        ld      a, c
        out     (0x10), a
        push    hl
        ld      de, #12
        ld      b, #64
fc_row:
        call    lcd_wait
        ld      a, (hl)
        out     (0x11), a
        add     hl, de
        djnz    fc_row
        pop     hl
        inc     hl
        inc     c
        ld      a, c
        cp      #0x2C
        jr      nz, fc_col
        ret

lcd_wait:
        push    af
lw_loop:
        in      a, (0x10)
        rla
        jr      c, lw_loop
        pop     af
        ret

; 15 MHz-safe Port $01 keypad group read: A = group mask -> returns A = key bits
; Waits ~12 us (~182 T-states @ 15 MHz) so the TI-84+ SE keypad matrix settles cleanly!
key_read_grp:
        push    af
        ld      a, #0xFF
        out     (0x01), a
        pop     af
        out     (0x01), a
        ld      b, #14                  ; 14 * 13 = 182 T-states (~12.1 us @ 15 MHz)
krg_wait:
        djnz    krg_wait
        in      a, (0x01)
        ret

; ============================================================================
; uint16_t ti84_hw_poll_raw(void)   [returns DE: L = action bits, H = exit_req]
;   L bits: 0=DOWN, 1=LEFT, 2=RIGHT, 3=UP, 4=A(2ND), 5=B(ALPHA), 6=START(ENTER), 7=SELECT(MODE)
;   H bit0: 1 if CLEAR pressed
; ============================================================================
_ti84_hw_poll_raw::
        ; Group $FE: arrows (bit0=D, bit1=L, bit2=R, bit3=U)
        ld      a, #0xFE
        call    key_read_grp
        cpl
        and     #0x0F
        ld      e, a                    ; E = low nibble (D, L, R, U)
        ld      d, #0x00                ; D = exit_req

        ; Group $BF: bit5=2ND (A), bit6=MODE (SELECT)
        ld      a, #0xBF
        call    key_read_grp
        bit     5, a
        jr      nz, no_2nd
        set     4, e
no_2nd:
        bit     6, a
        jr      nz, no_mode
        set     7, e
no_mode:

        ; Group $DF: bit7=ALPHA (B)
        ld      a, #0xDF
        call    key_read_grp
        bit     7, a
        jr      nz, no_alpha
        set     5, e
no_alpha:

        ; Group $FD: bit0=ENTER (START), bit6=CLEAR (exit_req)
        ld      a, #0xFD
        call    key_read_grp
        bit     0, a
        jr      nz, no_enter
        set     6, e
no_enter:
        bit     6, a
        jr      nz, no_clear
        ld      d, #0x01
no_clear:
        ret

; ============================================================================
; uint8_t ti84_cndata_init(void)   [returns A: 1 if CNDATA AppVar found, 0 if missing]
; Locates AppVar "CNDATA" in RAM or Flash Archive and caches (page, payload_ptr).
; ============================================================================
find_sym_hl:
        ld      de, #OP1
        ld      bc, #9
        ldir
        rst     0x28
        .dw     _ChkFindSym
        ret

_ti84_cndata_init::
        ld      hl, #str_cndata_name
        call    find_sym_hl
        jr      c, cndata_missing
        ; On TI-OS: B = 0 if in RAM (DE -> 2B size + data), B > 0 if in Flash Archive
        ld      a, b
        ld      (cndataPage), a
        or      a
        jr      nz, cndata_archived
        ; Unarchived RAM AppVar: skip 2-byte size prefix
        inc     de
        inc     de
        ld      (cndataPtr), de
        ld      a, #1
        ret
cndata_archived:
        ; Archived Flash AppVar: DE points to VAT entry header in Flash page B.
        ; Skip 9-byte fixed header + name length byte + name bytes + 2-byte size prefix.
        ; Read name length byte at (page B, DE + 9) via FlashToRam into OP1!
        ex      de, hl
        ld      de, #9
        add     hl, de
        call    norm_flash_hl
        push    bc
        push    hl
        ld      a, b                    ; A = normalized Flash page (may have incremented across $8000!)
        ld      de, #OP1
        ld      bc, #1
        rst     0x28
        .dw     _FlashToRam
        pop     hl
        pop     bc
        ld      a, (OP1)                ; name length (6 for "CNDATA")
        add     a, #3                   ; +1 len byte + 2 size bytes
        ld      e, a
        ld      d, #0
        add     hl, de
        call    norm_flash_hl
        ld      a, b
        ld      (cndataPage), a
        ld      (cndataPtr), hl
        ld      a, #1
        ret
cndata_missing:
        xor     a
        ret

; Normalize Flash address HL in page B when HL >= $8000 -> wrap to $4000, inc B
norm_flash_hl:
        ld      a, h
        cp      #0x80
        ret     c
        sub     #0x40
        ld      h, a
        inc     b
        ret

; ============================================================================
; void ti84_cndata_read(uint16_t offset, uint8_t *dst, uint16_t len)
; SDCC __sdcccall(1): HL = offset, DE = dst, stack[+2] = len
; Reads `len` bytes from CNDATA AppVar at `offset` into RAM `dst` (handles RAM or Flash!).
; ============================================================================
_ti84_cndata_read::
        pop     iy                      ; IY = return address (temp)
        pop     bc                      ; BC = len (callee-cleanup per SDCC __sdcccall(1)!)
        push    iy                      ; push return address back
        ld      iy, #iyFlags            ; restore TI-OS IY before any bcall!
        ld      a, b
        or      c
        ret     z
        push    de                      ; save dst
        ld      de, (cndataPtr)
        add     hl, de                  ; HL = base + offset (sets Carry if >= $10000!)
        ld      a, (cndataPage)
        or      a
        jr      nz, read_from_flash
        ; RAM copy: HL = src, pop DE = dst, BC = len
        pop     de
        ldir
        ret
read_from_flash:
        ; Carry-safe multi-page Flash normalization (handles CNDATA up to 64 KB across any page boundary!)
        ld      d, a                    ; D = current Flash page
        jr      nc, rf_norm_loop        ; if add hl, de wrapped past $FFFF:
        ; Wrapped by $10000 = 4 Flash pages ($4000 each), restore HL into $4000+ range
        inc     d
        inc     d
        inc     d
        inc     d
rf_norm_loop:
        ld      a, h
        cp      #0x40
        jr      nc, rf_chk_hi
        add     a, #0x40
        ld      h, a
        dec     d
        jr      rf_norm_loop
rf_chk_hi:
        cp      #0x80
        jr      c, rf_page_ok
        sub     #0x40
        ld      h, a
        inc     d
        jr      rf_norm_loop
rf_page_ok:
        ; Direct Port $06 Bank 1 ($4000..$7FFF) Flash LDIR (~10x-100x faster than bcall _FlashToRam!)
        ; Safe because DI is set, code executes in Bank 2 ($9D95..$BFFF), and Port $06 is restored!
        ld      a, d
        ld      (rfPage), a             ; active Flash page
        pop     de                      ; DE = RAM dst
        in      a, (0x06)
        push    af                      ; save original TI-OS Bank 1 page
rf_chunk_loop:
        ld      a, (rfPage)
        out     (0x06), a               ; map Flash page into $4000..$7FFF
        push    hl                      ; save src ($4000..$7FFF)
        xor     a                       ; avail = $8000 - HL (1..$4000)
        sub     l
        ld      l, a
        ld      a, #0x80
        sbc     a, h
        ld      h, a                    ; HL = avail
        or      a
        sbc     hl, bc                  ; avail - remaining BC
        jr      nc, rf_last_chunk       ; avail >= BC -> copy all BC in one burst!
        add     hl, bc                  ; HL = avail
        push    bc                      ; save total BC
        ld      b, h
        ld      c, l                    ; BC = avail (bytes to end of this page)
        pop     hl                      ; HL = total BC
        or      a
        sbc     hl, bc                  ; HL = next_rem = total BC - avail (> 0)
        ex      (sp), hl                ; stack top = next_rem, HL = saved src
        ldir                            ; copy to end of page ($8000)
        pop     bc                      ; BC = next_rem
        ld      hl, #0x4000             ; wrap src to start of next Flash page
        ld      a, (rfPage)
        inc     a
        ld      (rfPage), a
        jr      rf_chunk_loop
rf_last_chunk:
        pop     hl                      ; restore src
        ldir                            ; copy remaining BC bytes at 21 T-states/byte!
        pop     af
        out     (0x06), a               ; restore original TI-OS Bank 1 page
        ret

; ============================================================================
; uint8_t ti84_save_load(uint8_t *buf, uint16_t len) [HL = buf, DE = len -> A=1/0]
; Loads save data from AppVar "CNSAVE" if present.
; ============================================================================
_ti84_save_load::
        push    hl                      ; save buf
        push    de                      ; save len
        ld      hl, #str_cnsave_name
        call    find_sym_hl
        jr      c, save_not_found
        ld      a, b
        or      a
        jr      nz, save_not_found      ; CNSAVE is kept unarchived in RAM for instant write
        ; DE -> 2-byte size + data
        ex      de, hl
        inc     hl
        inc     hl                      ; HL = src data
        pop     bc                      ; BC = len
        pop     de                      ; DE = buf
        ldir
        ld      a, #1
        ret
save_not_found:
        pop     de
        pop     hl
        xor     a
        ret

; ============================================================================
; void ti84_save_store(const uint8_t *buf, uint16_t len) [HL = buf, DE = len]
; Writes/updates AppVar "CNSAVE" in RAM.
; ============================================================================
_ti84_save_store::
        push    hl                      ; save src buf
        push    de                      ; save len
        ld      hl, #str_cnsave_name
        call    find_sym_hl
        jr      c, save_create
        ; Delete existing CNSAVE before recreating cleanly
        rst     0x28
        .dw     _DelVarArc
        ld      hl, #str_cnsave_name
        ld      de, #OP1
        ld      bc, #9
        ldir
save_create:
        pop     hl                      ; HL = len
        push    hl
        rst     0x28
        .dw     _CreateAppVar           ; returns DE -> 2B size + data
        inc     de
        inc     de
        pop     bc                      ; BC = len
        pop     hl                      ; HL = src buf
        ldir
        ret

; ============================================================================
; void ti84_beep(uint8_t period, uint8_t cycles) [A = period, L = cycles]
; Short 1-bit click/tone on TI-84 Plus 2.5mm I/O link port (Port $00).
; ============================================================================
_ti84_beep::
        ld      d, a                    ; D = half-period
        ld      e, l                    ; E = cycles
        or      a
        ret     z
        ld      a, e
        or      a
        ret     z
beep_loop:
        ld      a, #0x03                ; ring+tip high
        out     (0x00), a
        ld      b, d
b_wait1:
        djnz    b_wait1
        xor     a                       ; ring+tip low
        out     (0x00), a
        ld      b, d
b_wait2:
        djnz    b_wait2
        dec     e
        jr      nz, beep_loop
        ret

; ============================================================================
; void ti84_delay_ms(uint8_t ms) [A = approx ms @ 15 MHz]
; ============================================================================
_ti84_delay_ms::
        or      a
        ret     z
        ld      d, a
dly_outer:
        ld      bc, #577                ; 577 * 26 T-states = 15,002 T-states = 1.000 ms @ 15 MHz!
dly_inner:
        dec     bc
        ld      a, b
        or      c
        jr      nz, dly_inner
        dec     d
        jr      nz, dly_outer
        ret

; ============================================================================
; uint16_t ti84_entropy16(void) [returns DE = TI-84 RTC ($45/$46) ^ Z80 R]
; Read-only hardware entropy: live 1-second RTC counter + 7-bit Z80 refresh!
; ============================================================================
_ti84_entropy16::
        in      a, (0x45)               ; TI-84+ / SE RTC seconds LSB
        ld      e, a
        in      a, (0x46)               ; TI-84+ / SE RTC seconds byte 1
        ld      d, a
        ld      a, r                    ; Z80 instruction-fetch refresh counter
        xor     e
        ld      e, a
        ret

; uint16_t ti84_xorshift16(uint16_t x) [HL = x -> DE = next x, period 65,535]
_ti84_xorshift16::
        ld      a, h
        or      l
        jr      nz, xs_nz
        ld      hl, #0xACE1
xs_nz:
        ld      a, h
        rra
        ld      a, l
        rra
        ld      e, a
        ld      a, #0
        rra
        xor     l
        ld      l, a
        ld      a, h
        xor     e
        ld      h, a
        ld      a, h
        srl     a
        xor     l
        ld      l, a
        ld      a, h
        xor     l
        ld      d, a
        ld      e, l
        ret

; ============================================================================
; Fast Z80 ASM primitives (SDCC __sdcccall(1)) — smaller & 5x-15x faster!
; ============================================================================
; void *memset(void *dst, int c, size_t n) [HL=dst, E=c, stack[+2]=n -> DE=dst]
_memset::
        pop     iy
        pop     bc
        push    iy
        ld      iy, #iyFlags
        push    hl
        ld      a, b
        or      c
        jr      z, ms_done
        ld      (hl), e
        dec     bc
        ld      a, b
        or      c
        jr      z, ms_done
        ld      d, h
        ld      e, l
        inc     de
        ldir
ms_done:
        pop     de
        ret

; void *memcpy(void *dst, const void *src, size_t n) [HL=dst, DE=src, stack[+2]=n -> DE=dst]
_memcpy::
        pop     iy
        pop     bc
        push    iy
        ld      iy, #iyFlags
        push    hl
        ld      a, b
        or      c
        jr      z, mc_done
        ex      de, hl
        ldir
mc_done:
        pop     de
        ret

; void k_fb_blit_tile(uint8_t col, uint8_t row, const uint8_t *tile8) [A=col, L=row, stack[+2]=tile8]
_k_fb_blit_tile::
        ld      c, a
        ld      a, l
        add     a, l
        add     a, l                    ; A = row * 3 (0..21)
        ld      l, a
        ld      h, #0
        add     hl, hl                  ; *6
        add     hl, hl                  ; *12
        add     hl, hl                  ; *24
        add     hl, hl                  ; *48
        add     hl, hl                  ; *96
        ld      b, #0
        add     hl, bc                  ; + col
        ld      de, #plotSScreen
        add     hl, de
        ex      de, hl                  ; DE = &plotSScreen[row*96 + col]
        pop     iy
        pop     hl                      ; HL = tile8 (callee cleanup)
        push    iy
        ld      iy, #iyFlags
        ld      b, #8
bt_row:
        ld      a, (hl)
        ld      (de), a
        inc     hl
        ld      a, e
        add     a, #12
        ld      e, a
        jr      nc, bt_nc
        inc     d
bt_nc:
        djnz    bt_row
        ret

; void k_fb_set_px(uint8_t x, uint8_t y, uint8_t ink) [A=x, L=y, stack[+2]=ink (1B callee cleanup)]
_k_fb_set_px::
        ld      c, a
        cp      #96
        jr      nc, spx_ret
        ld      a, l
        cp      #64
        jr      nc, spx_ret
        ld      h, #0
        add     hl, hl
        add     hl, hl
        ld      d, h
        ld      e, l
        add     hl, hl
        add     hl, de                  ; HL = y * 12
        ld      a, c
        rrca
        rrca
        rrca
        and     #0x1F
        ld      e, a
        ld      d, #0
        add     hl, de
        ld      de, #plotSScreen
        add     hl, de
        ld      a, c
        and     #7
        ld      de, #px_masks
        add     a, e
        ld      e, a
        jr      nc, spx_mnc
        inc     d
spx_mnc:
        ld      a, (de)
        ld      b, a
        push    hl
        ld      hl, #4
        add     hl, sp
        ld      a, (hl)
        pop     hl
        or      a
        jr      z, spx_clr
        ld      a, (hl)
        or      b
        ld      (hl), a
        jr      spx_ret
spx_clr:
        ld      a, b
        cpl
        and     (hl)
        ld      (hl), a
spx_ret:
        pop     hl
        inc     sp
        jp      (hl)
px_masks:
        .db     0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01

; void ti84_blit_bytes(uint8_t *dst, const uint8_t *src, uint8_t stride, uint8_t h, uint8_t or_mode)
; SDCC __sdcccall(1): HL=dst, DE=src, stack[+2]=stride, [+3]=h, [+4]=or_mode (3B callee cleanup!)
_ti84_blit_bytes::
        push    ix
        ld      ix, #0
        add     ix, sp
        ; IX+4 = stride, IX+5 = h, IX+6 = or_mode; HL = dst, DE = src
        ld      c, 5(ix)                ; C = h (rows)
bb_row:
        ld      a, c
        or      a
        jr      z, bb_done
        push    hl                      ; save row start dst
        ld      b, 4(ix)                ; B = stride (bytes/row)
bb_col:
        ld      a, (de)                 ; src byte
        inc     de
        bit     0, 6(ix)                ; or_mode?
        jr      z, bb_store
        or      (hl)
bb_store:
        ld      (hl), a
        inc     hl
        djnz    bb_col
        pop     hl
        push    bc
        ld      bc, #12
        add     hl, bc
        pop     bc
        dec     c
        jr      bb_row
bb_done:
        pop     ix
        pop     hl                      ; ret addr
        inc     sp                      ; clean 3 bytes of stack args
        inc     sp
        inc     sp
        jp      (hl)

; AppVar name headers (type 0x15 = AppVarObj)
str_cndata_name:
        .db     0x15, 'C', 'N', 'D', 'A', 'T', 'A', 0x00, 0x00
str_cnsave_name:
        .db     0x15, 'C', 'N', 'S', 'A', 'V', 'E', 0x00, 0x00

        .area   _GSINIT
        .area   _GSFINAL
        .area   _CONST
        .area   _DATA
        .area   _BSS
