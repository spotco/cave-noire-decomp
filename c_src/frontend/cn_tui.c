/*
 * Cave Noire — Minimal Alternate Desktop Frontend (c_src/frontend/cn_tui.c)
 *
 * Step 3.4.7: Playable pure-C99 terminal frontend exercising ONLY the portable
 * core contract (`cn_core.h` -> `cn_data.h` + `game_model.h` enums/constants):
 *   - ZERO internal engine header includes
 *   - ZERO reads or writes of `GameModel` internals (`inst.model_storage`)
 *   - Supports both full ROM (`cn_data_init_rom_buffer`) and 32 KB Bank 2+3
 *     table-pack (`--banks-only` -> `cn_data_init_banks`) modes
 *   - Atomic file-backed 512-byte Konami SRAM persistence (`CnSaveStore`)
 *     compatible with `src/game.gb` (MBC2) and `c_src/cave_noire_c.gb` (MBC5)
 *   - Renders all 12 scenes purely from `cn_view_*()` snapshots & `CnEventBuffer`
 *   - Dual mode: interactive keyboard play OR deterministic `--script` /
 *     `--trace-json` / `--dump-screen` mode for 4-way differential verification
 *     (`ASM == GB_C == NATIVE_C == ALT_FRONTEND`)
 *
 * Usage:
 *   cave_noire_tui [rom_path] [--banks-only] [--save file.ram | --no-save]
 *                  [--seed 0x1991] [--plain] [--script path|-]
 *                  [--trace-json] [--dump-screen]
 */

#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif

#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <errno.h>

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <conio.h>
#else
#include <termios.h>
#include <unistd.h>
#endif

#include "cn_core.h"

/* -------------------------------------------------------------------------
 * Display Name Tables (Charmap, Quests, Items, Monsters)
 * ------------------------------------------------------------------------- */

static char decode_cn_char(uint8_t ch) {
    if (ch <= 0x19u) return (char)('A' + ch);
    if (ch <= 0x33u) return (char)('a' + (ch - 0x1Au));
    switch (ch) {
        case 0x34u: return '.';
        case 0x35u: return '!';
        case 0x36u: return '?';
        case 0x37u: return '-';
        case 0x38u: return ',';
        case 0x39u: return '\'';
        case 0x3Au: return ' ';
        default:    return ' ';
    }
}

static void decode_player_name(const uint8_t raw[MODEL_NAME_LEN], char out[MODEL_NAME_LEN + 1u]) {
    uint8_t i;
    for (i = 0u; i < MODEL_NAME_LEN; i++) {
        out[i] = decode_cn_char(raw[i]);
    }
    out[MODEL_NAME_LEN] = '\0';
}

static const char *quest_name(uint8_t q) {
    switch (q) {
        case QUEST_MONSTER: return "Monster";
        case QUEST_GOLD:    return "Gold";
        case QUEST_ORB:     return "Orb";
        case QUEST_FAIRY:   return "Fairy";
        default:            return "None";
    }
}

static const char *item_name(uint8_t id) {
    switch (id) {
        case ITEM_NONE:     return "(empty)";
        case ITEM_HEAL:     return "Heal";
        case ITEM_ANTIDOTE: return "Antidote";
        case ITEM_FIRE:     return "Fire";
        case ITEM_STAIRS:   return "Stairs";
        case ITEM_BOULDER:  return "Boulder";
        case ITEM_LUCK:     return "Luck+1";
        case ITEM_ORB:      return "Orb";
        case ITEM_ATTACK:   return "Attack";
        case ITEM_DEFENSE:  return "Defense";
        case ITEM_CLOAK:    return "Cloak";
        case ITEM_HEAL_B:   return "Heal";
        case ITEM_FLIGHT:   return "Flight";
        case ITEM_LAMPLIT:  return "Lamplit";
        case ITEM_FAIGAA:   return "Faigaa";
        case ITEM_GOLD_A:   return "Gold";
        case ITEM_GOLD_B:   return "Gold+";
        case ITEM_HP_UP:    return "HP Up";
        case ITEM_CHANGE:   return "Change";
        case ITEM_KEY:      return "Key";
        case ITEM_SWORD_1:  return "Sword+1";
        case ITEM_SWORD_2:  return "Sword+2";
        case ITEM_SWORD_3:  return "Sword+3";
        case ITEM_SWORD_4:  return "Sword+5";
        case ITEM_SHIELD_1: return "Shield+1";
        case ITEM_SHIELD_2: return "Shield+2";
        case ITEM_SHIELD_3: return "Shield+3";
        case ITEM_SHIELD_4: return "Shield+5";
        default:            return "Scroll?";
    }
}

static const char *monster_class_name(uint8_t cid) {
    switch (cid) {
        case  2u: return "Slime";
        case  3u: return "Tarantula";
        case  4u: return "Barokusu";
        case  5u: return "Death";
        case  6u: return "Crab";
        case  7u: return "Bat";
        case  8u: return "Goblin";
        case  9u: return "Ghost";
        case 10u: return "Beetle";
        case 11u: return "Knight";
        case 12u: return "Ogre";
        case 13u: return "Wraith";
        case 14u: return "Scorpion";
        case 15u: return "Lizard";
        case 16u: return "Golem";
        case 17u: return "Serpent";
        case 18u: return "Pester";
        case 19u: return "Minotaur";
        case 20u: return "Demon";
        case 21u: return "Wyvern";
        case 22u: return "Shadow";
        case 23u: return "Statue";
        case 24u: return "Dragon";
        case 25u: return "Mimic";
        case 26u: return "Specter";
        case 27u: return "Phantom";
        default:  return "Monster";
    }
}

static char monster_glyph(const CnMonsterView *mv) {
    if (mv->is_sleeping_mimic != 0u) {
        return '$';
    }
    if (mv->class_id >= 2u && mv->class_id <= 27u) {
        return (char)('A' + (mv->class_id - 2u));
    }
    return 'M';
}

static const char *scene_name(uint8_t s) {
    switch (s) {
        case SCENE_TITLE:           return "TITLE";
        case SCENE_GUILD:           return "GUILD";
        case SCENE_CONFIG_AVATAR:   return "CONFIG_AVATAR";
        case SCENE_CONFIG_NAME:     return "CONFIG_NAME";
        case SCENE_QUEST_SELECT:    return "QUEST_SELECT";
        case SCENE_LEVEL_SELECT:    return "LEVEL_SELECT";
        case SCENE_QUEST_CONFIRM:   return "QUEST_CONFIRM";
        case SCENE_CHARACTER_SHEET: return "CHARACTER_SHEET";
        case SCENE_ITEM_LOADOUT:    return "ITEM_LOADOUT";
        case SCENE_DUNGEON_READY:   return "DUNGEON_READY";
        case SCENE_DUNGEON:         return "DUNGEON";
        case SCENE_CONFIG_MENU:     return "CONFIG_MENU";
        default:                    return "UNKNOWN";
    }
}

/* -------------------------------------------------------------------------
 * Atomic File-Backed 512-Byte Konami Save Store (`CnSaveStore`)
 * ------------------------------------------------------------------------- */

typedef struct {
    char     path[512];
    uint8_t  buf[SRAM_SAVE_SIZE];
    bool     loaded_once;
    uint16_t flush_count;
} FileSaveBacking;

static uint8_t *file_save_map_rw(void *ctx) {
    FileSaveBacking *bk = (FileSaveBacking *)ctx;
    if (bk == NULL || bk->path[0] == '\0') {
        return NULL;
    }
    if (!bk->loaded_once) {
        FILE *fp;
        errno = 0;
        fp = fopen(bk->path, "rb");
        if (fp == NULL) {
            if (errno != ENOENT) {
                /* Existing path unreadable (directory, EACCES, I/O error):
                 * fail cleanly instead of treating it as a blank save.
                 */
                return NULL;
            }
            memset(bk->buf, 0xFF, sizeof(bk->buf));
        } else {
            size_t got = fread(bk->buf, 1u, SRAM_SAVE_SIZE, fp);
            bool io_err = (ferror(fp) != 0);
            fclose(fp);
            if (io_err || got < SRAM_SAVE_SIZE) {
                /* Truncated or unreadable existing save: refuse to clobber it. */
                return NULL;
            }
        }
        bk->loaded_once = true;
    }
    return bk->buf;
}

static bool write_atomic_512(const char *path, const uint8_t buf[SRAM_SAVE_SIZE]) {
    char tmp_path[544];
    FILE *fp;
    if (snprintf(tmp_path, sizeof(tmp_path), "%s.tmp", path) >= (int)sizeof(tmp_path)) {
        return false;
    }
    fp = fopen(tmp_path, "wb");
    if (fp == NULL) {
        return false;
    }
    if (fwrite(buf, 1u, SRAM_SAVE_SIZE, fp) != SRAM_SAVE_SIZE || fflush(fp) != 0) {
        fclose(fp);
        remove(tmp_path);
        return false;
    }
    if (fclose(fp) != 0) {
        remove(tmp_path);
        return false;
    }
#ifdef _WIN32
    if (!MoveFileExA(tmp_path, path, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
        remove(tmp_path);
        return false;
    }
#else
    if (rename(tmp_path, path) != 0) {
        remove(tmp_path);
        return false;
    }
#endif
    return true;
}

static bool file_save_unmap_rw(bool dirty, void *ctx) {
    FileSaveBacking *bk = (FileSaveBacking *)ctx;
    if (bk == NULL) {
        return false;
    }
    if (!dirty) {
        return true;
    }
    if (!write_atomic_512(bk->path, bk->buf)) {
        return false;
    }
    bk->flush_count++;
    return true;
}

static void file_save_store_init(FileSaveBacking *bk, const char *path, CnSaveStore *out_store) {
    memset(bk, 0, sizeof(*bk));
    memset(out_store, 0, sizeof(*out_store));
    snprintf(bk->path, sizeof(bk->path), "%s", path);
    out_store->map_rw   = file_save_map_rw;
    out_store->unmap_rw = file_save_unmap_rw;
    out_store->ctx      = bk;
}

/* -------------------------------------------------------------------------
 * Semantic Event Log Ring Buffer
 * ------------------------------------------------------------------------- */

#define LOG_MAX_LINES 8u
#define LOG_LINE_LEN  96u

typedef struct {
    char    lines[LOG_MAX_LINES][LOG_LINE_LEN];
    uint8_t count;
} EventLog;

static void event_log_push(EventLog *log, const char *msg) {
    if (log->count < LOG_MAX_LINES) {
        snprintf(log->lines[log->count++], LOG_LINE_LEN, "%s", msg);
    } else {
        uint8_t i;
        for (i = 0u; i + 1u < LOG_MAX_LINES; i++) {
            memcpy(log->lines[i], log->lines[i + 1u], LOG_LINE_LEN);
        }
        snprintf(log->lines[LOG_MAX_LINES - 1u], LOG_LINE_LEN, "%s", msg);
    }
}

static void format_event(const CnEvent *ev, char out[LOG_LINE_LEN]) {
    switch (ev->type) {
        case CN_EV_SCENE_CHANGED:
            snprintf(out, LOG_LINE_LEN, "Scene: %s -> %s", scene_name(ev->a), scene_name(ev->b));
            break;
        case CN_EV_FLOOR_ENTERED:
            snprintf(out, LOG_LINE_LEN, "Entered B%uF (%u rooms%s)",
                     (unsigned)ev->a, (unsigned)ev->b, ev->c ? ", DARK" : "");
            break;
        case CN_EV_FLOOR_GEN_FAILED:
            snprintf(out, LOG_LINE_LEN, "Floor B%uF generation failed (returned to Guild)", (unsigned)ev->a);
            break;
        case CN_EV_QUEST_COMPLETED:
            snprintf(out, LOG_LINE_LEN, "Quest %s complete (%u/%u)! Exit Door opened!",
                     quest_name(ev->a), (unsigned)ev->b, (unsigned)ev->c);
            break;
        case CN_EV_QUEST_CLEARED:
            snprintf(out, LOG_LINE_LEN, "QUEST CLEARED! %s L%u (unlocked=%u)",
                     quest_name(ev->a), (unsigned)ev->b, (unsigned)ev->c);
            break;
        case CN_EV_PLAYER_DIED:
            snprintf(out, LOG_LINE_LEN, "GAME OVER! Player defeated (cause=%u)", (unsigned)ev->a);
            break;
        case CN_EV_SAVE_LOADED:
            snprintf(out, LOG_LINE_LEN, "Save %s (op=%u)", ev->a ? "loaded" : "initialized blank", (unsigned)ev->b);
            break;
        case CN_EV_SAVE_WRITTEN:
            snprintf(out, LOG_LINE_LEN, "Save written (op=%u)", (unsigned)ev->a);
            break;
        case CN_EV_SAVE_FAILED:
            snprintf(out, LOG_LINE_LEN, "SAVE ERROR (op=%u, status=%u)", (unsigned)ev->a, (unsigned)ev->b);
            break;
        case CN_EV_ROOM_CHANGED:
            snprintf(out, LOG_LINE_LEN, "Moved Room %u -> Room %u (%u,%u)",
                     (unsigned)ev->a, (unsigned)ev->b, (unsigned)ev->c, (unsigned)ev->d);
            break;
        case CN_EV_SECRET_OPENED:
            snprintf(out, LOG_LINE_LEN, "Discovered secret passage in Room %u!", (unsigned)ev->a);
            break;
        case CN_EV_WARPED:
            snprintf(out, LOG_LINE_LEN, "Warped Room %u -> Room %u (%u,%u)",
                     (unsigned)ev->a, (unsigned)ev->b, (unsigned)ev->c, (unsigned)ev->d);
            break;
        case CN_EV_HOLE_FELL:
            snprintf(out, LOG_LINE_LEN, "Fell down hole to B%uF! HP=%u", (unsigned)ev->a, (unsigned)ev->b);
            break;
        case CN_EV_PLAYER_ATTACKED:
            snprintf(out, LOG_LINE_LEN, "Attack dealt %u dmg%s", (unsigned)ev->a, ev->b ? " (KILLED!)" : "");
            break;
        case CN_EV_MONSTER_ATTACKED:
            if (ev->a == COMBAT_DAMAGE_POISON) {
                snprintf(out, LOG_LINE_LEN, "Monster inflicted POISON! HP=%u", (unsigned)ev->b);
            } else {
                snprintf(out, LOG_LINE_LEN, "Monster hit for %u dmg (HP=%u)", (unsigned)ev->a, (unsigned)ev->b);
            }
            break;
        case CN_EV_PLAYER_POISONED:
            snprintf(out, LOG_LINE_LEN, "Poisoned (%u turns remaining)", (unsigned)ev->a);
            break;
        case CN_EV_CHEST_OPENED:
            snprintf(out, LOG_LINE_LEN, "Opened chest at (%u,%u)", (unsigned)ev->b, (unsigned)ev->c);
            break;
        case CN_EV_ITEM_PICKED_UP:
            snprintf(out, LOG_LINE_LEN, "Picked up %s (inv=%u/8)", item_name(ev->a), (unsigned)ev->b);
            break;
        case CN_EV_GOLD_PICKED_UP:
            snprintf(out, LOG_LINE_LEN, "Picked up %u Gold (total=%u)", (unsigned)ev->a, (unsigned)ev->b);
            break;
        case CN_EV_ITEM_USED:
            snprintf(out, LOG_LINE_LEN, "Used %s", item_name(ev->a));
            break;
        case CN_EV_ITEM_DROPPED:
            snprintf(out, LOG_LINE_LEN, "Dropped %s (inv=%u/8)", item_name(ev->a), (unsigned)ev->b);
            break;
        case CN_EV_FAIRY_RESCUED:
            snprintf(out, LOG_LINE_LEN, "Rescued Fairy! (%u/%u)", (unsigned)ev->a, (unsigned)ev->b);
            break;
        default:
            out[0] = '\0';
            break;
    }
}

static void ingest_events(EventLog *log, const CnEventBuffer *evb, const CnStepResult *res) {
    uint8_t i;
    char line[LOG_LINE_LEN];
    if (evb == NULL) return;
    for (i = 0u; i < evb->count; i++) {
        format_event(&evb->items[i], line);
        if (line[0] != '\0') {
            event_log_push(log, line);
        }
    }
    if (res != NULL && (res->critical_events_lost || res->sink_error)) {
        snprintf(line, sizeof(line), "WARNING: event overflow/sink error (crit=%u sink=%u)",
                 (unsigned)res->critical_events_lost, (unsigned)res->sink_error);
        event_log_push(log, line);
    }
}

/* -------------------------------------------------------------------------
 * Normalized JSON Snapshot Emitter (100% from `cn_view_*()` — Zero Internals)
 * ------------------------------------------------------------------------- */

static const char *turn_phase_from_view(const CnSessionView *sv) {
    if (sv->scene == SCENE_TITLE) return "TITLE";
    if (sv->scene == SCENE_GUILD) return "GUILD";
    if (sv->run_outcome == RUN_GAME_OVER) return "GAME_OVER";
    if (sv->run_outcome == RUN_CLEARED) return "CLEARED";
    switch (sv->substate) {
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
            switch (sv->popup_kind) {
                case POPUP_PICKUP_GOLD: return "POPUP_GOLD";
                case POPUP_PICKUP_ITEM: return "POPUP_ITEM";
                case POPUP_STAT:        return "POPUP_STAT";
                case POPUP_ORB_SCAN:    return "POPUP_ORB";
                default:                return "POPUP";
            }
        default:                  return "OTHER";
    }
}

static const char *target_kind_str(uint8_t k) {
    switch (k) {
        case TARGET_NONE:    return "NONE";
        case TARGET_MONSTER: return "MONSTER";
        case TARGET_CHEST:   return "CHEST";
        default:             return "OTHER";
    }
}

static void emit_normalized_json(const CnGame *g, int step_index, const char *action) {
    CnSessionView sv;
    CnPlayerView pv;
    CnQuestView qv;
    CnInventoryView iv;
    CnUiView uv;
    CnDungeonView dv;
    CnRoomView rv;
    CnMonsterView monsters[DUNGEON_MAX_MONSTERS];
    uint8_t mcount, i, r, c;
    bool have_room;

    (void)cn_view_session(g, &sv);
    (void)cn_view_player(g, &pv);
    (void)cn_view_quest(g, &qv);
    (void)cn_view_inventory(g, &iv);
    (void)cn_view_ui(g, &uv);
    (void)cn_view_dungeon(g, &dv);
    have_room = (cn_view_room(g, pv.active_room, &rv) == CN_OK);
    mcount = cn_view_monsters(g, 0u, monsters, DUNGEON_MAX_MONSTERS);

    printf("{\"impl\":\"ALT_FRONTEND\",\"step_index\":%d,\"action\":\"%s\",", step_index, action);
    printf("\"scene\":%u,\"turn_phase\":\"%s\",\"raw_phase\":%u,",
           (unsigned)sv.scene, turn_phase_from_view(&sv), (unsigned)sv.substate);

    if (sv.substate == SUBSTATE_TARGET_ADJ || sv.substate == SUBSTATE_AIM_CURSOR ||
        sv.substate == SUBSTATE_ADJ_ITEM) {
        uint8_t norm_slot = (uv.target_kind == TARGET_CHEST) ? 0u : uv.target_slot;
        printf("\"target\":{\"kind\":\"%s\",\"slot\":%u,\"row\":%u,\"col\":%u},",
               target_kind_str(uv.target_kind), (unsigned)norm_slot,
               (unsigned)uv.cursor_row, (unsigned)uv.cursor_col);
    } else {
        printf("\"target\":{\"kind\":\"NONE\",\"slot\":0,\"row\":0,\"col\":0},");
    }

    printf("\"player\":{\"active_room\":%u,\"row\":%u,\"col\":%u,\"facing\":%u,"
           "\"hp\":%u,\"max_hp\":%u,\"attack\":%u,\"defense\":%u,\"lucky\":%u,"
           "\"eff_attack\":%u,\"eff_defense\":%u,\"run_outcome\":%u},",
           (unsigned)pv.active_room, (unsigned)pv.row, (unsigned)pv.col, (unsigned)pv.facing,
           (unsigned)pv.hp, (unsigned)pv.max_hp, (unsigned)pv.attack, (unsigned)pv.defense,
           (unsigned)pv.lucky, (unsigned)pv.eff_attack, (unsigned)pv.eff_defense,
           (unsigned)sv.run_outcome);

    printf("\"status\":{\"poison_turns\":%u,\"active_buff\":%u,\"buff_turns\":%u,\"room_entry_mercy\":%u},",
           (unsigned)pv.poison_turns, (unsigned)pv.active_buff,
           (unsigned)pv.buff_turns, (unsigned)pv.room_entry_mercy);

    printf("\"quest\":{\"quest_type\":%u,\"quest_level\":%u,\"quest_target\":%u,"
           "\"quest_progress\":%u,\"quest_complete\":%u,\"floor\":%u,"
           "\"room_count\":%u,\"is_dark_floor\":%u},",
           (unsigned)qv.quest_type, (unsigned)qv.quest_level, (unsigned)qv.quest_target,
           (unsigned)qv.quest_progress, (unsigned)qv.quest_complete, (unsigned)sv.current_floor,
           (unsigned)dv.room_count, (unsigned)dv.is_dark_floor);

    printf("\"inventory\":[");
    for (i = 0u; i < MODEL_INVENTORY_SIZE; i++) {
        printf("%s%u", i ? "," : "", (unsigned)iv.slots[i]);
    }
    printf("],");

    printf("\"active_room_tiles\":[");
    if (have_room) {
        for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
            printf("%s[", r ? "," : "");
            for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
                uint8_t raw = rv.tiles[r][c];
                if (c) printf(",");
                if ((raw & DUNGEON_OVERLAY_FLAG) != 0u) {
                    printf("\"OV:0x%02X\"", (unsigned)rv.overlay_items[r][c]);
                } else {
                    printf("%u", (unsigned)raw);
                }
            }
            printf("]");
        }
        printf("],\"active_room_dark_rows\":[");
        for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
            printf("%s%u", r ? "," : "", (unsigned)rv.dark_rows[r]);
        }
        printf("],");
    } else {
        printf("],\"active_room_dark_rows\":[],");
    }

    printf("\"monsters\":[");
    for (i = 0u; i < mcount; i++) {
        printf("%s{\"slot\":%u,\"class_id\":%u,\"room_id\":%u,\"row\":%u,\"col\":%u,\"hp\":%u,\"ai_state\":%u}",
               i ? "," : "", (unsigned)monsters[i].slot, (unsigned)monsters[i].class_id,
               (unsigned)monsters[i].room_id, (unsigned)monsters[i].row, (unsigned)monsters[i].col,
               (unsigned)monsters[i].hp, (unsigned)monsters[i].ai_state);
    }
    printf("],\"rng_state\":%u}\n", (unsigned)sv.rng_state);
}

/* -------------------------------------------------------------------------
 * Pure View-Based Screen Renderer (All 12 Scenes)
 * ------------------------------------------------------------------------- */

static char terrain_glyph(uint8_t raw, uint8_t ov_item) {
    if ((raw & DUNGEON_OVERLAY_FLAG) != 0u) {
        if ((ov_item & DUNGEON_CHEST_CLOSED_BIT) != 0u) return '$';
        switch (ov_item & 0x7Fu) {
            case ITEM_GOLD_A:
            case ITEM_GOLD_B:   return 'g';
            case ITEM_ORB:      return 'o';
            case ITEM_KEY:      return 'k';
            case ITEM_SWORD_1:
            case ITEM_SWORD_2:
            case ITEM_SWORD_3:
            case ITEM_SWORD_4:  return '/';
            case ITEM_SHIELD_1:
            case ITEM_SHIELD_2:
            case ITEM_SHIELD_3:
            case ITEM_SHIELD_4: return ']';
            default:            return '!';
        }
    }
    switch (raw) {
        case TILE_VOID:        return ' ';
        case TILE_FLOOR:       return '.';
        case TILE_HOLE:
        case TILE_PILLAR_BODY: return 'O';
        case TILE_CRUMBLED:    return '=';
        case TILE_CRUMBLE:     return '~';
        case TILE_STAIRS_DOWN: return '>';
        case TILE_EXIT_DOOR:   return 'E';
        case 0x13u:            return 'w'; /* Shallow walkable water stream (Bank 0 $2D8B class 0x01) */
        case TILE_BRIDGE_A:
        case TILE_BRIDGE_B:
        case TILE_BRIDGE_C:    return '-';
        case TILE_LAVA_A:
        case TILE_LAVA_B:
        case TILE_LAVA_PIER:   return '^';
        case TILE_BOULDER:     return '%';
        case TILE_CRACK:
        case TILE_CRACK_RAW:   return ':';
        case TILE_WARP:        return '*';
        case TILE_DARK_FOG:    return '.';
        case TILE_FAIRY_CAGE:  return 'F';
        case 0x24u: case 0x25u: case 0x26u: case 0x27u: case 0x28u: case 0x29u:
            return '.';
        default:               return '#';
    }
}

static char facing_char(uint8_t f) {
    switch (f) {
        case FACING_RIGHT: return '>';
        case FACING_LEFT:  return '<';
        case FACING_UP:    return '^';
        case FACING_DOWN:  return 'v';
        default:           return '@';
    }
}

static const CnMonsterView *find_monster_cell(
    const CnMonsterView *mons, uint8_t mcount, uint8_t r, uint8_t c
) {
    uint8_t i;
    for (i = 0u; i < mcount; i++) {
        if (r >= mons[i].row && r < (uint8_t)(mons[i].row + mons[i].height) &&
            c >= mons[i].col && c < (uint8_t)(mons[i].col + mons[i].width)) {
            return &mons[i];
        }
    }
    return NULL;
}

static const char *cell_ansi_color(
    bool is_player, bool is_cloaked, bool is_cur, bool dark,
    const CnMonsterView *mv, uint8_t raw_tile, uint8_t ov_item
) {
    if (is_cur) return "\033[1;33m";       /* Bright yellow targeting/aim bracket */
    if (is_player) return is_cloaked ? "\033[2;36m" : "\033[1;32m"; /* Green / dim cyan */
    if (dark) return (mv != NULL) ? "\033[1;35m" : "\033[90m";      /* Magenta eyes / dark gray fog */
    if (mv != NULL) return (mv->is_sleeping_mimic != 0u) ? "\033[1;33m" : "\033[1;31m"; /* Red monster */
    if ((raw_tile & DUNGEON_OVERLAY_FLAG) != 0u) {
        return ((ov_item & DUNGEON_CHEST_CLOSED_BIT) != 0u) ? "\033[1;33m" : "\033[33m";
    }
    switch (raw_tile) {
        case 0x13u:            return "\033[1;36m"; /* Cyan shallow water */
        case TILE_LAVA_A:
        case TILE_LAVA_B:
        case TILE_LAVA_PIER:   return "\033[31m";   /* Red lava */
        case TILE_STAIRS_DOWN:
        case TILE_EXIT_DOOR:   return "\033[1;37m"; /* Bright white stairs/exit */
        case TILE_WARP:
        case TILE_FAIRY_CAGE:  return "\033[1;35m"; /* Bright magenta warp/fairy */
        case TILE_HOLE:
        case TILE_PILLAR_BODY:
        case TILE_CRUMBLE:
        case TILE_CRUMBLED:
        case TILE_CRACK:
        case TILE_CRACK_RAW:   return "\033[33m";   /* Yellow hazards */
        case TILE_FLOOR:
        case 0x24u: case 0x25u: case 0x26u: case 0x27u: case 0x28u: case 0x29u:
                               return "\033[2m";    /* Dim floor dots */
        default:               return "\033[90m";   /* Gray walls / boulders */
    }
}

static void render_dungeon(
    const CnGame *g,
    const CnSessionView *sv,
    const CnPlayerView *pv,
    const CnQuestView *qv,
    const CnInventoryView *iv,
    const CnUiView *uv,
    const CnDungeonView *dv,
    const EventLog *log,
    bool use_ansi
) {
    CnRoomView rv;
    CnMonsterView mons[DUNGEON_MAX_MONSTERS];
    uint8_t mcount, r, c, i;
    bool have_room = (cn_view_room(g, pv->active_room, &rv) == CN_OK);
    bool show_cursor = (sv->substate == SUBSTATE_TARGET_ADJ ||
                        sv->substate == SUBSTATE_AIM_CURSOR ||
                        sv->substate == SUBSTATE_ADJ_ITEM);
    const char *eol = use_ansi ? "\033[K\n" : "\n";
    char pname[MODEL_NAME_LEN + 1u];

    decode_player_name(pv->name, pname);
    mcount = cn_view_monsters(g, pv->active_room, mons, DUNGEON_MAX_MONSTERS);

    printf("%s=== CAVE NOIRE [DUNGEON] %s | %s L%u B%uF/%uF | Room %u/%u | Turn %u ===%s%s",
           use_ansi ? "\033[1;37m" : "",
           pname, quest_name(qv->quest_type), (unsigned)qv->quest_level,
           (unsigned)sv->current_floor, (unsigned)qv->max_floor,
           (unsigned)pv->active_room, (unsigned)dv->room_count, (unsigned)sv->turn_count,
           use_ansi ? "\033[0m" : "", eol);

    printf("HP:%2u/%-2u  ATK:%2u(%2u)  DEF:%2u(%2u)  LCK:%2u  Goal:%u/%u%s",
           (unsigned)pv->hp, (unsigned)pv->max_hp,
           (unsigned)pv->attack, (unsigned)pv->eff_attack,
           (unsigned)pv->defense, (unsigned)pv->eff_defense,
           (unsigned)pv->lucky, (unsigned)qv->quest_progress, (unsigned)qv->quest_target,
           qv->quest_complete ? " [EXIT OPEN]" : "");
    if (pv->poison_turns > 0u) printf("  [POISON:%u]", (unsigned)pv->poison_turns);
    if (pv->active_buff == BUFF_ATTACK)  printf("  [ATK+:%u]", (unsigned)pv->buff_turns);
    if (pv->active_buff == BUFF_DEFENSE) printf("  [DEF+:%u]", (unsigned)pv->buff_turns);
    if (pv->active_buff == BUFF_CLOAK)   printf("  [CLOAK:%u]", (unsigned)pv->buff_turns);
    if (pv->room_entry_mercy != 0u)      printf("  [MERCY]");
    if (pv->warning_flags & WORLD_WARN_SECRET_NEAR) printf("  [? SECRET]");
    if (pv->warning_flags & WORLD_WARN_CRACK_AHEAD) printf("  [!! CRACK]");
    if (pv->warning_flags & WORLD_WARN_TRAP_FLOOR)  printf("  [! CRUMBLE]");
    printf("%s", eol);

    printf("+------------------------------+  +- FLOOR MAP ------+%s", eol);
    for (r = 0u; r < DUNGEON_ROOM_ROWS; r++) {
        printf("|");
        for (c = 0u; c < DUNGEON_ROOM_COLS; c++) {
            bool is_cur = (show_cursor && uv->cursor_row == r && uv->cursor_col == c);
            bool is_player = (pv->row == r && pv->col == c);
            bool dark = have_room && cn_room_view_is_dark(&rv, r, c);
            const CnMonsterView *mv = have_room ? find_monster_cell(mons, mcount, r, c) : NULL;
            uint8_t raw_tile = have_room ? rv.tiles[r][c] : 0u;
            uint8_t ov_item  = have_room ? rv.overlay_items[r][c] : 0u;
            char left = is_cur ? '[' : ' ';
            char right = is_cur ? ']' : ' ';
            char ch = ' ';
            if (have_room) {
                if (is_player) {
                    ch = '@';
                    if (!is_cur) {
                        if (pv->active_buff == BUFF_CLOAK) {
                            left = '(';
                            right = ')';
                        } else {
                            right = facing_char(pv->facing);
                        }
                    }
                } else if (dark) {
                    if (mv != NULL) {
                        ch = 'o';
                        if (!is_cur) right = 'o';
                    } else {
                        ch = '?';
                    }
                } else if (mv != NULL) {
                    ch = monster_glyph(mv);
                } else {
                    ch = terrain_glyph(raw_tile, ov_item);
                }
            }
            if (use_ansi) {
                const char *col = cell_ansi_color(
                    is_player, pv->active_buff == BUFF_CLOAK, is_cur, dark, mv, raw_tile, ov_item
                );
                printf("%s%c%c%c\033[0m", col, left, ch, right);
            } else {
                printf("%c%c%c", left, ch, right);
            }
        }
        printf("|  | ");
        for (c = 0u; c < DUNGEON_GRID_DIM; c++) {
            uint8_t rid = dv->floor_grid[r * DUNGEON_GRID_DIM + c];
            if (rid == 0u) {
                printf(". ");
            } else if (rid == pv->active_room) {
                printf("%s@ %s", use_ansi ? "\033[1;32m" : "", use_ansi ? "\033[0m" : "");
            } else if (rid == dv->stairs_room) {
                printf("%s> %s", use_ansi ? "\033[1;37m" : "", use_ansi ? "\033[0m" : "");
            } else if (rid == dv->exit_room && qv->quest_complete) {
                printf("%sE %s", use_ansi ? "\033[1;33m" : "", use_ansi ? "\033[0m" : "");
            } else {
                printf("%u ", (unsigned)rid);
            }
        }
        printf("|%s", eol);
    }
    printf("+------------------------------+  +------------------+%s", eol);

    /* Active substate / popup / item menu / pause menu */
    if (sv->substate == SUBSTATE_PAUSE_MENU) {
        printf("[PAUSE] %sMap   %sStatus   %sBGM:%s   %sRetire   (Up/Down, A=Act, B=Resume, !=Retire)%s",
               (iv->menu_action == PAUSE_OPT_MAP)    ? ">" : " ",
               (iv->menu_action == PAUSE_OPT_STATUS) ? ">" : " ",
               (iv->menu_action == PAUSE_OPT_BGM)    ? ">" : " ",
               (uv->bgm_muted == 0u) ? "ON" : "OFF",
               (iv->menu_action == PAUSE_OPT_RETIRE) ? ">" : " ", eol);
    } else if (sv->substate == SUBSTATE_PAUSE_STATUS) {
        printf("[PAUSE STATUS] %s HP:%u/%u ATK:%u(%u) DEF:%u(%u) LCK:%u (A/B=Resume)%s",
               pname, (unsigned)pv->hp, (unsigned)pv->max_hp,
               (unsigned)pv->attack, (unsigned)pv->eff_attack,
               (unsigned)pv->defense, (unsigned)pv->eff_defense,
               (unsigned)pv->lucky, eol);
    } else if (sv->substate == SUBSTATE_PAUSE_MAP) {
        printf("[PAUSE MAP] Visited mask=0x%03X Active Room %u/%u (A/B=Resume)%s",
               (unsigned)dv->visited_rooms, (unsigned)pv->active_room,
               (unsigned)dv->room_count, eol);
    } else if (sv->substate == SUBSTATE_ITEM_MENU) {
        printf("[ITEM MENU] %sUse   %sDrop   %sClose   (A=Select, B=Cancel)%s",
               (iv->menu_action == ITEM_ACTION_USE) ? ">" : " ",
               (iv->menu_action == ITEM_ACTION_DROP) ? ">" : " ",
               (iv->menu_action == ITEM_ACTION_CLOSE) ? ">" : " ", eol);
    } else if (sv->substate == SUBSTATE_ITEM_SLOT) {
        printf("[ITEM %s] Choose slot (Arrows=Move, A=Confirm, B=Back)%s",
               (iv->menu_action == ITEM_ACTION_DROP) ? "DROP" : "USE", eol);
    } else if (sv->substate == SUBSTATE_TARGET_ADJ) {
        printf("[TARGET] %s at (%u,%u) (A=Act, B=Cancel)%s",
               target_kind_str(uv->target_kind), (unsigned)uv->cursor_row, (unsigned)uv->cursor_col, eol);
    } else if (sv->substate == SUBSTATE_AIM_CURSOR || sv->substate == SUBSTATE_ADJ_ITEM) {
        printf("[AIM %s] Cursor (%u,%u) (Arrows=Move, A=Confirm, B=Cancel)%s",
               item_name(iv->pending_item_id), (unsigned)uv->cursor_row, (unsigned)uv->cursor_col, eol);
    } else if (sv->substate == SUBSTATE_POPUP) {
        if (sv->popup_kind == POPUP_PICKUP_GOLD) {
            printf("[POPUP] Picked up Gold! (Press A/B)%s", eol);
        } else if (sv->popup_kind == POPUP_PICKUP_ITEM) {
            printf("[POPUP] Found %s! (Press A)%s", item_name(iv->pending_pickup_id), eol);
        } else if (sv->popup_kind == POPUP_STAT) {
            printf("[POPUP] Stats updated! HP:%u/%u ATK:%u DEF:%u LCK:%u (Press A/B)%s",
                   (unsigned)pv->hp, (unsigned)pv->max_hp, (unsigned)pv->eff_attack,
                   (unsigned)pv->eff_defense, (unsigned)pv->lucky, eol);
        } else if (sv->popup_kind == POPUP_ORB_SCAN) {
            printf("[POPUP] Orb glow result=%u (Press A/B)%s", (unsigned)iv->last_orb_scan_result, eol);
        }
    }

    /* Inventory 2x4 grid */
    printf("Inventory (%u/8): ", (unsigned)iv->count);
    for (i = 0u; i < MODEL_INVENTORY_SIZE; i++) {
        bool sel = (sv->substate == SUBSTATE_ITEM_SLOT && iv->menu_cursor == i);
        printf("%s%u:%-8s%s", sel ? "[" : " ", (unsigned)(i + 1u), item_name(iv->slots[i]), sel ? "]" : " ");
        if (i == 3u) printf("%s                 ", eol);
    }
    printf("%s", eol);

    /* Active room monsters */
    printf("Room Monsters (%u): ", (unsigned)mcount);
    if (mcount == 0u) {
        printf("(none)%s", eol);
    } else {
        printf("%s", eol);
        for (i = 0u; i < mcount; i++) {
            const CnMonsterView *mv = &mons[i];
            printf("  %c %-9s #%u HP:%2u ATK:%2u DEF:%2u pos:(%u,%u) %ux%u%s%s",
                   monster_glyph(mv),
                   mv->is_sleeping_mimic ? "Chest?" : monster_class_name(mv->class_id),
                   (unsigned)mv->slot, (unsigned)mv->hp, (unsigned)mv->attack, (unsigned)mv->defense,
                   (unsigned)mv->row, (unsigned)mv->col, (unsigned)mv->width, (unsigned)mv->height,
                   mv->is_sleeping_mimic ? " [SLEEPING]" : "", eol);
        }
    }

    if (log != NULL && log->count > 0u) {
        printf("Events:%s", eol);
        for (i = 0u; i < log->count; i++) {
            printf("  - %s%s", log->lines[i], eol);
        }
    }
    printf("Legend: @=You w=Water ^=Lava O=Hole ~=Crumble >=Stairs E=Exit $=Chest A-Z=Monsters%s", eol);
    printf("Keys: WASD/Arrows=Move  Z/Enter=A(Menu/Act)  X/Esc=B(Wait/Cancel)  P=Pause  Q=Quit%s", eol);
}

static void render_screen(const CnGame *g, const CnGameData *data, const EventLog *log, bool use_ansi) {
    CnSessionView sv;
    CnPlayerView pv;
    CnQuestView qv;
    CnInventoryView iv;
    CnUiView uv;
    CnDungeonView dv;
    const char *eol = use_ansi ? "\033[K\n" : "\n";
    char pname[MODEL_NAME_LEN + 1u];
    uint8_t i, r, c;

    (void)cn_view_session(g, &sv);
    (void)cn_view_player(g, &pv);
    (void)cn_view_quest(g, &qv);
    (void)cn_view_inventory(g, &iv);
    (void)cn_view_ui(g, &uv);
    (void)cn_view_dungeon(g, &dv);
    decode_player_name(pv.name, pname);

    if (use_ansi) {
        /* Home cursor in-place inside alternate screen buffer (zero scrollback spam). */
        fputs("\033[H", stdout);
    }

    switch (sv.scene) {
        case SCENE_TITLE:
            printf("================================================%s", eol);
            printf("           CAVE NOIRE (Portable Core TUI)       %s", eol);
            printf("================================================%s", eol);
            printf("  Save status: %s%s", sv.sram_valid ? "Valid 512B Save Loaded" : "Fresh Session", eol);
            printf("  Press Z / Enter (A) or P (Start) to begin.%s", eol);
            printf("  Press Q to quit.%s", eol);
            break;

        case SCENE_GUILD:
            printf("=== GUILD HALL ===%s", eol);
            printf("  Hero: %s (%s)%s", pname, (pv.avatar == AVATAR_PENTARO) ? "Pentaro" : "Hinako", eol);
            printf("  Progress: Monster=L%u%s  Gold=L%u%s  Orb=L%u%s  Fairy=L%u%s%s",
                   (unsigned)(qv.unlocked_level[0] >= MODEL_MASTER_CLEARED ? 10u : qv.unlocked_level[0]),
                   qv.unlocked_level[0] >= MODEL_MASTER_CLEARED ? "*" : "",
                   (unsigned)(qv.unlocked_level[1] >= MODEL_MASTER_CLEARED ? 10u : qv.unlocked_level[1]),
                   qv.unlocked_level[1] >= MODEL_MASTER_CLEARED ? "*" : "",
                   (unsigned)(qv.unlocked_level[2] >= MODEL_MASTER_CLEARED ? 10u : qv.unlocked_level[2]),
                   qv.unlocked_level[2] >= MODEL_MASTER_CLEARED ? "*" : "",
                   (unsigned)(qv.unlocked_level[3] >= MODEL_MASTER_CLEARED ? 10u : qv.unlocked_level[3]),
                   qv.unlocked_level[3] >= MODEL_MASTER_CLEARED ? "*" : "", eol);
            printf("%s  %s Quest%s", eol, (uv.guild_cursor == GUILD_OPTION_QUEST)  ? ">" : " ", eol);
            printf("  %s Config%s", (uv.guild_cursor == GUILD_OPTION_CONFIG) ? ">" : " ", eol);
            break;

        case SCENE_CONFIG_MENU:
            printf("=== CONFIG MENU ===%s", eol);
            printf("  %s Exit to Guild%s", (uv.config_option == CONFIG_OPT_EXIT)   ? ">" : " ", eol);
            printf("  %s Rename Hero%s",   (uv.config_option == CONFIG_OPT_RENAME) ? ">" : " ", eol);
            printf("  %s Erase All%s",     (uv.config_option == CONFIG_OPT_ERASE)  ? ">" : " ", eol);
            if (uv.config_confirm != CONFIG_CONFIRM_NONE) {
                printf("%s  Confirm?  %s OK   %s NO%s", eol,
                       (uv.config_confirm == CONFIG_CONFIRM_OK) ? ">" : " ",
                       (uv.config_confirm == CONFIG_CONFIRM_NO) ? ">" : " ", eol);
            }
            break;

        case SCENE_CONFIG_AVATAR:
            printf("=== SELECT AVATAR ===%s", eol);
            printf("  %s Pentaro   %s Hinako%s",
                   (pv.avatar == AVATAR_PENTARO) ? ">" : " ",
                   (pv.avatar == AVATAR_HINAKO)  ? ">" : " ", eol);
            printf("  (Left/Right to choose, A to confirm)%s", eol);
            break;

        case SCENE_CONFIG_NAME:
            printf("=== NAME ENTRY ===%s", eol);
            printf("  Name: [%s] (cursor=%u)%s%s", pname, (unsigned)pv.name_len, eol, eol);
            for (r = 0u; r < 4u; r++) {
                printf("  ");
                for (c = 0u; c < 15u; c++) {
                    uint8_t idx = (uint8_t)(r * 15u + c);
                    bool sel = (uv.name_grid_row == r && uv.name_grid_col == c);
                    if (idx == 0x3Bu) {
                        printf("%sEND%s", sel ? "[" : " ", sel ? "]" : " ");
                    } else {
                        char ch = decode_cn_char(idx);
                        if (ch == ' ') ch = '_';
                        printf("%s%c%s", sel ? "[" : " ", ch, sel ? "]" : " ");
                    }
                }
                printf("%s", eol);
            }
            printf("  (Arrows=Move, A=Type/END, B=Backspace)%s", eol);
            break;

        case SCENE_QUEST_SELECT:
        case SCENE_LEVEL_SELECT: {
            uint8_t qk = (uv.map_row == 0u)
                ? ((uv.map_col == 0u) ? QUEST_GOLD : QUEST_ORB)
                : ((uv.map_col == 0u) ? QUEST_MONSTER : QUEST_FAIRY);
            uint8_t qidx = (uint8_t)(qk - 1u);
            uint8_t sel_lvl = qv.selected_level[qidx];
            uint8_t unl_lvl = qv.unlocked_level[qidx];
            uint8_t max_fl  = cn_data_max_floor(data, qk, sel_lvl);
            uint8_t tgt     = cn_data_quest_target(qk, sel_lvl);
            printf("=== %s ===%s", (sv.scene == SCENE_LEVEL_SELECT) ? "LEVEL SELECT" : "QUEST SELECT", eol);
            printf("  %s[2] Gold   (L%u)     %s[3] Orb    (L%u)%s",
                   (qk == QUEST_GOLD) ? ">" : " ", (unsigned)qv.selected_level[1],
                   (qk == QUEST_ORB)  ? ">" : " ", (unsigned)qv.selected_level[2], eol);
            printf("  %s[1] Monster(L%u)     %s[4] Fairy  (L%u)%s%s",
                   (qk == QUEST_MONSTER) ? ">" : " ", (unsigned)qv.selected_level[0],
                   (qk == QUEST_FAIRY)   ? ">" : " ", (unsigned)qv.selected_level[3], eol, eol);
            printf("  Selected: %s Quest | Level %u (Unlocked %u%s) | Target: %u | Floors: %u%s",
                   quest_name(qk), (unsigned)sel_lvl,
                   (unsigned)(unl_lvl >= MODEL_MASTER_CLEARED ? 10u : unl_lvl),
                   (unl_lvl >= MODEL_MASTER_CLEARED) ? " MASTER*" : "",
                   (unsigned)tgt, (unsigned)max_fl, eol);
            break;
        }

        case SCENE_QUEST_CONFIRM:
            printf("=== MISSION SCROLL ===%s", eol);
            printf("  Quest:  %s (Level %u)%s", quest_name(qv.quest_type), (unsigned)qv.quest_level, eol);
            printf("  Goal:   %u%s", (unsigned)qv.quest_target, eol);
            printf("%s  %s OK     %s NO%s", eol,
                   (uv.confirm_cursor == CONFIRM_OPTION_OK) ? ">" : " ",
                   (uv.confirm_cursor == CONFIRM_OPTION_NO) ? ">" : " ", eol);
            break;

        case SCENE_CHARACTER_SHEET:
            printf("=== CHARACTER SHEET ===%s", eol);
            printf("  Hero: %s (%s)%s", pname, (pv.avatar == AVATAR_PENTARO) ? "Pentaro" : "Hinako", eol);
            printf("  HP: %u/%u   ATK: %u   DEF: %u   LCK: %u%s",
                   (unsigned)pv.hp, (unsigned)pv.max_hp,
                   (unsigned)pv.attack, (unsigned)pv.defense, (unsigned)pv.lucky, eol);
            printf("  Press A to receive starting items...%s", eol);
            break;

        case SCENE_ITEM_LOADOUT:
        case SCENE_DUNGEON_READY:
            printf("=== STARTING ITEM LOADOUT ===%s", eol);
            for (i = 0u; i < MODEL_STARTING_ITEMS; i++) {
                if (i < uv.loadout_revealed) {
                    printf("  [%u] %s%s", (unsigned)(i + 1u), item_name(iv.slots[i]), eol);
                } else {
                    printf("  [%u] ...%s", (unsigned)(i + 1u), eol);
                }
            }
            if (uv.loadout_revealed >= MODEL_STARTING_ITEMS) {
                printf("  Press A to enter the dungeon!%s", eol);
            }
            break;

        case SCENE_DUNGEON:
            render_dungeon(g, &sv, &pv, &qv, &iv, &uv, &dv, log, use_ansi);
            break;

        default:
            printf("=== SCENE %u ===%s", (unsigned)sv.scene, eol);
            break;
    }

    if (sv.scene != SCENE_DUNGEON && log != NULL && log->count > 0u) {
        printf("%sEvents:%s", eol, eol);
        for (i = 0u; i < log->count; i++) {
            printf("  - %s%s", log->lines[i], eol);
        }
    }
    if (use_ansi) {
        /* Erase any remaining rows below the rendered frame, then flush in one write. */
        fputs("\033[J", stdout);
    }
    fflush(stdout);
}

/* -------------------------------------------------------------------------
 * Input Parsing (Script Actions + Interactive Terminal Keys)
 * ------------------------------------------------------------------------- */

static uint8_t parse_action_mask(const char *action) {
    uint8_t mask = INPUT_NONE;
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

static char g_tui_outbuf[16384];
static bool g_alt_screen_active = false;

static void tui_term_leave(void) {
    if (g_alt_screen_active) {
        fputs("\033[0m\033[?25h\033[?1049l", stdout);
        fflush(stdout);
        g_alt_screen_active = false;
    }
}

static void tui_term_enter(bool use_ansi) {
    if (!use_ansi) return;
#ifdef _WIN32
    {
        HANDLE h = GetStdHandle(STD_OUTPUT_HANDLE);
        DWORD mode = 0u;
#ifndef ENABLE_VIRTUAL_TERMINAL_PROCESSING
#define ENABLE_VIRTUAL_TERMINAL_PROCESSING 0x0004u
#endif
        if (h != INVALID_HANDLE_VALUE && GetConsoleMode(h, &mode)) {
            SetConsoleMode(h, mode | ENABLE_VIRTUAL_TERMINAL_PROCESSING);
        }
    }
#endif
    setvbuf(stdout, g_tui_outbuf, _IOFBF, sizeof(g_tui_outbuf));
    fputs("\033[?1049h\033[?25l\033[2J\033[H", stdout);
    fflush(stdout);
    g_alt_screen_active = true;
    atexit(tui_term_leave);
}

#ifndef _WIN32
static struct termios g_saved_term;
static bool g_term_raw = false;

static void term_restore(void) {
    if (g_term_raw) {
        tcsetattr(STDIN_FILENO, TCSANOW, &g_saved_term);
        g_term_raw = false;
    }
}

static void term_enable_raw(void) {
    struct termios raw;
    if (!isatty(STDIN_FILENO)) return;
    if (tcgetattr(STDIN_FILENO, &g_saved_term) == 0) {
        raw = g_saved_term;
        raw.c_lflag &= (tcflag_t)~(ICANON | ECHO);
        raw.c_cc[VMIN] = 1;
        raw.c_cc[VTIME] = 0;
        if (tcsetattr(STDIN_FILENO, TCSANOW, &raw) == 0) {
            g_term_raw = true;
            atexit(term_restore);
        }
    }
}
#endif

static int read_interactive_key(uint8_t *out_input, bool *out_force_save) {
    *out_input = INPUT_NONE;
    *out_force_save = false;

#ifdef _WIN32
    int ch = _getch();
    if (ch == 0 || ch == 0xE0) {
        int ext = _getch();
        if (ext == 72) *out_input = INPUT_UP;
        else if (ext == 80) *out_input = INPUT_DOWN;
        else if (ext == 75) *out_input = INPUT_LEFT;
        else if (ext == 77) *out_input = INPUT_RIGHT;
        return 1;
    }
#else
    int ch = getchar();
    if (ch == EOF) return 0;
    if (ch == 27) {
        int n1 = getchar();
        if (n1 == '[') {
            int n2 = getchar();
            if (n2 == 'A') *out_input = INPUT_UP;
            else if (n2 == 'B') *out_input = INPUT_DOWN;
            else if (n2 == 'C') *out_input = INPUT_RIGHT;
            else if (n2 == 'D') *out_input = INPUT_LEFT;
            return 1;
        }
        *out_input = INPUT_B;
        return 1;
    }
#endif

    switch (ch) {
        case 'q': case 'Q': return 0;
        case 'w': case 'W': case 'k': case 'K': *out_input = INPUT_UP;     break;
        case 's': case 'S': case 'j': case 'J': *out_input = INPUT_DOWN;   break;
        case 'a': case 'A': case 'h': case 'H': *out_input = INPUT_LEFT;   break;
        case 'd': case 'D': case 'l': case 'L': *out_input = INPUT_RIGHT;  break;
        case 'z': case 'Z': case '\r': case '\n': case ' ': *out_input = INPUT_A; break;
        case 'x': case 'X': case 8: case 127: case 27: *out_input = INPUT_B; break;
        case 'p': case 'P': *out_input = INPUT_START;  break;
        case '!':           *out_input = (uint8_t)(INPUT_START | INPUT_A | INPUT_B); break;
        case '\t':          *out_input = INPUT_SELECT; break;
        case 'r': case 'R': *out_force_save = true;    break;
        default: break;
    }
    return 1;
}

static uint8_t *read_file_all(const char *path, size_t *out_size) {
    FILE *fp = fopen(path, "rb");
    long sz;
    uint8_t *buf;
    if (fp == NULL) return NULL;
    if (fseek(fp, 0, SEEK_END) != 0) { fclose(fp); return NULL; }
    sz = ftell(fp);
    if (sz <= 0 || fseek(fp, 0, SEEK_SET) != 0) { fclose(fp); return NULL; }
    buf = (uint8_t *)malloc((size_t)sz);
    if (buf == NULL) { fclose(fp); return NULL; }
    if (fread(buf, 1u, (size_t)sz, fp) != (size_t)sz) {
        free(buf);
        fclose(fp);
        return NULL;
    }
    fclose(fp);
    *out_size = (size_t)sz;
    return buf;
}

/* -------------------------------------------------------------------------
 * Main Entrypoint
 * ------------------------------------------------------------------------- */

int main(int argc, char **argv) {
    const char *rom_path    = "../src/game.gb";
    const char *save_path   = NULL;
    const char *script_path = NULL;
    bool banks_only  = false;
    bool no_save     = false;
    bool trace_json  = false;
    bool dump_screen = false;
    bool plain_mode  = false;
    uint16_t seed    = 0x1991u;
    int i;

    uint8_t *rom_bytes = NULL;
    size_t rom_size = 0u;
    CnGameData data;
    FileSaveBacking file_save;
    CnSaveStore store;
    const CnSaveStore *store_ptr = NULL;
    CnNativeInstance inst;
    CnEvent ev_storage[32];
    CnEventBuffer evb;
    EventLog log;
    CnStatus init_st;

    for (i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--banks-only") == 0) {
            banks_only = true;
        } else if (strcmp(argv[i], "--no-save") == 0) {
            no_save = true;
            save_path = NULL;
        } else if (strcmp(argv[i], "--trace-json") == 0) {
            trace_json = true;
        } else if (strcmp(argv[i], "--dump-screen") == 0) {
            dump_screen = true;
        } else if (strcmp(argv[i], "--plain") == 0) {
            plain_mode = true;
        } else if (strcmp(argv[i], "--save") == 0 && i + 1 < argc) {
            save_path = argv[++i];
            no_save = false;
        } else if (strcmp(argv[i], "--script") == 0 && i + 1 < argc) {
            script_path = argv[++i];
        } else if (strcmp(argv[i], "--seed") == 0 && i + 1 < argc) {
            seed = (uint16_t)strtoul(argv[++i], NULL, 0);
        } else if (argv[i][0] != '-') {
            rom_path = argv[i];
        } else {
            fprintf(stderr, "Unknown option: %s\n", argv[i]);
            return 2;
        }
    }

    rom_bytes = read_file_all(rom_path, &rom_size);
    if (rom_bytes == NULL || rom_size < CN_MIN_ROM_BYTES) {
        fprintf(stderr, "ERROR: failed to load ROM >= 64 KB from %s\n", rom_path);
        free(rom_bytes);
        return 2;
    }

    if (banks_only) {
        if (cn_data_init_banks(
                &data,
                rom_bytes + 2u * CN_ROM_BANK_SIZE, CN_ROM_BANK_SIZE,
                rom_bytes + 3u * CN_ROM_BANK_SIZE, CN_ROM_BANK_SIZE) != CN_OK) {
            fprintf(stderr, "ERROR: cn_data_init_banks failed\n");
            free(rom_bytes);
            return 2;
        }
    } else {
        if (cn_data_init_rom_buffer(&data, rom_bytes, (uint32_t)rom_size) != CN_OK) {
            fprintf(stderr, "ERROR: cn_data_init_rom_buffer failed\n");
            free(rom_bytes);
            return 2;
        }
    }

    if (!no_save && save_path != NULL) {
        file_save_store_init(&file_save, save_path, &store);
        store_ptr = &store;
    }

    memset(&log, 0, sizeof(log));
    cn_event_buffer_init(&evb, ev_storage, 32u);
    init_st = cn_native_init(&inst, &data, store_ptr, seed, &evb);
    if (init_st != CN_OK && init_st != CN_ERR_IO) {
        fprintf(stderr, "ERROR: cn_native_init failed (status=%u)\n", (unsigned)init_st);
        free(rom_bytes);
        return 2;
    }
    ingest_events(&log, &evb, NULL);

    if (script_path != NULL) {
        FILE *sfp = (strcmp(script_path, "-") == 0) ? stdin : fopen(script_path, "r");
        char line[512];
        int step_index = 0;

        if (sfp == NULL) {
            fprintf(stderr, "ERROR: cannot open script %s\n", script_path);
            (void)cn_game_shutdown(&inst.game);
            free(rom_bytes);
            return 2;
        }

        while (fgets(line, (int)sizeof(line), sfp) != NULL) {
            char cmd[64];
            size_t len = strlen(line);
            while (len > 0u && (line[len - 1u] == '\n' || line[len - 1u] == '\r')) {
                line[--len] = '\0';
            }
            if (len == 0u || line[0] == '#') continue;
            if (sscanf(line, "%63s", cmd) != 1) continue;

            if (strcmp(cmd, "init_floor") == 0) {
                unsigned q = 1u, lvl = 1u, fl = 1u, sd = 0x1991u;
                CnStatus st;
                if (sscanf(line, "%*s %u %u %u %x", &q, &lvl, &fl, &sd) != 4) {
                    fprintf(stderr, "ERROR: bad init_floor syntax: %s\n", line);
                    if (sfp != stdin) fclose(sfp);
                    (void)cn_game_shutdown(&inst.game);
                    free(rom_bytes);
                    return 2;
                }
                cn_event_buffer_clear(&evb);
                st = cn_game_enter_dungeon_floor(&inst.game, (uint8_t)q, (uint8_t)lvl, (uint8_t)fl, (uint16_t)sd, &evb);
                if (st != CN_OK) {
                    fprintf(stderr, "ERROR: cn_game_enter_dungeon_floor failed (status=%u)\n", (unsigned)st);
                    if (sfp != stdin) fclose(sfp);
                    (void)cn_game_shutdown(&inst.game);
                    free(rom_bytes);
                    return 3;
                }
                ingest_events(&log, &evb, NULL);
                step_index = 0;
                if (trace_json) emit_normalized_json(&inst.game, 0, "init");
                if (dump_screen) render_screen(&inst.game, &data, &log, false);
            } else if (strcmp(cmd, "seed_rng") == 0) {
                unsigned sd = 0u;
                if (sscanf(line, "%*s %x", &sd) == 1) {
                    (void)cn_game_seed_rng(&inst.game, (uint16_t)sd);
                }
            } else if (strcmp(cmd, "step") == 0) {
                char act[64];
                CnStepResult res;
                if (sscanf(line, "%*s %63s", act) != 1) {
                    fprintf(stderr, "ERROR: bad step syntax: %s\n", line);
                    if (sfp != stdin) fclose(sfp);
                    (void)cn_game_shutdown(&inst.game);
                    free(rom_bytes);
                    return 2;
                }
                cn_event_buffer_clear(&evb);
                (void)cn_game_step(&inst.game, parse_action_mask(act), &evb, &res);
                ingest_events(&log, &evb, &res);
                step_index++;
                if (trace_json) emit_normalized_json(&inst.game, step_index, act);
                if (dump_screen) render_screen(&inst.game, &data, &log, false);
            } else if (strcmp(cmd, "tick") == 0) {
                unsigned n = 1u, k;
                if (sscanf(line, "%*s %u", &n) == 1) {
                    for (k = 0u; k < n; k++) {
                        CnStepResult res;
                        cn_event_buffer_clear(&evb);
                        (void)cn_game_step(&inst.game, INPUT_NONE, &evb, &res);
                        ingest_events(&log, &evb, &res);
                    }
                }
            } else if (strcmp(cmd, "snapshot") == 0) {
                char lbl[64] = "snapshot";
                (void)sscanf(line, "%*s %63s", lbl);
                emit_normalized_json(&inst.game, step_index, lbl);
            } else if (strcmp(cmd, "dump_screen") == 0) {
                render_screen(&inst.game, &data, &log, false);
            } else if (strcmp(cmd, "save_full") == 0) {
                cn_event_buffer_clear(&evb);
                if (cn_game_store_save_full(&inst.game, &evb) != CN_OK) {
                    fprintf(stderr, "ERROR: save_full failed\n");
                    if (sfp != stdin) fclose(sfp);
                    (void)cn_game_shutdown(&inst.game);
                    free(rom_bytes);
                    return 4;
                }
                ingest_events(&log, &evb, NULL);
            } else if (strcmp(cmd, "save_buf") == 0) {
                char outp[256];
                uint8_t sbuf[SRAM_SAVE_SIZE];
                memset(sbuf, 0xFF, sizeof(sbuf));
                if (sscanf(line, "%*s %255s", outp) != 1 ||
                    cn_game_save_to_buffer(&inst.game, sbuf) != CN_OK ||
                    !write_atomic_512(outp, sbuf)) {
                    fprintf(stderr, "ERROR: save_buf failed\n");
                    if (sfp != stdin) fclose(sfp);
                    (void)cn_game_shutdown(&inst.game);
                    free(rom_bytes);
                    return 4;
                }
            } else if (strcmp(cmd, "load_buf") == 0) {
                char inp[256];
                size_t ssz = 0u;
                uint8_t *sbuf;
                if (sscanf(line, "%*s %255s", inp) != 1) {
                    fprintf(stderr, "ERROR: bad load_buf syntax\n");
                    if (sfp != stdin) fclose(sfp);
                    (void)cn_game_shutdown(&inst.game);
                    free(rom_bytes);
                    return 2;
                }
                sbuf = read_file_all(inp, &ssz);
                if (sbuf == NULL || ssz < SRAM_SAVE_SIZE ||
                    cn_game_load_from_buffer(&inst.game, sbuf) != CN_OK) {
                    fprintf(stderr, "ERROR: load_buf failed for %s\n", inp);
                    free(sbuf);
                    if (sfp != stdin) fclose(sfp);
                    (void)cn_game_shutdown(&inst.game);
                    free(rom_bytes);
                    return 4;
                }
                free(sbuf);
            } else if (strcmp(cmd, "quit") == 0) {
                break;
            } else {
                fprintf(stderr, "ERROR: unknown script command: %s\n", cmd);
                if (sfp != stdin) fclose(sfp);
                (void)cn_game_shutdown(&inst.game);
                free(rom_bytes);
                return 2;
            }
        }
        if (sfp != stdin) fclose(sfp);
    } else {
        /* Interactive Terminal Loop */
#ifndef _WIN32
        term_enable_raw();
#endif
        tui_term_enter(!plain_mode);
        for (;;) {
            CnSessionView sv;
            CnUiView uv;
            uint8_t inp = INPUT_NONE;
            bool force_save = false;
            CnStepResult res;

            /* Auto-advance Item Loadout reveal pacing so interactive play feels responsive. */
            (void)cn_view_session(&inst.game, &sv);
            (void)cn_view_ui(&inst.game, &uv);
            while (sv.scene == SCENE_ITEM_LOADOUT && uv.loadout_revealed < MODEL_STARTING_ITEMS) {
                cn_event_buffer_clear(&evb);
                (void)cn_game_step(&inst.game, INPUT_NONE, &evb, &res);
                ingest_events(&log, &evb, &res);
                (void)cn_view_session(&inst.game, &sv);
                (void)cn_view_ui(&inst.game, &uv);
            }

            render_screen(&inst.game, &data, &log, !plain_mode);
            if (!read_interactive_key(&inp, &force_save)) {
                break;
            }
            if (force_save && store_ptr != NULL) {
                cn_event_buffer_clear(&evb);
                (void)cn_game_store_save_full(&inst.game, &evb);
                ingest_events(&log, &evb, NULL);
                continue;
            }
            if (inp != INPUT_NONE) {
                cn_event_buffer_clear(&evb);
                (void)cn_game_step(&inst.game, inp, &evb, &res);
                ingest_events(&log, &evb, &res);
            }
        }
    }

    (void)cn_game_shutdown(&inst.game);
    free(rom_bytes);
    return 0;
}
