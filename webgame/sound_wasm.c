/*
 * Cave Noire Enhanced — Standalone Konami Bank 7 Sound Engine for WASM (webgame/sound_wasm.c)
 *
 * Faithful C99 port of Konami's Bank 7 64 Hz sound driver (`c_src/sound_gb.c`),
 * running inside `cave_noire.wasm` against a virtual Game Boy APU register file
 * (`g_apu_state`) read by `webgame/apu.js` to drive 4 authentic WebAudio GB channels.
 */

#include <stdint.h>
#include <string.h>

/* Virtual GB APU state exposed to JS (`wasm_get_apu_ptr()`, 64 bytes):
 *   [0..19]  : NR10..NR44 ($FF10..$FF23)
 *   [20..22] : NR50, NR51, NR52 ($FF24..$FF26)
 *   [23]     : reserved
 *   [24..39] : Wave RAM 16 bytes ($FF30..$FF3F)
 *   [40..43] : Monotonic trigger counters for CH1, CH2, CH3, CH4
 *   [44]     : Monotonic wave RAM update counter
 *   [45..63] : reserved
 */
static uint8_t g_bank7[0x4000];
static uint8_t g_apu_state[64];

typedef struct {
    uint8_t  id;
    uint8_t  prio;
    uint16_t ptr;
    uint8_t  timer;
    uint8_t  flags1;
    uint8_t  flags2;
    uint8_t  loop1_cnt;
    uint8_t  loop2_cnt;
    uint8_t  vib_id;
    int8_t   transpose;
    uint8_t  atten;
    uint16_t vib_delta;
    uint8_t  vib_loop_cnt;
    uint8_t  env_loop_cnt;
    uint8_t  ctrl_flags;
    uint8_t  len_unit;
    uint8_t  octave;
    uint16_t freq;
    uint8_t  vol;
    uint8_t  duty;
    uint8_t  env_reg;
    uint8_t  gate;
    uint8_t  gate_cnt;
    uint8_t  vib_cnt;
    uint8_t  vib_reload;
    uint8_t  wave_cnt;
    uint8_t  wave_reload;
    uint8_t  vol_out;
    uint16_t loop1_ptr;
    uint16_t loop2_ptr;
    uint16_t call_ret;
    uint16_t inf_ptr;
    uint16_t vib_base;
    uint8_t  vib_idx;
    uint8_t  vib_mark;
    uint8_t  vib_scale;
    uint8_t  vib_delay_unit;
    uint8_t  vib_delay_reload;
    uint8_t  vib_delay_cnt;
    uint8_t  env_id;
    uint8_t  env_cnt;
    uint8_t  env_reload;
    uint8_t  env_val;
    uint16_t env_base;
    uint8_t  env_idx;
    uint8_t  env_mark;
    uint8_t  duty_cnt;
    uint8_t  duty_alt;
    uint8_t  duty_delay;
    uint8_t  pan;
    uint8_t  sfx_loop_cnt;
    uint16_t sfx_loop_ptr;
    uint8_t  sfx_vol_acc;
    uint16_t sfx_freq_acc;
    uint8_t  sfx_flags;
} SndChan;

static SndChan g_ch[7];
static uint8_t g_shadow_nr[20];
static uint8_t g_nr51_shadow;
static uint8_t g_tempo_inc;
static uint8_t g_tempo_acc;
static uint8_t g_tempo_skip;
static uint8_t g_snd_fade_rate;
static uint8_t g_fade_cnt;
static uint8_t g_fade_step;

static const uint8_t CH_REG_OFF[7]  = { 0u, 5u, 15u, 0u, 5u, 10u, 15u };
static const uint8_t CH_PAN_MASK[7] = { 0x11u, 0x22u, 0x88u, 0x11u, 0x22u, 0x44u, 0x88u };

static uint8_t b7_u8(uint16_t gb_addr) {
    if (gb_addr < 0x4000u || gb_addr >= 0x8000u) return 0u;
    return g_bank7[gb_addr - 0x4000u];
}

static uint16_t b7_u16(uint16_t gb_addr) {
    return (uint16_t)b7_u8(gb_addr) | ((uint16_t)b7_u8((uint16_t)(gb_addr + 1u)) << 8);
}

static uint8_t ch_is_masked(uint8_t ci) {
    if (ci == 3u && g_ch[0].id != 0u) return 1u;
    if (ci == 4u && g_ch[1].id != 0u) return 1u;
    return 0u;
}

static void apu_write_raw(uint8_t off, uint8_t val) {
    if (off < 23u) {
        g_apu_state[off] = val;
    }
}

static void apu_write_reg(uint8_t ci, uint8_t reg_idx, uint8_t val) {
    uint8_t off;
    if (ch_is_masked(ci)) return;
    off = (uint8_t)(CH_REG_OFF[ci] + reg_idx);
    if (off >= 20u) return;
    if ((g_ch[ci].flags1 & 0x40u) != 0u || g_shadow_nr[off] != val) {
        g_shadow_nr[off] = val;
        g_apu_state[off] = val;
        if (reg_idx == 4u && (val & 0x80u) != 0u) {
            uint8_t hw = (uint8_t)(CH_REG_OFF[ci] / 5u);
            if (hw < 4u) g_apu_state[40u + hw]++;
        }
    }
}

static void apu_trigger_ch(uint8_t ci) {
    uint8_t off, hw;
    if (ch_is_masked(ci)) return;
    off = (uint8_t)(CH_REG_OFF[ci] + 4u);
    if (off >= 20u) return;
    g_apu_state[off] = (uint8_t)(g_shadow_nr[off] | 0x80u);
    hw = (uint8_t)(CH_REG_OFF[ci] / 5u);
    if (hw < 4u) g_apu_state[40u + hw]++;
}

static void apply_pan(uint8_t ci) {
    uint8_t mask = CH_PAN_MASK[ci];
    if (ch_is_masked(ci)) return;
    g_nr51_shadow = (uint8_t)((g_nr51_shadow & (uint8_t)~mask) | (g_ch[ci].pan & mask));
    apu_write_raw(21u, g_nr51_shadow);
}

static void apply_duty_or_wave(uint8_t ci) {
    if (CH_REG_OFF[ci] == 10u) {
        uint16_t wave_ptr = b7_u16((uint16_t)(0x4D90u + ((uint16_t)g_ch[ci].duty << 1)));
        uint8_t i;
        apu_write_raw(10u, 0x00u);
        for (i = 0u; i < 16u; i++) {
            g_apu_state[24u + i] = b7_u8((uint16_t)(wave_ptr + i));
        }
        g_apu_state[44u]++;
    } else {
        apu_write_reg(ci, 1u, (uint8_t)(g_ch[ci].duty << 4));
    }
}

static void write_freq_regs(uint8_t ci, uint16_t f) {
    apu_write_reg(ci, 3u, (uint8_t)(f & 0xFFu));
    apu_write_reg(ci, 4u, (uint8_t)(f >> 8));
}

static void apply_freq_with_vib(uint8_t ci) {
    SndChan *c = &g_ch[ci];
    uint16_t delta = ((c->flags2 & 0x80u) != 0u) ? 0u : c->vib_delta;
    uint16_t out_f = ((c->flags1 & 0x08u) != 0u)
        ? (uint16_t)(c->freq - delta)
        : (uint16_t)(c->freq + delta);
    write_freq_regs(ci, out_f);
}

static void step_vib_table(uint8_t ci) {
    SndChan *c = &g_ch[ci];
    uint8_t guard = 8u;
    if (c->vib_id == 0u) return;
    while (guard--) {
        uint8_t b = b7_u8((uint16_t)(c->vib_base + c->vib_idx));
        if (b == 0xFBu) { c->vib_idx++; c->vib_mark = c->vib_idx; continue; }
        if (b == 0xFEu) {
            uint8_t lim = b7_u8((uint16_t)(c->vib_base + c->vib_idx + 1u));
            if (lim == c->vib_loop_cnt) { c->vib_loop_cnt = 0u; c->vib_idx = (uint8_t)(c->vib_idx + 2u); continue; }
            if (lim != 0xFFu) c->vib_loop_cnt++;
            c->vib_idx = c->vib_mark;
            continue;
        }
        if (b == 0xFFu) return;
        c->vib_cnt = (uint8_t)(b >> 4);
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
    SndChan *c = &g_ch[ci];
    uint8_t guard = 8u;
    if (c->env_id == 0u) return;
    while (guard--) {
        uint8_t b = b7_u8((uint16_t)(c->env_base + c->env_idx));
        if (b == 0xFBu) { c->env_idx++; c->env_mark = c->env_idx; continue; }
        if (b == 0xFEu) {
            uint8_t lim = b7_u8((uint16_t)(c->env_base + c->env_idx + 1u));
            if (lim == c->env_loop_cnt) { c->env_loop_cnt = 0u; c->env_idx = (uint8_t)(c->env_idx + 2u); continue; }
            if (lim != 0xFFu) c->env_loop_cnt++;
            c->env_idx = c->env_mark;
            continue;
        }
        if (b == 0xFFu) { c->flags2 |= 0x02u; return; }
        c->env_cnt    = (uint8_t)(b >> 4);
        c->env_reload = c->env_cnt;
        c->env_val    = (uint8_t)(b & 0x0Fu);
        c->env_idx++;
        return;
    }
}

static uint8_t compute_note_vol(uint8_t ci) {
    SndChan *c = &g_ch[ci];
    c->flags1 &= (uint8_t)~0x40u;
    if (ci == 5u) {
        uint8_t v;
        uint8_t att = (uint8_t)(c->atten + (g_fade_step >> 1));
        g_shadow_nr[10] = 0x80u;
        apu_write_raw(10u, 0x80u);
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
        if (ci != 0u && ci != 1u) att = (uint8_t)(att + g_fade_step);
        v = (v >= att) ? (uint8_t)(v - att) : 0u;
        v = (uint8_t)(v << 4);
        c->vol_out = v;
        return v;
    }
}

static void init_channel_slot(uint8_t ci, uint8_t sound_id, uint8_t prio, uint16_t start_ptr) {
    SndChan *c = &g_ch[ci];
    if (prio < c->prio) return;
    if (ci == 3u) {
        g_snd_fade_rate = 0u;
        g_fade_cnt = 0u;
        g_fade_step = 0u;
        g_tempo_inc = 0u;
        g_tempo_acc = 0u;
        g_tempo_skip = 0u;
    }
    memset(c, 0, sizeof(*c));
    c->id     = sound_id;
    c->prio   = prio;
    c->ptr    = start_ptr;
    c->timer  = 1u;
    c->flags1 = 0x40u;
    c->pan    = 0xFFu;
    if (b7_u8(start_ptr) == 0xE1u) {
        c->flags2 |= 0x30u;
    }
}

void wasm_snd_init(void) {
    memset(g_ch, 0, sizeof(g_ch));
    memset(g_shadow_nr, 0, sizeof(g_shadow_nr));
    memset(g_apu_state, 0, sizeof(g_apu_state));
    g_nr51_shadow = 0xFFu;
    g_tempo_inc = g_tempo_acc = g_tempo_skip = 0u;
    g_snd_fade_rate = g_fade_cnt = g_fade_step = 0u;
    apu_write_raw(20u, 0x77u);
    apu_write_raw(21u, 0xFFu);
    apu_write_raw(22u, 0x80u);
}

void wasm_snd_fade_out(uint8_t rate) {
    g_snd_fade_rate = rate;
    if (rate == 0u) {
        g_fade_cnt = 0u;
        g_fade_step = 0u;
    }
}

void wasm_snd_play(uint8_t sound_id) {
    uint16_t hdr_addr, p;
    uint8_t prio, mask;

    if (sound_id == 0u) {
        memset(g_ch, 0, sizeof(g_ch));
        memset(g_shadow_nr, 0, sizeof(g_shadow_nr));
        g_nr51_shadow = 0xFFu;
        g_tempo_inc = g_tempo_acc = g_tempo_skip = 0u;
        g_snd_fade_rate = g_fade_cnt = g_fade_step = 0u;
        apu_write_raw(2u, 0u);
        apu_write_raw(7u, 0u);
        apu_write_raw(12u, 0u);
        apu_write_raw(10u, 0u);
        apu_write_raw(17u, 0u);
        apu_write_raw(21u, 0xFFu);
        return;
    }

    hdr_addr = b7_u16((uint16_t)(0x4FB0u + ((uint16_t)sound_id << 1)));
    if (hdr_addr < 0x4CE6u || hdr_addr >= 0x7FE0u) return;
    prio = b7_u8(hdr_addr);
    mask = b7_u8((uint16_t)(hdr_addr + 1u));
    p    = (uint16_t)(hdr_addr + 2u);

    if ((mask & 0x01u) != 0u) {
        uint16_t sp = b7_u16(p); p += 2u;
        if (prio >= g_ch[0].prio) {
            apu_write_raw(0u, 0x08u);
            g_shadow_nr[0] = 0x08u;
            g_nr51_shadow |= 0x11u;
            init_channel_slot(0u, sound_id, prio, sp);
        } else return;
    }
    if ((mask & 0x02u) != 0u) {
        uint16_t sp = b7_u16(p); p += 2u;
        g_nr51_shadow |= 0x22u;
        init_channel_slot(1u, sound_id, prio, sp);
    }
    if ((mask & 0x04u) != 0u) {
        uint16_t sp = b7_u16(p); p += 2u;
        if (prio >= g_ch[2].prio) {
            g_nr51_shadow |= 0x88u;
            init_channel_slot(2u, sound_id, prio, sp);
        } else return;
    }
    if ((mask & 0x08u) != 0u) {
        uint16_t sp = b7_u16(p); p += 2u;
        if (g_ch[0].id == 0u) { apu_write_raw(0u, 0x08u); g_shadow_nr[0] = 0x08u; }
        g_nr51_shadow |= 0x11u;
        init_channel_slot(3u, sound_id, prio, sp);
    }
    if ((mask & 0x10u) != 0u) {
        uint16_t sp = b7_u16(p); p += 2u;
        g_nr51_shadow |= 0x22u;
        init_channel_slot(4u, sound_id, prio, sp);
    }
    if ((mask & 0x20u) != 0u) {
        uint16_t sp = b7_u16(p); p += 2u;
        g_nr51_shadow |= 0x44u;
        init_channel_slot(5u, sound_id, prio, sp);
    }
    if ((mask & 0x40u) != 0u) {
        uint16_t sp = b7_u16(p); p += 2u;
        g_nr51_shadow |= 0x88u;
        init_channel_slot(6u, sound_id, prio, sp);
    }
    apu_write_raw(21u, g_nr51_shadow);
}

static void end_channel(uint8_t ci) {
    SndChan *c = &g_ch[ci];
    c->flags2 &= 0x0Fu;
    c->id   = 0u;
    c->prio = 0u;
    apu_write_reg(ci, 2u, 0x00u);
    if (ci == 5u) {
        g_shadow_nr[10] = 0x00u;
        apu_write_raw(10u, 0x00u);
        return;
    }
    if (ci == 0u) {
        g_shadow_nr[0] = 0x00u;
        apu_write_raw(0u, 0x00u);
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
    SndChan *c = &g_ch[ci];
    uint8_t arg = b7_u8(*de);
    switch (op) {
        case 0xE7u: c->len_unit = arg; (*de)++; break;
        case 0xE8u: c->env_reg = (uint8_t)(arg & 0x0Fu); c->gate = (uint8_t)(arg >> 4); (*de)++; break;
        case 0xE9u: apu_write_reg(ci, 0u, arg); (*de)++; break;
        case 0xEAu: {
            uint8_t sub = (uint8_t)(arg >> 4), lo = (uint8_t)(arg & 0x0Fu);
            if (sub == 0u) c->transpose = (int8_t)lo;
            else if (sub == 1u) c->transpose = (int8_t)(-(int8_t)lo);
            else if (sub == 4u) { c->duty = lo; apply_duty_or_wave(ci); }
            else if (sub == 5u) c->flags1 = (lo != 0u) ? (uint8_t)(lo | 0x02u) : (uint8_t)(lo & (uint8_t)~0x02u);
            (*de)++;
            break;
        }
        case 0xEBu:
            if (raw_sfx) {
                c->sfx_loop_cnt = 0u; c->sfx_vol_acc = 0u; c->sfx_freq_acc = 0u; c->sfx_flags = 0u;
                c->sfx_loop_ptr = *de;
                return;
            }
            c->vib_id = arg;
            if (arg == 0u) { c->vib_delta = 0u; (*de)++; }
            else {
                uint8_t p2 = b7_u8((uint16_t)(*de + 1u));
                uint8_t du = (uint8_t)(p2 >> 4);
                c->vib_delay_unit = du;
                if (du == 0u) c->flags2 &= (uint8_t)~0x80u;
                else { uint8_t tot = (uint8_t)(du * c->len_unit); c->vib_delay_reload = tot; c->vib_delay_cnt = tot; }
                c->vib_scale = (uint8_t)(p2 & 0x0Fu);
                c->vib_base  = b7_u16((uint16_t)(0x5400u + ((uint16_t)(arg - 1u) << 1)));
                c->vib_loop_cnt = 0u;
                (*de) += 2u;
            }
            break;
        case 0xECu:
            if (raw_sfx) {
                c->sfx_loop_cnt++;
                if (arg == c->sfx_loop_cnt) { c->sfx_vol_acc = 0u; c->sfx_freq_acc = 0u; (*de) += 3u; }
                else {
                    uint8_t vd = b7_u8((uint16_t)(*de + 1u));
                    uint8_t fd = b7_u8((uint16_t)(*de + 2u));
                    if ((vd & 0x80u) != 0u) c->sfx_flags |= 0x01u; else c->sfx_flags &= (uint8_t)~0x01u;
                    c->sfx_vol_acc = (uint8_t)(c->sfx_vol_acc + (vd & 0x0Fu));
                    if ((fd & 0x80u) != 0u) c->sfx_flags |= 0x02u; else c->sfx_flags &= (uint8_t)~0x02u;
                    c->sfx_freq_acc = (uint16_t)(c->sfx_freq_acc + (uint16_t)(fd & 0x7Fu));
                    *de = c->sfx_loop_ptr;
                }
                return;
            }
            c->env_id = arg;
            if (arg != 0u) {
                c->env_base = b7_u16((uint16_t)(0x4E30u + ((uint16_t)(arg - 1u) << 1)));
                c->env_loop_cnt = 0u;
            }
            (*de)++;
            break;
        case 0xEDu:
            if (arg == 0u) c->flags1 &= (uint8_t)~0x10u;
            else { c->flags1 |= 0x10u; c->duty_alt = (uint8_t)(arg & 0x0Fu); c->duty_delay = (uint8_t)(arg >> 4); }
            (*de)++;
            break;
        case 0xEEu: g_tempo_inc = arg; (*de)++; break;
        case 0xEFu:
            if (ci != 6u) { c->pan = arg; apply_pan(ci); (*de)++; }
            else { (*de) += 2u; }
            break;
        default: (*de)++; break;
    }
}

static void step_channel(uint8_t ci) {
    SndChan *c = &g_ch[ci];
    uint16_t de = c->ptr;
    uint8_t guard = 64u;

    c->timer--;
    if (c->timer != 0u) {
        if ((c->flags1 & 0x80u) != 0u || (c->flags2 & 0x10u) != 0u || ci == 2u || ci == 6u) return;
        if ((c->flags1 & 0x10u) != 0u) {
            c->duty_cnt++;
            if (c->duty_cnt == c->duty_delay) apply_duty_or_wave(ci);
        }
        if (c->gate_cnt >= c->timer) c->flags1 |= 0x01u;
        if (c->vib_id != 0u) {
            if (c->vib_delay_unit == 0u || c->vib_delay_cnt == 0u || --c->vib_delay_cnt == 0u) {
                c->flags2 &= (uint8_t)~0x80u;
                if (--c->vib_cnt == 0u) { c->vib_cnt = c->vib_reload; step_vib_table(ci); apply_freq_with_vib(ci); }
            }
        }
        if (c->env_id != 0u) {
            if (--c->env_cnt == 0u) {
                c->env_cnt = c->env_reload;
                c->flags2 = (uint8_t)((c->flags2 & (uint8_t)~0x02u) | 0x01u);
                step_env_table(ci);
                apply_freq_with_vib(ci);
            }
        }
        if (ci == 5u) {
            if ((c->flags1 & 0x01u) != 0u) {
                if (c->env_reg == 0u) apu_write_reg(ci, 2u, 0x00u);
                else if (--c->wave_cnt == 0u) {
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
                    } else apu_write_reg(ci, 2u, 0x00u);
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

    c->flags1 &= (uint8_t)~0x81u;
    if (ci == 5u) { g_shadow_nr[10] = 0x00u; apu_write_raw(10u, 0x00u); }

    while (guard--) {
        uint8_t op = b7_u8(de);
        if (op >= 0xFBu) {
            de++;
            if (op == 0xFBu) {
                if ((c->ctrl_flags & 0x01u) == 0u) { c->ctrl_flags |= 0x01u; c->loop1_ptr = de; }
                else {
                    uint8_t cnt = b7_u8(de); c->loop1_cnt++;
                    if (c->loop1_cnt == cnt) { c->loop1_cnt = 0u; c->ctrl_flags &= (uint8_t)~0x01u; de++; }
                    else de = c->loop1_ptr;
                }
                continue;
            }
            if (op == 0xFCu) {
                if ((c->ctrl_flags & 0x02u) == 0u) { c->ctrl_flags |= 0x02u; c->loop2_ptr = de; }
                else {
                    uint8_t cnt = b7_u8(de); c->loop2_cnt++;
                    if (c->loop2_cnt == cnt) { c->loop2_cnt = 0u; c->ctrl_flags &= (uint8_t)~0x02u; de++; }
                    else de = c->loop2_ptr;
                }
                continue;
            }
            if (op == 0xFDu) {
                if ((c->ctrl_flags & 0x04u) == 0u) { uint16_t tgt = b7_u16(de); c->ctrl_flags |= 0x04u; c->call_ret = (uint16_t)(de + 2u); de = tgt; }
                else { c->ctrl_flags &= (uint8_t)~0x04u; de = c->call_ret; }
                continue;
            }
            if (op == 0xFEu) {
                if ((c->ctrl_flags & 0x08u) == 0u) { c->ctrl_flags |= 0x08u; c->inf_ptr = de; }
                else de = c->inf_ptr;
                continue;
            }
            c->ptr = (uint16_t)(de - 1u);
            end_channel(ci);
            return;
        }

        if ((c->flags2 & 0x20u) != 0u) {
            c->gate_cnt = 0u;
            if (op == 0xE1u) {
                c->len_unit = b7_u8((uint16_t)(de + 1u));
                c->duty     = (uint8_t)(b7_u8((uint16_t)(de + 2u)) & 0x0Fu);
                apply_duty_or_wave(ci);
                apu_write_reg(ci, 0u, b7_u8((uint16_t)(de + 3u)));
                de += 4u;
                op = b7_u8(de);
            }
            if (op == 0x00u) { c->ptr = (uint16_t)(de + 1u); c->flags1 = 0x80u; c->timer = c->len_unit; apu_write_reg(ci, 2u, 0x00u); return; }
            if (op >= 0xFBu) continue;
            if (op >= 0xE7u && op < 0xF0u) { de++; handle_e7_ef_cmd(ci, op, &de, 1u); continue; }
            {
                uint8_t b0 = op, b1 = b7_u8((uint16_t)(de + 1u));
                uint16_t raw_f = (uint16_t)(((uint16_t)(b0 & 0x0Fu) << 8) | b1);
                uint16_t f_adj = ((c->sfx_flags & 0x02u) != 0u) ? (uint16_t)(raw_f + (uint16_t)(~c->sfx_freq_acc)) : (uint16_t)(raw_f + c->sfx_freq_acc);
                uint8_t v_hi = (uint8_t)(b0 & 0xF0u), v_d = (uint8_t)(c->sfx_vol_acc << 4);
                uint8_t v_out = ((c->sfx_flags & 0x01u) != 0u) ? (uint8_t)(v_hi - v_d) : (uint8_t)(v_hi + v_d);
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

        if (op == 0xE0u) {
            c->env_id = 0u;
            c->len_unit = b7_u8((uint16_t)(de + 1u));
            de += 2u;
            if (ci != 6u) {
                uint8_t b1 = b7_u8(de++);
                if (ci == 2u) {
                    c->env_reg = (uint8_t)(b1 & 0x0Fu);
                    c->vol = (uint8_t)(b1 >> 4);
                    apu_write_reg(ci, 2u, b1);
                    apu_trigger_ch(ci);
                } else {
                    uint8_t b2 = b7_u8(de++);
                    c->vol = (uint8_t)(b1 & 0x0Fu);
                    c->duty = (uint8_t)(b1 >> 4);
                    apply_duty_or_wave(ci);
                    c->env_reg = (uint8_t)(b2 & 0x0Fu);
                    c->gate = (uint8_t)(b2 >> 4);
                }
            }
            continue;
        }
        if (op >= 0xE1u && op <= 0xE6u) { c->octave = (uint8_t)((op & 0x0Fu) - 1u); de++; continue; }
        if (op >= 0xE7u && op <= 0xEFu) { de++; handle_e7_ef_cmd(ci, op, &de, 0u); continue; }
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

        if ((c->flags1 & 0x02u) != 0u && ci != 2u) {
            c->pan = (uint8_t)((c->pan >> 4) | (c->pan << 4));
            apply_pan(ci);
        }
        c->ptr = (uint16_t)(de + 1u);
        if (ci == 2u) {
            c->timer = c->len_unit;
            apu_write_reg(ci, 3u, op);
            apu_write_reg(ci, 4u, 0x80u);
            return;
        }
        {
            uint8_t dur_n = (uint8_t)(op & 0x0Fu);
            c->timer = (dur_n == 0u) ? (uint8_t)((c->len_unit & 0x0Fu) << 4) : (uint8_t)(dur_n * c->len_unit);
        }
        if (c->vib_delay_unit != 0u) { c->flags2 |= 0x80u; c->vib_delay_cnt = c->vib_delay_reload; }
        if ((op & 0xF0u) == 0u) { c->flags1 |= 0xC0u; apu_write_reg(ci, 2u, 0x00u); return; }
        if (ci == 6u) {
            uint8_t idx = (uint8_t)((op >> 4) - 1u);
            wasm_snd_play(b7_u8((uint16_t)(0x531Cu + idx)));
            return;
        }
        if (ci != 5u) {
            c->duty_cnt = 0u;
            if ((c->flags1 & 0x10u) != 0u) apu_write_reg(ci, 1u, (uint8_t)(c->duty_alt << 4));
        }
        c->gate_cnt = (c->gate == 0x0Fu) ? (uint8_t)(c->timer - 1u) : (uint8_t)(((uint16_t)c->timer * (uint16_t)c->gate) >> 4);
        c->vib_loop_cnt = 0u;
        {
            int16_t note_idx = (int16_t)(c->octave * 12u) + (int16_t)((op >> 4) - 1u) + (int16_t)c->transpose;
            if (note_idx < 0) note_idx = 0;
            if (note_idx > 84) note_idx = 84;
            c->freq = b7_u16((uint16_t)(0x4CE6u + ((uint16_t)note_idx << 1)));
        }
        if (c->vib_id != 0u || c->env_id != 0u) {
            c->vib_idx = 0u; c->env_idx = 0u;
            step_vib_table(ci);
            step_env_table(ci);
        }
        apply_freq_with_vib(ci);
        if (c->env_id != 0u) c->vol = c->env_val;
        apu_write_reg(ci, 2u, compute_note_vol(ci));
        apu_trigger_ch(ci);
        return;
    }
    c->ptr = de;
    if (c->timer == 0u) c->timer = 1u;
}

static void tick_bgm_fade(void) {
    if (g_snd_fade_rate == 0u) return;
    g_fade_cnt++;
    if (g_fade_cnt != g_snd_fade_rate) return;
    g_fade_cnt = 0u;
    g_fade_step++;
    if (g_fade_step == 1u) { memset(&g_ch[6], 0, sizeof(g_ch[6])); return; }
    if (g_fade_step == 5u) {
        g_snd_fade_rate = 0u; g_fade_cnt = 0u; g_fade_step = 0u;
        if (g_ch[0].id == 0u) { apu_write_raw(2u, 0u); g_shadow_nr[2] = 0u; }
        if (g_ch[1].id == 0u) { apu_write_raw(7u, 0u); g_shadow_nr[7] = 0u; }
        apu_write_raw(12u, 0u); g_shadow_nr[12] = 0u;
        g_nr51_shadow = 0xFFu;
        memset(&g_ch[3], 0, sizeof(g_ch[3]));
        memset(&g_ch[4], 0, sizeof(g_ch[4]));
        memset(&g_ch[5], 0, sizeof(g_ch[5]));
    }
}

void wasm_snd_tick_64hz(void) {
    uint8_t ci;
    tick_bgm_fade();
    {
        uint8_t prev = g_tempo_acc;
        g_tempo_acc  = (uint8_t)(prev + g_tempo_inc);
        g_tempo_skip = (g_tempo_acc < prev) ? 1u : 0u;
    }
    for (ci = 0u; ci < 7u; ci++) {
        if (ci == 3u && g_tempo_skip != 0u) break;
        if (g_ch[ci].id != 0u) step_channel(ci);
    }
}

uint8_t *wasm_snd_bank7_ptr(void) { return g_bank7; }
uint8_t *wasm_snd_apu_ptr(void)   { return g_apu_state; }
