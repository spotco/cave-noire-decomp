# Cave Noire — TI-84 Plus / SE C99 & Z80 Build Makefile
#
# Mirrors c_src/Makefile conventions:
#   make assets       - compile ti84/assets/ 1bpp PNGs -> ti84/gen/*.inc + ti84/gen/cn_assets_ti84.c
#   make test-native  - compile & run native desktop C99 unit tests (ti84_lcd.c + cn_assets_ti84.c)
#   make preview      - assemble & emulate CAVEN84.8xp via local spotco/ti84asm (spasm.exe + emu_run.py)
#   make clean        - remove build/ and gen/ outputs

PYTHON  ?= python
HOST_CC ?= $(shell command -v gcc 2>/dev/null || command -v clang 2>/dev/null || echo /c/msys64/ucrt64/bin/gcc.exe)

ifeq ($(OS),Windows_NT)
EXE := .exe
else
EXE :=
endif

BUILD   := build
GEN     := gen
C_SRC   := ../c_src

HOST_CFLAGS := -std=c99 -Wall -Wextra -Werror -O2 -Iinclude -I$(C_SRC)

GEN_C_ASSETS := $(GEN)/cn_assets_ti84.c
NATIVE_LCD_TEST := $(BUILD)/test_ti84_lcd$(EXE)

# Portable core engine sources from ../c_src/ (ready to link as the TI-84 C port grows)
PORTABLE_CORE_SRCS := \
	$(C_SRC)/cn_data.c \
	$(C_SRC)/cn_core.c \
	$(C_SRC)/cn_native_backend.c \
	$(C_SRC)/menu_logic.c \
	$(C_SRC)/dungeon_engine.c \
	$(C_SRC)/player_world.c \
	$(C_SRC)/combat_monsters.c \
	$(C_SRC)/items_sram.c \
	$(C_SRC)/game_turn.c

TI84_HAL_SRCS := src/ti84_lcd.c

.PHONY: all assets test-native preview clean

all: assets test-native

assets: $(GEN_C_ASSETS)

$(GEN_C_ASSETS): assets/catalog.json tools/build_assets.py
	$(PYTHON) tools/build_assets.py

$(BUILD):
	mkdir -p $(BUILD)

$(NATIVE_LCD_TEST): $(BUILD) $(GEN_C_ASSETS) $(TI84_HAL_SRCS) tests/test_ti84_lcd.c include/ti84_lcd.h include/ti84_assets.h
	$(HOST_CC) $(HOST_CFLAGS) $(TI84_HAL_SRCS) $(GEN_C_ASSETS) tests/test_ti84_lcd.c -o $@

test-native: $(NATIVE_LCD_TEST)
	./$(NATIVE_LCD_TEST)

preview: assets
	$(PYTHON) tools/verify_ti84.py

clean:
	rm -rf $(BUILD) $(GEN)
