/*
 * Cave Noire — Minimal Headless Native Consumer Example
 * (c_src/examples/headless_consumer.c)
 *
 * Contract demonstration (NOT the Step 3.4.7 frontend):
 *   - Includes ONLY `cn_core.h` (which brings `cn_data.h` + `game_model.h` enums)
 *   - NEVER accesses `GameModel` internals, `GameTurnOps`, or bank headers
 *   - Loads gameplay tables via the 32 KB Bank 2 + Bank 3 adapter
 *   - Drives a full Title -> Guild -> Config (Rename) -> Quest Select ->
 *     Level Select -> Confirm -> CharSheet -> Item Loadout -> Dungeon sequence
 *   - Consumes read-only `Cn*View` snapshots and chronological `CnEvent`s
 *   - Exports the 512-byte Konami SRAM save buffer and reloads it cleanly into
 *     a second independent `CnNativeInstance`
 *
 * Usage:
 *   ./build/headless_consumer ../src/game.gb
 */

#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>

#include "cn_core.h"

static uint8_t *read_rom_file(const char *path, size_t *out_size) {
    FILE *fp = fopen(path, "rb");
    long sz;
    uint8_t *buf;
    if (!fp) return NULL;
    if (fseek(fp, 0, SEEK_END) != 0) { fclose(fp); return NULL; }
    sz = ftell(fp);
    if (sz <= 0 || fseek(fp, 0, SEEK_SET) != 0) { fclose(fp); return NULL; }
    buf = (uint8_t *)malloc((size_t)sz);
    if (!buf) { fclose(fp); return NULL; }
    if (fread(buf, 1, (size_t)sz, fp) != (size_t)sz) {
        free(buf);
        fclose(fp);
        return NULL;
    }
    fclose(fp);
    *out_size = (size_t)sz;
    return buf;
}

static bool step_checked(CnGame *g, uint8_t input, CnEventBuffer *evb) {
    CnStepResult r;
    CnStatus st = cn_game_step(g, input, evb, &r);
    return (st == CN_OK && r.save_error == 0u && r.critical_events_lost == 0u && r.sink_error == 0u);
}

int main(int argc, char **argv) {
    const char *rom_path = (argc > 1) ? argv[1] : "../src/game.gb";
    size_t rom_size = 0u;
    uint8_t *rom_bytes;
    CnGameData data;
    uint8_t sram_backing[SRAM_SAVE_SIZE];
    CnMemSaveBacking mem_backing;
    CnSaveStore store;
    CnNativeInstance inst1, inst2;
    CnEvent ev_storage[32];
    CnEventBuffer evb;
    CnSessionView sv;
    CnPlayerView pv;
    CnQuestView qv;
    CnInventoryView iv;
    CnDungeonView dv;
    CnRoomView rv;
    CnMonsterView monsters[DUNGEON_MAX_MONSTERS];
    uint8_t exported_save[SRAM_SAVE_SIZE];
    uint8_t mcount, attempts = 0u, clears = 0u;
    uint16_t tick;
    bool ok = true;

    rom_bytes = read_rom_file(rom_path, &rom_size);
    if (rom_bytes == NULL || rom_size < CN_MIN_ROM_BYTES) {
        fprintf(stderr, "ERROR: cannot load ROM >= 64 KB from %s\n", rom_path);
        free(rom_bytes);
        return 1;
    }

    /* Demonstrate 32 KB Bank 2 + Bank 3 table pack adapter (no ROM header needed). */
    if (cn_data_init_banks(
            &data,
            rom_bytes + 2u * CN_ROM_BANK_SIZE, CN_ROM_BANK_SIZE,
            rom_bytes + 3u * CN_ROM_BANK_SIZE, CN_ROM_BANK_SIZE) != CN_OK) {
        fprintf(stderr, "ERROR: cn_data_init_banks failed\n");
        free(rom_bytes);
        return 1;
    }

    memset(sram_backing, 0xFF, sizeof(sram_backing));
    cn_save_store_memory_init(&mem_backing, sram_backing, &store);
    cn_event_buffer_init(&evb, ev_storage, 32u);

    if (cn_native_init(&inst1, &data, &store, 0x1991u, &evb) != CN_OK) {
        fprintf(stderr, "ERROR: cn_native_init failed\n");
        free(rom_bytes);
        return 1;
    }

    /* 1. Menu flow: Title -> Guild -> Config -> Rename -> Avatar -> Name ("A") -> Guild */
    cn_event_buffer_clear(&evb);
    ok = ok && step_checked(&inst1.game, INPUT_A, &evb);      /* Title -> Guild */
    ok = ok && step_checked(&inst1.game, INPUT_DOWN, &evb);   /* Guild cursor -> Config */
    ok = ok && step_checked(&inst1.game, INPUT_A, &evb);      /* -> Config Menu (opt 1=Exit) */
    ok = ok && step_checked(&inst1.game, INPUT_DOWN, &evb);   /* -> opt 2=Rename */
    ok = ok && step_checked(&inst1.game, INPUT_A, &evb);      /* -> Confirm prompt (NO) */
    ok = ok && step_checked(&inst1.game, INPUT_LEFT, &evb);   /* -> OK */
    ok = ok && step_checked(&inst1.game, INPUT_A, &evb);      /* -> Avatar Select */
    ok = ok && step_checked(&inst1.game, INPUT_RIGHT, &evb);  /* -> Hinako (avatar=1) */
    ok = ok && step_checked(&inst1.game, INPUT_A, &evb);      /* -> Name Entry */
    ok = ok && step_checked(&inst1.game, INPUT_A, &evb);      /* Type 'A' (0x00) */
    ok = ok && step_checked(&inst1.game, INPUT_UP, &evb);     /* Wrap to row 3 */
    ok = ok && step_checked(&inst1.game, INPUT_LEFT, &evb);   /* Wrap to col 14 (END) */
    ok = ok && step_checked(&inst1.game, INPUT_A, &evb);      /* Save profile -> Guild */

    /* 2. Quest Select -> Level Select -> Confirm -> CharSheet -> Loadout -> Dungeon */
    ok = ok && step_checked(&inst1.game, INPUT_A, &evb);      /* Guild -> Quest Select */
    ok = ok && step_checked(&inst1.game, INPUT_A, &evb);      /* Lock Monster Quest -> Level Select */
    ok = ok && step_checked(&inst1.game, INPUT_A, &evb);      /* Lock Level 1 -> Confirm */
    ok = ok && step_checked(&inst1.game, INPUT_A, &evb);      /* Confirm OK (+attempt) -> CharSheet */
    ok = ok && step_checked(&inst1.game, INPUT_A, &evb);      /* CharSheet -> Item Loadout */
    for (tick = 0u; tick < 200u && ok; tick++) {
        ok = step_checked(&inst1.game, INPUT_NONE, NULL);
    }
    cn_event_buffer_clear(&evb);
    ok = ok && step_checked(&inst1.game, INPUT_A, &evb);      /* Enter Dungeon Floor 1 */

    /* 3. Inspect read-only views and execute a few dungeon turns */
    ok = ok && (cn_view_session(&inst1.game, &sv) == CN_OK) && (sv.scene == SCENE_DUNGEON);
    ok = ok && (cn_view_player(&inst1.game, &pv) == CN_OK) && (pv.avatar == 1u) && (pv.name[0] == 0x00u);
    ok = ok && (cn_view_quest(&inst1.game, &qv) == CN_OK) && (qv.quest_type == QUEST_MONSTER);
    ok = ok && (cn_view_inventory(&inst1.game, &iv) == CN_OK) && (iv.count == 4u);
    ok = ok && (cn_view_dungeon(&inst1.game, &dv) == CN_OK) && (dv.room_count >= 1u);
    ok = ok && (cn_view_room(&inst1.game, pv.active_room, &rv) == CN_OK);
    mcount = cn_view_monsters(&inst1.game, 0u, monsters, DUNGEON_MAX_MONSTERS);

    /* Perform wait + move + open/close item menu via public step API */
    ok = ok && step_checked(&inst1.game, INPUT_B, &evb);      /* Wait 1 turn */
    ok = ok && step_checked(&inst1.game, INPUT_RIGHT, &evb);  /* Step/target right */
    ok = ok && step_checked(&inst1.game, INPUT_B, &evb);      /* Cancel or wait */
    ok = ok && (cn_view_session(&inst1.game, &sv) == CN_OK) && (sv.turn_count >= 1u);

    /* 4. Export 512-byte save buffer via public API & reload into a fresh second instance */
    memset(exported_save, 0, sizeof(exported_save));
    ok = ok && (cn_game_save_to_buffer(&inst1.game, exported_save) == CN_OK);
    ok = ok && (cn_game_read_save_counters(&inst1.game, sram_backing, QUEST_MONSTER, 1u, &attempts, &clears) == CN_OK);
    ok = ok && (attempts == 1u) && (clears == 0u);

    ok = ok && (cn_native_init(&inst2, &data, NULL, 0x2026u, NULL) == CN_OK);
    ok = ok && (cn_game_load_from_buffer(&inst2.game, exported_save) == CN_OK);
    {
        CnPlayerView pv2;
        CnQuestView qv2;
        ok = ok && (cn_view_player(&inst2.game, &pv2) == CN_OK);
        ok = ok && (cn_view_quest(&inst2.game, &qv2) == CN_OK);
        ok = ok && (pv2.avatar == 1u) && (pv2.name[0] == 0x00u) && (qv2.quest_type == QUEST_MONSTER);
    }

    ok = ok && (cn_game_shutdown(&inst1.game) == CN_OK);
    ok = ok && (cn_game_shutdown(&inst2.game) == CN_OK);
    free(rom_bytes);

    printf("[headless_consumer] ok=%d scene=%u floor=%u rooms=%u monsters=%u turns=%u events=%u attempts=%u\n",
           ok ? 1 : 0, (unsigned)sv.scene, (unsigned)sv.current_floor,
           (unsigned)dv.room_count, (unsigned)mcount, (unsigned)sv.turn_count,
           (unsigned)evb.count, (unsigned)attempts);
    return ok ? 0 : 1;
}
