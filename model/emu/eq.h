/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
// Behavioural model of the D-50/D-550 per-tone EQ, which the reverb chip (MB87126) applies.
//
// Settings: the firmware takes the EQ coefficients from ROM tables (EPROM 0x8000-0x966B, see
// docs/la32_registers.md) and writes them to reverb chip registers. The settings are recovered by
// matching the current register words against those table records, so the model follows the chip
// interface. The table words are 14 bits; the firmware adds bit 14 and an even-parity bit 15.
//
// Filters (fitted to captures of the D-550's outputs, docs/la32_registers.md):
//   low EQ:  y = x + k * LP1(x), first-order low pass at 1.1 x the nominal frequency (boost) or the
//            nominal frequency (cut)
//   high EQ: y = x + k * BP(x), band pass at the nominal frequency with Q = 0.6 x the nominal Q
//   k = 10^(dB/20) - 1; a boost of g dB also attenuates the whole tone by g/2 dB (low EQ: g/2 + 1 dB)
//   (measured).
// Accuracy against hardware: typically 0.3-1.4 dB below 4-6 kHz; low-EQ boosts at 350-500 Hz are off by
// up to about 1.7 dB.
#pragma once
#include <cmath>
#include <cstdint>
#include <vector>

class ToneEq {
public:
	// registers of one tone: low frequency (8 words), low gain (2), high frequency x Q (10), high gain (2)
	std::vector<int> r_lf, r_lg, r_hf, r_hg;
	int lf = 0, lg = 12, hf = 0, hq = 0, hg = 12;   // parameter indices as in the patch (gain 12 = 0 dB)

	ToneEq(std::vector<int> lf_, std::vector<int> lg_, std::vector<int> hf_, std::vector<int> hg_)
		: r_lf(lf_), r_lg(lg_), r_hf(hf_), r_hg(hg_) { design(); }

	bool uses(int reg) const {
		for (auto *v : {&r_lf, &r_lg, &r_hf, &r_hg}) for (int r : *v) if (r == reg) return true;
		return false;
	}

	// Re-identify the settings from the current register words (14 bits) and the ROM tables. The
	// register lists are in table column order, and the match is by position: some records hold the
	// same words in different columns (e.g. low gain 0 dB and -8 dB).
	void update(const uint16_t *w, const std::vector<uint8_t> &rom) {
		auto rd = [&](int a) { return (uint16_t)(rom[a] | rom[a + 1] << 8); };
		auto score = [&](const std::vector<int> &regs, int a) {
			int s = 0;
			for (size_t k = 0; k < regs.size(); k++) s += w[regs[k]] == rd(a + 2 * (int)k);
			return s;
		};
		auto best = [&](const std::vector<int> &regs, int base, int n, int stride) {
			int bi = 0, bs = -1;
			for (int i = 0; i < n; i++) { int s = score(regs, base + i * stride); if (s > bs) { bs = s; bi = i; } }
			return bi;
		};
		lf = best(r_lf, 0x94a0, 16, 16);   // 16 frequencies x 8 words
		lg = best(r_lg, 0x9604, 25, 4);    // 25 gains x 2 words
		hg = best(r_hg, 0x95a0, 25, 4);
		int bs = -1;                       // 22 frequencies x 12 Q slots (9 used) x 10 words
		for (int f = 0; f < 22; f++)
			for (int q = 0; q < 9; q++) {
				int s = score(r_hf, 0x8000 + (f * 12 + q) * 20);
				if (s > bs) { bs = s; hf = f; hq = q; }
			}
		design();
	}

	double process(double x) {
		// low: one-pole low pass (bilinear), y = x + k * lp
		double lp = lb * (x + lx) - la * ly; lx = x; ly = lp;
		double y = x + lk * lp;
		// high: band-pass biquad (direct form I), z = y + k * bp
		double bp = b0 * (y - y2) - a1 * p1 - a2 * p2;
		y2 = y1; y1 = y; p2 = p1; p1 = bp;
		return att * (y + hk * bp);
	}

private:
	double lb = 0, la = 0, lk = 0, lx = 0, ly = 0;
	double b0 = 0, a1 = 0, a2 = 0, hk = 0, y1 = 0, y2 = 0, p1 = 0, p2 = 0, att = 1;

	void design() {
		static const double LF[16] = {63, 75, 88, 105, 125, 150, 175, 210, 250, 300, 350, 420, 500, 600, 700, 840};
		static const double HF[22] = {250, 300, 350, 420, 500, 600, 700, 840, 1000, 1200, 1400, 1700, 2000, 2400,
		                              2800, 3400, 4000, 4800, 5600, 6700, 8000, 9500};
		static const double HQ[9] = {0.3, 0.5, 0.7, 1.0, 1.4, 2.0, 3.0, 4.2, 6.0};
		const double fs = 32000;
		double gl = lg - 12, gh = hg - 12;
		double fl = LF[lf] * (gl > 0 ? 1.1 : 1.0);
		double K = std::tan(M_PI * fl / fs);
		lb = K / (1 + K); la = (K - 1) / (1 + K); lk = std::pow(10, gl / 20) - 1;
		double w = 2 * M_PI * HF[hf] / fs, al = std::sin(w) / (2 * 0.6 * HQ[hq]), a0 = 1 + al;
		b0 = al / a0; a1 = -2 * std::cos(w) / a0; a2 = (1 - al) / a0; hk = std::pow(10, gh / 20) - 1;
		// boost headroom: g/2 dB per section; a low boost measures about 1 dB more
		att = std::pow(10, -((gl > 0 ? gl / 2 + 1 : 0) + std::max(gh, 0.0) / 2) / 20);
	}
};
