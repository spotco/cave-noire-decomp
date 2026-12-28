/*
 * Cave Noire — Native C99 Headless Trace Runner (c_src/tests/native_trace_runner.c)
 *
 * Drives the pure platform-independent C99 game core (menu_logic, dungeon_engine,
 * player_world, combat_monsters, items_sram, game_turn) from a line-oriented
 * action script on stdin and emits one JSON Normalized Gameplay Snapshot per
 * requested boundary on stdout.
 *
 * Used by `tools/diff_engine.py` for 3-way differential verification
 * (ASM PyBoy vs. Game Boy C PyBoy vs. Native C core) and under ASan/UBSan.
 *
 * Usage:
 *   ./build/native_trace_runner ../src/game.gb < trace.script
 *
 * Script commands (one per line, '#' comments and blank lines ignored):
 *   init_floor <quest_type> <quest_level> <floor> <seed_hex>
 *   set_inv <i0> <i1> <i2> <i3> <i4> <i5> <i6> <i7>
 *   set_hp <hp>
 *   set_poison <turns>
 *   set_stats <hp> <max_hp> <atk> <def> <lck> <quest_target>
 *   seed_rng <seed_hex> [reason...]
 *   step <action>       (up|down|left|right|a|b|start|select|b+right|...)
 *   snapshot [label]
 */

#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>

#include "game_model.h"
#include "det_rng.h"
#include "dungeon_common.h"
#include "menu_logic.h"
#include "dungeon_engine.h"
#include "player_world.h"
#include "combat_monsters.h"
#include "items_sram.h"
#include "game_turn.h"

typedef struct {
    uint8_t *data;
    size_t   size;
} HostRom;

static uint8_t host_rom_read(uint8_t bank, uint16_t gb_addr, void *ctx) {
    const HostRom *hr = (const HostRom *)ctx;
    size_t off;
    if (gb_addr < 0x4000u || gb_addr >= 0x8000u) return 0u;
    off = (size_t)bank * 0x4000u + (size_t)(gb_addr - 0x4000u);
    if (off >= hr->size) return 0u;
    return hr->data[off];
}

static bool load_rom(const char *path, HostRom *out) {
    FILE *fp = fopen(path, "rb");
    long sz;
    if (!fp) return false;
    if (fseek(fp, 0, SEEK_END) != 0) { fclose(fp); return false; }
    sz = ftell(fp);
    if (sz <= 0 || fseek(fp, 0, SEEK_SET) != 0) { fclose(fp); return false; }
    out->data = (uint8_t *)malloc((size_t)sz);
    if (!out->data) { fclose(fp); return false; }
    if (fread(out->data, 1, (size_t)sz, fp) != (size_t)sz) {
        free(out->data);
        fclose(fp);
        return false;
    }
    out->size = (size_t)sz;
    fclose(fp);
    return true;
}

static WorldEvent native_apply_landing(GameModel *m, bool room_changed, const DungeonRomSource *rom) {
    return world_apply_landing_terrain_ex(m, room_changed, rom, NULL, NULL);
}

static WorldEvent native_collapse_crumbled(GameModel *m, const DungeonRomSource *rom) {
    return world_collapse_crumbled_ex(m, rom, NULL, NULL);
}

static GameTurnOps make_native_ops(const DungeonRomSource *rom) {
    GameTurnOps ops;
    ops.rom                   = rom;
    ops.gen_floor             = dungeon_generate_floor;
    ops.spawn_monsters        = monsters_spawn_floor;
    ops.on_floor_entered      = world_on_floor_entered;
    ops.find_monster_at       = monsters_find_at;
    ops.player_attack_slot    = combat_player_attack_slot;
    ops.damage_monster_slot   = combat_damage_monster_slot;
    ops.check_quest_complete  = combat_check_quest_complete;
    ops.run_monster_turn      = monsters_run_turn;
    ops.change_monsters_room  = monsters_change_in_active_room;
    ops.clear_monsters_room   = monsters_clear_active_room;
    ops.recalc_equipment      = inv_recalc_equipment;
    ops.compact_inventory     = inv_compact;
    ops.open_chest            = item_open_chest;
    ops.pickup_at_player      = item_pickup_at_player;
    ops.begin_pickup          = item_begin_pickup_at_player;
    ops.confirm_pickup        = item_confirm_pickup;
    ops.drop_slot             = item_drop_slot;
    ops.use_slot              = item_use_slot;
    ops.step_aim              = item_step_aim_cursor;
    ops.step_adj              = item_step_adj_item;
    ops.tick_status           = status_tick_turn;
    ops.world_step            = world_step;
    ops.apply_landing_terrain = native_apply_landing;
    ops.collapse_crumbled     = native_collapse_crumbled;
    return ops;
}

static uint8_t parse_action_mask(const char *action) {
    uint8_t mask = 0u;
    const char *p = action;
    while (*p != '\0') {
        char tok[32];
        size_t len = 0u;
        while (*p != '\0' && *p != '+' && *p != ',') {
            if (len + 1u < sizeof(tok)) {
                tok[len++] = *p;
            }
            p++;
        }
        tok[len] = '\0';
        if (*p == '+' || *p == ',') p++;

        if (strcmp(tok, "right") == 0)       mask |= INPUT_RIGHT;
        else if (strcmp(tok, "left") == 0)   mask |= INPUT_LEFT;
        else if (strcmp(tok, "up") == 0)     mask |= INPUT_UP;
        else if (strcmp(tok, "down") == 0)   mask |= INPUT_DOWN;
        else if (strcmp(tok, "a") == 0)      mask |= INPUT_A;
        else if (strcmp(tok, "b") == 0)      mask |= INPUT_B;
        else if (strcmp(tok, "select") == 0) mask |= INPUT_SELECT;
        else if (strcmp(tok, "start") == 0)  mask |= INPUT_START;
    }
    return mask;
}

static const char *turn_phase_name(const GameModel *m) {
    if (m->scene == SCENE_TITLE) return "TITLE";
    if (m->scene == SCENE_GUILD) return "GUILD";
    if (m->dungeon.run_outcome == RUN_GAME_OVER) return "GAME_OVER";
    if (m->dungeon.run_outcome == RUN_CLEARED) return "CLEARED";
    switch (m->combat.substate) {
        case SUBSTATE_EXPLORE:      return "EXPLORE";
        case SUBSTATE_TARGET_ADJ:   return "TARGET_ADJ";
        case SUBSTATE_ITEM_MENU:    return "ITEM_MENU";
        case SUBSTATE_ITEM_SLOT:    return "ITEM_SLOT";
        case SUBSTATE_AIM_CURSOR:   return "AIM_CURSOR";
        case SUBSTATE_ADJ_ITEM:     return "ADJ_ITEM";
        case SUBSTATE_PAUSE_MENU:   return "PAUSE_MENU";
        case SUBSTATE_PAUSE_STATUS: return "PAUSE_STATUS";
        case SUBSTATE_PAUSE_MAP:    return "PAUSE_MAP";
        case SUBSTATE_POPUP:
            switch (m->combat.popup_kind) {
                case POPUP_PICKUP_GOLD: return "POPUP_GOLD";
                case POPUP_PICKUP_ITEM: return "POPUP_ITEM";
                case POPUP_STAT:        return "POPUP_STAT";
                case POPUP_ORB_SCAN:    return "POPUP_ORB";
                default:                return "POPUP";
            }
        default:                  return "OTHER";
    }
}

static const char *target_kind_name(uint8_t k) {
    switch (k) {
        case TARGET_NONE:    return "NONE";
        case TARGET_MONSTER: return "MONSTER";
        case TARGET_CHEST:   return "CHEST";
        default:             return "OTHER";
    }
}

static void emit_snapshot(const GameModel *m, int step_index, const char *action) {
    uint8_t i, r, c;
    bool first;

    printf("{\"impl\":\"NATIVE_C\",\"step_index\":%d,\"action\":\"%s\",", step_index, action);
    printf("\"turn_phase\":\"%s\",\"raw_phase\":%u,", turn_phase_name(m), (unsigned)m->combat.substate);

    /* Target state */
    if (m->combat.substate == SUBSTATE_TARGET_ADJ || m->combat.substate == SUBSTATE_AIM_CURSOR ||
        m->combat.substate == SUBSTATE_ADJ_ITEM) {
        uint8_t norm_slot = (m->combat.target_kind == TARGET_CHEST) ? 0u : m->combat.target_slot;
        printf("\"target\":{\"kind\":\"%s\",\"slot\":%u,\"row\":%u,\"col\":%u},",
               target_kind_name(m->combat.target_kind),
               (unsigned)norm_slot,
               (unsigned)m->combat.cursor_row,
               (unsigned)m->combat.cursor_col);
    } else {
        printf("\"target\":{\"kind\":\"NONE\",\"slot\":0,\"row\":0,\"col\":0},");
    }

    /* Player state */
    printf("\"player\":{\"active_room\":%u,\"row\":%u,\"col\":%u,\"facing\":%u,"
           "\"hp\":%u,\"max_hp\":%u,\"attack\":%u,\"defense\":%u,\"lucky\":%u,"
           "\"eff_attack\":%u,\"eff_defense\":%u,\"run_outcome\":%u},",
           (unsigned)m->dungeon.active_room,
           (unsigned)m->dungeon.player_row,
           (unsigned)m->dungeon.player_col,
           (unsigned)m->dungeon.player_facing,
           (unsigned)m->stats.hp,
           (unsigned)m->stats.max_hp,
           (unsigned)m->stats.attack,
           (unsigned)m->stats.defense,
           (unsigned)m->stats.lucky,
           (unsigned)cn_effective_attack(m),
           (unsigned)cn_effective_defense(m),
           (unsigned)m->dungeon.run_outcome);

    /* Status state (including ASM $C25F room_entry_mercy) */
    printf("\"status\":{\"poison_turns\":%u,\"active_buff\":%u,\"buff_turns\":%u,\"room_entry_mercy\":%u},",
           (unsigned)m->combat.poison_turns,
           (unsigned)m->combat.active_buff,
           (unsigned)m->combat.buff_turns,
           (unsigned)m->combat.room_entry_mercy);

    /* Quest & floor */
    printf("\"quest\":{\"quest_type\":%u,\"quest_level\":%u,\"quest_target\":%u,"
           "\"quest_progress\":%u,\"quest_complete\":%u,\"floor\":%u,"
           "\"room_count\":%u,\"is_dark_floor\":%u},",
           (unsigned)m->quest.quest_type,
           (unsigned)m->quest.quest_level,
           (unsigned)m->quest.quest_target,
           (unsigned)m->dungeon.quest_progress,
           (unsigned)m->dungeon.quest_complete,
           (unsigned)m->current_floor,
           (unsigned)m->dungeon.room_count,
           (unsigned)m->dungeon.is_dark_floor);

    /* 8-slot inventory */
    printf("\"inventory\":[");
    for (i = 0u; i < MODEL_INVENTORY_SIZE; i++) {
        printf("%s%u", i ? "," : "", (unsigned)m->inventory[i]);
    }
    printf("],");

    /* Active room normalized tiles + dark_rows */
    printf("\"active_room_tiles\":[");
    if (m->dungeon.active_room >= 1u && m->dungeon.active_room <= DUNGEON_MAX_ROOMS) {
        const DungeonRoom *rm = &m->dungeon.rooms[m->dungeon.active_room - 1u];
        for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
            printf("%s[", r ? "," : "");
            for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                uint8_t raw = rm->tiles[r][c];
                if (c) printf(",");
                if ((raw & DUNGEON_OVERLAY_FLAG) != 0u) {
                    uint8_t idx = (uint8_t)(raw & 0x7Fu);
                    uint8_t ov = (idx < DUNGEON_MAX_OVERLAYS) ? m->dungeon.overlay_item[idx] : 0u;
                    printf("\"OV:0x%02X\"", (unsigned)ov);
                } else {
                    printf("%u", (unsigned)raw);
                }
            }
            printf("]");
        }
        printf("],\"active_room_dark_rows\":[");
        for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
            printf("%s%u", r ? "," : "", (unsigned)rm->dark_rows[r]);
        }
        printf("],");
    } else {
        printf("],\"active_room_dark_rows\":[],");
    }

    /* Monsters */
    printf("\"monsters\":[");
    first = true;
    for (i = 0u; i < DUNGEON_MAX_MONSTERS; i++) {
        const MonsterSlot *ms = &m->combat.monsters[i];
        if (ms->class_id != 0u) {
            if (!first) printf(",");
            first = false;
            printf("{\"slot\":%u,\"class_id\":%u,\"room_id\":%u,\"row\":%u,\"col\":%u,\"hp\":%u,\"ai_state\":%u}",
                   (unsigned)i,
                   (unsigned)ms->class_id,
                   (unsigned)ms->room_id,
                   (unsigned)ms->row,
                   (unsigned)ms->col,
                   (unsigned)ms->hp,
                   (unsigned)ms->ai_state);
        }
    }
    printf("],\"rng_state\":%u", (unsigned)m->rng_state);
#ifdef CN_DETERMINISTIC_RNG
    {
        uint32_t cur_total = g_det_rng_log.total_calls;
        uint32_t start_seq = g_det_rng_log.consumed_calls;
        uint32_t delta     = cur_total - start_seq;
        if (g_det_rng_log.overflowed != 0u || delta > CN_DET_RNG_LOG_CAP) {
            fprintf(stderr,
                    "ERROR: deterministic C RNG log overflow at step %d (%s): delta=%lu > cap=%u (overflowed=%u)\n",
                    step_index, action, (unsigned long)delta, (unsigned)CN_DET_RNG_LOG_CAP,
                    (unsigned)g_det_rng_log.overflowed);
            exit(4);
        }
        printf(",\"rng_total_calls\":%lu,\"rng_calls\":[", (unsigned long)cur_total);
        {
            uint32_t s;
            bool rfirst = true;
            for (s = start_seq; s < cur_total; s++) {
                const CnDetRngEntry *e = &g_det_rng_log.entries[s & (CN_DET_RNG_LOG_CAP - 1u)];
                if (e->site_id == CN_RNG_SITE_UNKNOWN) {
                    fprintf(stderr, "ERROR: unknown RNG site_id=0 at seq=%lu\n", (unsigned long)s);
                    exit(4);
                }
                if (!rfirst) printf(",");
                rfirst = false;
                printf("{\"seq\":%lu,\"site_id\":%u,\"bound\":%u,\"pre_state\":%u,\"post_state\":%u,\"result\":%u}",
                       (unsigned long)s,
                       (unsigned)e->site_id,
                       (unsigned)e->bound,
                       (unsigned)e->pre_state,
                       (unsigned)e->post_state,
                       (unsigned)e->result);
            }
        }
        printf("]");
        g_det_rng_log.consumed_calls = cur_total;
    }
#endif
    printf("}\n");
}

int main(int argc, char **argv) {
    HostRom hrom;
    DungeonRomSource rom;
    GameTurnOps ops;
    GameModel m;
    char line[512];
    int step_index = 0;

    if (argc < 2) {
        fprintf(stderr, "Usage: %s <path/to/game.gb>\n", argv[0]);
        return 2;
    }
    if (!load_rom(argv[1], &hrom)) {
        fprintf(stderr, "ERROR: cannot load ROM: %s\n", argv[1]);
        return 2;
    }

    rom.read_u8 = host_rom_read;
    rom.ctx     = &hrom;
    ops         = make_native_ops(&rom);
    game_model_init(&m);

    while (fgets(line, (int)sizeof(line), stdin) != NULL) {
        char cmd[64];
        size_t n = strlen(line);
        while (n > 0u && (line[n - 1u] == '\n' || line[n - 1u] == '\r')) {
            line[--n] = '\0';
        }
        if (n == 0u || line[0] == '#') continue;

        if (sscanf(line, "%63s", cmd) != 1) continue;

        if (strcmp(cmd, "init_floor") == 0) {
            unsigned qtype = 1u, qlvl = 1u, flr = 1u, seed = 0x1991u;
            if (sscanf(line, "%*s %u %u %u %x", &qtype, &qlvl, &flr, &seed) != 4) {
                fprintf(stderr, "ERROR: bad init_floor syntax: %s\n", line);
                free(hrom.data);
                return 2;
            }
            game_model_init(&m);
            m.scene              = SCENE_DUNGEON;
            m.quest.quest_type   = (uint8_t)qtype;
            m.quest.quest_level  = (uint8_t)qlvl;
            m.quest.quest_target = quest_target_for((uint8_t)qtype, (uint8_t)qlvl);
            m.stats              = base_stats_for_level((uint8_t)qlvl);
            m.current_floor      = (uint8_t)flr;
            m.rng_state          = (uint16_t)seed;
#ifdef CN_DETERMINISTIC_RNG
            cn_det_rng_reset(m.rng_state);
#endif
            if (!dungeon_generate_floor(&m, &rom)) {
                fprintf(stderr, "ERROR: dungeon_generate_floor failed (q=%u lvl=%u f=%u seed=0x%04X)\n",
                        qtype, qlvl, flr, seed);
                free(hrom.data);
                return 3;
            }
            monsters_spawn_floor(&m, &rom);
            world_on_floor_entered(&m);
            step_index = 0;
            emit_snapshot(&m, 0, "init");
        } else if (strcmp(cmd, "set_inv") == 0) {
            unsigned v[8] = {0};
            int got = sscanf(line, "%*s %x %x %x %x %x %x %x %x",
                             &v[0], &v[1], &v[2], &v[3], &v[4], &v[5], &v[6], &v[7]);
            for (int k = 0; k < 8; k++) {
                m.inventory[k] = (k < got) ? (uint8_t)v[k] : 0u;
            }
            inv_recalc_equipment(&m);
        } else if (strcmp(cmd, "set_hp") == 0) {
            unsigned hp = 10u;
            if (sscanf(line, "%*s %u", &hp) == 1) {
                m.stats.hp = (uint8_t)hp;
            }
        } else if (strcmp(cmd, "set_poison") == 0) {
            unsigned pt = 0u;
            if (sscanf(line, "%*s %u", &pt) == 1) {
                m.combat.poison_turns = (uint8_t)pt;
            }
        } else if (strcmp(cmd, "set_buff") == 0) {
            unsigned btype = 0u, bturns = 0u, mag = 0u;
            int got = sscanf(line, "%*s %x %u %u", &btype, &bturns, &mag);
            if (got >= 2) {
                m.combat.active_buff = (uint8_t)btype;
                m.combat.buff_turns  = (uint8_t)bturns;
                m.combat.temp_atk_bonus = (btype == BUFF_ATTACK) ? (uint8_t)(got >= 3 ? mag : 4u) : 0u;
                m.combat.temp_def_bonus = (btype == BUFF_DEFENSE) ? (uint8_t)(got >= 3 ? mag : 4u) : 0u;
            }
        } else if (strcmp(cmd, "clear_monsters") == 0) {
            memset(m.combat.monsters, 0, sizeof(m.combat.monsters));
            memset(m.combat.room_monster_budget, 0, sizeof(m.combat.room_monster_budget));
        } else if (strcmp(cmd, "set_monster") == 0) {
            unsigned sl = 0u, cls = 0u, rid = 1u, rr = 1u, cc = 1u, drop = 0u, hp_ov = 0u;
            int got = sscanf(line, "%*s %u %u %u %u %u %x %u", &sl, &cls, &rid, &rr, &cc, &drop, &hp_ov);
            if (got >= 5 && sl < DUNGEON_MAX_MONSTERS) {
                monster_init_slot(&m, (uint8_t)sl, (uint8_t)cls, (uint8_t)rid, (uint8_t)rr, (uint8_t)cc, &rom, false);
                if (got >= 6 && drop != 0u) {
                    m.combat.monsters[sl].drop_item = (uint8_t)drop;
                }
                if (got >= 7 && hp_ov != 0u) {
                    m.combat.monsters[sl].hp          = (uint8_t)hp_ov;
                    m.combat.monsters[sl].extra_state = (uint8_t)hp_ov;
                }
            }
        } else if (strcmp(cmd, "set_tile") == 0) {
            unsigned rid = 1u, rr = 0u, cc = 0u, tid = 9u;
            if (sscanf(line, "%*s %u %u %u %x", &rid, &rr, &cc, &tid) == 4 &&
                rid >= 1u && rid <= DUNGEON_MAX_ROOMS && rr < DUNGEON_ROOM_ROWS && cc < DUNGEON_ROOM_COLS) {
                m.dungeon.rooms[rid - 1u].tiles[rr][cc] = (uint8_t)tid;
                world_update_warnings(&m.dungeon);
            }
        } else if (strcmp(cmd, "set_overlay") == 0) {
            unsigned rid = 1u, rr = 0u, cc = 0u, osl = 50u, oitem = 1u, ounder = 9u;
            if (sscanf(line, "%*s %u %u %u %u %x %x", &rid, &rr, &cc, &osl, &oitem, &ounder) == 6 &&
                rid >= 1u && rid <= DUNGEON_MAX_ROOMS && rr < DUNGEON_ROOM_ROWS && cc < DUNGEON_ROOM_COLS &&
                osl >= 1u && osl < DUNGEON_MAX_OVERLAYS) {
                m.dungeon.overlay_item[osl]       = (uint8_t)oitem;
                m.dungeon.overlay_under_tile[osl] = (uint8_t)ounder;
                m.dungeon.rooms[rid - 1u].tiles[rr][cc] = (uint8_t)(DUNGEON_OVERLAY_FLAG | osl);
                if (osl > m.dungeon.overlay_count) m.dungeon.overlay_count = (uint8_t)osl;
            }
        } else if (strcmp(cmd, "set_player_pos") == 0) {
            unsigned rid = 1u, rr = 0u, cc = 0u;
            if (sscanf(line, "%*s %u %u %u", &rid, &rr, &cc) == 3 &&
                rid >= 1u && rid <= DUNGEON_MAX_ROOMS && rr < DUNGEON_ROOM_ROWS && cc < DUNGEON_ROOM_COLS) {
                m.dungeon.active_room = (uint8_t)rid;
                m.dungeon.player_row  = (uint8_t)rr;
                m.dungeon.player_col  = (uint8_t)cc;
                world_update_warnings(&m.dungeon);
            }
        } else if (strcmp(cmd, "set_quest_flags") == 0) {
            unsigned qcomp = 0u, qprog = 0u, qtgt = 3u;
            if (sscanf(line, "%*s %u %u %u", &qcomp, &qprog, &qtgt) == 3) {
                m.dungeon.quest_complete = (uint8_t)qcomp;
                m.dungeon.quest_progress = (uint8_t)qprog;
                m.quest.quest_target     = (uint8_t)qtgt;
            }
        } else if (strcmp(cmd, "set_fairy_under") == 0) {
            unsigned u = 9u;
            if (sscanf(line, "%*s %x", &u) == 1) {
                m.combat.fairy_cage_under_tile = (uint8_t)u;
            }
        } else if (strcmp(cmd, "set_dark_all") == 0) {
            unsigned rid = 1u;
            if (sscanf(line, "%*s %u", &rid) == 1 && rid >= 1u && rid <= DUNGEON_MAX_ROOMS) {
                m.dungeon.is_dark_floor = 1u;
                for (uint8_t r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
                    m.dungeon.rooms[rid - 1u].dark_rows[r] = 0x03FFu;
                }
            }
        } else if (strcmp(cmd, "set_stats") == 0) {
            unsigned hp = 10u, mhp = 10u, atk = 4u, dfn = 4u, lck = 4u, qt = 3u;
            if (sscanf(line, "%*s %u %u %u %u %u %u", &hp, &mhp, &atk, &dfn, &lck, &qt) == 6) {
                m.stats.hp           = (uint8_t)hp;
                m.stats.max_hp       = (uint8_t)mhp;
                m.stats.attack       = (uint8_t)atk;
                m.stats.defense      = (uint8_t)dfn;
                m.stats.lucky        = (uint8_t)lck;
                m.quest.quest_target = (uint8_t)qt;
            }
        } else if (strcmp(cmd, "seed_rng") == 0) {
            unsigned seed = 0u;
            if (sscanf(line, "%*s %x", &seed) == 1) {
                m.rng_state = (uint16_t)seed;
#ifdef CN_DETERMINISTIC_RNG
                cn_det_rng_reset(m.rng_state);
#endif
            }
        } else if (strcmp(cmd, "step") == 0) {
            char act[64];
            if (sscanf(line, "%*s %63s", act) != 1) {
                fprintf(stderr, "ERROR: bad step syntax: %s\n", line);
                free(hrom.data);
                return 2;
            }
            (void)game_turn_step(&m, parse_action_mask(act), &ops);
            step_index++;
            emit_snapshot(&m, step_index, act);
        } else if (strcmp(cmd, "snapshot") == 0) {
            char lbl[64] = "snapshot";
            (void)sscanf(line, "%*s %63s", lbl);
            emit_snapshot(&m, step_index, lbl);
        } else {
            fprintf(stderr, "ERROR: unknown trace command: %s\n", line);
            free(hrom.data);
            return 2;
        }
    }

    free(hrom.data);
    return 0;
}
