# Cave Noire — GBDK-2020 C Port Makefile (Step 3.1)
#
# Builds c_src/cave_noire_c.gb directly from humanized C sources + exported
# English assets (src/assets/en/ + src/assets/common/) with zero IPS dependency.

LCC    ?= lcc
PYTHON ?= python
LANG   ?= en

TARGET := cave_noire_c.gb
BUILD  := build
GEN    := gen

# MBC5 + RAM + BATTERY (0x1B), 16 ROM banks (256 KB), 1 RAM bank (8 KB)
# -Wl-j -Wl-m emit .noi and .map symbol tables for oracle/debugger inspection.
LCCFLAGS := -Wm-yt0x1B -Wm-yo16 -Wm-ya1 -Wm-ynCAVENOIRE_C -Wl-j -Wl-m

ASSET_DEPS := $(wildcard ../src/assets/common/*) $(wildcard ../src/assets/$(LANG)/*)
GEN_SRCS   := $(GEN)/assets_bank1.c $(GEN)/assets_bank2.c $(GEN)/assets_bank3.c \
              $(GEN)/assets_bank4.c $(GEN)/assets_bank5.c $(GEN)/assets_bank6.c
GEN_HDR    := $(GEN)/assets_en.h

CORE_SRCS  := main.c core.c gfx_loader.c menu_logic.c menu_view.c
CORE_OBJS  := $(patsubst %.c,$(BUILD)/%.o,$(CORE_SRCS))
GEN_OBJS   := $(patsubst $(GEN)/%.c,$(BUILD)/%.o,$(GEN_SRCS))

.PHONY: all assets clean

all: $(TARGET)

assets: $(GEN_HDR)

$(GEN_HDR) $(GEN_SRCS): ../tools/export_assets_c.py $(ASSET_DEPS)
	$(PYTHON) ../tools/export_assets_c.py --lang $(LANG) --out $(GEN)

$(BUILD):
	mkdir -p $(BUILD)

$(BUILD)/%.o: %.c $(GEN_HDR) core.h gfx_loader.h game_model.h menu_logic.h menu_view.h wram.h | $(BUILD)
	$(LCC) -c -o $@ $<

$(BUILD)/%.o: $(GEN)/%.c $(GEN_HDR) | $(BUILD)
	$(LCC) -c -o $@ $<

$(TARGET): $(CORE_OBJS) $(GEN_OBJS)
	$(LCC) $(LCCFLAGS) -o $@ $(CORE_OBJS) $(GEN_OBJS)

clean:
	rm -rf $(BUILD) $(GEN) $(TARGET) *.ihx *.map *.noi *.sym *.cdb
