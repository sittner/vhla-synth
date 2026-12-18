/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
// Behavioural model of the D-550 chorus chip (MB87137), from hardware measurements (docs/mb87137.md).
// Reference implementation of the same equations: model/tools/mb87137.py.
//
// CPU interface: F007 = register address (80-DF), F000 = data bits 11-8, F001 = data bits 7-0 (the write to F001
// commits). Registers: blocks 80/A0 (lower tone) and 90/B0 (upper), D8/DE (lower) and DA/DF (upper).
// Coefficients are value/2048, 12-bit two's complement (0x800 = -1). Per tone and sample, with the dry input x:
//   w1 = x + DA*e2                     e1, f1 = w1 delayed by E1 - m1, F1 + m1   (block 1 = 90 / 80)
//   w2 = C*e1 + D*f1 - DF*w1           e2, f2 = w2 delayed by E2 - m2, F2 + m2   (block 2 = B0 / A0)
//   L = a1*GL1*f1 + a2*GL2*f2          R = a1*GR1*e1 + a2*GR2*e2   (upper tone)
//   L = a1*GL1*e1 + a2*GL2*e2          R = a1*GR1*f1 + a2*GR2*f2   (lower tone: E taps to L, F taps to R; measured)
// E/F (+E/+F) = negative sample counts; m = two triangle LFOs (rate +2/+3, 0.097656 Hz per unit; depth +6/+7 in
// 1/8 samples); a = amplitude LFOs, L: rate +0, depth +4, R: rate +1, depth +5: 1 - depth/2048 * (1 + tri)/2 (triangle,
// measured; R lags L by 0.395 period on the unit: same rate, no reset at patch load, so the offset persists).
// Gains: upper +9 (L) / +A (R), lower +8 (L) / +B (R). Output latency 2 samples (upper), 1 (lower).
// Not modelled / unknown: the interpolation of fractional delays (linear here), the LFO start phases, the 8 %
// lower R level (analog). (The "LFO jumps" of earlier hardware captures were lost audio blocks of the capture.)
#pragma once
#include <cmath>
#include <cstdint>
#include <vector>

class Mb87137 {
public:
	uint16_t reg[256] = {};

	void write(int a, uint8_t v) {             // a = 0..7 (F000-F007)
		if (a == 7) sel = v;
		else if (a == 0) hi = v & 0x0f;
		else if (a == 1) { reg[sel] = (uint16_t)(hi << 8 | v); dirty = true; }
	}

	// one sample: xu/xl = dry tone signals (full level), adds the wet outputs to L/R
	void process(double xu, double xl, double &L, double &R) {
		if (dirty) { setup(); dirty = false; }
		double t = (n - n % 5) / FS;              // the LFOs (and so the delays) update every 5 samples (logic analyser)
		run(tone[0], xu, t, L, R);
		run(tone[1], xl, t, L, R);
		n++;
	}

private:
	static constexpr double FS = 32000.0, HZ_PER_RATE = FS / (5 * 65536.0);
	static constexpr int LINE = 8192;           // > 4095 + depth
	struct Block { double E = 0, F = 0, C = 0, D = 0, GL = 0, GR = 0, r1 = 0, r2 = 0, d1 = 0, d2 = 0, ar = 0, ad = 0, ar2 = 0, ad2 = 0; };
	struct Tone {
		Block b1, b2;
		double DA = 0, DF = 0;
		int lat = 2;
		bool swap = false;                      // lower tone: E taps -> L, F taps -> R
		std::vector<double> w1 = std::vector<double>(LINE), w2 = std::vector<double>(LINE);
		double outL[4] = {}, outR[4] = {};
	};
	Tone tone[2];                               // 0 = upper, 1 = lower
	uint8_t sel = 0, hi = 0;
	bool dirty = true;
	uint64_t n = 0;

	// every multiply acts as register x 1023/1024 (measured 2026-11-12 on the chorus SRAM + DAC bus: feedback 128, 768, 1024 and the
	// block feeds; docs/mb87137.md); the exact rounding of the products is not reproduced (+-1 LSB)
	static double coef(int v) { v &= 0xfff; return (v & 0x800 ? v - 4096 : v) / 2048.0 * (1023.0 / 1024.0); }
	static double dly(int v) { v &= 0xfff; return v ? 4096 - v : 0; }
	static double tri(double ph) { ph -= std::floor(ph); return 4 * std::fabs(ph - 0.5) - 1; }
	static double am(double d, double r, double t, double ph) { return d ? 1 - d * 0.5 * (1 + tri(r * t + ph)) : 1; }

	void block(Block &b, int base, int gl, int gr) {
		auto g = [&](int o) { return (int)reg[base + o]; };
		b.E = dly(g(14)); b.F = dly(g(15)); b.C = coef(g(12)); b.D = coef(g(13));
		b.GL = coef(g(gl)); b.GR = coef(g(gr));
		b.r1 = g(2) * HZ_PER_RATE; b.r2 = g(3) * HZ_PER_RATE; b.d1 = g(6) / 8.0; b.d2 = g(7) / 8.0;
		b.ar = g(0) * HZ_PER_RATE; b.ad = g(4) / 2048.0; b.ar2 = g(1) * HZ_PER_RATE; b.ad2 = g(5) / 2048.0;
	}
	void setup() {
		block(tone[0].b1, 0x90, 9, 10); block(tone[0].b2, 0xB0, 9, 10);
		tone[0].DA = coef(reg[0xDA]); tone[0].DF = coef(reg[0xDF]); tone[0].lat = 2; tone[0].swap = false;
		block(tone[1].b1, 0x80, 8, 11); block(tone[1].b2, 0xA0, 8, 11);
		tone[1].DA = coef(reg[0xD8]); tone[1].DF = coef(reg[0xDE]); tone[1].lat = 1; tone[1].swap = true;
	}
	static double rd(const std::vector<double> &w, uint64_t i, double d) {
		double p = (double)i - std::max(d, 0.0);
		double k = std::floor(p), fr = p - k;
		const double a = w[(uint64_t)k & (LINE - 1)], b = w[((uint64_t)k + 1) & (LINE - 1)];
		return a + (b - a) * fr;
	}
	void run(Tone &T, double x, double t, double &L, double &R) {
		const Block &b1 = T.b1, &b2 = T.b2;
		double m1 = b1.d1 * tri(b1.r1 * t) + b1.d2 * tri(b1.r2 * t + 0.25);
		double m2 = b2.d1 * tri(b2.r1 * t) + b2.d2 * tri(b2.r2 * t + 0.25);
		double a1 = am(b1.ad, b1.ar, t, 0), a2 = am(b2.ad, b2.ar, t, 0);           // L
		double a1r = am(b1.ad2, b1.ar2, t, 0.605), a2r = am(b2.ad2, b2.ar2, t, 0.605);  // R lags L by 0.395 period
		uint64_t i = n + LINE;                  // keep indices positive
		double e2 = rd(T.w2, i, std::max(1.0, b2.E - m2));
		double w1 = x + T.DA * e2;
		T.w1[i & (LINE - 1)] = w1;
		double e1 = rd(T.w1, i, b1.E - m1), f1 = rd(T.w1, i, b1.F + m1);
		double w2 = b1.C * e1 + b1.D * f1 - T.DF * w1;
		T.w2[i & (LINE - 1)] = w2;
		double f2 = rd(T.w2, i, b2.F + m2);
		double tl1 = T.swap ? e1 : f1, tl2 = T.swap ? e2 : f2, tr1 = T.swap ? f1 : e1, tr2 = T.swap ? f2 : e2;
		double l = a1 * b1.GL * tl1 + a2 * b2.GL * tl2, r = a1r * b1.GR * tr1 + a2r * b2.GR * tr2;
		// output latency
		int k = (int)(n & 3);
		L += T.outL[(n - T.lat) & 3]; R += T.outR[(n - T.lat) & 3];
		T.outL[k] = l; T.outR[k] = r;
	}
};
