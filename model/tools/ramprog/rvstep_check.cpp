/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
// Checks of the reverb step machine (model/emu/mb87126_step.h), docs/mb87126.md "Reference as a step machine":
//   rvstep_check dump SCRIPT DUMP          run the step machine on a script (rvprog.py run_script's format: 'p S ADDR COEF' hex,
//                                          'f L2 L1 U2 U1 CL CR' decimal) and write its per-step dump (compared with rvprog.py's)
//   rvstep_check lock [SETS FRAMES SEED [PREFIX]]   step machine against the frame core in chip timing (mb87126_core.h
//                                          frame_words) on random programs, words and coefficient changes between frames,
//                                          loud enough to saturate: every memory write, both DAC values and both chorus sends of
//                                          every frame; with PREFIX each set's inputs are also written as a script PREFIX<set>.txt
//                                          (the format of dump; the VHDL testbench's cases, hdl/mb87126)
//   rvstep_check old [SETS FRAMES SEED]    the same against the frame core's own timing (frame(): partial 2 in the frame of
//                                          partial 1): where the two first differ (the one intended difference)
// Build variants for the fault test: -DRV_FAULT_ROUND (products without the +1), -DRV_TABLE_FILE="..." (another table).
#include "../../emu/mb87126_step.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <random>
#include <string>

static const int WSTEPS = 37;

static int lock(int sets, int frames, unsigned seed, bool chip, const char *prefix = nullptr) {
	std::mt19937 rnd(seed);
	auto R = [&](int n) { return (int)(rnd() % (unsigned)n); };
	long words = 0, diff = 0;
	int first_f = -1, first_s = -1;
	long per_step[132] = {};
	for (int set = 0; set < sets; set++) {
		static Mb87126Core core; static Mb87126Step st;
		core.~Mb87126Core(); new (&core) Mb87126Core();
		st.~Mb87126Step(); new (&st) Mb87126Step();
		auto coefw = [&]() {
			switch (R(5)) {
			case 0: return 0;
			case 1: return R(1 << 14);                       // anything, e = 0..3
			case 2: return 0x1000 | R(4096);                 // e = 1
			case 3: return 0x2000 | R(4096);                 // e = 2
			default: return R(4096);                         // fine coefficient
			}
		};
		FILE *sc = nullptr;
		if (prefix) {
			std::string fn = std::string(prefix) + std::to_string(set) + ".txt";
			if (!(sc = fopen(fn.c_str(), "w"))) { fprintf(stderr, "cannot write %s\n", fn.c_str()); exit(2); }
		}
		uint16_t ad[128]; for (auto &a : ad) a = R(1 << 14);
		for (int s = 0; s < 128; s++) {
			uint16_t w = coefw(); core.write(s, ad[s], w); st.write(s, ad[s], w);
			if (sc) fprintf(sc, "p %02X %04X %04X\n", s, ad[s], w);
		}
		const int amp = set % 3 == 0 ? 32767 : set % 3 == 1 ? 3000 : 200;
		for (int f = 0; f < frames; f++) {
			if (R(4) == 0) {                                // coefficient changes between frames, often at the boundary steps
				static const int hot[] = {0x01, 0x79, 0x7D, 0x7E, 0x7F, 0x02, 0x04, 0x10, 0x30, 0x50, 0x70, 0x34, 0x74};
				for (int k = 0; k < 3; k++) {
					int s = R(2) ? hot[R(13)] : R(128);
					uint16_t a = core.addr[s], w = coefw();
					core.write(s, a, w); st.write(s, a, w);
					if (sc) fprintf(sc, "p %02X %04X %04X\n", s, a, w);
				}
			}
			int16_t la[4]; for (auto &x : la) x = (int16_t)(R(2 * amp + 1) - amp);
			int16_t cl = (int16_t)(R(2 * amp + 1) - amp), cr = (int16_t)(R(2 * amp + 1) - amp);
			core.chorus_l = st.chorus_l = cl; core.chorus_r = st.chorus_r = cr;
			if (sc) fprintf(sc, "f %d %d %d %d %d %d\n", la[0], la[1], la[2], la[3], cl, cr);
			if (chip) core.frame_words(la);
			else {
				int32_t xu = core.prod(0x70, la[3] * 256 + 255) + core.prod(0x50, la[2] * 256 + 255);
				int32_t xl = core.prod(0x30, la[1] * 256 + 255) + core.prod(0x10, la[0] * 256 + 255);
				core.frame(xu, xl);
			}
			st.frame(la);
			if (f < 2) continue;                            // the frame core has no state for the first frames' held sums
			auto cmp = [&](int idx, long a, long b) {
				words++;
				if (a != b) { diff++; per_step[idx]++; if (first_f < 0) { first_f = f; first_s = idx; } }
			};
			for (int s = 0; s < 128; s++) if (Mb87126Core::OPS[s] == 'W') cmp(s, core.peek(s), st.peek(s));
			cmp(128, core.dac_l, st.dac_l); cmp(129, core.dac_u, st.dac_u);
			cmp(130, core.y3a, st.y3a); cmp(131, core.y3b, st.y3b);
		}
		if (sc) fclose(sc);
	}
	printf("step machine against the frame core (%s): %d sets x %d frames, %ld words compared, %ld differ\n",
	       chip ? "chip timing" : "its own timing", sets, frames, words, diff);
	if (diff) {
		static const char *ext[] = {"DAC L", "DAC U", "Y3a", "Y3b"};
		printf("  first difference: frame %d, %s%s\n", first_f, first_s < 128 ? "W" : "",
		       first_s < 128 ? (std::to_string(first_s / 16) + "0123456789ABCDEF"[first_s % 16]).c_str() : ext[first_s - 128]);
		printf("  words that differ, per store:");
		for (int i = 0; i < 132; i++) if (per_step[i]) {
			if (i < 128) printf(" W%02X:%ld", i, per_step[i]); else printf(" %s:%ld", ext[i - 128], per_step[i]);
		}
		printf("\n");
	}
	return diff ? 1 : 0;
}

static int dump(const char *script, const char *out) {
	FILE *f = fopen(script, "r"), *d = fopen(out, "w");
	if (!f || !d) { fprintf(stderr, "cannot open %s / %s\n", script, out); return 2; }
	static Mb87126Step st;
	st.dump = d;
	char line[256];
	while (fgets(line, sizeof line, f)) {
		if (line[0] == 'p') { unsigned s, a, w; sscanf(line + 1, "%x %x %x", &s, &a, &w); st.write(s, a, w); }
		else if (line[0] == 'f') {
			int v[6]; sscanf(line + 1, "%d %d %d %d %d %d", &v[0], &v[1], &v[2], &v[3], &v[4], &v[5]);
			int16_t la[4] = {(int16_t)v[0], (int16_t)v[1], (int16_t)v[2], (int16_t)v[3]};
			st.chorus_l = v[4]; st.chorus_r = v[5];
			st.frame(la);
		}
	}
	fclose(d); fclose(f);
	return 0;
}

int main(int argc, char **argv) {
	std::string cmd = argc > 1 ? argv[1] : "";
	if (cmd == "dump" && argc > 3) return dump(argv[2], argv[3]);
	if (cmd == "lock" || cmd == "old") {
		int sets = argc > 2 ? atoi(argv[2]) : 12, frames = argc > 3 ? atoi(argv[3]) : 3000;
		unsigned seed = argc > 4 ? (unsigned)atoi(argv[4]) : 1;
		return lock(sets, frames, seed, cmd == "lock", argc > 5 ? argv[5] : nullptr);
	}
	fprintf(stderr, "usage: rvstep_check dump SCRIPT DUMP | lock [SETS FRAMES SEED [PREFIX]] | old [SETS FRAMES SEED]\n");
	return 2;
}
