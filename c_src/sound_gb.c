/*
 * Cave Noire — Konami Bank 7 Sound Engine Port (c_src/sound_gb.c)
 *
 * Compiled into ROM Bank 15 (-Wf-bo15). Drives the Game Boy APU registers
 * ($FF10-$FF26, Wave RAM $FF30-$FF3F) directly from Cave Noire's verbatim
 * Bank 7 bytecode and tables ($4CE6-$7CEE) via Bank-0 read helpers.
 *
 * Channel layout (matching ASM $D080..$D680):
 *   ch 0 : SFX Pulse 1 (rNR10-rNR14, reg_off 0)
 *   ch 1 : SFX Pulse 2 (rNR20-rNR24, reg_off 5)
 *   ch 2 : SFX Noise   (rNR40-rNR44, reg_off 15)
 *   ch 3 : BGM Pulse 1 (rNR10-rNR14, reg_off 0, masked by ch 0)
 *   ch 4 : BGM Pulse 2 (rNR20-rNR24, reg_off 5, masked by ch 1)
 *   ch 5 : BGM Wave    (rNR30-rNR34, reg_off 10 + $FF30-$FF3F)
 *   ch 6 : BGM Perc    (maps note nibble via $531C -> sound_driver_play)
 */

#include <gb/gb.h>
#include <stdint.h>
#include <string.h>
#include "sound_gb.h"
#include "anim_gb.h"

typedef struct {
    uint8_t  id;               /* +$80: active sound ID (0 = inactive) */
    uint8_t  prio;             /* +$81: priority */
    uint16_t ptr;              /* +$82/$83: Bank 7 GB bytecode address */
    uint8_t  timer;            /* +$84: frames remaining on current note */
    uint8_t  flags1;           /* +$85: bit0=gate_rel, bit1=pan_alt, bit3=vib_neg, bit4=duty_mod, bit6=force_wr, bit7=rest */
    uint8_t  flags2;           /* +$86: bit0=env_trig, bit1=env_hold, bit4=raw_sfx_active, bit5=raw_sfx, bit7=vib_delay */
    uint8_t  loop1_cnt;        /* +$87 */
    uint8_t  loop2_cnt;        /* +$88 */
    uint8_t  vib_id;           /* +$89 */
    int8_t   transpose;        /* +$8A */
    uint8_t  atten;            /* +$8B: volume attenuation */
    uint16_t vib_delta;        /* +$8C/$8D */
    uint8_t  vib_loop_cnt;     /* +$8E */
    uint8_t  env_loop_cnt;     /* +$8F */
    uint8_t  ctrl_flags;       /* +$90: bit0=loop1, bit1=loop2, bit2=sub, bit3=inf */
    uint8_t  len_unit;         /* +$91 */
    uint8_t  octave;           /* +$92 */
    uint16_t freq;             /* +$93/$94 */
    uint8_t  vol;              /* +$97 */
    uint8_t  duty;             /* +$98 */
    uint8_t  env_reg;          /* +$99 */
    uint8_t  gate;             /* +$9A */
    uint8_t  gate_cnt;         /* +$9B */
    uint8_t  vib_cnt;          /* +$9C */
    uint8_t  vib_reload;       /* +$9D */
    uint8_t  wave_cnt;         /* +$9E */
    uint8_t  wave_reload;      /* +$9F */
    uint8_t  vol_out;          /* +$A1 */
    uint16_t loop1_ptr;        /* +$A2 */
    uint16_t loop2_ptr;        /* +$A4 */
    uint16_t call_ret;         /* +$A6 */
    uint16_t inf_ptr;          /* +$A8 */
    uint16_t vib_base;         /* +$AA */
    uint8_t  vib_idx;          /* +$AC */
    uint8_t  vib_mark;         /* +$AD */
    uint8_t  vib_scale;        /* +$AE */
    uint8_t  vib_delay_unit;   /* +$AF */
    uint8_t  vib_delay_reload; /* +$B0 */
    uint8_t  vib_delay_cnt;    /* +$B1 */
    uint8_t  env_id;           /* +$B2 */
    uint8_t  env_cnt;          /* +$B3 */
    uint8_t  env_reload;       /* +$B4 */
    uint8_t  env_val;          /* +$B5 */
    uint16_t env_base;         /* +$B6 */
    uint8_t  env_idx;          /* +$B8 */
    uint8_t  env_mark;         /* +$B9 */
    uint8_t  duty_cnt;         /* +$BA */
    uint8_t  duty_alt;         /* +$BB */
    uint8_t  duty_delay;       /* +$BC */
    uint8_t  pan;              /* +$BD */
    uint8_t  sfx_loop_cnt;     /* +$BF */
    uint16_t sfx_loop_ptr;     /* +$C0 */
    uint8_t  sfx_vol_acc;      /* +$C2 */
    uint16_t sfx_freq_acc;     /* +$C3/$C4 */
    uint8_t  sfx_flags;        /* +$C5: bit0=vol_sub, bit1=freq_sub */
} SndChan;

static SndChan g_ch[7];
static uint8_t g_shadow_nr[20]; /* Mirrors $FF10..$FF23 ($D1C6..$D1D9) */
static uint8_t g_nr51_shadow;   /* $D0D0 */
static uint8_t g_tempo_inc;     /* $D0CC */
static uint8_t g_tempo_acc;     /* $D0CD */
static uint8_t g_tempo_skip;    /* $D0CE */
uint8_t g_snd_fade_rate;        /* $C03D: 5-step BGM fade rate (0 = inactive) */
static uint8_t g_fade_cnt;      /* $D0DA: ticks elapsed in current fade step */
static uint8_t g_fade_step;     /* $D0DB: fade attenuation step (0..5) */
static uint8_t g_delayed_sfx;   /* Deferred SFX ID (for simultaneous combat retal) */
static uint8_t g_delayed_ticks; /* 64 Hz ticks until g_delayed_sfx fires */
static uint8_t g_crumble_idx;   /* 0..79 flat index of active $0F tile, or 0xFF if none */

/* Fast pointer table avoids 16-bit software multiply for g_ch[ci] in 64 Hz ISR */
static SndChan * const CH_PTR[7] = {
    &g_ch[0], &g_ch[1], &g_ch[2], &g_ch[3], &g_ch[4], &g_ch[5], &g_ch[6]
};

/* Channel -> APU register base offset from $FF10 (Bank 7 $498C). */
static const uint8_t CH_REG_OFF[7] = { 0u, 5u, 15u, 0u, 5u, 10u, 15u };

/* Channel -> NR51 pan mask (Bank 7 $44C2). */
static const uint8_t CH_PAN_MASK[7] = { 0x11u, 0x22u, 0x88u, 0x11u, 0x22u, 0x44u, 0x88u };

static uint8_t ch_is_masked(uint8_t ci) {
    if (ci == 3u && g_ch[0].id != 0u) return 1u;
    if (ci == 4u && g_ch[1].id != 0u) return 1u;
    return 0u;
}

static void apu_write_reg(uint8_t ci, uint8_t reg_idx, uint8_t val) {
    uint8_t off;
    if (ch_is_masked(ci)) {
        return;
    }
    off = (uint8_t)(CH_REG_OFF[ci] + reg_idx);
    if (off >= 20u) {
        return;
    }
    if ((CH_PTR[ci]->flags1 & 0x40u) != 0u || g_shadow_nr[off] != val) {
        g_shadow_nr[off] = val;
        *(volatile uint8_t *)(0xFF10u + off) = val;
    }
}

static void apu_trigger_ch(uint8_t ci) {
    uint8_t off;
    if (ch_is_masked(ci)) {
        return;
    }
    off = (uint8_t)(CH_REG_OFF[ci] + 4u);
    if (off < 20u) {
        *(volatile uint8_t *)(0xFF10u + off) = (uint8_t)(g_shadow_nr[off] | 0x80u);
    }
}

static void apply_pan(uint8_t ci) {
    uint8_t mask = CH_PAN_MASK[ci];
    if (ch_is_masked(ci)) {
        return;
    }
    g_nr51_shadow = (uint8_t)((g_nr51_shadow & (uint8_t)~mask) | (CH_PTR[ci]->pan & mask));
    NR51_REG = g_nr51_shadow;
}

static void apply_duty_or_wave(uint8_t ci) {
    if (CH_REG_OFF[ci] == 10u) {
        /* CH3 Wave channel: copy 16 bytes from Bank 7 word[$4D90 + duty*2] to $FF30 */
        uint16_t wave_ptr = snd_read_bank7_u16((uint16_t)(0x4D90u + ((uint16_t)CH_PTR[ci]->duty << 1)));
        NR30_REG = 0x00u;
        snd_copy_bank7_wave_ram(wave_ptr);
    } else {
        apu_write_reg(ci, 1u, (uint8_t)(CH_PTR[ci]->duty << 4));
    }
}

static void write_freq_regs(uint8_t ci, uint16_t f) {
    apu_write_reg(ci, 3u, (uint8_t)(f & 0xFFu));
    apu_write_reg(ci, 4u, (uint8_t)(f >> 8));
}

static void apply_freq_with_vib(uint8_t ci) {
    SndChan *c = CH_PTR[ci];
    uint16_t delta = ((c->flags2 & 0x80u) != 0u) ? 0u : c->vib_delta;
    uint16_t out_f = ((c->flags1 & 0x08u) != 0u)
        ? (uint16_t)(c->freq - delta)
        : (uint16_t)(c->freq + delta);
    write_freq_regs(ci, out_f);
}

static void step_vib_table(uint8_t ci) {
    SndChan *c = CH_PTR[ci];
    uint8_t guard = 8u;
    if (c->vib_id == 0u) {
        return;
    }
    while (guard--) {
        uint8_t b = snd_read_bank7_u8((uint16_t)(c->vib_base + c->vib_idx));
        if (b == 0xFBu) {
            c->vib_idx++;
            c->vib_mark = c->vib_idx;
            continue;
        }
        if (b == 0xFEu) {
            uint8_t lim = snd_read_bank7_u8((uint16_t)(c->vib_base + c->vib_idx + 1u));
            if (lim == c->vib_loop_cnt) {
                c->vib_loop_cnt = 0u;
                c->vib_idx = (uint8_t)(c->vib_idx + 2u);
                continue;
            }
            if (lim != 0xFFu) {
                c->vib_loop_cnt++;
            }
            c->vib_idx = c->vib_mark;
            continue;
        }
        if (b == 0xFFu) {
            return;
        }
        c->vib_cnt    = (uint8_t)(b >> 4);
        c->vib_reload = c->vib_cnt;
        if ((b & 0x08u) != 0u) c->flags1 |= 0x08u;
        else                   c->flags1 &= (uint8_t)~0x08u;
        {
            uint8_t mag = (uint8_t)(b & 0x07u);
            uint8_t sc  = c->vib_scale;
            c->vib_delta = (sc == 0u) ? (uint16_t)mag : (uint16_t)((uint8_t)(mag * sc));
        }
        c->vib_idx++;
        return;
    }
}

static void step_env_table(uint8_t ci) {
    SndChan *c = CH_PTR[ci];
    uint8_t guard = 8u;
    if (c->env_id == 0u) {
        return;
    }
    while (guard--) {
        uint8_t b = snd_read_bank7_u8((uint16_t)(c->env_base + c->env_idx));
        if (b == 0xFBu) {
            c->env_idx++;
            c->env_mark = c->env_idx;
            continue;
        }
        if (b == 0xFEu) {
            uint8_t lim = snd_read_bank7_u8((uint16_t)(c->env_base + c->env_idx + 1u));
            if (lim == c->env_loop_cnt) {
                c->env_loop_cnt = 0u;
                c->env_idx = (uint8_t)(c->env_idx + 2u);
                continue;
            }
            if (lim != 0xFFu) {
                c->env_loop_cnt++;
            }
            c->env_idx = c->env_mark;
            continue;
        }
        if (b == 0xFFu) {
            c->flags2 |= 0x02u;
            return;
        }
        c->env_cnt    = (uint8_t)(b >> 4);
        c->env_reload = c->env_cnt;
        c->env_val    = (uint8_t)(b & 0x0Fu);
        c->env_idx++;
        return;
    }
}

static uint8_t compute_note_vol(uint8_t ci) {
    SndChan *c = CH_PTR[ci];
    c->flags1 &= (uint8_t)~0x40u;
    if (ci == 5u) {
        uint8_t v;
        uint8_t att = (uint8_t)(c->atten + (g_fade_step >> 1));
        g_shadow_nr[10] = 0x80u;
        NR30_REG = 0x80u;
        c->wave_cnt    = c->env_reg;
        c->wave_reload = c->env_reg;
        v = (uint8_t)(((c->vol & 0x0Fu) >> 1) & 0x03u);
        v = (uint8_t)(v + att);
        if (v >= 4u) v = 0u;
        c->vol_out = v;
        return (uint8_t)(v << 5);
    }
    {
        uint8_t att = c->atten;
        uint8_t v = (uint8_t)(c->vol & 0x0Fu);
        if (ci != 0u && ci != 1u) {
            att = (uint8_t)(att + g_fade_step);
        }
        v = (v >= att) ? (uint8_t)(v - att) : 0u;
        v = (uint8_t)(v << 4);
        c->vol_out = v;
        return v;
    }
}

static void init_channel_slot(uint8_t ci, uint8_t sound_id, uint8_t prio, uint16_t start_ptr) {
    SndChan *c = CH_PTR[ci];
    if (prio < c->prio) {
        return;
    }
    if (ci == 3u) {
        g_snd_fade_rate = 0u;
        g_fade_cnt   = 0u;
        g_fade_step  = 0u;
        g_tempo_inc  = 0u;
        g_tempo_acc  = 0u;
        g_tempo_skip = 0u;
    }
    memset(c, 0, sizeof(*c));
    c->id     = sound_id;
    c->prio   = prio;
    c->ptr    = start_ptr;
    c->timer  = 1u;
    c->flags1 = 0x40u;
    c->pan    = 0xFFu;
    if (snd_read_bank7_u8(start_ptr) == 0xE1u) {
        c->flags2 |= 0x30u; /* Raw SFX stream mode */
    }
}

void sound_driver_init(void) {
    memset(g_ch, 0, sizeof(g_ch));
    memset(g_shadow_nr, 0, sizeof(g_shadow_nr));
    g_nr51_shadow   = 0xFFu;
    g_tempo_inc     = 0u;
    g_tempo_acc     = 0u;
    g_tempo_skip    = 0u;
    g_snd_fade_rate = 0u;
    g_fade_cnt      = 0u;
    g_fade_step     = 0u;
    g_delayed_sfx   = 0u;
    g_delayed_ticks = 0u;
    g_crumble_idx   = 0xFFu;
    NR52_REG = 0x80u;
    NR51_REG = 0xFFu;
    NR50_REG = 0x77u;
}

void sound_driver_fade_out(uint8_t rate) {
    g_snd_fade_rate = rate;
    if (rate == 0u) {
        g_fade_cnt  = 0u;
        g_fade_step = 0u;
    }
}

void sound_driver_play(uint8_t sound_id) {
    uint16_t hdr_addr;
    uint8_t prio;
    uint8_t mask;
    uint16_t p;

    if (sound_id == 0u) {
        memset(g_ch, 0, sizeof(g_ch));
        memset(g_shadow_nr, 0, sizeof(g_shadow_nr));
        g_nr51_shadow   = 0xFFu;
        g_tempo_inc     = 0u;
        g_tempo_acc     = 0u;
        g_tempo_skip    = 0u;
        g_snd_fade_rate = 0u;
        g_fade_cnt      = 0u;
        g_fade_step     = 0u;
        g_delayed_sfx   = 0u;
        g_delayed_ticks = 0u;
        NR12_REG = 0x00u;
        NR22_REG = 0x00u;
        NR32_REG = 0x00u;
        NR30_REG = 0x00u;
        NR42_REG = 0x00u;
        NR51_REG = 0xFFu;
        return;
    }

    /* Bank 7 $4FB0 pointer table */
    hdr_addr = snd_read_bank7_u16((uint16_t)(0x4FB0u + ((uint16_t)sound_id << 1)));
    if (hdr_addr < 0x4CE6u || hdr_addr >= 0x7FE0u) {
        return;
    }
    prio = snd_read_bank7_u8(hdr_addr);
    mask = snd_read_bank7_u8((uint16_t)(hdr_addr + 1u));
    p    = (uint16_t)(hdr_addr + 2u);

    /* Bit order matches $4AE3-$4B0F:
     *   bit 0 -> ch 0 (SFX Pulse 1)
     *   bit 1 -> ch 1 (SFX Pulse 2)
     *   bit 2 -> ch 2 (SFX Noise)
     *   bit 3 -> ch 3 (BGM Pulse 1)
     *   bit 4 -> ch 4 (BGM Pulse 2)
     *   bit 5 -> ch 5 (BGM Wave)
     *   bit 6 -> ch 6 (BGM Perc)
     */
    if ((mask & 0x01u) != 0u) {
        uint16_t sp = snd_read_bank7_u16(p);
        p += 2u;
        if (prio >= g_ch[0].prio) {
            NR10_REG = 0x08u;
            g_shadow_nr[0] = 0x08u;
            g_nr51_shadow |= 0x11u;
            init_channel_slot(0u, sound_id, prio, sp);
        } else {
            return;
        }
    }
    if ((mask & 0x02u) != 0u) {
        uint16_t sp = snd_read_bank7_u16(p);
        p += 2u;
        g_nr51_shadow |= 0x22u;
        init_channel_slot(1u, sound_id, prio, sp);
    }
    if ((mask & 0x04u) != 0u) {
        uint16_t sp = snd_read_bank7_u16(p);
        p += 2u;
        if (prio >= g_ch[2].prio) {
            g_nr51_shadow |= 0x88u;
            init_channel_slot(2u, sound_id, prio, sp);
        } else {
            return;
        }
    }
    if ((mask & 0x08u) != 0u) {
        uint16_t sp = snd_read_bank7_u16(p);
        p += 2u;
        if (g_ch[0].id == 0u) {
            NR10_REG = 0x08u;
            g_shadow_nr[0] = 0x08u;
        }
        g_nr51_shadow |= 0x11u;
        init_channel_slot(3u, sound_id, prio, sp);
    }
    if ((mask & 0x10u) != 0u) {
        uint16_t sp = snd_read_bank7_u16(p);
        p += 2u;
        g_nr51_shadow |= 0x22u;
        init_channel_slot(4u, sound_id, prio, sp);
    }
    if ((mask & 0x20u) != 0u) {
        uint16_t sp = snd_read_bank7_u16(p);
        p += 2u;
        g_nr51_shadow |= 0x44u;
        init_channel_slot(5u, sound_id, prio, sp);
    }
    if ((mask & 0x40u) != 0u) {
        uint16_t sp = snd_read_bank7_u16(p);
        p += 2u;
        g_nr51_shadow |= 0x88u;
        init_channel_slot(6u, sound_id, prio, sp);
    }
    NR51_REG = g_nr51_shadow;
}

static void end_channel(uint8_t ci) {
    SndChan *c = CH_PTR[ci];
    c->flags2 &= 0x0Fu;
    c->id   = 0u;
    c->prio = 0u;
    apu_write_reg(ci, 2u, 0x00u);
    if (ci == 5u) {
        g_shadow_nr[10] = 0x00u;
        NR30_REG = 0x00u;
        return;
    }
    if (ci == 0u) {
        g_shadow_nr[0] = 0x00u;
        NR10_REG = 0x00u;
        if (g_ch[3].id != 0u) {
            apply_duty_or_wave(3u);
            apply_pan(3u);
            write_freq_regs(3u, g_ch[3].freq);
        }
    } else if (ci == 1u) {
        if (g_ch[4].id != 0u) {
            apply_duty_or_wave(4u);
            apply_pan(4u);
            write_freq_regs(4u, g_ch[4].freq);
        }
    }
}

static void handle_e7_ef_cmd(uint8_t ci, uint8_t op, uint16_t *de, uint8_t raw_sfx) {
    SndChan *c = CH_PTR[ci];
    uint8_t arg = snd_read_bank7_u8(*de);

    switch (op) {
        case 0xE7u:
            c->len_unit = arg;
            (*de)++;
            break;
        case 0xE8u:
            c->env_reg = (uint8_t)(arg & 0x0Fu);
            c->gate    = (uint8_t)(arg >> 4);
            (*de)++;
            break;
        case 0xE9u:
            apu_write_reg(ci, 0u, arg);
            (*de)++;
            break;
        case 0xEAu: {
            uint8_t sub = (uint8_t)(arg >> 4);
            uint8_t lo  = (uint8_t)(arg & 0x0Fu);
            if (sub == 0u) {
                c->transpose = (int8_t)lo;
            } else if (sub == 1u) {
                c->transpose = (int8_t)(-(int8_t)lo);
            } else if (sub == 4u) {
                c->duty = lo;
                apply_duty_or_wave(ci);
            } else if (sub == 5u) {
                c->flags1 = (lo != 0u) ? (uint8_t)(lo | 0x02u) : (uint8_t)(lo & (uint8_t)~0x02u);
            }
            (*de)++;
            break;
        }
        case 0xEBu:
            if (raw_sfx) {
                /* Raw SFX loop start ($4A6A) */
                c->sfx_loop_cnt = 0u;
                c->sfx_vol_acc  = 0u;
                c->sfx_freq_acc = 0u;
                c->sfx_flags    = 0u;
                c->sfx_loop_ptr = *de;
                return;
            }
            c->vib_id = arg;
            if (arg == 0u) {
                c->vib_delta = 0u;
                (*de)++;
            } else {
                uint8_t p2 = snd_read_bank7_u8((uint16_t)(*de + 1u));
                uint8_t du = (uint8_t)(p2 >> 4);
                c->vib_delay_unit = du;
                if (du == 0u) {
                    c->flags2 &= (uint8_t)~0x80u;
                } else {
                    uint8_t tot = (uint8_t)(du * c->len_unit);
                    c->vib_delay_reload = tot;
                    c->vib_delay_cnt    = tot;
                }
                c->vib_scale = (uint8_t)(p2 & 0x0Fu);
                c->vib_base  = snd_read_bank7_u16((uint16_t)(0x5400u + ((uint16_t)(arg - 1u) << 1)));
                c->vib_loop_cnt = 0u;
                (*de) += 2u;
            }
            break;
        case 0xECu:
            if (raw_sfx) {
                /* Raw SFX loop end ($4A82): count, vol_delta, freq_delta */
                c->sfx_loop_cnt++;
                if (arg == c->sfx_loop_cnt) {
                    c->sfx_vol_acc  = 0u;
                    c->sfx_freq_acc = 0u;
                    (*de) += 3u;
                } else {
                    uint8_t vd = snd_read_bank7_u8((uint16_t)(*de + 1u));
                    uint8_t fd = snd_read_bank7_u8((uint16_t)(*de + 2u));
                    if ((vd & 0x80u) != 0u) c->sfx_flags |= 0x01u;
                    else                    c->sfx_flags &= (uint8_t)~0x01u;
                    c->sfx_vol_acc = (uint8_t)(c->sfx_vol_acc + (vd & 0x0Fu));
                    if ((fd & 0x80u) != 0u) c->sfx_flags |= 0x02u;
                    else                    c->sfx_flags &= (uint8_t)~0x02u;
                    c->sfx_freq_acc = (uint16_t)(c->sfx_freq_acc + (uint16_t)(fd & 0x7Fu));
                    *de = c->sfx_loop_ptr;
                }
                return;
            }
            c->env_id = arg;
            if (arg != 0u) {
                c->env_base     = snd_read_bank7_u16((uint16_t)(0x4E30u + ((uint16_t)(arg - 1u) << 1)));
                c->env_loop_cnt = 0u;
            }
            (*de)++;
            break;
        case 0xEDu:
            if (arg == 0u) {
                c->flags1 &= (uint8_t)~0x10u;
            } else {
                c->flags1    |= 0x10u;
                c->duty_alt   = (uint8_t)(arg & 0x0Fu);
                c->duty_delay = (uint8_t)(arg >> 4);
            }
            (*de)++;
            break;
        case 0xEEu:
            g_tempo_inc = arg;
            (*de)++;
            break;
        case 0xEFu:
            if (ci != 6u) {
                c->pan = arg;
                apply_pan(ci);
                (*de)++;
            } else {
                (*de) += 2u;
            }
            break;
        default:
            (*de)++;
            break;
    }
}

static void step_channel(uint8_t ci) {
    SndChan *c = CH_PTR[ci];
    uint16_t de = c->ptr;
    uint8_t guard = 64u;

    /* Tick active note timer */
    c->timer--;
    if (c->timer != 0u) {
        if ((c->flags1 & 0x80u) != 0u || (c->flags2 & 0x10u) != 0u || ci == 2u || ci == 6u) {
            return;
        }
        /* Duty modulation */
        if ((c->flags1 & 0x10u) != 0u) {
            c->duty_cnt++;
            if (c->duty_cnt == c->duty_delay) {
                apply_duty_or_wave(ci);
            }
        }
        /* Gate release check */
        if (c->gate_cnt >= c->timer) {
            c->flags1 |= 0x01u;
        }
        /* Vibrato tick */
        if (c->vib_id != 0u) {
            if (c->vib_delay_unit == 0u || c->vib_delay_cnt == 0u || --c->vib_delay_cnt == 0u) {
                c->flags2 &= (uint8_t)~0x80u;
                if (--c->vib_cnt == 0u) {
                    c->vib_cnt = c->vib_reload;
                    step_vib_table(ci);
                    apply_freq_with_vib(ci);
                }
            }
        }
        /* Software envelope tick */
        if (c->env_id != 0u) {
            if (--c->env_cnt == 0u) {
                c->env_cnt = c->env_reload;
                c->flags2 = (uint8_t)((c->flags2 & (uint8_t)~0x02u) | 0x01u);
                step_env_table(ci);
                apply_freq_with_vib(ci);
            }
        }
        if (ci == 5u) {
            /* Wave channel stepped fade */
            if ((c->flags1 & 0x01u) != 0u) {
                if (c->env_reg == 0u) {
                    apu_write_reg(ci, 2u, 0x00u);
                } else if (--c->wave_cnt == 0u) {
                    c->wave_cnt = c->wave_reload;
                    if (c->vol_out != 0u) {
                        uint8_t v = (uint8_t)((c->vol_out + 1u) & 3u);
                        c->vol_out = v;
                        if (v != 0u) {
                            v = (uint8_t)(v + c->atten + (g_fade_step >> 1));
                            if (v >= 4u) v = 0u;
                            v = (uint8_t)(v << 5);
                        }
                        apu_write_reg(ci, 2u, v);
                    } else {
                        apu_write_reg(ci, 2u, 0x00u);
                    }
                }
            }
            return;
        }
        if (c->env_id != 0u) {
            c->vol = c->env_val;
            apu_write_reg(ci, 2u, (uint8_t)(c->env_val << 4));
            if ((c->flags2 & 0x01u) != 0u && (c->flags2 & 0x02u) == 0u) {
                c->flags2 &= (uint8_t)~0x01u;
                apu_trigger_ch(ci);
            }
        } else if (c->gate_cnt == c->timer) {
            apu_write_reg(ci, 2u, (uint8_t)(c->env_reg | c->vol_out));
            apu_trigger_ch(ci);
        }
        return;
    }

    /* Timer expired: fetch next bytecode event(s) until a note/rest/end */
    c->flags1 &= (uint8_t)~0x81u;
    if (ci == 5u) {
        g_shadow_nr[10] = 0x00u;
        NR30_REG = 0x00u;
    }

    while (guard--) {
        uint8_t op = snd_read_bank7_u8(de);

        /* Control opcodes $FB..$FF */
        if (op >= 0xFBu) {
            de++;
            if (op == 0xFBu) {
                if ((c->ctrl_flags & 0x01u) == 0u) {
                    c->ctrl_flags |= 0x01u;
                    c->loop1_ptr = de;
                } else {
                    uint8_t cnt = snd_read_bank7_u8(de);
                    c->loop1_cnt++;
                    if (c->loop1_cnt == cnt) {
                        c->loop1_cnt = 0u;
                        c->ctrl_flags &= (uint8_t)~0x01u;
                        de++;
                    } else {
                        de = c->loop1_ptr;
                    }
                }
                continue;
            }
            if (op == 0xFCu) {
                if ((c->ctrl_flags & 0x02u) == 0u) {
                    c->ctrl_flags |= 0x02u;
                    c->loop2_ptr = de;
                } else {
                    uint8_t cnt = snd_read_bank7_u8(de);
                    c->loop2_cnt++;
                    if (c->loop2_cnt == cnt) {
                        c->loop2_cnt = 0u;
                        c->ctrl_flags &= (uint8_t)~0x02u;
                        de++;
                    } else {
                        de = c->loop2_ptr;
                    }
                }
                continue;
            }
            if (op == 0xFDu) {
                if ((c->ctrl_flags & 0x04u) == 0u) {
                    uint16_t target = snd_read_bank7_u16(de);
                    c->ctrl_flags |= 0x04u;
                    c->call_ret = (uint16_t)(de + 2u);
                    de = target;
                } else {
                    c->ctrl_flags &= (uint8_t)~0x04u;
                    de = c->call_ret;
                }
                continue;
            }
            if (op == 0xFEu) {
                if ((c->ctrl_flags & 0x08u) == 0u) {
                    c->ctrl_flags |= 0x08u;
                    c->inf_ptr = de;
                } else {
                    de = c->inf_ptr;
                }
                continue;
            }
            /* 0xFF: End of channel */
            c->ptr = (uint16_t)(de - 1u);
            end_channel(ci);
            return;
        }

        /* Raw SFX mode ($4993) */
        if ((c->flags2 & 0x20u) != 0u) {
            c->gate_cnt = 0u;
            if (op == 0xE1u) {
                c->len_unit = snd_read_bank7_u8((uint16_t)(de + 1u));
                c->duty     = (uint8_t)(snd_read_bank7_u8((uint16_t)(de + 2u)) & 0x0Fu);
                apply_duty_or_wave(ci);
                apu_write_reg(ci, 0u, snd_read_bank7_u8((uint16_t)(de + 3u)));
                de += 4u;
                op = snd_read_bank7_u8(de);
            }
            if (op == 0x00u) {
                c->ptr    = (uint16_t)(de + 1u);
                c->flags1 = 0x80u;
                c->timer  = c->len_unit;
                apu_write_reg(ci, 2u, 0x00u);
                return;
            }
            if (op >= 0xFBu) {
                continue;
            }
            if (op >= 0xE7u && op < 0xF0u) {
                de++;
                handle_e7_ef_cmd(ci, op, &de, 1u);
                continue;
            }
            /* Raw 2-byte SFX note */
            {
                uint8_t b0 = op;
                uint8_t b1 = snd_read_bank7_u8((uint16_t)(de + 1u));
                uint16_t raw_f = (uint16_t)(((uint16_t)(b0 & 0x0Fu) << 8) | b1);
                uint16_t f_adj = ((c->sfx_flags & 0x02u) != 0u)
                    ? (uint16_t)(raw_f + (uint16_t)(~c->sfx_freq_acc))
                    : (uint16_t)(raw_f + c->sfx_freq_acc);
                uint8_t v_hi = (uint8_t)(b0 & 0xF0u);
                uint8_t v_d  = (uint8_t)(c->sfx_vol_acc << 4);
                uint8_t v_out = ((c->sfx_flags & 0x01u) != 0u)
                    ? (uint8_t)(v_hi - v_d)
                    : (uint8_t)(v_hi + v_d);

                apply_pan(ci);
                c->timer = c->len_unit;
                c->vol   = v_hi;
                write_freq_regs(ci, f_adj);
                c->ptr = (uint16_t)(de + 2u);
                apu_write_reg(ci, 2u, v_out);
                apu_trigger_ch(ci);
                return;
            }
        }

        /* Standard BGM/SFX opcodes */
        if (op == 0xE0u) {
            c->env_id = 0u;
            c->len_unit = snd_read_bank7_u8((uint16_t)(de + 1u));
            de += 2u;
            if (ci != 6u) {
                uint8_t b1 = snd_read_bank7_u8(de++);
                if (ci == 2u) {
                    c->env_reg = (uint8_t)(b1 & 0x0Fu);
                    c->vol     = (uint8_t)(b1 >> 4);
                    apu_write_reg(ci, 2u, b1);
                    apu_trigger_ch(ci);
                } else {
                    uint8_t b2 = snd_read_bank7_u8(de++);
                    c->vol     = (uint8_t)(b1 & 0x0Fu);
                    c->duty    = (uint8_t)(b1 >> 4);
                    apply_duty_or_wave(ci);
                    c->env_reg = (uint8_t)(b2 & 0x0Fu);
                    c->gate    = (uint8_t)(b2 >> 4);
                }
            }
            continue;
        }
        if (op >= 0xE1u && op <= 0xE6u) {
            c->octave = (uint8_t)((op & 0x0Fu) - 1u);
            de++;
            continue;
        }
        if (op >= 0xE7u && op <= 0xEFu) {
            de++;
            handle_e7_ef_cmd(ci, op, &de, 0u);
            continue;
        }
        if (op >= 0xF0u) {
            c->atten = (uint8_t)(op & 0x0Fu);
            if (ci == 2u) {
                uint8_t v = (uint8_t)(((c->vol & 0x0Fu) - c->atten) << 4);
                c->vol_out = v;
                apu_write_reg(ci, 2u, (uint8_t)(v | c->env_reg));
                apu_trigger_ch(ci);
            }
            de++;
            continue;
        }

        /* Note / Rest ($00..$DF) */
        if ((c->flags1 & 0x02u) != 0u && ci != 2u) {
            c->pan = (uint8_t)((c->pan >> 4) | (c->pan << 4));
            apply_pan(ci);
        }
        c->ptr = (uint16_t)(de + 1u);

        if (ci == 2u) {
            /* Noise channel raw polynomial counter */
            c->timer = c->len_unit;
            apu_write_reg(ci, 3u, op);
            apu_write_reg(ci, 4u, 0x80u);
            return;
        }

        /* Compute note duration */
        {
            uint8_t dur_n = (uint8_t)(op & 0x0Fu);
            c->timer = (dur_n == 0u)
                ? (uint8_t)((c->len_unit & 0x0Fu) << 4)
                : (uint8_t)(dur_n * c->len_unit);
        }
        if (c->vib_delay_unit != 0u) {
            c->flags2 |= 0x80u;
            c->vib_delay_cnt = c->vib_delay_reload;
        }
        if ((op & 0xF0u) == 0u) {
            /* Rest */
            c->flags1 |= 0xC0u;
            apu_write_reg(ci, 2u, 0x00u);
            return;
        }
        if (ci == 6u) {
            /* BGM percussion channel triggers mapped SFX */
            uint8_t idx = (uint8_t)((op >> 4) - 1u);
            uint8_t sfx = snd_read_bank7_u8((uint16_t)(0x531Cu + idx));
            sound_driver_play(sfx);
            return;
        }
        if (ci != 5u) {
            c->duty_cnt = 0u;
            if ((c->flags1 & 0x10u) != 0u) {
                apu_write_reg(ci, 1u, (uint8_t)(c->duty_alt << 4));
            }
        }
        /* Gate release counter */
        if (c->gate == 0x0Fu) {
            c->gate_cnt = (uint8_t)(c->timer - 1u);
        } else {
            c->gate_cnt = (uint8_t)(((uint16_t)c->timer * (uint16_t)c->gate) >> 4);
        }
        c->vib_loop_cnt = 0u;

        /* Lookup note frequency from Bank 7 $4CE6 table (85 entries: 0..84) */
        {
            int16_t note_idx = (int16_t)(c->octave * 12u) + (int16_t)((op >> 4) - 1u) + (int16_t)c->transpose;
            if (note_idx < 0) note_idx = 0;
            if (note_idx > 84) note_idx = 84;
            c->freq = snd_read_bank7_u16((uint16_t)(0x4CE6u + ((uint16_t)note_idx << 1)));
        }

        if (c->vib_id != 0u || c->env_id != 0u) {
            c->vib_idx = 0u;
            c->env_idx = 0u;
            step_vib_table(ci);
            step_env_table(ci);
        }
        apply_freq_with_vib(ci);
        if (c->env_id != 0u) {
            c->vol = c->env_val;
        }
        apu_write_reg(ci, 2u, compute_note_vol(ci));
        apu_trigger_ch(ci);
        return;
    }

    /* Safety clamp if a long non-note opcode chain ever exhausts guard */
    c->ptr = de;
    if (c->timer == 0u) {
        c->timer = 1u;
    }
}

/* Port of Bank 7 Call_007_4083 ($4083-$40C7): 5-step BGM fade-out */
static void tick_bgm_fade(void) {
    if (g_snd_fade_rate == 0u) {
        return;
    }
    g_fade_cnt++;
    if (g_fade_cnt != g_snd_fade_rate) {
        return;
    }
    g_fade_cnt = 0u;
    g_fade_step++;
    if (g_fade_step == 1u) {
        /* Jump_007_4c73: stop BGM percussion channel */
        memset(&g_ch[6], 0, sizeof(g_ch[6]));
        return;
    }
    if (g_fade_step == 5u) {
        g_snd_fade_rate = 0u;
        g_fade_cnt  = 0u;
        g_fade_step = 0u;
        if (g_ch[0].id == 0u) {
            NR12_REG = 0x00u;
            g_shadow_nr[2] = 0x00u;
        }
        if (g_ch[1].id == 0u) {
            NR22_REG = 0x00u;
            g_shadow_nr[7] = 0x00u;
        }
        NR32_REG = 0x00u;
        g_shadow_nr[12] = 0x00u;
        /* Jump_007_4c5f: clear BGM channels 3..5 */
        g_nr51_shadow = 0xFFu;
        memset(&g_ch[3], 0, sizeof(g_ch[3]));
        memset(&g_ch[4], 0, sizeof(g_ch[4]));
        memset(&g_ch[5], 0, sizeof(g_ch[5]));
    }
}

void sound_driver_update(void) {
    uint8_t ci;

    if (g_delayed_sfx != 0u) {
        if (g_delayed_ticks <= 1u) {
            uint8_t s = g_delayed_sfx;
            g_delayed_sfx   = 0u;
            g_delayed_ticks = 0u;
            sound_driver_play(s);
        } else {
            g_delayed_ticks--;
        }
    }

    tick_bgm_fade();

    /* Tempo accumulator ($40C8): skips BGM channels on carry */
    {
        uint8_t prev = g_tempo_acc;
        g_tempo_acc  = (uint8_t)(prev + g_tempo_inc);
        g_tempo_skip = (g_tempo_acc < prev) ? 1u : 0u;
    }

    {
        SndChan *c = g_ch;
        for (ci = 0u; ci < 7u; ci++, c++) {
            if (ci == 3u && g_tempo_skip != 0u) {
                break;
            }
            if (c->id != 0u) {
                step_channel(ci);
            }
        }
    }
}

/* -------------------------------------------------------------------------
 * Bank-15 Gameplay Audio Dispatch (Bank 0/1 Call_000_00d9 parity)
 * ------------------------------------------------------------------------- */

static const uint8_t DUNGEON_BGM_START[4] = {
    SND_BGM_DUNGEON_0, SND_BGM_DUNGEON_1, SND_BGM_DUNGEON_2, SND_BGM_DUNGEON_3
};

static const uint8_t DUNGEON_BGM_RESUME[4] = {
    SND_BGM_DUNGEON_0_RES, SND_BGM_DUNGEON_1_RES, SND_BGM_DUNGEON_2, SND_BGM_DUNGEON_3_RES
};

/* Bank 1 $65F4 (start) / $6600 (resume) active dungeon BGM selector */
static uint8_t select_dungeon_bgm(const GameModel *m, uint8_t resume) {
    if (m->dungeon.quest_complete != 0u) {
        return resume ? SND_BGM_EXIT_DOOR_RES : SND_BGM_EXIT_DOOR;
    }
    if (m->dungeon.is_dark_floor != 0u) {
        return resume ? SND_BGM_DARK_FLOOR_RES : SND_BGM_DARK_FLOOR;
    }
    return resume
        ? DUNGEON_BGM_RESUME[m->dungeon.theme_id & 3u]
        : DUNGEON_BGM_START[m->dungeon.theme_id & 3u];
}

/* Exact ASM Bank 1 $5B06/$5B0C player-hits-monster SFX tier lookup. */
void sound_play_player_hit_sfx(uint8_t dmg) {
    if (dmg == 0u) {
        sound_driver_play(SND_SFX_PLAYER_HIT_0);
    } else if (dmg < 5u) {
        sound_driver_play(SND_SFX_ATTACK);
    } else if (dmg < 12u) {
        sound_driver_play(SND_SFX_PLAYER_HIT_MD);
    } else {
        sound_driver_play(SND_SFX_PLAYER_HIT_LG);
    }
}

/* Exact ASM Bank 1 $5B23/$5B29 monster-hits-player SFX tier lookup. */
void sound_play_monster_hit_sfx(uint8_t dmg) {
    if (dmg == 0xFFu) {
        sound_driver_play(SND_SFX_PLAYER_POISON);
    } else if (dmg == 0u) {
        sound_driver_play(SND_SFX_MON_HIT_0);
    } else if (dmg < 6u) {
        sound_driver_play(SND_SFX_MON_HIT_SM);
    } else if (dmg < 12u) {
        sound_driver_play(SND_SFX_MON_HIT_MD);
    } else {
        sound_driver_play(SND_SFX_MON_HIT_LG);
    }
}

/* Exact ASM Bank 1 $5BBA-$5BC5 low-HP warning chimes (HP 1..3 -> 0x57/0x6E/0x6F). */
void sound_play_low_hp_sfx(uint8_t hp) {
    if (hp == 1u) {
        sound_driver_play(SND_SFX_LOW_HP_1);
    } else if (hp == 2u) {
        sound_driver_play(SND_SFX_LOW_HP_2);
    } else if (hp == 3u) {
        sound_driver_play(SND_SFX_LOW_HP_3);
    }
}

void sound_play_dungeon_bgm(const GameModel *m, uint8_t resume) {
    if (m->ui.bgm_muted != 0u) {
        sound_driver_play(SND_STOP_BGM);
    } else {
        sound_driver_play(select_dungeon_bgm(m, resume));
    }
}

/* Returns 1 if Bank-0 caller must run Bank-2 PCM + Quest Clear BGM. */
uint8_t sound_dispatch_step(
    const GameModel     *m,
    const CnStepResult  *res,
    const CnEventBuffer *ebuf,
    uint8_t              input,
    const SndStepPrev   *prev
) {
    uint8_t i;
    uint8_t has_hole          = 0u;
    uint8_t has_player_attack = 0u;
    uint8_t has_monster_atk   = 0u;
    uint8_t has_player_died   = 0u;
    uint8_t has_quest_cleared = 0u;
    uint8_t moved_onto_water  = 0u;

    /* 1. Scene transitions & menu audio */
    if (res->scene_changed != 0u) {
        if (res->scene == SCENE_GUILD) {
            if (res->prev_scene == SCENE_CONFIG_NAME) {
                sound_driver_play(SND_SFX_CONFIRM);
                sound_driver_play(SND_BGM_GUILD);
            } else if (res->prev_scene == SCENE_TITLE || res->prev_scene == SCENE_DUNGEON) {
                if (prev->anim_active == 0u) {
                    sound_driver_play(SND_BGM_GUILD);
                }
            } else if (res->prev_scene == SCENE_CONFIG_MENU) {
                sound_driver_play(SND_SFX_MENU_OK);
            } else {
                sound_driver_play(SND_SFX_CURSOR);
            }
        } else if (res->scene == SCENE_DUNGEON) {
            if (prev->anim_active == 0u) {
                sound_play_dungeon_bgm(m, 0u);
            }
        } else if (res->scene == SCENE_TITLE) {
            if (prev->anim_active == 0u) {
                sound_driver_play(SND_BGM_TITLE);
            }
        } else if (res->prev_scene == SCENE_GUILD &&
                   (res->scene == SCENE_QUEST_SELECT || res->scene == SCENE_CONFIG_MENU)) {
            sound_driver_play(SND_SFX_CONFIRM);
        } else if ((res->prev_scene == SCENE_QUEST_SELECT && res->scene == SCENE_LEVEL_SELECT) ||
                   (res->prev_scene == SCENE_LEVEL_SELECT && res->scene == SCENE_QUEST_CONFIRM) ||
                   (res->prev_scene == SCENE_QUEST_CONFIRM && res->scene == SCENE_CHARACTER_SHEET) ||
                   (res->prev_scene == SCENE_CHARACTER_SHEET && res->scene == SCENE_ITEM_LOADOUT) ||
                   (res->prev_scene == SCENE_CONFIG_AVATAR && res->scene == SCENE_CONFIG_NAME) ||
                   (res->prev_scene == SCENE_CONFIG_MENU && res->scene == SCENE_CONFIG_AVATAR)) {
            sound_driver_play(SND_SFX_MENU_OK);
        } else {
            sound_driver_play(SND_SFX_MENU_OK);
        }
    } else if (res->scene == SCENE_ITEM_LOADOUT) {
        if (m->ui.loadout_revealed != prev->prev_loadout_revealed) {
            sound_driver_play(SND_SFX_LOADOUT_ITEM);
        }
    } else if (res->scene == SCENE_DUNGEON) {
        if (m->ui.bgm_muted != prev->prev_bgm_muted) {
            /* Pause Menu Option 2 BGM toggle (Bank 1 $65C9 -> $2C mute / $6600 resume) */
            if (m->ui.bgm_muted != 0u) {
                sound_driver_play(SND_STOP_BGM);
            } else {
                sound_driver_play(select_dungeon_bgm(m, 1u));
            }
        } else if (input != INPUT_NONE) {
            uint8_t sub = m->combat.substate;
            if ((sub == SUBSTATE_PAUSE_MENU && prev->prev_substate == SUBSTATE_PAUSE_MENU &&
                 (input & (INPUT_UP | INPUT_DOWN)) != 0u) ||
                (sub == SUBSTATE_ITEM_MENU && prev->prev_substate == SUBSTATE_ITEM_MENU &&
                 (input & (INPUT_LEFT | INPUT_RIGHT)) != 0u)) {
                sound_driver_play(SND_SFX_CURSOR_ALT);
            } else if (sub == SUBSTATE_ITEM_SLOT && prev->prev_substate == SUBSTATE_ITEM_SLOT &&
                       (input & (INPUT_UP | INPUT_DOWN | INPUT_LEFT | INPUT_RIGHT)) != 0u) {
                sound_driver_play(SND_SFX_CURSOR_CONFIRM);
            } else if ((sub == SUBSTATE_AIM_CURSOR || sub == SUBSTATE_ADJ_ITEM) &&
                       prev->prev_substate == sub &&
                       (input & (INPUT_UP | INPUT_DOWN | INPUT_LEFT | INPUT_RIGHT)) != 0u) {
                sound_driver_play(SND_SFX_CURSOR);
            }
        }
    } else if (input != INPUT_NONE) {
        if (res->scene == SCENE_LEVEL_SELECT) {
            uint8_t qidx = (m->quest.quest_type >= 1u && m->quest.quest_type <= MODEL_QUEST_COUNT)
                ? (uint8_t)(m->quest.quest_type - 1u) : 0u;
            if (m->quest.selected_level[qidx] != prev->prev_selected_level) {
                sound_driver_play(SND_SFX_LEVEL_STEP);
            }
        } else if (res->scene == SCENE_CONFIG_NAME) {
            if ((input & INPUT_A) != 0u) {
                sound_driver_play(SND_SFX_NAME_TYPE);
            } else if ((input & (INPUT_UP | INPUT_DOWN | INPUT_LEFT | INPUT_RIGHT | INPUT_B)) != 0u) {
                sound_driver_play(SND_SFX_CURSOR);
            }
        } else if (res->scene == SCENE_CONFIG_MENU) {
            if ((input & (INPUT_UP | INPUT_DOWN | INPUT_LEFT | INPUT_RIGHT)) != 0u) {
                sound_driver_play(SND_SFX_CURSOR_ALT);
            } else if ((input & (INPUT_A | INPUT_B)) != 0u) {
                sound_driver_play(SND_SFX_MENU_OK);
            }
        } else if (res->scene == SCENE_QUEST_SELECT) {
            if ((input & (INPUT_UP | INPUT_DOWN | INPUT_LEFT | INPUT_RIGHT)) != 0u) {
                sound_driver_play(SND_SFX_CURSOR_ALT);
            }
        } else if (res->scene == SCENE_QUEST_CONFIRM) {
            if ((input & (INPUT_UP | INPUT_DOWN | INPUT_LEFT | INPUT_RIGHT)) != 0u) {
                sound_driver_play(SND_SFX_CURSOR_CONFIRM);
            }
        } else if (res->scene == SCENE_GUILD || res->scene == SCENE_CONFIG_AVATAR) {
#ifdef CAVE_NOIRE_ENHANCED
            if (res->scene == SCENE_GUILD && m->ui.guild_cursor == GUILD_OPTION_AUTO &&
                (input & (INPUT_A | INPUT_LEFT | INPUT_RIGHT)) != 0u) {
                sound_driver_play(SND_SFX_MENU_OK);
            } else
#endif
            if ((input & (INPUT_UP | INPUT_DOWN | INPUT_LEFT | INPUT_RIGHT)) != 0u) {
                sound_driver_play(SND_SFX_CURSOR);
            }
        }
    }

    /* 2. Pre-scan step events for cross-event interactions */
    for (i = 0u; i < ebuf->count; i++) {
        uint8_t t = ebuf->items[i].type;
        if (t == CN_EV_HOLE_FELL)           has_hole = 1u;
        else if (t == CN_EV_PLAYER_ATTACKED) has_player_attack = 1u;
        else if (t == CN_EV_MONSTER_ATTACKED) has_monster_atk = 1u;
        else if (t == CN_EV_PLAYER_DIED)    has_player_died = 1u;
        else if (t == CN_EV_QUEST_CLEARED)  has_quest_cleared = 1u;
    }

    if (has_quest_cleared != 0u) {
        if (prev->anim_active == 0u) {
            sound_driver_play(SND_STOP_ALL);
            return 1u;
        }
        return 0u;
    }

    /* 3. Dispatch semantic dungeon events */
    for (i = 0u; i < ebuf->count; i++) {
        const CnEvent *ev = &ebuf->items[i];
        switch (ev->type) {
            case CN_EV_PLAYER_DIED:
                /* When anim_gb runs the 64-tick ($C149=$40) death sequence, it plays
                 * 0x00 + 0x3C before the 24f fade and 0x25 upon entering Game Over.
                 */
                if (prev->anim_active == 0u) {
                    sound_driver_play(SND_STOP_ALL);
                    sound_driver_play(SND_BGM_GAME_OVER);
                }
                break;
            case CN_EV_QUEST_COMPLETED:
                /* When combat animation is active (e.g. Monster Quest final melee kill),
                 * anim_gb defers 0x2D + 0x12 until combat finishes (matching ASM $0B28).
                 */
                if (prev->anim_active == 0u) {
                    sound_driver_play(SND_SFX_EXIT_APPEAR);
                    if (m->ui.bgm_muted == 0u) {
                        sound_driver_play(SND_BGM_EXIT_DOOR);
                    }
                }
                break;
            case CN_EV_FLOOR_ENTERED:
                if (res->prev_scene == SCENE_DUNGEON && prev->anim_active == 0u) {
                    if (has_hole == 0u) {
                        sound_driver_play(SND_SFX_STAIRS);
                    }
                    if (m->ui.bgm_muted == 0u &&
                        m->dungeon.is_dark_floor != prev->prev_is_dark) {
                        sound_driver_play(select_dungeon_bgm(m, 0u));
                    }
                }
                break;
            case CN_EV_HOLE_FELL:
                if (prev->anim_active == 0u) {
                    sound_driver_play(SND_SFX_HOLE);
                }
                break;
            case CN_EV_WARPED:
                if (prev->anim_active == 0u) {
                    sound_driver_play(SND_SFX_WARP);
                }
                break;
            case CN_EV_SECRET_OPENED:
                sound_driver_play(SND_SFX_SECRET_OPEN);
                break;
            case CN_EV_ACTION_BLOCKED:
                if (prev->anim_active == 0u) {
                    sound_driver_play(SND_SFX_BLOCKED);
                }
                break;
            case CN_EV_PLAYER_MOVED: {
                uint8_t cur_tile = (m->dungeon.active_room >= 1u &&
                                    m->dungeon.active_room <= DUNGEON_MAX_ROOMS)
                    ? m->dungeon.rooms[m->dungeon.active_room - 1u]
                        .tiles[m->dungeon.player_row][m->dungeon.player_col]
                    : 0u;
                if (cur_tile == 0x13u) {
                    moved_onto_water = 1u;
                }
                break;
            }
            case CN_EV_WAITED:
                if (has_monster_atk == 0u && has_player_died == 0u) {
                    sound_driver_play(SND_SFX_CURSOR);
                }
                break;
            case CN_EV_PLAYER_ATTACKED:
                if (prev->anim_active == 0u) {
                    if (prev->prev_substate == SUBSTATE_AIM_CURSOR &&
                        (prev->prev_pending_item_id == ITEM_FIRE || prev->prev_pending_item_id == ITEM_FAIGAA)) {
                        sound_driver_play(
                            (prev->prev_pending_item_id == ITEM_FIRE) ? SND_SFX_FIRE : SND_SFX_FAIGAA
                        );
                        if (ev->b != 0u) {
                            g_delayed_sfx   = SND_SFX_MONSTER_KILL;
                            g_delayed_ticks = 36u;
                        }
                    } else if (ev->b != 0u) {
                        sound_driver_play(SND_SFX_MONSTER_KILL);
                    } else {
                        sound_play_player_hit_sfx(ev->a);
                    }
                }
                break;
            case CN_EV_MONSTER_ATTACKED:
                if (prev->anim_active == 0u && has_player_died == 0u && res->turn_advanced != 0u) {
                    if (has_player_attack != 0u) {
                        uint8_t msfx;
                        if (ev->a == 0xFFu)      msfx = SND_SFX_PLAYER_POISON;
                        else if (ev->a == 0u)    msfx = SND_SFX_MON_HIT_0;
                        else if (ev->a < 6u)     msfx = SND_SFX_MON_HIT_SM;
                        else if (ev->a < 12u)    msfx = SND_SFX_MON_HIT_MD;
                        else                     msfx = SND_SFX_MON_HIT_LG;
                        g_delayed_sfx   = msfx;
                        g_delayed_ticks = 36u;
                    } else {
                        sound_play_monster_hit_sfx(ev->a);
                    }
                }
                break;
            case CN_EV_CHEST_OPENED:
                sound_driver_play(SND_SFX_CHEST_OPEN);
                break;
            case CN_EV_GOLD_PICKED_UP:
                sound_driver_play(SND_SFX_GOLD);
                break;
            case CN_EV_ITEM_PICKED_UP:
                /* Exact ASM Bank 1 $5071-$509F: POPUP_PICKUP_ITEM always plays 0x37
                 * (equip >= $18, Q3 Orb $07, Q4 Key $14) or 0x36 (all other items,
                 * including HP-Up $12 & Luck $06 — whose 0x65/0x5A SFX play on the
                 * subsequent POPUP_STAT roll-up at Bank 1 $5DF6 in anim_trans_gb.c).
                 */
                if (prev->prev_substate != SUBSTATE_POPUP) {
                    if (ev->a >= ITEM_SWORD_1 ||
                        (m->quest.quest_type == QUEST_ORB && ev->a == ITEM_ORB) ||
                        (m->quest.quest_type == QUEST_FAIRY && ev->a == ITEM_KEY)) {
                        sound_driver_play(SND_SFX_PICKUP_RARE);
                    } else {
                        sound_driver_play(SND_SFX_PICKUP_ITEM);
                    }
                }
                break;
            case CN_EV_ITEM_USED:
                switch (ev->a) {
                    case ITEM_HEAL:
                    case ITEM_HEAL_B:
                    case ITEM_ANTIDOTE:
                    case ITEM_ATTACK:
                    case ITEM_DEFENSE:
                        if (prev->anim_active == 0u) sound_driver_play(SND_SFX_STAT_UP);
                        break;
                    case ITEM_FIRE:
                        if (prev->anim_active == 0u) sound_driver_play(SND_SFX_FIRE);
                        break;
                    case ITEM_FAIGAA:
                        if (prev->anim_active == 0u) sound_driver_play(SND_SFX_FAIGAA);
                        break;
                    case ITEM_STAIRS:
                        if (prev->anim_active == 0u) sound_driver_play(SND_SFX_STAIRS_ITEM);
                        break;
                    case ITEM_BOULDER:
                        if (prev->anim_active == 0u) sound_driver_play(SND_SFX_BOULDER);
                        break;
                    case ITEM_CLOAK:
                        if (prev->anim_active == 0u) sound_driver_play(SND_SFX_CLOAK);
                        break;
                    case ITEM_FLIGHT:
                        if (prev->anim_active == 0u) sound_driver_play(SND_SFX_FLIGHT);
                        break;
                    case ITEM_LAMPLIT:
                        if (prev->anim_active == 0u) sound_driver_play(SND_SFX_LAMPLIT);
                        break;
                    case ITEM_CHANGE:
                        if (prev->anim_active == 0u) sound_driver_play(SND_SFX_CHANGE);
                        break;
                    case ITEM_KEY:
                        if (prev->anim_active == 0u) sound_driver_play(SND_SFX_FAIRY_UNLOCK);
                        break;
                    case ITEM_ORB:
                        if (prev->anim_active == 0u && prev->prev_popup_kind != POPUP_ORB_SCAN) {
                            uint8_t orb_res = m->combat.last_orb_scan_result;
                            if (orb_res == 7u)      sound_driver_play(SND_BGM_ORB_SCAN_ORB);
                            else if (orb_res == 8u) sound_driver_play(SND_BGM_ORB_SCAN_SWORD);
                            else if (orb_res == 9u) sound_driver_play(SND_BGM_ORB_SCAN_SHIELD);
                            else                    sound_driver_play(SND_BGM_ORB_SCAN_NONE);
                        }
                        break;
                    default:
                        break;
                }
                break;
            case CN_EV_ITEM_DROPPED:
                if (prev->anim_active == 0u) {
                    sound_driver_play(SND_SFX_DROP_ITEM);
                }
                break;
            case CN_EV_FAIRY_RESCUED:
                if (prev->anim_active == 0u) {
                    sound_driver_play(SND_SFX_FAIRY_UNLOCK);
                    if (m->ui.bgm_muted == 0u) {
                        sound_driver_play(SND_BGM_FAIRY_RESCUE);
                    }
                }
                break;
            case CN_EV_TARGET_CHANGED:
                if (ev->a != TARGET_NONE) {
                    sound_driver_play(SND_SFX_TARGET_LOCK);
                }
                break;
            case CN_EV_SUBSTATE_CHANGED:
                /* Restore dungeon BGM (or silence if muted) after dismissing Orb Scan popup
                 * (when TRANS_ANIM_ORB_DISMISS is active, Bank 18 resumes BGM after 32f $C03D=$10 fade).
                 */
                if (prev->anim_active == 0u &&
                    ev->a == SUBSTATE_POPUP && prev->prev_popup_kind == POPUP_ORB_SCAN &&
                    ev->b == SUBSTATE_EXPLORE) {
                    if (m->ui.bgm_muted != 0u) {
                        sound_driver_play(SND_STOP_BGM);
                    } else {
                        sound_driver_play(select_dungeon_bgm(m, 1u));
                    }
                }
                break;
            default:
                break;
        }
    }

    /* 4. Exact ASM Bank 1 $6937 ($1F->$0F 0x45), Bank 0 $0CF3 ($0F->$0E/$1E 0x41),
     *    and Bank 0 $362D (shallow water $13 0x40):
     *    Detect actual active-room tile transitions (catching TARGET_ADJ deferred
     *    collapse and Flight off $0F in addition to EXPLORE walks) and separate
     *    same-step CH4 overlaps ($0F->$13 and $0F->$1F) by 20 ticks matching ASM!
     */
    if (res->scene != SCENE_DUNGEON) {
        g_crumble_idx = 0xFFu;
    } else if (res->prev_scene == SCENE_DUNGEON && input != INPUT_NONE) {
        uint8_t is_flight = (uint8_t)(
            prev->anim_active != 0u &&
            prev->prev_substate == SUBSTATE_AIM_CURSOR &&
            prev->prev_pending_item_id == ITEM_FLIGHT
        );
        uint8_t cfx = g_anim_sh.step_crumble_fx;
        uint8_t new_crack_idx = 0xFFu;
        if (m->current_floor == g_anim_sh.pre_floor &&
            g_anim_sh.pre_active_room >= 1u &&
            g_anim_sh.pre_active_room <= m->dungeon.room_count) {
            const DungeonRoom *prm = &m->dungeon.rooms[g_anim_sh.pre_active_room - 1u];
            /* O(1) check for $0F->$0E/$1E collapse via tracked $0F index or prev_tile */
            if (g_crumble_idx < (uint8_t)(DUNGEON_ROOM_ROWS * DUNGEON_ROOM_COLS)) {
                uint8_t nt = (&prm->tiles[0][0])[g_crumble_idx];
                if (nt == TILE_HOLE || nt == TILE_PILLAR_BODY) {
                    cfx |= 0x01u;
                    g_crumble_idx = 0xFFu;
                } else if (nt != TILE_CRUMBLED) {
                    g_crumble_idx = 0xFFu;
                }
            }
            if ((cfx & 0x01u) == 0u &&
                prev->prev_tile == TILE_CRUMBLED &&
                has_hole == 0u &&
                g_anim_sh.pre_pr < DUNGEON_ROOM_ROWS &&
                g_anim_sh.pre_pc < DUNGEON_ROOM_COLS) {
                uint8_t nt = prm->tiles[g_anim_sh.pre_pr][g_anim_sh.pre_pc];
                if (nt == TILE_HOLE || nt == TILE_PILLAR_BODY) {
                    cfx |= 0x01u;
                }
            }
            /* O(1) check for $1F->$0F crack at player's current cell (or Flight onto $1F) */
            if (m->dungeon.active_room == g_anim_sh.pre_active_room &&
                m->dungeon.player_row < DUNGEON_ROOM_ROWS &&
                m->dungeon.player_col < DUNGEON_ROOM_COLS) {
                uint8_t pr = m->dungeon.player_row;
                uint8_t pc = m->dungeon.player_col;
                if ((cfx & 0x04u) != 0u) {
                    new_crack_idx = (uint8_t)(pr * DUNGEON_ROOM_COLS + pc);
                } else if (is_flight == 0u &&
                           ((cfx & 0x02u) != 0u ||
                            (g_anim_sh.pre_room_tiles[pr][pc] == TILE_CRUMBLE &&
                             prm->tiles[pr][pc] == TILE_CRUMBLED))) {
                    cfx |= 0x02u;
                    new_crack_idx = (uint8_t)(pr * DUNGEON_ROOM_COLS + pc);
                }
            }
        } else {
            g_crumble_idx = 0xFFu;
        }
        if (new_crack_idx != 0xFFu) {
            g_crumble_idx = new_crack_idx;
        }
        {
            uint8_t did_collapse = (uint8_t)((cfx & 0x01u) != 0u && has_hole == 0u);
            uint8_t did_crack    = (uint8_t)((cfx & 0x02u) != 0u && is_flight == 0u);

            if (moved_onto_water != 0u && did_collapse != 0u) {
                /* ASM: $362D 0x40 on step, then $0CF3 0x41 at +20f */
                sound_driver_play(SND_SFX_WATER);
                g_delayed_sfx   = SND_SFX_CRUMBLE;
                g_delayed_ticks = 20u;
            } else if (did_collapse != 0u && did_crack != 0u) {
                /* ASM: $0CF3 0x41 first, then $6937 0x45 at +20f */
                sound_driver_play(SND_SFX_CRUMBLE);
                g_delayed_sfx   = SND_SFX_HOLE;
                g_delayed_ticks = 20u;
            } else {
                if (moved_onto_water != 0u) {
                    sound_driver_play(SND_SFX_WATER);
                }
                if (did_collapse != 0u) {
                    if (is_flight != 0u || (prev->anim_active != 0u && has_player_attack != 0u)) {
                        g_delayed_sfx   = SND_SFX_CRUMBLE;
                        g_delayed_ticks = 20u;
                    } else {
                        sound_driver_play(SND_SFX_CRUMBLE);
                    }
                }
                if (did_crack != 0u) {
                    sound_driver_play(SND_SFX_HOLE);
                }
            }
        }
    }

    /* 5. Exact ASM Bank 0 $0B46 -> $3734 -> Bank 1 $5BA3/$5BC5:
     *    Poison tick in EXPLORE that drops HP to 1..3 triggers 0x57/0x6E/0x6F.
     */
    if (res->scene == SCENE_DUNGEON &&
        res->turn_advanced != 0u &&
        prev->anim_active == 0u &&
        has_player_died == 0u &&
        has_monster_atk == 0u &&
        g_anim_sh.pre_poison > 0u &&
        m->stats.hp < g_anim_sh.pre_hp &&
        m->stats.hp >= 1u && m->stats.hp <= 3u) {
        sound_play_low_hp_sfx(m->stats.hp);
    }
    return 0u;
}
