/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
// s5chain: the reference of the full design's chain in free run (hdl/vhla_synth/README.md 6.3, PARTS.md 4): the reverb's
// step machine (model/emu/mb87126_step.h) and the chorus's ROM interpreter (model/emu/mb87137_rom.h) joined frame by
// frame as vhla_synth_snd joins the cores, with the CPU's chorus writes inside a frame where the core takes them:
// the commit (a write of F001) sets the core's pending write; the core takes it in the first clock behind the commit
// whose phase in the step is >= 6 (PH_IDLE) in a step whose word does not fetch (hdl/mb87137/rtl/mb87137.vhd: take,
// hdl/mb87137/README.md 4.4), and the words of the steps behind that one see it. So a commit at frame clock C acts
// before word k + 1 of the interpreter, k the step of that clock (step k = clocks 24 k .. 24 k + 23; word 00 = step 00).
// F007 (the select) and F000 (the high byte) act at once, as the core latches them; the take uses the select and the high
// byte of the commit's time (the core's pw_addr / pw_data).
//
//   s5chain ROMFILE < script > frames
// script lines:
//   rv S W1 W2      a reverb word (hex) as the gate array presents it, between two frames (it acts from the next one)
//   ch C A V        a chorus port write (A = 0..7 for F000-F007, V the byte, hex) at clock C (decimal) of the next frame
//   f L0 L1 L2 L3   one frame; the LA32's four words (decimal) of the frame before
// output: one line per frame: F Y3A Y3B CHL CHR DACL DACU (decimal)
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#include "mb87126_step.h"
#include "mb87137_rom.h"

struct Take { int word; int sel, hi, lo; };

int main(int argc, char **argv) {
	if (argc != 2) { fprintf(stderr, "usage: s5chain ROMFILE < script\n"); return 2; }
	static Mb87126Step rv;
	static Mb87137Rom ch;
	if (!ch.load(argv[1])) { fprintf(stderr, "s5chain: cannot load 128 words from %s\n", argv[1]); return 2; }
	for (int a = 0; a < 128; a++) {                 // the coupling's premise (a word that reads x_lo before 39 or x_up after 79 stops the tool)
		const int n7 = ch.ctrl[a] >> 28;
		if (n7 == 0xE && a <= 0x39) { fprintf(stderr, "s5chain: word %02X reads x_lo before the store 39\n", a); return 2; }
		if (n7 == 0xC && a >= 0x79) { fprintf(stderr, "s5chain: word %02X reads x_up after the store 79\n", a); return 2; }
	}
	int chl = 0, chr = 0, y3b_prev = 0, sel = 0, hi = 0;
	std::vector<Take> takes;                        // this frame's commits, in order
	char line[256];
	long frames = 0, late = 0;
	while (fgets(line, sizeof line, stdin)) {
		unsigned a, b, c;
		int l[4], clk;
		if (sscanf(line, "rv %x %x %x", &a, &b, &c) == 3) {
			rv.write((int)a, (uint16_t)b, (uint16_t)c);
		} else if (sscanf(line, "ch %d %x %x", &clk, &a, &b) == 3) {
			if (a == 7) sel = (int)b;
			else if (a == 0) hi = (int)b & 0x0f;
			else if (a == 1) {
				int k = -1;                         // the take: the first clock > clk with phase >= 6 in a step without a fetch
				for (int t = clk + 1; t < 3072; t++) if (t % 24 >= 6 && ch.fet[t / 24] == 0) { k = t / 24; break; }
				if (k < 0) { k = 127; late++; }     // none left in this frame: taken in the next frame before word 00
				takes.push_back({k + 1, sel, hi, (int)b});
			}
		} else if (sscanf(line, "f %d %d %d %d", &l[0], &l[1], &l[2], &l[3]) == 4) {
			const int16_t w[4] = {(int16_t)l[0], (int16_t)l[1], (int16_t)l[2], (int16_t)l[3]};
			rv.chorus_l = chl; rv.chorus_r = chr;
			rv.frame(w);
			int at = 0;
			for (auto &t : takes) {
				if (t.word > 127) continue;
				ch.words(at, t.word, y3b_prev, rv.y3a);
				at = t.word;
				ch.write(7, (uint8_t)t.sel); ch.write(0, (uint8_t)t.hi); ch.write(1, (uint8_t)t.lo);
			}
			ch.words(at, 128, y3b_prev, rv.y3a);
			ch.finish(chl, chr);
			std::vector<Take> next;                 // a commit with no take left in this frame: before word 00 of the next
			for (auto &t : takes) if (t.word > 127) next.push_back({0, t.sel, t.hi, t.lo});
			takes.clear();
			for (auto &t : next) { ch.write(7, (uint8_t)t.sel); ch.write(0, (uint8_t)t.hi); ch.write(1, (uint8_t)t.lo); }
			ch.write(7, (uint8_t)sel); ch.write(0, (uint8_t)hi);
			y3b_prev = rv.y3b;
			printf("F %d %d %d %d %d %d\n", rv.y3a, rv.y3b, chl, chr, rv.dac_l, rv.dac_u);
			frames++;
		} else if (line[0] != '\n' && line[0] != '#') {
			fprintf(stderr, "s5chain: a line not understood: %s", line);
			return 2;
		}
	}
	fprintf(stderr, "s5chain: %ld frames, %ld chorus commits taken in the next frame\n", frames, late);
	return 0;
}
