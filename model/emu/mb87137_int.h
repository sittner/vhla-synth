/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
// Integer model of the D-550 chorus chip (MB87137), exact against the bench captures of 2026-11-13 / 14 (docs/mb87137.md:
// "Bench through the monitor", "Output stage and LFOs"). Python reference: model/tools/ramprog/mb87137int.py (make check-chorus).
//
// CPU interface: F007 = register address (80-DF), F000 = data bits 11-8, F001 = data bits 7-0 (the write to F001 commits).
// F(c, y) = floor(c y / 2048) with 12-bit two's-complement coefficients, a 16-bit result (-1 x -32768 = -32768); U = 0x7FF,
// sat = 16 bits. Four lines of 1024 samples, delays modulo 1024, all reads of a frame before its writes (delay 0 = 1024). Per tone (upper: blocks
// 90 / B0, lower: 80 / A0) and sample, the taps being read once per sample and used for feeds and outputs:
//   tap   = F(g, F(~w, a) + F(w, b))     a, b = neighbouring line samples, w = interpolation weight, g = tremolo gain
//   S2    = sat(F(C2, tapE2) + F(D2, tapF2))
//   v     = sat(F(in, x) + F(cross, x other tone) + F(fb, S2) + F(fb', S2 other tone))        D6 D7 DA DB / D4 D5 D8 D9
//   line1 = sat(F(w1, v))                                                                     DD / DC
//   line2 = sat(F(w2, v) + F(U, F(C1, tapE1)) + F(D1, tapF1))                                 DF / DE
//   L     = F(gL, sat(sum over tones and blocks of F(+8, tapE) + F(+9, tapF) + F(D1 | D0, x)))
//   R     = F(gR, sat(sum ...                      F(+A, tapE) + F(+B, tapF) + F(D2 | D3, x)))
// LFOs: 16-bit phase accumulators advanced by the rate (+0..+3, 12 bits unsigned) every 5 samples, in different frames of
// the 5-frame cycle (LSTEP, relative to the output tremolos). Delay LFOs (+2 / +3, depth
// +6 / +7): triangle T = -16384..16383, offset = floor(depth T / 512) in 1/256 samples, E tap delay - offset, F tap + offset.
// Tremolo (+0 / +1, depth +4 / +5, E / F tap): V = 0..32767, g = (0x7FF - floor(depth V / 32768)) mod 2048.
// Output tremolo gL / gR: the same law with the rates C0 / C1 and the depths C4 / C5 (0 in the firmware: gain U). C2, C3 and
// C6-CF have no effect.
// The LFO step frames (LSTEP) follow from the program ROM: word +5 of each block steps one LFO of the frame's LFO block,
// four per frame, five LFO blocks in rotation (docs/mb87137.md, "Read port and program ROM"); the ROM interpreter
// model/tools/ramprog/chprog.py equals this model. Not from measurements: the LFO start phases (free on the hardware;
// chosen as in the earlier behavioural model).
#pragma once
#include <algorithm>
#include <cstdint>

class Mb87137Int {
public:
	uint16_t reg[256] = {};

	Mb87137Int() {
		for (auto &t : blk) for (auto &b : t) { b.lfo[0] = 0x8000; b.lfo[1] = 6881; b.lfo[2] = 0x4000; b.lfo[3] = 0x8000; }
	}

	void write(int a, uint8_t v) {             // a = 0..7 (F000-F007)
		if (a == 7) sel = v;
		else if (a == 0) hi = v & 0x0f;
		else if (a == 1) reg[sel] = (uint16_t)(hi << 8 | v);
	}

	// the chip's own sample: xu / xl = input words (the Y3b word and the Y3a word that follows it); L / R without output latency
	void step(int xu, int xl, int &L, int &R) {
		const int ph = (int)(n % 5);
		for (int t = 0; t < 2; t++) for (int b = 0; b < 2; b++) for (int i = 0; i < 4; i++)
			if (ph == LSTEP[t][b][i]) blk[t][b].lfo[i] = (uint16_t)(blk[t][b].lfo[i] + (reg[BASE[t][b] + i] & 0xfff));
		if (ph == 0) for (int i = 0; i < 2; i++) olfo[i] = (uint16_t)(olfo[i] + (reg[0xC0 + i] & 0xfff));
		const int x[2] = {xu, xl};
		int t2[2][2], s2[2];
		for (int t = 0; t < 2; t++) {
			taps(blk[t][1], BASE[t][1], t2[t]);
			s2[t] = sat(F(g(BASE[t][1] + 12), t2[t][0]) + F(g(BASE[t][1] + 13), t2[t][1]));
		}
		int l = 0, r = 0;
		for (int t = 0; t < 2; t++) {
			const int *c = COEF[t];
			int v = sat(F(g(c[0]), x[t]) + F(g(c[1]), x[1 - t]) + F(g(c[2]), s2[t]) + F(g(c[3]), s2[1 - t]));
			int t1[2];
			taps(blk[t][0], BASE[t][0], t1);
			blk[t][0].line[n & MASK] = (int16_t)sat(F(g(c[4]), v));
			blk[t][1].line[n & MASK] = (int16_t)sat(F(g(c[5]), v) + F(U, F(g(BASE[t][0] + 12), t1[0])) + F(g(BASE[t][0] + 13), t1[1]));
			for (int b = 0; b < 2; b++) {
				const int *tp = b ? t2[t] : t1;
				l += F(g(BASE[t][b] + 8), tp[0]) + F(g(BASE[t][b] + 9), tp[1]);
				r += F(g(BASE[t][b] + 10), tp[0]) + F(g(BASE[t][b] + 11), tp[1]);
			}
			l += F(g(c[6]), x[t]); r += F(g(c[7]), x[t]);
		}
		L = F((U - fdiv(g(0xC4) * uni(olfo[0]), 32768)) & 2047, sat(l));
		R = F((U - fdiv(g(0xC5) * uni(olfo[1]), 32768)) & 2047, sat(r));
		n++;
	}

private:
	static constexpr int U = 2047, SIZE = 1024, MASK = SIZE - 1;
	static constexpr int BASE[2][2] = {{0x90, 0xB0}, {0x80, 0xA0}};
	static constexpr int LSTEP[2][2][4] = {{{3, 3, 2, 3}, {4, 4, 4, 4}}, {{2, 2, 2, 2}, {4, 4, 3, 3}}};   // frame of the LFO step
	//                                  in    cross fb    fb'   w1    w2    ->L   ->R
	static constexpr int COEF[2][8] = {{0xD6, 0xD7, 0xDA, 0xDB, 0xDD, 0xDF, 0xD1, 0xD2}, {0xD4, 0xD5, 0xD8, 0xD9, 0xDC, 0xDE, 0xD0, 0xD3}};
	struct Block { int16_t line[SIZE] = {}; uint16_t lfo[4] = {}; };   // lfo: tremolo E (+0), tremolo F (+1), delay 1 (+2), delay 2 (+3)
	Block blk[2][2];                            // [tone: 0 = upper, 1 = lower][block]
	uint16_t olfo[2] = {};                      // output tremolo L, R (start phases: a choice)
	uint8_t sel = 0, hi = 0;
	uint32_t n = 0;

	static int F(int c, int y) { return (int16_t)(((int64_t)c * y) >> 11); }
	static int sat(int v) { return std::clamp(v, -32768, 32767); }
	int g(int a) const { int v = reg[a] & 0xfff; return v & 0x800 ? v - 4096 : v; }
	static int tri(uint16_t p) { int s = (int16_t)p; return s >= 16384 ? 32767 - s : s < -16384 ? -32769 - s : s; }
	static int uni(uint16_t p) { return p < 32768 ? p : 65535 - p; }
	static int fdiv(int a, int b) { return a >= 0 ? a / b : -((-a + b - 1) / b); }

	void taps(const Block &b, int base, int out[2]) const {
		int off = fdiv(g(base + 6) * tri(b.lfo[2]), 512) + fdiv(g(base + 7) * tri(b.lfo[3]), 512);
		for (int k = 0; k < 2; k++) {
			int sign = k ? 1 : -1;
			int tot = ((4096 - reg[base + 14 + k]) & 0xfff) * 256 + sign * off;
			int ip = k ? fdiv(tot, 256) : -fdiv(-tot, 256);      // E: delay = ip - w/256, F: delay = ip + w/256
			int w = (k ? tot - ip * 256 : ip * 256 - tot) * 8;
			int a = b.line[(n - ip) & MASK], c = b.line[(n - ip - sign) & MASK];
			int gain = (U - fdiv(g(base + 4 + k) * uni(b.lfo[k]), 32768)) & 2047;
			out[k] = F(gain, F(U - w, a) + F(w, c));
		}
	}
};
