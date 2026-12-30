# Cave Noire — GBDK-2020 C Port & Native Desktop Test Makefile
#
# Targets:
#   make                 - build c_src/cave_noire_c.gb (512 KB MBC5, parity build + title credit)
#   make enhanced        - build c_src/cave_noire_c_enhanced.gb (-DCAVE_NOIRE_ENHANCED=1)
#   make deterministic   - build test-only c_src/cave_noire_c_deterministic.gb + native_trace_runner_det (-DCN_DETERMINISTIC_RNG=1)
#   make ASSET_DIR=../scratch/extracted_assets - rebuild using extracted art/text/sound workspace
#   make frontend        - build c_src/build/cave_noire_tui (minimal desktop TUI frontend)
#   make test-native     - compile & run desktop C unit tests + trace runner + TUI (GCC/Clang, no GBDK)
#   make test-sanitizers - compile & run desktop C tests + trace runner under ASan + UBSan
#   make test-coverage   - generate baseline native C line & branch coverage report (gcov)
#   make play            - launch default paired deterministic dual-parity play (ASM + C)
#   make play-standalone-c   - diagnostic standalone release C ROM (natural RNG)
#   make play-standalone-asm - diagnostic standalone unmodified ASM ROM (natural RNG)
#   make clean           - remove build outputs and generated assets

LCC     ?= lcc
PYTHON  ?= python
LANG    ?= en

# Auto-detect desktop C compiler (GCC/Clang on PATH, or MSYS2 UCRT64 on Windows)
HOST_CC ?= $(shell command -v gcc 2>/dev/null || command -v clang 2>/dev/null || echo /c/msys64/ucrt64/bin/gcc.exe)
HOST_CFLAGS := -std=c99 -Wall -Wextra -Werror -O2 -I.

ifeq ($(OS),Windows_NT)
EXE := .exe
else
EXE :=
endif

TARGET          := cave_noire_c.gb
DET_TARGET      := cave_noire_c_deterministic.gb
AUTO_TARGET     := cave_noire_c_autoplay.gb
ENH_TARGET      := cave_noire_c_enhanced.gb
BUILD           := build
BUILD_DET       := build_det
BUILD_AUTO      := build_autoplay
BUILD_ENH       := build_enhanced
GEN             := gen
DET_SEED        ?= 0x1991u
EXTRA_CFLAGS    ?=
ENHANCED        ?= 0
ifeq ($(ENHANCED),1)
BASE_CFLAGS     := -DCAVE_NOIRE_ENHANCED=1 $(EXTRA_CFLAGS)
else
BASE_CFLAGS     := $(EXTRA_CFLAGS)
endif
DET_CFLAGS      := -DCN_DETERMINISTIC_RNG=1 -DCN_DETERMINISTIC_SEED=$(DET_SEED) $(EXTRA_CFLAGS)
AUTO_CFLAGS     := -DCN_ENABLE_AUTOPLAY=1 $(EXTRA_CFLAGS)
ENH_CFLAGS      := -DCAVE_NOIRE_ENHANCED=1 $(EXTRA_CFLAGS)

# Optional extracted asset workspace overrides (art + text + sound)
ASSET_DIR       ?=
TEXT_DIR        ?= $(if $(ASSET_DIR),$(ASSET_DIR)/text,)
GFX_DIR         ?= $(if $(ASSET_DIR),$(ASSET_DIR)/gfx,)
AUDIO_DIR       ?= $(if $(ASSET_DIR),$(ASSET_DIR)/audio,)
EXPORT_FLAGS    := $(if $(TEXT_DIR),--text-dir "$(TEXT_DIR)",) \
                   $(if $(GFX_DIR),--gfx-dir "$(GFX_DIR)",) \
                   $(if $(AUDIO_DIR),--audio-dir "$(AUDIO_DIR)",)
NATIVE_MENU     := $(BUILD)/test_menu_logic$(EXE)
NATIVE_DUNGEON  := $(BUILD)/test_dungeon_engine$(EXE)
NATIVE_WORLD    := $(BUILD)/test_player_world$(EXE)
NATIVE_COMBAT   := $(BUILD)/test_combat_items_sram$(EXE)
NATIVE_CONTRACT := $(BUILD)/test_portable_contract$(EXE)
NATIVE_EXAMPLE  := $(BUILD)/headless_consumer$(EXE)
NATIVE_FRONTEND := $(BUILD)/cave_noire_tui$(EXE)
NATIVE_FUZZ     := $(BUILD)/test_fuzz_invariants$(EXE)
NATIVE_AI       := $(BUILD)/test_ai_player$(EXE)
NATIVE_TRACE    := $(BUILD)/native_trace_runner$(EXE)
NATIVE_TRACE_DET := $(BUILD_DET)/native_trace_runner_det$(EXE)

# MBC5 + RAM + BATTERY (0x1B), 32 ROM banks (512 KB), 1 RAM bank (8 KB)
# -Wl-j -Wl-m emit .noi and .map symbol tables for oracle/debugger inspection.
LCCFLAGS := -Wm-yt0x1B -Wm-yo32 -Wm-ya1 -Wm-ynCAVENOIRE_C -Wl-j -Wl-m

ASSET_DEPS := $(wildcard ../src/assets/common/*) $(wildcard ../src/assets/$(LANG)/*) \
              ../src/assets/text/charmaps.json $(wildcard ../src/assets/text/common/*) \
              $(wildcard ../src/assets/text/$(LANG)/*) ../tools/text_assets.py
GEN_SRCS   := $(GEN)/assets_bank1.c $(GEN)/assets_bank2.c $(GEN)/assets_bank3.c \
              $(GEN)/assets_bank4.c $(GEN)/assets_bank5.c $(GEN)/assets_bank6.c \
              $(GEN)/assets_bank7.c
GEN_HDR    := $(GEN)/assets_en.h

CORE_SRCS  := main.c core.c gfx_loader.c gfx_screens.c menu_logic.c menu_view.c \
              dungeon_engine.c combat_monsters.c items_sram.c player_world.c \
              game_turn.c cn_data.c cn_core.c sram_io.c dungeon_view.c \
              dungeon_overlay.c anim_gb.c anim_items_gb.c anim_trans_gb.c \
              anim_clear_gb.c anim_ending_gb.c anim_intro_gb.c sound_gb.c model_layout.c
CORE_OBJS  := $(patsubst %.c,$(BUILD)/%.o,$(CORE_SRCS))
GEN_OBJS   := $(patsubst $(GEN)/%.c,$(BUILD)/%.o,$(GEN_SRCS))
DET_CORE_SRCS := $(CORE_SRCS) det_rng.c
DET_CORE_OBJS := $(patsubst %.c,$(BUILD_DET)/%.o,$(DET_CORE_SRCS))
DET_GEN_OBJS  := $(patsubst $(GEN)/%.c,$(BUILD_DET)/%.o,$(GEN_SRCS))
AUTO_CORE_SRCS := $(CORE_SRCS) cn_ai.c autoplay_gb.c
AUTO_CORE_OBJS := $(patsubst %.c,$(BUILD_AUTO)/%.o,$(AUTO_CORE_SRCS))
AUTO_GEN_OBJS  := $(patsubst $(GEN)/%.c,$(BUILD_AUTO)/%.o,$(GEN_SRCS))
ENH_GEN_SRC    := $(GEN)/assets_enhanced.c
ENH_GEN_HDR    := $(GEN)/assets_enhanced.h
ENH_CORE_SRCS  := $(CORE_SRCS) cn_ai.c autoplay_gb.c enhanced_gb.c enhanced_b22.c
ENH_CORE_OBJS  := $(patsubst %.c,$(BUILD_ENH)/%.o,$(ENH_CORE_SRCS))
ENH_GEN_OBJS   := $(patsubst $(GEN)/%.c,$(BUILD_ENH)/%.o,$(GEN_SRCS)) $(BUILD_ENH)/assets_enhanced.o

PORTABLE_HDRS := game_model.h det_rng.h dungeon_common.h dungeon_engine.h combat_monsters.h \
                 items_sram.h player_world.h game_turn.h menu_logic.h \
                 cn_data.h cn_core.h

.PHONY: all enhanced deterministic autoplay assets clean-assets frontend play play-standalone-c play-standalone-enhanced play-standalone-asm test-native test-sanitizers test-coverage clean

all: $(TARGET)

enhanced: $(ENH_TARGET)

deterministic: $(DET_TARGET) $(NATIVE_TRACE_DET)

autoplay: $(AUTO_TARGET)

frontend: $(NATIVE_FRONTEND)

play: $(DET_TARGET)
	$(PYTHON) ../tools/play_paired.py

play-standalone-c: $(TARGET)
	$(PYTHON) ../tools/play_paired.py --mode standalone-c

play-standalone-enhanced: $(ENH_TARGET)
	$(PYTHON) ../tools/play_paired.py --mode standalone-enhanced

play-standalone-asm:
	$(PYTHON) ../tools/play_paired.py --mode standalone-asm

assets: $(GEN_HDR)

$(GEN_HDR) $(GEN_SRCS): ../tools/export_assets_c.py $(ASSET_DEPS)
	$(PYTHON) ../tools/export_assets_c.py --lang $(LANG) --out $(GEN) $(EXPORT_FLAGS)

$(ENH_GEN_HDR) $(ENH_GEN_SRC): ../tools/export_enhanced_assets_c.py ../src/assets/enhanced/enhanced_assets.json
	$(PYTHON) ../tools/export_enhanced_assets_c.py --in ../src/assets/enhanced/enhanced_assets.json --out $(GEN)

$(BUILD):
	mkdir -p $(BUILD)

$(BUILD_DET):
	mkdir -p $(BUILD_DET)

$(BUILD_AUTO):
	mkdir -p $(BUILD_AUTO)

$(BUILD_ENH):
	mkdir -p $(BUILD_ENH)

# Dedicated ROM banks for portable C99 modules (zero GBDK pragmas inside modules):
#   Bank 8  : dungeon_engine.o
#   Bank 9  : combat_monsters.o
#   Bank 10 : items_sram.o
#   Bank 11 : player_world.o
#   Bank 12 : menu_logic.o + game_turn.o
#   Bank 13 : cn_core.o
#   Bank 14 : cn_data.o
$(BUILD)/dungeon_engine.o: dungeon_engine.c $(PORTABLE_HDRS) | $(BUILD)
	$(LCC) $(BASE_CFLAGS) -Wf-bo8 -c -o $@ $<

$(BUILD)/combat_monsters.o: combat_monsters.c $(PORTABLE_HDRS) | $(BUILD)
	$(LCC) $(BASE_CFLAGS) -Wf-bo9 -c -o $@ $<

$(BUILD)/items_sram.o: items_sram.c $(PORTABLE_HDRS) | $(BUILD)
	$(LCC) $(BASE_CFLAGS) -Wf-bo10 -c -o $@ $<

$(BUILD)/player_world.o: player_world.c $(PORTABLE_HDRS) | $(BUILD)
	$(LCC) $(BASE_CFLAGS) -Wf-bo11 -c -o $@ $<

$(BUILD)/menu_logic.o: menu_logic.c $(PORTABLE_HDRS) | $(BUILD)
	$(LCC) $(BASE_CFLAGS) -Wf-bo12 -c -o $@ $<

$(BUILD)/game_turn.o: game_turn.c $(PORTABLE_HDRS) | $(BUILD)
	$(LCC) $(BASE_CFLAGS) -Wf-bo12 -c -o $@ $<

$(BUILD)/cn_core.o: cn_core.c $(PORTABLE_HDRS) | $(BUILD)
	$(LCC) $(BASE_CFLAGS) -Wf-bo13 -c -o $@ $<

$(BUILD)/cn_data.o: cn_data.c $(PORTABLE_HDRS) | $(BUILD)
	$(LCC) $(BASE_CFLAGS) -Wf-bo14 -c -o $@ $<

$(BUILD)/gfx_screens.o: gfx_screens.c $(GEN_HDR) core.h gfx_loader.h title_overlay.h | $(BUILD)
	$(LCC) $(BASE_CFLAGS) -Wf-bo14 -c -o $@ $<

$(BUILD)/menu_view.o: menu_view.c $(GEN_HDR) core.h gfx_loader.h menu_view.h $(PORTABLE_HDRS) | $(BUILD)
	$(LCC) $(BASE_CFLAGS) -Wf-bo14 -c -o $@ $<

$(BUILD)/dungeon_overlay.o: dungeon_overlay.c $(GEN_HDR) core.h gfx_loader.h dungeon_overlay.h $(PORTABLE_HDRS) | $(BUILD)
	$(LCC) $(BASE_CFLAGS) -Wf-bo14 -c -o $@ $<

$(BUILD)/sound_gb.o: sound_gb.c sound_gb.h $(PORTABLE_HDRS) | $(BUILD)
	$(LCC) $(BASE_CFLAGS) -Wf-bo15 -c -o $@ $<

$(BUILD)/anim_gb.o: anim_gb.c anim_gb.h $(GEN_HDR) gfx_loader.h sound_gb.h $(PORTABLE_HDRS) | $(BUILD)
	$(LCC) $(BASE_CFLAGS) -Wf-bo16 -c -o $@ $<

$(BUILD)/anim_items_gb.o: anim_items_gb.c anim_gb.h $(GEN_HDR) gfx_loader.h sound_gb.h $(PORTABLE_HDRS) | $(BUILD)
	$(LCC) $(BASE_CFLAGS) -Wf-bo17 -c -o $@ $<

$(BUILD)/anim_trans_gb.o: anim_trans_gb.c anim_gb.h $(GEN_HDR) core.h gfx_loader.h sound_gb.h $(PORTABLE_HDRS) | $(BUILD)
	$(LCC) $(BASE_CFLAGS) -Wf-bo18 -c -o $@ $<

$(BUILD)/anim_clear_gb.o: anim_clear_gb.c anim_gb.h $(GEN_HDR) core.h gfx_loader.h dungeon_overlay.h sound_gb.h $(PORTABLE_HDRS) | $(BUILD)
	$(LCC) $(BASE_CFLAGS) -Wf-bo19 -c -o $@ $<

$(BUILD)/anim_ending_gb.o: anim_ending_gb.c anim_gb.h $(GEN_HDR) core.h gfx_loader.h sound_gb.h $(PORTABLE_HDRS) | $(BUILD)
	$(LCC) $(BASE_CFLAGS) -Wf-bo20 -c -o $@ $<

$(BUILD)/anim_intro_gb.o: anim_intro_gb.c anim_gb.h $(GEN_HDR) core.h gfx_loader.h sound_gb.h title_overlay.h $(PORTABLE_HDRS) | $(BUILD)
	$(LCC) $(BASE_CFLAGS) -Wf-bo21 -c -o $@ $<

$(BUILD)/%.o: %.c $(GEN_HDR) core.h gfx_loader.h menu_view.h dungeon_view.h dungeon_overlay.h anim_gb.h sound_gb.h sram_io.h wram.h $(PORTABLE_HDRS) | $(BUILD)
	$(LCC) $(BASE_CFLAGS) -c -o $@ $<

$(BUILD)/%.o: $(GEN)/%.c $(GEN_HDR) | $(BUILD)
	$(LCC) -c -o $@ $<

$(TARGET): $(CORE_OBJS) $(GEN_OBJS)
	$(LCC) $(LCCFLAGS) -o $@ $(CORE_OBJS) $(GEN_OBJS)

# Enhanced build (-DCAVE_NOIRE_ENHANCED=1) into build_enhanced/
# Enhanced-only assets live exclusively in ROM Bank 22 (`assets_enhanced.o`) and
# AI engine lives in ROM Bank 1 (`cn_ai.o`), keeping parity builds 100% untouched.
$(BUILD_ENH)/cn_ai.o: cn_ai.c cn_ai.h $(PORTABLE_HDRS) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -Wf-bo1 -c -o $@ $<

$(BUILD_ENH)/assets_enhanced.o: $(ENH_GEN_SRC) $(ENH_GEN_HDR) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -Wf-bo22 -c -o $@ $<

$(BUILD_ENH)/enhanced_gb.o: enhanced_gb.c enhanced_gb.h $(ENH_GEN_HDR) $(PORTABLE_HDRS) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -c -o $@ $<

$(BUILD_ENH)/enhanced_b22.o: enhanced_b22.c enhanced_gb.h $(ENH_GEN_HDR) $(PORTABLE_HDRS) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -Wf-bo22 -c -o $@ $<

$(BUILD_ENH)/dungeon_engine.o: dungeon_engine.c $(PORTABLE_HDRS) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -Wf-bo8 -c -o $@ $<

$(BUILD_ENH)/combat_monsters.o: combat_monsters.c $(PORTABLE_HDRS) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -Wf-bo9 -c -o $@ $<

$(BUILD_ENH)/items_sram.o: items_sram.c $(PORTABLE_HDRS) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -Wf-bo10 -c -o $@ $<

$(BUILD_ENH)/player_world.o: player_world.c $(PORTABLE_HDRS) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -Wf-bo11 -c -o $@ $<

$(BUILD_ENH)/menu_logic.o: menu_logic.c $(PORTABLE_HDRS) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -Wf-bo12 -c -o $@ $<

$(BUILD_ENH)/game_turn.o: game_turn.c $(PORTABLE_HDRS) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -Wf-bo12 -c -o $@ $<

$(BUILD_ENH)/cn_core.o: cn_core.c $(PORTABLE_HDRS) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -Wf-bo13 -c -o $@ $<

$(BUILD_ENH)/cn_data.o: cn_data.c $(PORTABLE_HDRS) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -Wf-bo14 -c -o $@ $<

$(BUILD_ENH)/gfx_screens.o: gfx_screens.c $(GEN_HDR) core.h gfx_loader.h title_overlay.h enhanced_gb.h | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -Wf-bo14 -c -o $@ $<

$(BUILD_ENH)/menu_view.o: menu_view.c $(GEN_HDR) core.h gfx_loader.h menu_view.h $(PORTABLE_HDRS) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -Wf-bo14 -c -o $@ $<

$(BUILD_ENH)/dungeon_overlay.o: dungeon_overlay.c $(GEN_HDR) core.h gfx_loader.h dungeon_overlay.h $(PORTABLE_HDRS) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -Wf-bo14 -c -o $@ $<

$(BUILD_ENH)/sound_gb.o: sound_gb.c sound_gb.h $(PORTABLE_HDRS) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -Wf-bo15 -c -o $@ $<

$(BUILD_ENH)/anim_gb.o: anim_gb.c anim_gb.h $(GEN_HDR) gfx_loader.h sound_gb.h $(PORTABLE_HDRS) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -Wf-bo16 -c -o $@ $<

$(BUILD_ENH)/anim_items_gb.o: anim_items_gb.c anim_gb.h $(GEN_HDR) gfx_loader.h sound_gb.h $(PORTABLE_HDRS) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -Wf-bo17 -c -o $@ $<

$(BUILD_ENH)/anim_trans_gb.o: anim_trans_gb.c anim_gb.h $(GEN_HDR) core.h gfx_loader.h sound_gb.h $(PORTABLE_HDRS) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -Wf-bo18 -c -o $@ $<

$(BUILD_ENH)/anim_clear_gb.o: anim_clear_gb.c anim_gb.h $(GEN_HDR) core.h gfx_loader.h dungeon_overlay.h sound_gb.h $(PORTABLE_HDRS) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -Wf-bo19 -c -o $@ $<

$(BUILD_ENH)/anim_ending_gb.o: anim_ending_gb.c anim_gb.h $(GEN_HDR) core.h gfx_loader.h sound_gb.h $(PORTABLE_HDRS) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -Wf-bo20 -c -o $@ $<

$(BUILD_ENH)/anim_intro_gb.o: anim_intro_gb.c anim_gb.h $(GEN_HDR) core.h gfx_loader.h sound_gb.h title_overlay.h enhanced_gb.h $(PORTABLE_HDRS) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -Wf-bo21 -c -o $@ $<

$(BUILD_ENH)/%.o: %.c $(GEN_HDR) core.h gfx_loader.h menu_view.h dungeon_view.h dungeon_overlay.h anim_gb.h sound_gb.h sram_io.h wram.h cn_ai.h enhanced_gb.h $(PORTABLE_HDRS) | $(BUILD_ENH)
	$(LCC) $(ENH_CFLAGS) -c -o $@ $<

$(BUILD_ENH)/%.o: $(GEN)/%.c $(GEN_HDR) | $(BUILD_ENH)
	$(LCC) -c -o $@ $<

$(ENH_TARGET): $(ENH_CORE_OBJS) $(ENH_GEN_OBJS)
	$(LCC) $(LCCFLAGS) -o $@ $(ENH_CORE_OBJS) $(ENH_GEN_OBJS)

# Test-only deterministic build (-DCN_DETERMINISTIC_RNG=1) into build_det/
$(BUILD_DET)/dungeon_engine.o: dungeon_engine.c $(PORTABLE_HDRS) | $(BUILD_DET)
	$(LCC) $(DET_CFLAGS) -Wf-bo8 -c -o $@ $<

$(BUILD_DET)/combat_monsters.o: combat_monsters.c $(PORTABLE_HDRS) | $(BUILD_DET)
	$(LCC) $(DET_CFLAGS) -Wf-bo9 -c -o $@ $<

$(BUILD_DET)/items_sram.o: items_sram.c $(PORTABLE_HDRS) | $(BUILD_DET)
	$(LCC) $(DET_CFLAGS) -Wf-bo10 -c -o $@ $<

$(BUILD_DET)/player_world.o: player_world.c $(PORTABLE_HDRS) | $(BUILD_DET)
	$(LCC) $(DET_CFLAGS) -Wf-bo11 -c -o $@ $<

$(BUILD_DET)/menu_logic.o: menu_logic.c $(PORTABLE_HDRS) | $(BUILD_DET)
	$(LCC) $(DET_CFLAGS) -Wf-bo12 -c -o $@ $<

$(BUILD_DET)/game_turn.o: game_turn.c $(PORTABLE_HDRS) | $(BUILD_DET)
	$(LCC) $(DET_CFLAGS) -Wf-bo12 -c -o $@ $<

$(BUILD_DET)/cn_core.o: cn_core.c $(PORTABLE_HDRS) | $(BUILD_DET)
	$(LCC) $(DET_CFLAGS) -Wf-bo13 -c -o $@ $<

$(BUILD_DET)/cn_data.o: cn_data.c $(PORTABLE_HDRS) | $(BUILD_DET)
	$(LCC) $(DET_CFLAGS) -Wf-bo14 -c -o $@ $<

$(BUILD_DET)/gfx_screens.o: gfx_screens.c $(GEN_HDR) core.h gfx_loader.h title_overlay.h | $(BUILD_DET)
	$(LCC) $(DET_CFLAGS) -Wf-bo14 -c -o $@ $<

$(BUILD_DET)/menu_view.o: menu_view.c $(GEN_HDR) core.h gfx_loader.h menu_view.h $(PORTABLE_HDRS) | $(BUILD_DET)
	$(LCC) $(DET_CFLAGS) -Wf-bo14 -c -o $@ $<

$(BUILD_DET)/dungeon_overlay.o: dungeon_overlay.c $(GEN_HDR) core.h gfx_loader.h dungeon_overlay.h $(PORTABLE_HDRS) | $(BUILD_DET)
	$(LCC) $(DET_CFLAGS) -Wf-bo14 -c -o $@ $<

$(BUILD_DET)/sound_gb.o: sound_gb.c sound_gb.h $(PORTABLE_HDRS) | $(BUILD_DET)
	$(LCC) $(DET_CFLAGS) -Wf-bo15 -c -o $@ $<

$(BUILD_DET)/anim_gb.o: anim_gb.c anim_gb.h $(GEN_HDR) gfx_loader.h sound_gb.h $(PORTABLE_HDRS) | $(BUILD_DET)
	$(LCC) $(DET_CFLAGS) -Wf-bo16 -c -o $@ $<

$(BUILD_DET)/anim_items_gb.o: anim_items_gb.c anim_gb.h $(GEN_HDR) gfx_loader.h sound_gb.h $(PORTABLE_HDRS) | $(BUILD_DET)
	$(LCC) $(DET_CFLAGS) -Wf-bo17 -c -o $@ $<

$(BUILD_DET)/anim_trans_gb.o: anim_trans_gb.c anim_gb.h $(GEN_HDR) core.h gfx_loader.h sound_gb.h $(PORTABLE_HDRS) | $(BUILD_DET)
	$(LCC) $(DET_CFLAGS) -Wf-bo18 -c -o $@ $<

$(BUILD_DET)/anim_clear_gb.o: anim_clear_gb.c anim_gb.h $(GEN_HDR) core.h gfx_loader.h dungeon_overlay.h sound_gb.h $(PORTABLE_HDRS) | $(BUILD_DET)
	$(LCC) $(DET_CFLAGS) -Wf-bo19 -c -o $@ $<

$(BUILD_DET)/anim_ending_gb.o: anim_ending_gb.c anim_gb.h $(GEN_HDR) core.h gfx_loader.h sound_gb.h $(PORTABLE_HDRS) | $(BUILD_DET)
	$(LCC) $(DET_CFLAGS) -Wf-bo20 -c -o $@ $<

$(BUILD_DET)/anim_intro_gb.o: anim_intro_gb.c anim_gb.h $(GEN_HDR) core.h gfx_loader.h sound_gb.h title_overlay.h $(PORTABLE_HDRS) | $(BUILD_DET)
	$(LCC) $(DET_CFLAGS) -Wf-bo21 -c -o $@ $<

$(BUILD_DET)/%.o: %.c $(GEN_HDR) core.h gfx_loader.h menu_view.h dungeon_view.h dungeon_overlay.h anim_gb.h sound_gb.h sram_io.h wram.h $(PORTABLE_HDRS) | $(BUILD_DET)
	$(LCC) $(DET_CFLAGS) -c -o $@ $<

$(BUILD_DET)/%.o: $(GEN)/%.c $(GEN_HDR) | $(BUILD_DET)
	$(LCC) -c -o $@ $<

$(DET_TARGET): $(DET_CORE_OBJS) $(DET_GEN_OBJS)
	$(LCC) $(LCCFLAGS) -o $@ $(DET_CORE_OBJS) $(DET_GEN_OBJS)

# Optional Game Boy autoplay ROM build (-DCN_ENABLE_AUTOPLAY=1, cn_ai.o in Bank 1)
$(BUILD_AUTO)/cn_ai.o: cn_ai.c cn_ai.h $(PORTABLE_HDRS) | $(BUILD_AUTO)
	$(LCC) $(AUTO_CFLAGS) -Wf-bo1 -c -o $@ $<

$(BUILD_AUTO)/dungeon_engine.o: dungeon_engine.c $(PORTABLE_HDRS) | $(BUILD_AUTO)
	$(LCC) $(AUTO_CFLAGS) -Wf-bo8 -c -o $@ $<

$(BUILD_AUTO)/combat_monsters.o: combat_monsters.c $(PORTABLE_HDRS) | $(BUILD_AUTO)
	$(LCC) $(AUTO_CFLAGS) -Wf-bo9 -c -o $@ $<

$(BUILD_AUTO)/items_sram.o: items_sram.c $(PORTABLE_HDRS) | $(BUILD_AUTO)
	$(LCC) $(AUTO_CFLAGS) -Wf-bo10 -c -o $@ $<

$(BUILD_AUTO)/player_world.o: player_world.c $(PORTABLE_HDRS) | $(BUILD_AUTO)
	$(LCC) $(AUTO_CFLAGS) -Wf-bo11 -c -o $@ $<

$(BUILD_AUTO)/menu_logic.o: menu_logic.c $(PORTABLE_HDRS) | $(BUILD_AUTO)
	$(LCC) $(AUTO_CFLAGS) -Wf-bo12 -c -o $@ $<

$(BUILD_AUTO)/game_turn.o: game_turn.c $(PORTABLE_HDRS) | $(BUILD_AUTO)
	$(LCC) $(AUTO_CFLAGS) -Wf-bo12 -c -o $@ $<

$(BUILD_AUTO)/cn_core.o: cn_core.c $(PORTABLE_HDRS) | $(BUILD_AUTO)
	$(LCC) $(AUTO_CFLAGS) -Wf-bo13 -c -o $@ $<

$(BUILD_AUTO)/cn_data.o: cn_data.c $(PORTABLE_HDRS) | $(BUILD_AUTO)
	$(LCC) $(AUTO_CFLAGS) -Wf-bo14 -c -o $@ $<

$(BUILD_AUTO)/gfx_screens.o: gfx_screens.c $(GEN_HDR) core.h gfx_loader.h title_overlay.h | $(BUILD_AUTO)
	$(LCC) $(AUTO_CFLAGS) -Wf-bo14 -c -o $@ $<

$(BUILD_AUTO)/menu_view.o: menu_view.c $(GEN_HDR) core.h gfx_loader.h menu_view.h $(PORTABLE_HDRS) | $(BUILD_AUTO)
	$(LCC) $(AUTO_CFLAGS) -Wf-bo14 -c -o $@ $<

$(BUILD_AUTO)/dungeon_overlay.o: dungeon_overlay.c $(GEN_HDR) core.h gfx_loader.h dungeon_overlay.h $(PORTABLE_HDRS) | $(BUILD_AUTO)
	$(LCC) $(AUTO_CFLAGS) -Wf-bo14 -c -o $@ $<

$(BUILD_AUTO)/sound_gb.o: sound_gb.c sound_gb.h $(PORTABLE_HDRS) | $(BUILD_AUTO)
	$(LCC) $(AUTO_CFLAGS) -Wf-bo15 -c -o $@ $<

$(BUILD_AUTO)/anim_gb.o: anim_gb.c anim_gb.h $(GEN_HDR) gfx_loader.h sound_gb.h $(PORTABLE_HDRS) | $(BUILD_AUTO)
	$(LCC) $(AUTO_CFLAGS) -Wf-bo16 -c -o $@ $<

$(BUILD_AUTO)/anim_items_gb.o: anim_items_gb.c anim_gb.h $(GEN_HDR) gfx_loader.h sound_gb.h $(PORTABLE_HDRS) | $(BUILD_AUTO)
	$(LCC) $(AUTO_CFLAGS) -Wf-bo17 -c -o $@ $<

$(BUILD_AUTO)/anim_trans_gb.o: anim_trans_gb.c anim_gb.h $(GEN_HDR) core.h gfx_loader.h sound_gb.h $(PORTABLE_HDRS) | $(BUILD_AUTO)
	$(LCC) $(AUTO_CFLAGS) -Wf-bo18 -c -o $@ $<

$(BUILD_AUTO)/anim_clear_gb.o: anim_clear_gb.c anim_gb.h $(GEN_HDR) core.h gfx_loader.h dungeon_overlay.h sound_gb.h $(PORTABLE_HDRS) | $(BUILD_AUTO)
	$(LCC) $(AUTO_CFLAGS) -Wf-bo19 -c -o $@ $<

$(BUILD_AUTO)/anim_ending_gb.o: anim_ending_gb.c anim_gb.h $(GEN_HDR) core.h gfx_loader.h sound_gb.h $(PORTABLE_HDRS) | $(BUILD_AUTO)
	$(LCC) $(AUTO_CFLAGS) -Wf-bo20 -c -o $@ $<

$(BUILD_AUTO)/anim_intro_gb.o: anim_intro_gb.c anim_gb.h $(GEN_HDR) core.h gfx_loader.h sound_gb.h title_overlay.h $(PORTABLE_HDRS) | $(BUILD_AUTO)
	$(LCC) $(AUTO_CFLAGS) -Wf-bo21 -c -o $@ $<

$(BUILD_AUTO)/%.o: %.c $(GEN_HDR) core.h gfx_loader.h menu_view.h dungeon_view.h dungeon_overlay.h anim_gb.h sound_gb.h sram_io.h wram.h cn_ai.h $(PORTABLE_HDRS) | $(BUILD_AUTO)
	$(LCC) $(AUTO_CFLAGS) -c -o $@ $<

$(BUILD_AUTO)/%.o: $(GEN)/%.c $(GEN_HDR) | $(BUILD_AUTO)
	$(LCC) -c -o $@ $<

$(AUTO_TARGET): $(AUTO_CORE_OBJS) $(AUTO_GEN_OBJS)
	$(LCC) $(LCCFLAGS) -o $@ $(AUTO_CORE_OBJS) $(AUTO_GEN_OBJS)

$(NATIVE_TRACE_DET): tests/native_trace_runner.c det_rng.c combat_monsters.c items_sram.c game_turn.c player_world.c dungeon_engine.c menu_logic.c $(PORTABLE_HDRS) | $(BUILD_DET)
	PATH="$(dir $(HOST_CC)):$$PATH" "$(HOST_CC)" $(HOST_CFLAGS) $(DET_CFLAGS) -o $@ tests/native_trace_runner.c det_rng.c combat_monsters.c items_sram.c game_turn.c player_world.c dungeon_engine.c menu_logic.c

$(NATIVE_MENU): tests/test_menu_logic.c menu_logic.c $(PORTABLE_HDRS) | $(BUILD)
	PATH="$(dir $(HOST_CC)):$$PATH" "$(HOST_CC)" $(HOST_CFLAGS) -o $@ tests/test_menu_logic.c menu_logic.c

$(NATIVE_DUNGEON): tests/test_dungeon_engine.c dungeon_engine.c menu_logic.c $(PORTABLE_HDRS) | $(BUILD)
	PATH="$(dir $(HOST_CC)):$$PATH" "$(HOST_CC)" $(HOST_CFLAGS) -o $@ tests/test_dungeon_engine.c dungeon_engine.c menu_logic.c

$(NATIVE_WORLD): tests/test_player_world.c player_world.c dungeon_engine.c menu_logic.c $(PORTABLE_HDRS) | $(BUILD)
	PATH="$(dir $(HOST_CC)):$$PATH" "$(HOST_CC)" $(HOST_CFLAGS) -o $@ tests/test_player_world.c player_world.c dungeon_engine.c menu_logic.c

$(NATIVE_COMBAT): tests/test_combat_items_sram.c combat_monsters.c items_sram.c game_turn.c player_world.c dungeon_engine.c menu_logic.c $(PORTABLE_HDRS) | $(BUILD)
	PATH="$(dir $(HOST_CC)):$$PATH" "$(HOST_CC)" $(HOST_CFLAGS) -o $@ tests/test_combat_items_sram.c combat_monsters.c items_sram.c game_turn.c player_world.c dungeon_engine.c menu_logic.c

$(NATIVE_CONTRACT): tests/test_portable_contract.c cn_data.c cn_core.c cn_native_backend.c combat_monsters.c items_sram.c game_turn.c player_world.c dungeon_engine.c menu_logic.c $(PORTABLE_HDRS) | $(BUILD)
	PATH="$(dir $(HOST_CC)):$$PATH" "$(HOST_CC)" $(HOST_CFLAGS) -o $@ tests/test_portable_contract.c cn_data.c cn_core.c cn_native_backend.c combat_monsters.c items_sram.c game_turn.c player_world.c dungeon_engine.c menu_logic.c

$(NATIVE_EXAMPLE): examples/headless_consumer.c cn_data.c cn_core.c cn_native_backend.c combat_monsters.c items_sram.c game_turn.c player_world.c dungeon_engine.c menu_logic.c $(PORTABLE_HDRS) | $(BUILD)
	PATH="$(dir $(HOST_CC)):$$PATH" "$(HOST_CC)" $(HOST_CFLAGS) -o $@ examples/headless_consumer.c cn_data.c cn_core.c cn_native_backend.c combat_monsters.c items_sram.c game_turn.c player_world.c dungeon_engine.c menu_logic.c

$(NATIVE_FRONTEND): frontend/cn_tui.c cn_data.c cn_core.c cn_native_backend.c combat_monsters.c items_sram.c game_turn.c player_world.c dungeon_engine.c menu_logic.c $(PORTABLE_HDRS) | $(BUILD)
	PATH="$(dir $(HOST_CC)):$$PATH" "$(HOST_CC)" $(HOST_CFLAGS) -o $@ frontend/cn_tui.c cn_data.c cn_core.c cn_native_backend.c combat_monsters.c items_sram.c game_turn.c player_world.c dungeon_engine.c menu_logic.c

$(NATIVE_FUZZ): tests/test_fuzz_invariants.c combat_monsters.c items_sram.c game_turn.c player_world.c dungeon_engine.c menu_logic.c $(PORTABLE_HDRS) | $(BUILD)
	PATH="$(dir $(HOST_CC)):$$PATH" "$(HOST_CC)" $(HOST_CFLAGS) -o $@ tests/test_fuzz_invariants.c combat_monsters.c items_sram.c game_turn.c player_world.c dungeon_engine.c menu_logic.c

$(NATIVE_AI): tests/test_ai_player.c cn_ai.c cn_ai.h cn_data.c cn_core.c cn_native_backend.c combat_monsters.c items_sram.c game_turn.c player_world.c dungeon_engine.c menu_logic.c $(PORTABLE_HDRS) | $(BUILD)
	PATH="$(dir $(HOST_CC)):$$PATH" "$(HOST_CC)" $(HOST_CFLAGS) -o $@ tests/test_ai_player.c cn_ai.c cn_data.c cn_core.c cn_native_backend.c combat_monsters.c items_sram.c game_turn.c player_world.c dungeon_engine.c menu_logic.c

$(NATIVE_TRACE): tests/native_trace_runner.c combat_monsters.c items_sram.c game_turn.c player_world.c dungeon_engine.c menu_logic.c $(PORTABLE_HDRS) | $(BUILD)
	PATH="$(dir $(HOST_CC)):$$PATH" "$(HOST_CC)" $(HOST_CFLAGS) -o $@ tests/native_trace_runner.c combat_monsters.c items_sram.c game_turn.c player_world.c dungeon_engine.c menu_logic.c

test-native: $(NATIVE_MENU) $(NATIVE_DUNGEON) $(NATIVE_WORLD) $(NATIVE_COMBAT) $(NATIVE_CONTRACT) $(NATIVE_EXAMPLE) $(NATIVE_FRONTEND) $(NATIVE_FUZZ) $(NATIVE_AI) $(NATIVE_TRACE)
	PATH="$(dir $(HOST_CC)):$$PATH" ./$(NATIVE_MENU) ../src/game.gb
	PATH="$(dir $(HOST_CC)):$$PATH" ./$(NATIVE_DUNGEON) ../src/game.gb
	PATH="$(dir $(HOST_CC)):$$PATH" ./$(NATIVE_WORLD) ../src/game.gb
	PATH="$(dir $(HOST_CC)):$$PATH" ./$(NATIVE_COMBAT) ../src/game.gb
	PATH="$(dir $(HOST_CC)):$$PATH" ./$(NATIVE_CONTRACT) ../src/game.gb
	PATH="$(dir $(HOST_CC)):$$PATH" ./$(NATIVE_EXAMPLE) ../src/game.gb
	PATH="$(dir $(HOST_CC)):$$PATH" ./$(NATIVE_FUZZ) ../src/game.gb
	PATH="$(dir $(HOST_CC)):$$PATH" ./$(NATIVE_AI) ../src/game.gb

test-sanitizers:
	$(PYTHON) ../tools/run_sanitizers.py

test-coverage:
	$(PYTHON) ../tools/report_coverage.py

clean-assets:
	rm -rf $(GEN)

clean:
	rm -rf $(BUILD) $(BUILD_DET) $(BUILD_AUTO) $(BUILD_ENH) $(GEN) $(TARGET) $(DET_TARGET) $(AUTO_TARGET) $(ENH_TARGET) *.ihx *.map *.noi *.sym *.cdb
