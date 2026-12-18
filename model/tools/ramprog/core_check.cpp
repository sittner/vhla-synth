/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
// Checks model/emu/mb87126_core.h against the DRAM captures (input written by core_check.py): every write step with a formula.
#include "../../emu/mb87126_core.h"
#include <cstdio>
#include <vector>
#include <map>
int main(int argc, char **argv) {
	FILE *f = fopen(argv[1], "r");
	Mb87126Core c;
	std::map<int, std::pair<long, long>> res;
	char tag[16];
	while (fscanf(f, "%15s", tag) == 1) {
		if (tag[0] == 'P') {                       // program: 128 x (addr word)
			for (int s = 0; s < 128; s++) { unsigned a, w; fscanf(f, "%x %x", &a, &w); c.write(s, a, w); }
		} else {                                   // capture: nframes, then nframes x 128 values (missing = 99999999)
			int nf; fscanf(f, "%d", &nf);
			std::vector<std::vector<int32_t>> fr(nf, std::vector<int32_t>(128));
			for (auto &r : fr) for (auto &x : r) fscanf(f, "%d", &x);
			for (int k = 1; k < nf; k++)
				for (int s = 0; s < 128; s++) {
					if (Mb87126Core::OPS[s] != 'W' || s == 0x73 || s == 0x33 || s == 0x13 || s == 0x53) continue;
					auto &r = res[s]; r.second++;
					if (c.compute(s, fr[k].data(), fr[k - 1].data()) == fr[k][s]) r.first++;
				}
		}
	}
	long ok = 0, n = 0;
	for (auto &[s, r] : res) { printf("W %02X: %ld/%ld\n", s, r.first, r.second); ok += r.first; n += r.second; }
	printf("total %ld/%ld\n", ok, n);
}
