# Cave Noire — GBDK-2020 C Port & Native Desktop Test Makefile
#
# Targets:
#   make              - build c_src/cave_noire_c.gb (256 KB MBC5)
#   make test-native  - compile & run desktop C unit tests (GCC/Clang, no GBDK)
#   make clean        - remove build outputs and generated assets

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
BUILD           := build
GEN             := gen
NATIVE_MENU     := $(BUILD)/test_menu_logic$(EXE)
NATIVE_DUNGEON  := $(BUILD)/test_dungeon_engine$(EXE)
NATIVE_WORLD    := $(BUILD)/test_player_world$(EXE)

# MBC5 + RAM + BATTERY (0x1B), 16 ROM banks (256 KB), 1 RAM bank (8 KB)
# -Wl-j -Wl-m emit .noi and .map symbol tables for oracle/debugger inspection.
LCCFLAGS := -Wm-yt0x1B -Wm-yo16 -Wm-ya1 -Wm-ynCAVENOIRE_C -Wl-j -Wl-m

ASSET_DEPS := $(wildcard ../src/assets/common/*) $(wildcard ../src/assets/$(LANG)/*)
GEN_SRCS   := $(GEN)/assets_bank1.c $(GEN)/assets_bank2.c $(GEN)/assets_bank3.c \
              $(GEN)/assets_bank4.c $(GEN)/assets_bank5.c $(GEN)/assets_bank6.c
GEN_HDR    := $(GEN)/assets_en.h

CORE_SRCS  := main.c core.c gfx_loader.c menu_logic.c menu_view.c \
              dungeon_engine.c player_world.c dungeon_view.c model_layout.c
CORE_OBJS  := $(patsubst %.c,$(BUILD)/%.o,$(CORE_SRCS))
GEN_OBJS   := $(patsubst $(GEN)/%.c,$(BUILD)/%.o,$(GEN_SRCS))

.PHONY: all assets test-native clean

all: $(TARGET)

assets: $(GEN_HDR)

$(GEN_HDR) $(GEN_SRCS): ../tools/export_assets_c.py $(ASSET_DEPS)
	$(PYTHON) ../tools/export_assets_c.py --lang $(LANG) --out $(GEN)

$(BUILD):
	mkdir -p $(BUILD)

$(BUILD)/dungeon_engine.o: dungeon_engine.c dungeon_engine.h game_model.h | $(BUILD)
	$(LCC) -Wf-bo8 -c -o $@ $<

$(BUILD)/player_world.o: player_world.c player_world.h dungeon_engine.h game_model.h | $(BUILD)
	$(LCC) -Wf-bo8 -c -o $@ $<

$(BUILD)/%.o: %.c $(GEN_HDR) core.h gfx_loader.h game_model.h menu_logic.h menu_view.h dungeon_engine.h player_world.h dungeon_view.h wram.h | $(BUILD)
	$(LCC) -c -o $@ $<

$(BUILD)/%.o: $(GEN)/%.c $(GEN_HDR) | $(BUILD)
	$(LCC) -c -o $@ $<

$(TARGET): $(CORE_OBJS) $(GEN_OBJS)
	$(LCC) $(LCCFLAGS) -o $@ $(CORE_OBJS) $(GEN_OBJS)

$(NATIVE_MENU): tests/test_menu_logic.c menu_logic.c menu_logic.h game_model.h | $(BUILD)
	PATH="$(dir $(HOST_CC)):$$PATH" "$(HOST_CC)" $(HOST_CFLAGS) -o $@ tests/test_menu_logic.c menu_logic.c

$(NATIVE_DUNGEON): tests/test_dungeon_engine.c dungeon_engine.c menu_logic.c dungeon_engine.h menu_logic.h game_model.h | $(BUILD)
	PATH="$(dir $(HOST_CC)):$$PATH" "$(HOST_CC)" $(HOST_CFLAGS) -o $@ tests/test_dungeon_engine.c dungeon_engine.c menu_logic.c

$(NATIVE_WORLD): tests/test_player_world.c player_world.c dungeon_engine.c menu_logic.c player_world.h dungeon_engine.h menu_logic.h game_model.h | $(BUILD)
	PATH="$(dir $(HOST_CC)):$$PATH" "$(HOST_CC)" $(HOST_CFLAGS) -o $@ tests/test_player_world.c player_world.c dungeon_engine.c menu_logic.c

test-native: $(NATIVE_MENU) $(NATIVE_DUNGEON) $(NATIVE_WORLD)
	PATH="$(dir $(HOST_CC)):$$PATH" ./$(NATIVE_MENU) ../src/game.gb
	PATH="$(dir $(HOST_CC)):$$PATH" ./$(NATIVE_DUNGEON) ../src/game.gb
	PATH="$(dir $(HOST_CC)):$$PATH" ./$(NATIVE_WORLD) ../src/game.gb

clean:
	rm -rf $(BUILD) $(GEN) $(TARGET) *.ihx *.map *.noi *.sym *.cdb
