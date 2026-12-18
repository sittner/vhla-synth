/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
// s3chain: the reference of the third-stage chain (hdl/stage3/README.md 6.2): the reverb's step machine
// (model/emu/mb87126_step.h) and the chorus's ROM interpreter (model/emu/mb87137_rom.h) joined frame by frame as the
// cores are joined in stage3_snd (hdl/stage3/README.md):
//   reverb frame m reads the LA32 words of LA32 frame m - 1 (given on the `f` line) and the chorus outputs of chorus
//   frame m - 1; it stores Y3a (step 39) and Y3b (step 79) of frame m;
//   chorus frame m takes x_lo = Y3a of frame m and x_up = Y3b of frame m - 1 (its reads of x_up, words 64-77, come
//   before the reverb's store 79; checked against the ROM at the start: a word that reads x_lo before 39 or x_up after
//   79 stops the tool);
//   the chorus latches start at 0 (the core's reset), so do the reverb (constructor) and the chorus outputs.
// The models are the judges of the blocks (their gates); this tool only joins them.
//
//   s3chain [--no-return] ROMFILE < script > frames   (--no-return: the reverb reads 0 at 1F / 5F: hdl/stage3's board
//                                                      plant 3, for its premise check)
// script lines (between frames, applied in order):
//   rv S W1 W2      a reverb word (hex: step, word 1, word 2), as the gate array presents it
//   ch A V          a chorus port write (hex: A = 0..7 for F000-F007, V the byte)
//   cell I V        set chorus cell I (hex: the read port's select = the interpreter's cell index) to V (hex, 16 bits)
//   f L0 L1 L2 L3   one frame; the LA32's four words (decimal) of the frame before
// output: one line per frame: F Y3A Y3B CHL CHR DACL DACU (decimal)
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include "mb87126_step.h"
#include "mb87137_rom.h"

int main(int argc, char **argv) {
	bool noret = argc == 3 && !strcmp(argv[1], "--no-return");
	if (argc != 2 && !noret) { fprintf(stderr, "usage: s3chain [--no-return] ROMFILE < script\n"); return 2; }
	const char *romfile = argv[argc - 1];
	static Mb87126Step rv;
	static Mb87137Rom ch;
	if (!ch.load(romfile)) { fprintf(stderr, "s3chain: cannot load 128 words from %s\n", romfile); return 2; }
	for (int a = 0; a < 128; a++) {                 // the coupling's premise (the docstring)
		const int n7 = ch.ctrl[a] >> 28;
		if (n7 == 0xE && a <= 0x39) { fprintf(stderr, "s3chain: word %02X reads x_lo before the store 39\n", a); return 2; }
		if (n7 == 0xC && a >= 0x79) { fprintf(stderr, "s3chain: word %02X reads x_up after the store 79\n", a); return 2; }
	}
	int chl = 0, chr = 0, y3b_prev = 0;
	char line[256];
	long frames = 0;
	while (fgets(line, sizeof line, stdin)) {
		unsigned a, b, c;
		int l[4];
		if (sscanf(line, "rv %x %x %x", &a, &b, &c) == 3) {
			rv.write((int)a, (uint16_t)b, (uint16_t)c);
		} else if (sscanf(line, "ch %x %x", &a, &b) == 2) {
			ch.write((int)a, (uint8_t)b);
		} else if (sscanf(line, "cell %x %x", &a, &b) == 2) {
			ch.set_cell((int)a, (int16_t)(uint16_t)b);
		} else if (sscanf(line, "f %d %d %d %d", &l[0], &l[1], &l[2], &l[3]) == 4) {
			const int16_t w[4] = {(int16_t)l[0], (int16_t)l[1], (int16_t)l[2], (int16_t)l[3]};
			rv.chorus_l = noret ? 0 : chl; rv.chorus_r = noret ? 0 : chr;
			rv.frame(w);
			ch.step(y3b_prev, rv.y3a, chl, chr);
			y3b_prev = rv.y3b;
			printf("F %d %d %d %d %d %d\n", rv.y3a, rv.y3b, chl, chr, rv.dac_l, rv.dac_u);
			frames++;
		} else if (line[0] != '\n' && line[0] != '#') {
			fprintf(stderr, "s3chain: a line not understood: %s", line);
			return 2;
		}
	}
	fprintf(stderr, "s3chain: %ld frames\n", frames);
	return 0;
}
