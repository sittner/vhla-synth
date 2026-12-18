/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
// idle state of the core: program from stdin, zero tone inputs, prints the last frame's dry and wet sums
#include "../../emu/mb87126_core.h"
#include <cstdio>
int main() {
	static Mb87126Core c; unsigned a, w;
	for (int s = 0; s < 128; s++) { scanf("%x %x", &a, &w); c.write(s, a, w); }
	for (int i = 0; i < 200000; i++) c.frame(0, 0);
	printf("%d %d %d %d\n", c.dry_l, c.dry_r, c.wet0, c.wet1);
}
