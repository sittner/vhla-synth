/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
// impulse response of the bit-exact core: program from stdin (128 x addr word), impulse of size A on both dry sums
#include "../../emu/mb87126_core.h"
#include <cstdio>
#include <cstdlib>
int main(int argc, char **argv) {
	static Mb87126Core c; unsigned a, w;
	for (int s = 0; s < 128; s++) { if (scanf("%x %x", &a, &w) != 2) return 1; c.write(s, a, w); }
	int A = argc > 1 ? atoi(argv[1]) : 100000, N = argc > 2 ? atoi(argv[2]) : 32000;
	for (int i = 0; i < N; i++) {
		c.frame(i == 0 ? A : 0, i == 0 ? A : 0);       // impulse on both tone inputs (through EQ and dry sums)
		printf("%d %d\n", c.wet0, c.wet1);
	}
}
