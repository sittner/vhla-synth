/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
// make check-chorus: runs model/emu/mb87137_int.h (or, with `rom FILE [DUMP]`, the ROM interpreter model/emu/mb87137_rom.h on the
// program words in FILE, DUMP = per-word dump) on a script from stdin ("r AA VVV" = register write, "x XU XL" = one sample)
// and prints L R per sample (the chip's own sample, no output latency); chint_check.py / chrom_check.py compare.
#include <cstdio>
#include <cstring>
#include "../../emu/mb87137_int.h"
#include "../../emu/mb87137_rom.h"

template <class C> static void run(C &ch) {
	char c; int a, b;
	while (scanf(" %c %i %i", &c, &a, &b) == 3) {
		if (c == 'r') { ch.write(7, (uint8_t)a); ch.write(0, (uint8_t)(b >> 8)); ch.write(1, (uint8_t)b); }
		else { int l, r; ch.step(a, b, l, r); printf("%d %d\n", l, r); }
	}
}

int main(int argc, char **argv) {
	if (argc >= 3 && !strcmp(argv[1], "take")) {     // `take FILE`: per line of stdin a system clock of the frame (0 - 3071),
		static Mb87137Rom ch;                          // the word a commit there acts from (Mb87137Rom::take_word, 128 = next frame)
		if (!ch.load(argv[2])) { fprintf(stderr, "cannot load %s\n", argv[2]); return 1; }
		int c;
		while (scanf("%d", &c) == 1) printf("%d\n", ch.take_word(c));
		return 0;
	}
	if (argc >= 3 && !strcmp(argv[1], "rom")) {
		static Mb87137Rom ch;
		if (!ch.load(argv[2])) { fprintf(stderr, "cannot load %s\n", argv[2]); return 1; }
		if (argc >= 4) ch.dump = fopen(argv[3], "w");
		run(ch);
		if (ch.dump) fclose(ch.dump);
	} else {
		static Mb87137Int ch;
		run(ch);
	}
}
