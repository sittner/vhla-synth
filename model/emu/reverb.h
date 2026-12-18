/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
// Behavioural model of the D-550 reverb (MB87126), from hardware impulse responses (docs/mb87126.md, "Reverb signal flow").
// Reference implementation of the same equations: model/tools/mb87126.py (compared with the measured responses there).
//
// The firmware writes each program step as word1 (14-bit address) and word2 (coefficient). The delay memory is one
// 16 K-word ring like the chip's DRAM: address a at sample n is cell (a + n) mod 16384, so data written at address w is
// read at address r after w - r samples. All delays follow from the addresses exactly (step 78: one sample more).
//   hall and gate (types 1-10, 15, 16 ...): a first section w = c02 x + fb w[-M], y = d w + w[-M] (read 01, write 05,
//         fb = step 03, d = step 06; halls: M = 1, d = 0) feeds both paths. Its state c09 w is the input line at address 2:
//         early taps = 9 reads (one side each, coefficient steps in ER). Its output y, at the delay of the step 02 read,
//         x c05 -> 4 allpasses (feedback / direct coefficient steps 07/0A, 08/0D, 0E/12, 13/16) -> 6 parallel combs
//         v = u - g LP(v[-N]), LP s = (1 - a) r + a s; L = combs 1/3/5, R = combs 2/4/6, each end tap x step 40 47 4B 4C 55 56
//         plus mid tap x step 58 3D 3C 3E 3B 7A, all x step 3F.
//         Gate types: the combs have g = 0 and comb 1 writes the diffused signal at -3, over the input line; the early and
//         comb taps then read it there (a dense, flat response that ends with the last tap). Hall types: the first section
//         has d = 0 (a 1-sample recursion, gain 0.67 at DC and 2 at Nyquist).
//   delay (types 11-14 ...): R = u delayed by (step 15 - step 03) + 1; L = step 19 x R delayed by (-3 - step 37);
//         u = x + step 05 x L (taken 3 samples early).
// Output: K x the two program outputs (0: combs 1/3/5 and the side-0 taps; 1: combs 2/4/6, side 1) through four gains (output
// stage, measured 2026-11-12): L = 75 out0 + 74 out1, R = 34 out1 + 35 out0 (output mode 0: 34 = 75, 35 = 74 = 0). Levels
// calibrated through the same analysis as the hardware responses.
// Not modelled / open: the exact arithmetic (word width, rounding); the exact reverb input
// (here: the mono sum after the chorus, before the reverb balance dry factor).
#pragma once
#include <cmath>
#include <cstdint>
#include <vector>

class Mb87126Reverb {
public:
	uint16_t addr[128] = {}, word[128] = {};

	void write(int step, uint16_t w1, uint16_t w2) {
		step &= 0x7f;
		if (addr[step] != (w1 & 0x3fff) || word[step] != (w2 & 0x3fff)) dirty = true;
		addr[step] = w1 & 0x3fff;
		word[step] = w2 & 0x3fff;
	}

	// one sample: x = mono input (dry level 1.0 = the dry tap), adds the wet output to L/R
	void process(double x, double &L, double &R) {
		if (dirty) { setup(); dirty = false; }
		double wl = 0, wr = 0;
		if (kind == SPACE) space(x, wl, wr);
		else delay(x, wl, wr);
		L += kk * (g75 * wl + g74 * wr); R += kk * (g34 * wr + g35 * wl);
		p = (p + 1) & MASK;
	}

private:
	static constexpr int SIZE = 16384, MASK = SIZE - 1, W_IN = 2;
	static constexpr double K_HALL = 0.955 / 2.6504, K_DELAY = 0.335;
	enum Kind { SPACE, DELAY };   // SPACE = hall and gate types (one program, gate = combs off)
	struct Er { int a, side; double k; };
	struct Comb { int r, w, m; double g, a, ge, gm, s; };
	struct Ap { int r, w; double fb, d; };
	std::vector<double> mem = std::vector<double>(SIZE), sec = std::vector<double>(SIZE);
	unsigned p = 0;
	bool dirty = true;
	Kind kind = SPACE;
	Er er[9] = {};
	Comb comb[6] = {};
	Ap ap[5] = {};
	double out = 0, kk = 0, g34 = 0, g35 = 0, g74 = 0, g75 = 0;
	int dp = 0, M = 1, d_r = 0, d_w = 0, d_l = 0;   // SPACE: comb path delay, first section delay; DELAY: R write/read, L read
	double c02 = 1, c05 = 1, c09 = 1;
	double fb = 0, gl = 0;

	double c(int s) const {
		int w = word[s], e = w >> 12 & 3, m = w & 0xfff;
		if (m & 0x800) m -= 4096;
		return m * std::pow(4.0, e - 1) / 2048;
	}
	double &at(int a) { return mem[(a + p) & MASK]; }

	void setup() {
		g34 = c(0x34); g35 = c(0x35); g74 = c(0x74); g75 = c(0x75);
		if (c(0x02) == 0 && c(0x7A) == 1.0 && c(0x3F) == 1.0) {
			kind = DELAY;
			d_w = addr[0x15]; d_r = addr[0x03] - 1;               // R: (15 - 03) + 1
			d_l = addr[0x37];                                       // L line written at -3, read here
			fb = c(0x05); gl = c(0x19);
			kk = K_DELAY;
			return;
		}
		kind = SPACE;
		static const int ER[9][3] = {{0x36, 0x3A, 0}, {0x37, 0x38, 1}, {0x28, 0x2F, 0}, {0x26, 0x2D, 1}, {0x17, 0x1D, 0},
		                             {0x0B, 0x0F, 1}, {0x07, 0x0C, 0}, {0x04, 0x0B, 1}, {0x78, 0x7D, 0}};
		for (int i = 0; i < 9; i++) er[i] = {addr[ER[i][0]] - (ER[i][0] == 0x78 ? 1 : 0), ER[i][2], c(ER[i][1])};
		dp = (W_IN - addr[0x02]) & MASK;
		ap[0] = {addr[0x01], addr[0x05], c(0x03), c(0x06)};
		M = (addr[0x05] - addr[0x01]) & MASK;
		c02 = c(0x02); c05 = c(0x05); c09 = c(0x09);
		static const int AR[4] = {0x03, 0x06, 0x0A, 0x0E}, AW[4] = {0x09, 0x0C, 0x10, 0x15},
		                 AF[4] = {0x07, 0x08, 0x0E, 0x13}, AD[4] = {0x0A, 0x0D, 0x12, 0x16};
		for (int i = 0; i < 4; i++) ap[i + 1] = {addr[AR[i]], addr[AW[i]], c(AF[i]), c(AD[i])};
		static const int CR[6] = {0x3D, 0x41, 0x42, 0x44, 0x4B, 0x4E}, CW[6] = {0x48, 0x4A, 0x51, 0x54, 0x59, 0x60},
		                 CM[6] = {0x52, 0x3A, 0x39, 0x3B, 0x38, 0x77}, CG[6] = {0x46, 0x48, 0x4F, 0x52, 0x57, 0x5E},
		                 CA[6] = {0x43, 0x44, 0x4A, 0x4E, 0x53, 0x5B}, GE[6] = {0x40, 0x47, 0x4B, 0x4C, 0x55, 0x56},
		                 GM[6] = {0x58, 0x3D, 0x3C, 0x3E, 0x3B, 0x7A};
		for (int i = 0; i < 6; i++)
			comb[i] = {addr[CR[i]], addr[CW[i]], addr[CM[i]], -c(CG[i]), c(CA[i]), c(GE[i]), c(GM[i]), comb[i].s};
		out = c(0x3F);
		kk = K_HALL;
	}

	void space(double x, double &L, double &R) {
		double ws = c02 * x + ap[0].fb * sec[(p - M) & MASK];
		sec[p] = ws;
		at(W_IN) = c09 * ws;
		for (const Er &e : er) (e.side ? R : L) += e.k * at(e.a);
		double u = c05 * (ap[0].d * sec[(p - dp) & MASK] + sec[(p - dp - M) & MASK]);
		for (int i = 1; i < 5; i++) {
			const Ap &a = ap[i];
			double wd = at(a.r), w = u + a.fb * wd;
			at(a.w) = w;
			u = a.d * w + wd;
		}
		double sl = 0, sr = 0;
		for (int i = 0; i < 6; i++) {
			Comb &k = comb[i];
			double r = at(k.r), m = at(k.m);
			k.s = (1 - k.a) * r + k.a * k.s;
			at(k.w) = u - k.g * k.s;
			(i & 1 ? sr : sl) += k.ge * r + k.gm * m;
		}
		L += out * sl; R += out * sr;
	}

	void delay(double x, double &L, double &R) {
		double r = at(d_r);
		L += gl * at(d_l); R += r;
		double lf = gl * at(d_l + 3);
		at(-3) = r;
		at(d_w) = x + fb * lf;
	}
};
