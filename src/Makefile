FLIPS ?= ../../cave-noire-translation/tools/flips/flips.exe
IPS   ?= ../../cave-noire-translation/cavenoire.ips

.PHONY: all en jp clean

all: en

en: game_en.gb

jp: game.gb

%.2bpp: %.png
	rgbgfx --colors embedded -o $@ $<

%.1bpp: %.png
	rgbgfx -d 1 -o $@ $<

game.o: game.asm bank_*.asm
	rgbasm -o game.o game.asm

game.gb: game.o
	rgblink -n game.sym -m game.map -o $@ $<
	rgbfix -v -p 255 $@
	@if which md5sum &>/dev/null; then md5sum $@; else md5 $@; fi

game_en.gb: game.gb $(IPS)
	"$(FLIPS)" --apply "$(IPS)" $< $@
	@if which md5sum &>/dev/null; then md5sum $@; else md5 $@; fi

clean:
	rm -f game.o game.gb game_en.gb game.sym game.map
	find . \( -iname '*.1bpp' -o -iname '*.2bpp' \) -exec rm {} +
