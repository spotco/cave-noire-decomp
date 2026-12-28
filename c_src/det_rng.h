/*
 * Cave Noire — Test-Only Deterministic RNG & Call-Trace Header (c_src/det_rng.h)
 *
 * Active ONLY when compiled with `-DCN_DETERMINISTIC_RNG=1` (`make deterministic`).
 * When disabled (normal builds), this header defines only the site ID constants
 * and compiles to ZERO extra code or WRAM.
 *
 * When enabled:
 *   - Fixes the initial LCG seed to `CN_DETERMINISTIC_SEED` (default 0x1991u),
 *     matching `src/asm_deterministic.gb` (`DETERMINISTIC_SEED = $1991`).
 *   - Routes every gameplay RNG call through `cn_det_rng_next()` (Bank 0 on GB,
 *     linked natively on host), preserving Konami's exact 17-bit LCG transition
 *     `(state * 23 + 0x0929) % 0x11D7` and range reduction.
 *   - Records every RNG call into `g_det_rng_log` (exported symbol `_g_det_rng_log`
 *     in `cave_noire_c_deterministic.noi`, 650 bytes WRAM, 0 impact on `GameModel`
 *     or `_g_model_layout` v7).
 */

#ifndef CAVE_NOIRE_DET_RNG_H
#define CAVE_NOIRE_DET_RNG_H

#include <stdint.h>

#ifndef CN_DETERMINISTIC_SEED
#define CN_DETERMINISTIC_SEED 0x1991u
#endif

/* Semantic RNG call site IDs matching ASM Bank 0/1 call sites 1-to-1. */
enum {
    CN_RNG_SITE_UNKNOWN         = 0u,
    CN_RNG_SITE_FLOOR_TRANSFORM = 1u,  /* Bank 0 $1178 */
    CN_RNG_SITE_FLOOR_LAYOUT    = 2u,  /* Bank 0 $132B */
    CN_RNG_SITE_ROOM_HFLIP      = 3u,  /* Bank 0 $139F */
    CN_RNG_SITE_ROOM_VFLIP      = 4u,  /* Bank 0 $13AE */
    CN_RNG_SITE_ROOM_TEMPLATE   = 5u,  /* Bank 0 $13CD */
    CN_RNG_SITE_TIER5_ROOM      = 6u,  /* Bank 0 $231E */
    CN_RNG_SITE_CORRIDOR_POS    = 7u,  /* Bank 0 $2551 */
    CN_RNG_SITE_WEIGHTED_ITEM   = 8u,  /* Bank 1 $7427 */
    CN_RNG_SITE_BONUS_ROOM      = 9u,  /* Bank 1 $748E */
    CN_RNG_SITE_GOLD_AMOUNT     = 10u, /* Bank 1 $50F7 */
    CN_RNG_SITE_COMBAT_MERCY    = 11u, /* Bank 1 $5C27 */
    CN_RNG_SITE_COMBAT_TABLE    = 12u, /* Bank 1 $5C2F */
    CN_RNG_SITE_CLEAR_CUTSCENE  = 13u  /* Bank 0 $16DE (ASM-only cutscene) */
};

#ifdef CN_DETERMINISTIC_RNG

#define CN_DET_RNG_LOG_CAP 64u
#define CN_DET_RNG_VERSION 2u

typedef struct {
    uint16_t seq;        /* 0: monotonic 0-based RNG call index (low 16 bits) */
    uint16_t pre_state;  /* 2: 16-bit LCG state before call */
    uint16_t post_state; /* 4: 16-bit LCG state after call */
    uint8_t  site_id;    /* 6: CN_RNG_SITE_* (must be non-zero) */
    uint8_t  bound;      /* 7: raw bound argument (0 => 255) */
    uint8_t  result;     /* 8: returned value */
    uint8_t  _pad;       /* 9: reserved 0 */
} CnDetRngEntry;

typedef struct {
    uint8_t       magic[4];       /* 0..3: "CNRN" */
    uint8_t       version;        /* 4: 2 */
    uint8_t       capacity;       /* 5: 64 */
    uint8_t       overflowed;     /* 6: latched 1 if an unconsumed entry was overwritten */
    uint8_t       _reserved;      /* 7: reserved 0 */
    uint32_t      total_calls;    /* 8..11: total recorded calls since reset */
    uint32_t      consumed_calls; /* 12..15: harness-acknowledged read cursor */
    uint16_t      seed_init;      /* 16..17: seed at last reset */
    uint16_t      _pad_hdr;       /* 18..19: 4-byte alignment padding */
    CnDetRngEntry entries[CN_DET_RNG_LOG_CAP]; /* 20..659: ring buffer */
} CnDetRngLog;

typedef char assert_cn_det_rng_entry_size[(sizeof(CnDetRngEntry) == 10u) ? 1 : -1];
typedef char assert_cn_det_rng_log_size[(sizeof(CnDetRngLog) == 660u) ? 1 : -1];

extern CnDetRngLog g_det_rng_log;

void    cn_det_rng_reset(uint16_t seed);
uint8_t cn_det_rng_next(uint16_t *rng_state, uint8_t bound, uint8_t site_id);

#endif /* CN_DETERMINISTIC_RNG */

#endif /* CAVE_NOIRE_DET_RNG_H */
