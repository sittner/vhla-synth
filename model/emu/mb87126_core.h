/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
// Bit-exact integer core of the D-550 reverb chip (MB87126), from the DRAM data (docs/mb87126.md, "Arithmetic").
//
// The chip runs a fixed 128-step program per 32 kHz sample frame on a 16 K-word memory (address a at frame n = cell (a + n) mod
// 16384). The memory-op pattern (which step reads, which writes) is the same for every program; the firmware sets each step's
// address (word1) and coefficient (word2). Values are 24-bit two's-complement words. Every write computed here was matched
// against the hardware memory contents in every captured value (model/tools/ramprog/verify.py: 31 write formulas,
// 109200/109200 over hall (flat / EQ boost / EQ cut), gate and delay programs; high EQ with the fine coefficients 7560/7560):
//   - a product coefficient x value is formed at full precision (coefficient = 12-bit mantissa x 4^(e-1) / 2048), shifted
//     arithmetically to the word's LSB, and +1 if it is negative; plain reads enter the sum unchanged.
//   - per-tone EQ (low: two first-order sections, high: one second-order section), reverb input, first section, input line,
//     4 allpasses, 6 combs with their damping state in memory, two wet sums; one fixed dataflow for hall, gate and delay types
//     (delay types: input via c04 into the diffusion, echo line via c19).
// Not from the memory (supplied by the caller): the tone samples (written at steps 73 upper / 33 lower; the hardware writes the
// LA32 sample x the partial coefficients, the 16-bit sample at bit 8 of the word) and steps 13 / 53 (written as 0 here. On the
// hardware they hold partial 2 of each tone, W13 = P(c10, .), W53 = P(c50, .), read back one frame later by 2E / 6E and added
// to partial 1 in 33 / 73: docs/mb87126.md, "Steps 13 / 53"; in frame() the caller adds both partials of one LA32 frame; frame_words() forms them as the chip does, see there). The dry sums (23 / 63) are exact; they include the chorus return (256 x output + 255) at c21 / c61.
// Word: 24-bit two's complement, saturating at +-2^23 (clamp() below). Coefficient e = 0 = fine part (prod()).
#pragma once
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <cstdlib>

// what the emulator takes from either reverb model (this frame core or the step machine, mb87126_step.h)
struct Mb87126Outputs {
	int32_t eq_u = 0, eq_l = 0, wet0 = 0, wet1 = 0, dry_l = 0, dry_r = 0;
	// DAC values (20 bits, signed) as on the DAC bus in this frame: LOWER = L, UPPER = R
	int32_t dac_l = 0, dac_u = 0;
	int32_t y3a = 0, y3b = 0;             // the chorus input words on the DAC bus in this frame (lower / upper, 16 bits)
	int32_t chorus_l = 0, chorus_r = 0;   // chorus chip output (16-bit) fed back into the dry sums; its input is eq >> 7
};

class Mb87126Core : public Mb87126Outputs {
public:
	uint16_t addr[128] = {}, coefw[128] = {};
	void write(int step, uint16_t w1, uint16_t w2) { step &= 0x7f; addr[step] = w1 & 0x3fff; coefw[step] = w2 & 0x3fff; }

	// one frame. xu / xl = tone samples (word units). Results: eq_u / eq_l (EQ outputs, steps 35 / 7E), dry_l / dry_r (dry
	// sums, 23 / 63), wet0 / wet1 (wet sums: side 0 = combs 1/3/5, step 5A; side 1 = combs 2/4/6, step 7C).
	void frame(int32_t xu, int32_t xl) {
		chip = false;
		ext_xu = xu; ext_xl = xl;
		run();
	}
	// Chip timing (test option, the emulator's --reverb-check): the frame core made equal to the step machine
	// (mb87126_step.h) word for word; the emulator itself runs the step machine. Three changes against frame():
	//   1. the tone inputs as the chip forms them from the four LA32 words of the frame (lower 2, lower 1, upper 2, upper 1):
	//      W13 = P(c10, X) + P(c11, undriven), W33 = R2E + P(c30, X) + P(c31, undriven), likewise 53 / 73: partial 2 enters
	//      the tone input one frame after partial 1 (docs/mb87126.md, "Steps 13 / 53"), where frame() adds both of one frame;
	//   2. the products that cross the frame boundary use the coefficient of the frame in which their step runs: c7E, c7F
	//      (the reverb input S) and c7D (W5A's R78 term) at the end of the frame, c79 (LOWER nibble) in the frame of the sum,
	//      c01 (LOWER word) in the next frame; frame() takes them all in the frame that uses the result;
	//   3. a held sum read as an operand or a plain term (S, T, U) passes the 24-bit saturator, as the output sums do in both.
	bool chip = false;      // all three (frame_words)
	void frame_words(const int16_t la32[4]) {
		chip = true;
		std::copy(la32, la32 + 4, la32w);
		run();
	}
	void run() {
		for (int s = 0; s < 128; s++) {
			char op = OPS[s];
			if (op == 'R') v[s] = mem[(addr[s] + n) & MASK];
			else if (op == 'W') {
				uint64_t o = ovf_count;
				v[s] = clamp(compute(s, v, pv));
				if (ovf_count != o) ovf_step[s]++;
				mem[(addr[s] + n) & MASK] = v[s];
			}
		}
		eq_u = v[0x35]; eq_l = v[0x7E]; wet0 = v[0x5A]; wet1 = v[0x7C]; dry_l = v[0x23]; dry_r = v[0x63];
		// the chorus sends (stores 39 / 79; measured 2026-11-15): the EQ outputs of the frame before, x c37 / c77, saturated, >> 8
		y3a = (int32_t)(sat24(prod(0x37, v[0x32])) >> 8); y3b = (int32_t)(sat24(prod(0x77, v[0x75])) >> 8);
		// output stage (captured on the DAC bus 2026-11-15, docs/mb87126.md "DAC output"): each output sum takes the previous frame's wet and dry
		// sums, UPPER through the reads R2A (W7C) / R2C (W5A) and R31 (W63 of the frame before at the firmware's addresses; the
		// unchanged frame() takes the held W63 itself), LOWER through R71 (W7C) / R72 (W5A) / R74 (W23);
		// LOWER's word goes out on the bus one frame later (store 7B, sent at the start of the next frame)
		int32_t su = prod(0x34, v[0x2A]) + prod(0x35, v[0x2C]) + prod(0x36, chip ? v[0x31] : pv[0x63]);
		int32_t sl = prod(0x74, v[0x71]) + prod(0x75, v[0x72]) + prod(0x76, v[0x74]);
		dac_u = dac20(0x41, 0x39, su);
		if (chip) {
			dac_l = (int32_t)(sat24(prod(0x01, (int32_t)sl_hold)) >> 8) * 16 | nib_l_hold;
			sl_hold = sat24(sl);
			nib_l_hold = (prod(0x79, (int32_t)sl_hold) >> 8) & 15;
			s_hold = (int64_t)prod(0x7E, v[0x79]) + prod(0x7F, v[0x7B]);
			p7d_hold = prod(0x7D, v[0x78]);
		} else {
			dac_l = dac_l_next;
			dac_l_next = dac20(0x01, 0x79, sl);
		}
		std::memcpy(pv, v, sizeof v);
		n++;
	}
	uint64_t ovf_step[128] = {};
	int32_t peek(int s) const { return v[s & 0x7f]; }
	int32_t dac_l_next = 0;
	// 20-bit DAC value of an output sum s: the 16-bit DAC word = the volume product (cv: 01 LOWER, 41 UPPER), stored, so saturated
	// to 24 bits, >> 8; the low nibble (IC11) = bits 3-0 of a second product (cn: 79 / 39 = 16 x the volume) >> 8, a path without
	// saturation (bench: the nibble-slot word wraps). The sum itself is saturated to 24 bits before the products (assumed, as at
	// a store; not reached on the bench).
	int32_t dac20(int cv, int cn, int32_t s) const {
		auto sat = [](int64_t x) { return (int32_t)std::clamp<int64_t>(x, -(1 << 23), (1 << 23) - 1); };
		s = sat(s);
		return (sat(prod(cv, s)) >> 8) * 16 | ((prod(cn, s) >> 8) & 15);
	}

	// the value of write step s from this frame's accesses cur[] and the previous frame's prev[] (for validation with captures)
	int32_t compute(int s, const int32_t *cur, const int32_t *prev) const {
		auto P = [&](int cs, int32_t x) { return prod(cs, x); };
		auto H = [&](int64_t x) { return chip ? (int32_t)sat24(x) : (int32_t)x; };   // a held sum read out (chip timing: saturated)
		auto X = [&](int i) { return la32w[i] * 256 + 255; };                       // a driven bus slot
		const int32_t UND = 0x7FFFFF;                                               // an undriven one
		switch (s) {
		// reverb input (accumulated across the frame boundary) and first section; input line
		case 0x05: return P(0x02, chip ? H(s_hold) : P(0x7E, prev[0x79]) + P(0x7F, prev[0x7B])) + P(0x03, cur[0x01]);
		// input line = c09 x first-section output y = c06 w + w[n-M]; + c19 x R18, the delay types' echo line (R18 = R0E there)
		case 0x1B: return P(0x09, H((int64_t)P(0x06, cur[0x05]) + cur[0x01])) + P(0x19, cur[0x18]);
		// diffusion: 4 allpasses
		// (delay types: the input sum enters here, x c04; c02 = 0 there)
		case 0x09: return P(0x04, chip ? H(s_hold) : P(0x7E, prev[0x79]) + P(0x7F, prev[0x7B])) + P(0x05, cur[0x02]) + P(0x07, cur[0x03]);
		case 0x0C: return cur[0x03] + P(0x0A, cur[0x09]) + P(0x08, cur[0x06]);
		case 0x10: return cur[0x06] + P(0x0D, cur[0x0C]) + P(0x0E, cur[0x0A]);
		case 0x15: return cur[0x0A] + P(0x12, cur[0x10]) + P(0x13, cur[0x0E]);
		case 0x18: return cur[0x0E] + P(0x16, cur[0x15]);
		// combs: damping state, then v = c3F u + (-g) s
		case 0x45: return P(0x42, cur[0x3D]) + P(0x43, cur[0x3E]);
		case 0x47: return P(0x45, cur[0x41]) + P(0x44, cur[0x3F]);
		case 0x48: return H(P(0x3F, cur[0x3C])) + P(0x46, cur[0x45]);
		case 0x4A: return H(P(0x3F, cur[0x3C])) + P(0x48, cur[0x47]);
		case 0x4C: return P(0x49, cur[0x42]) + P(0x4A, cur[0x43]);
		case 0x50: return P(0x4D, cur[0x44]) + P(0x4E, cur[0x46]);
		case 0x51: return H(P(0x3F, cur[0x3C])) + P(0x4F, cur[0x4C]);
		case 0x54: return H(P(0x3F, cur[0x3C])) + P(0x52, cur[0x50]);
		case 0x56: return P(0x54, cur[0x4B]) + P(0x53, cur[0x49]);
		case 0x59: return H(P(0x3F, cur[0x3C])) + P(0x57, cur[0x56]);
		case 0x5D: return P(0x5A, cur[0x4E]) + P(0x5B, cur[0x57]);
		case 0x60: return H(P(0x3F, cur[0x3C])) + P(0x5E, cur[0x5D]);
		// wet sums
		case 0x5A: return P(0x3A, cur[0x37]) + P(0x2F, cur[0x28]) + P(0x1D, cur[0x17]) + P(0x0C, cur[0x07]) + P(0x40, cur[0x3D]) +
		                  P(0x4B, cur[0x42]) + P(0x55, cur[0x4B]) + P(0x58, cur[0x52]) + P(0x3C, cur[0x39]) + P(0x3B, cur[0x38]) +
		                  (chip ? p7d_hold : P(0x7D, prev[0x78]));
		case 0x7C: return P(0x38, cur[0x36]) + P(0x2D, cur[0x26]) + P(0x0F, cur[0x0B]) + P(0x0B, cur[0x04]) + P(0x47, cur[0x41]) +
		                  P(0x4C, cur[0x44]) + P(0x56, cur[0x4E]) + P(0x3D, cur[0x3A]) + P(0x3E, cur[0x3B]) + P(0x7A, cur[0x77]);
		// upper tone EQ (x[n] = R12, x[n-1] = R11). Low EQ: double-precision coefficients too, the fine part in the step after the
		// main one (14/15, 17/18, 1A/1B, 1C/1E; full-precision DRAM captures of 2026-11-13: 1260 / 1260, without the fine parts 1225-1236)
		case 0x1A: return P(0x14, cur[0x11]) + P(0x15, cur[0x11]) + cur[0x12] + P(0x17, cur[0x14]) + P(0x18, cur[0x14]);
		case 0x20: return P(0x1A, cur[0x14]) + P(0x1B, cur[0x14]) + P(0x1C, cur[0x16]) + P(0x1E, cur[0x16]) + cur[0x1A];
		case 0x25: return P(0x23, cur[0x12]) + P(0x22, cur[0x20]);
		// (each coefficient with its fine part from the next word of the ROM record: 26/27, 24/25, 28/29, 2A/2B, 2C/2E; DRAM captured 2026-11-13)
		case 0x30: return P(0x26, cur[0x25]) + P(0x27, cur[0x25]) + P(0x24, cur[0x1E]) + P(0x25, cur[0x1E]) + P(0x28, cur[0x21]) +
		                  P(0x29, cur[0x21]) + P(0x2A, cur[0x22]) + P(0x2B, cur[0x22]) + P(0x2C, cur[0x24]) + P(0x2E, cur[0x24]);
		case 0x35: return P(0x33, cur[0x25]) + P(0x32, cur[0x30]);
		// lower tone EQ (x[n] = R58, x[n-1] = R5B). Low-EQ fine parts as in the upper tone (5C/59, 62/5D, 63/64, 65/66: the
		// firmware's column order; by symmetry, the captured lower levels never make a fine product nonzero)
		case 0x64: return P(0x5C, cur[0x55]) + P(0x59, cur[0x55]) + cur[0x58] + P(0x62, cur[0x5B]) + P(0x5D, cur[0x5B]);
		case 0x68: return P(0x63, cur[0x55]) + P(0x64, cur[0x55]) + P(0x65, cur[0x61]) + P(0x66, cur[0x61]) + cur[0x64];
		case 0x6B: return P(0x68, cur[0x58]) + P(0x69, cur[0x68]);
		case 0x7A: return P(0x6D, cur[0x6B]) + P(0x6C, cur[0x6B]) + P(0x6B, cur[0x65]) + P(0x6A, cur[0x65]) + P(0x67, cur[0x62]) +
		                  P(0x6E, cur[0x62]) + P(0x6F, cur[0x67]) + P(0x72, cur[0x67]) + P(0x73, cur[0x6A]) + P(0x78, cur[0x6A]);
		case 0x7E: return P(0x7C, cur[0x6B]) + P(0x7B, cur[0x7A]);
		// supplied by the caller (frame()); chip timing: from the LA32 words, partial 2 through 13 / 53 and the reads 2E / 6E
		case 0x73: return chip ? cur[0x6E] + P(0x70, X(3)) + P(0x71, UND) : ext_xu;
		case 0x33: return chip ? cur[0x2E] + P(0x30, X(1)) + P(0x31, UND) : ext_xl;
		case 0x13: return chip ? P(0x10, X(0)) + P(0x11, UND) : 0;
		case 0x53: return chip ? P(0x50, X(2)) + P(0x51, UND) : 0;
		// dry sums (L = 23, R = 63): the previous frame's EQ outputs (R1C/R5C = W35, R1D/R5E = W7E) x the dry levels, plus
		// the chorus return c21 / c61 x (256 x chorus output + 255) (captured on the DAC bus 2026-11-12; at idle the constant 255)
		case 0x23: return P(0x1F, cur[0x1C]) + P(0x20, cur[0x1D]) + P(0x21, 256 * chorus_l + 255);
		case 0x63: return P(0x5F, cur[0x5C]) + P(0x60, cur[0x5E]) + P(0x61, 256 * chorus_r + 255);
		default: return 0;
		}
	}

	// product rule: coefficient of step cs times x, floor to the LSB, +1 if negative
	int32_t prod(int cs, int32_t x) const {
		int w = coefw[cs], e = w >> 12 & 3, m = w & 0xfff;
		if (m & 0x800) m -= 4096;
		// e = 1..3: m x 4^e / 8192; e = 0: a fine coefficient, m / 2^21 (the low part of a double-precision coefficient; DRAM
		// captured 2026-11-13: 7560 / 7560 high-EQ values exact at freq 0 / Q 0, freq 0 / Q 5, freq 12)
		int64_t q = (int64_t)x * m * (e ? (1 << (2 * e)) : 1);
		int64_t f = q >> (e ? 13 : 21);        // arithmetic shift = floor
		return (int32_t)(f + (q < 0 ? 1 : 0));
	}
	double coef(int s) const {
		int w = coefw[s], e = w >> 12 & 3, m = w & 0xfff;
		if (m & 0x800) m -= 4096;
		return e ? m * (double)(1 << (2 * e)) / 8192.0 : m / 2097152.0;
	}

	static constexpr char OPS[129] =      // memory op per step (logic analyser, the same for every program)
		"-RRRRWRR-WRRW-R-WRRWRWRRW-WWRRR-WRRWRWR-R-R-R-R-WRRW-WRRRRRRRRRR-RRRRWRWWRWRW-R-WWRWWRWRRWWRRWR-WRRWWR-RW-RW--R--RRWRRRRRRWRW-W-";

private:
	static constexpr int SIZE = 16384, MASK = SIZE - 1;
	// word (DRAM captured 2026-11-13 with IC1 DQ1-4 = bits 20-23 probed): 24-bit two's complement, bit 23 stored inverted;
	// all EQ and dry-sum writes fit up to |x| = 4.9 M (probing bit 23 of IC1 alone looks like "sign + low 20 bits").
	// Saturating: W63 held at -2^23 for 21 frames while the formula ran to -10.5 M, then smooth again (A_loud_13).
	static inline uint64_t ovf_count = 0;    // statistics: writes that overflowed
	static int32_t clamp(int32_t x) {         // 24-bit two's complement word, saturating
		static const int bits = getenv("CORE_BITS") ? atoi(getenv("CORE_BITS")) : 24;   // test switch: word width
		static const bool sat = !getenv("CORE_WRAP") || !atoi(getenv("CORE_WRAP"));      // test switch: wrap instead of saturate
		const int32_t lim = 1 << (bits - 1);
		if (x >= -lim && x < lim) return x;
		ovf_count++;
		if (sat) return x < 0 ? -lim : lim - 1;
		uint32_t m = (uint32_t)x & ((1u << bits) - 1);
		return (int32_t)(m << (32 - bits)) >> (32 - bits);
	}
	int32_t mem[SIZE] = {};
	int32_t v[128] = {}, pv[128] = {};
	uint32_t n = 0;
	int32_t ext_xu = 0, ext_xl = 0;
	int16_t la32w[4] = {};
	int64_t s_hold = 0;                    // chip timing: the reverb input sum and c7D's product of the frame before,
	int32_t p7d_hold = 0;                  // the LOWER output sum (saturated) and its nibble
	int64_t sl_hold = 0;
	int32_t nib_l_hold = 0;
	static int64_t sat24(int64_t x) { return std::clamp<int64_t>(x, -(1 << 23), (1 << 23) - 1); }
};
