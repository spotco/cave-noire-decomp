/*
 * Cave Noire — Test-Only Deterministic RNG & Call-Trace Recorder (c_src/det_rng.c)
 *
 * Compiled into ROM Bank 0 (GBDK) and linked natively (host) ONLY when
 * `-DCN_DETERMINISTIC_RNG=1` is passed (`make deterministic`).
 *
 * Preserves Konami's exact 16-bit LCG transition (`Call_000_0456_CalculateRecordAddress`,
 * Bank 0 $0456-$04A9) while logging `(seq, site_id, bound, pre_state, post_state, result)`
 * into `g_det_rng_log` for 1-to-1 comparison against `src/asm_deterministic.gb`.
 */

#include <string.h>
#include "det_rng.h"

#ifdef CN_DETERMINISTIC_RNG

CnDetRngLog g_det_rng_log;

void cn_det_rng_reset(uint16_t seed) {
    memset(&g_det_rng_log, 0, sizeof(g_det_rng_log));
    g_det_rng_log.magic[0]  = 'C';
    g_det_rng_log.magic[1]  = 'N';
    g_det_rng_log.magic[2]  = 'R';
    g_det_rng_log.magic[3]  = 'N';
    g_det_rng_log.version   = CN_DET_RNG_VERSION;
    g_det_rng_log.capacity  = CN_DET_RNG_LOG_CAP;
    g_det_rng_log.seed_init = seed;
}

uint8_t cn_det_rng_next(uint16_t *rng_state, uint8_t bound, uint8_t site_id) {
    uint16_t orig = *rng_state;
    uint32_t hl3  = ((uint32_t)orig << 3) & 0xFFFFu;
    uint32_t c    = 0u;
    uint32_t hl;
    uint32_t val;
    uint8_t  eff_bound;
    uint8_t  result;

    hl = hl3 + hl3;
    if (hl > 0xFFFFu) {
        c = 1u;
        hl &= 0xFFFFu;
    }
    hl += hl3;
    if (hl > 0xFFFFu) {
        c = 1u;
        hl &= 0xFFFFu;
    }
    hl += 0x0929u;
    if (hl > 0xFFFFu) {
        c = 1u;
        hl &= 0xFFFFu;
    }
    if (hl < orig) {
        c = 0u;
    }
    hl = (hl - (uint32_t)orig) & 0xFFFFu;

    val = ((c << 16) | hl) % 0x11D7u;
    *rng_state = (uint16_t)val;

    eff_bound = (bound == 0u) ? 0xFFu : bound;
    result = (uint8_t)((val & 0xFFu) % (uint32_t)eff_bound);

    {
        uint32_t seq = g_det_rng_log.total_calls;
        CnDetRngEntry *e;
        if ((seq - g_det_rng_log.consumed_calls) >= CN_DET_RNG_LOG_CAP) {
            g_det_rng_log.overflowed = 1u;
        }
        e = &g_det_rng_log.entries[seq & (CN_DET_RNG_LOG_CAP - 1u)];
        e->seq        = (uint16_t)(seq & 0xFFFFu);
        e->pre_state  = orig;
        e->post_state = (uint16_t)val;
        e->site_id    = site_id;
        e->bound      = bound;
        e->result     = result;
        e->_pad       = 0u;
        g_det_rng_log.total_calls = seq + 1u;
    }

    return result;
}

#else
/* Keep translation unit non-empty under strict ISO C99 if ever compiled directly. */
typedef int cn_det_rng_disabled_t;
#endif
