EXPECTED_EN_MD5 := 9cf7725b41ee950f58c33e060718c2cf
EXPECTED_JP_MD5 := 10d92861e262069ce31559e12b927aa0

COMMON_ASSETS := $(wildcard assets/common/*)
EN_ASSETS     := $(wildcard assets/en/*)
JP_ASSETS     := $(wildcard assets/jp/*)

.PHONY: all en jp deterministic verify clean

# Default build: English ROM built natively from source + assets/en/ (no IPS needed)
all: en

en: game.gb

jp: game_jp.gb

deterministic: asm_deterministic.gb

%.2bpp: %.png
	rgbgfx --colors embedded -o $@ $<

%.1bpp: %.png
	rgbgfx -d 1 -o $@ $<

game.o: game.asm bank_*.asm $(COMMON_ASSETS) $(EN_ASSETS)
	rgbasm -o $@ game.asm

# Note: -f lh validates the Nintendo logo and header complement checksum ($014D)
# while preserving the original global checksum ($014E-$014F = $bd $b5) so the
# native EN build matches the Aeon Genesis IPS-patched ROM byte-for-byte.
# Switch to `rgbfix -v -p 255` once code/data diverge from the original layout.
game.gb: game.o
	rgblink -n game.sym -m game.map -o $@ $<
	rgbfix -f lh -p 255 $@
	@if which md5sum &>/dev/null; then md5sum $@; else md5 $@; fi

game_jp.o: game.asm bank_*.asm $(COMMON_ASSETS) $(JP_ASSETS)
	rgbasm -D LANG_JP -o $@ game.asm

game_jp.gb: game_jp.o
	rgblink -n game_jp.sym -m game_jp.map -o $@ $<
	rgbfix -v -p 255 $@
	@if which md5sum &>/dev/null; then md5sum $@; else md5 $@; fi

# Test-only deterministic English build for side-by-side parity mode:
# suppresses idle-frame RNG tick at $05E2 and initializes $C011-$C012 to $1991
# (zero address shifts vs. game.gb). Never replaces bit-identical game.gb.
asm_deterministic.o: game.asm bank_*.asm $(COMMON_ASSETS) $(EN_ASSETS)
	rgbasm -D DETERMINISTIC_RNG -o $@ game.asm

asm_deterministic.gb: asm_deterministic.o
	rgblink -n asm_deterministic.sym -m asm_deterministic.map -o $@ $<
	rgbfix -v -p 255 $@
	@if which md5sum &>/dev/null; then md5sum $@; else md5 $@; fi

verify: en jp
	@EN_MD5=$$(md5sum game.gb | awk '{print $$1}'); \
	JP_MD5=$$(md5sum game_jp.gb | awk '{print $$1}'); \
	if [ "$$EN_MD5" != "$(EXPECTED_EN_MD5)" ]; then \
		echo "ERROR: game.gb (EN) MD5 $$EN_MD5 != $(EXPECTED_EN_MD5)"; exit 1; \
	fi; \
	if [ "$$JP_MD5" != "$(EXPECTED_JP_MD5)" ]; then \
		echo "ERROR: game_jp.gb (JP) MD5 $$JP_MD5 != $(EXPECTED_JP_MD5)"; exit 1; \
	fi; \
	echo "OK: Both EN ($$EN_MD5) and JP ($$JP_MD5) match bit-identically!"

clean:
	rm -f game.o game_jp.o asm_deterministic.o game.gb game_jp.gb game_en.gb asm_deterministic.gb game.sym game_jp.sym asm_deterministic.sym game.map game_jp.map asm_deterministic.map
	find . \( -iname '*.1bpp' -o -iname '*.2bpp' \) -exec rm {} +
