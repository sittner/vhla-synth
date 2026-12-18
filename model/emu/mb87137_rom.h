/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
// The chorus chip (MB87137) as its micro-program: an interpreter of the program ROM words read from the chip
// (model/tools/ramprog/mb87137_rom.txt, loaded at run time; docs/mb87137.md, "Read port and program ROM" and "ROM interpreter
// in C++"). The C++ form of model/tools/ramprog/chprog.py (Machine), written as the VHDL chorus will be: the state is the set
// of registers the words name, step() executes one word, every decision comes from the word's bits.
//
// Machine (one word per step of 4 clocks, 128 steps per sample frame):
//   multiplier  P = F(coef, mc) (16 bits), or the LFO form (d x T) >> 9 / (d x V) >> 15; P keeps its value through words
//               without a product.  MD = multiplicand register (loaded with P or with Q).
//   adder       A (wide; codes in bits 23-20 use the product of the word before), B = delay offset, D = delay register for
//               the tap address.  L / R = output sums (loaded from A).  Q = A in 16 bits (limited if bit 13), WD = Q one word
//               later (RAM write data).  G = tremolo gain (bit 14: ~P & 0x7FF).
//   cells       0x00-0x43: LFO phases (row = block), 0x60-0x63 / 0x70-0x71: S1 / S2 terms; 16-bit words.
//   delay RAM   4 lines x 1024 words (HM6264), address = frame counter + tap offset.
//   counters    bc = register block (80, 90, A0, B0, C0), lb = LFO block (C0, 80, 90, A0, B0, one per frame), n = frame.
//   output      latches OL / OR load L / R at word 7F (SOUT falls); /DOE at 21 / 61 reads them in the next frame.
//
// Reset state = that of mb87137_int.h (the LFO start phases are free on the hardware; chosen as there): phase cells of
// blocks 80-B0 = 8000, 6881, 4000, 8000 (tremolo E, tremolo F, delay 1, delay 2), block C0 = 0; LFO block counter at C0 in
// frame 0; everything else 0.  With that the interpreter equals mb87137_int.h sample for sample (make check-chorus).
//
// Per-word dump (dump != nullptr): one line per executed word, the state after it; format in docs/mb87137.md.
#pragma once
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstring>

class Mb87137Rom {
public:
	uint16_t reg[256] = {};
	FILE *dump = nullptr;                       // per-word dump (state after every word)
	uint32_t dump_from = 0, dump_to = UINT32_MAX;   // frame range of the dump

	// the program: 128 words; ctrl = 32-bit control word, fet = 7-bit fetch field, xb = bit 7 of the last byte (cell column)
	uint32_t ctrl[128] = {};
	uint8_t fet[128] = {}, xb[128] = {};
	bool loaded = false;

	Mb87137Rom() { reset(); }

	bool load(const char *path) {
		FILE *f = fopen(path, "r");
		if (!f) return false;
		char line[256]; int cnt = 0;
		while (fgets(line, sizeof line, f)) {
			if (line[0] == '#') continue;
			unsigned a, w, fb;
			if (sscanf(line, "%x %x %x", &a, &w, &fb) != 3) continue;
			if (a < 128) { ctrl[a] = w; fet[a] = fb & 0x7f; xb[a] = fb >> 7 & 1; cnt++; }
		}
		fclose(f);
		loaded = cnt == 128;
		return loaded;
	}

	void reset() {
		memset(cell, 0, sizeof cell);
		memset(ram, 0, sizeof ram);
		for (int b = 0; b < 4; b++) {
			static const uint16_t ph[4] = {0x8000, 6881, 0x4000, 0x8000};
			for (int k = 0; k < 4; k++) cell[ROW[b] + k] = (int16_t)ph[k];
		}
		A = B = D = L = R = 0; P = MD = G = Q = WD = 0; inv = 0; OL = OR = 0;
		bc = lb = 0; ti = tf = 0; n = 0;
	}

	// a cell set from outside (hdl/stage3's chain reference: the cells as the core's read port gave them; i = the
	// read port's select, row << 4 | column)
	void set_cell(int i, int16_t v) { cell[i & 0x7f] = v; }

	void write(int a, uint8_t v) {              // a = 0..7 (F000-F007), as mb87137_int.h
		if (a == 7) sel = v;
		else if (a == 0) hi = v & 0x0f;
		else if (a == 1) reg[sel] = (uint16_t)(hi << 8 | v);
	}

	// one sample frame: the 128 words; L / R = the output latches after it (this frame's outputs, as Mb87137Int::step)
	void step(int xu, int xl, int &outl, int &outr) {
		words(0, 128, xu, xl);
		finish(outl, outr);
	}
	// one frame in parts, for CPU writes taken between two words (take_word): the words from .. to - 1, then finish()
	void words(int from, int to, int xu, int xl) { for (int a = from; a < to; a++) word(a, xu, xl); }
	void finish(int &outl, int &outr) { n++; outl = OL; outr = OR; }

	// The take of a CPU write (hdl/mb87137/README.md 4.4; docs/mb87137.md, "Write timing against the CPU's write strobe"
	// [C: 63 registers] and "Check against the write timing"): the coefficient memory has one port, which the program uses
	// in every word with a fetch (fet != 0). A commit (the write of F001) at system clock clk of the frame (24 clocks per
	// word, 3072 per frame; word 00 = the frame's first) is taken in the first clock after it whose phase in its word is
	// >= 6 (the word's idle clocks) in a word without a fetch; the words behind that one see it. Returns that word + 1,
	// or 128 when no such clock is left in the frame (the write is then taken before word 00 of the next frame).
	int take_word(int clk) const {
#ifdef CHORUS_PLANT_TAKE_AT_ONCE
		return clk / 24 + 1;                        // planted fault (make check-emu-chorus-take): taken at once, no fetch hold
#endif
		for (int t = clk + 1; t < 3072; t++) if (t % 24 >= 6 && !fet[t / 24]) return t / 24 + 1;
		return 128;
	}

	// the words read at the /DOE pulses of the last frame (21: L, 61: R; computed in the frame before)
	int doe[2] = {};

private:
	static constexpr int U = 2047;
	static constexpr int BASE[5] = {0x80, 0x90, 0xA0, 0xB0, 0xC0};     // register block by the block counter
	static constexpr int LFOBLK[5] = {0xC0, 0x80, 0x90, 0xA0, 0xB0};   // LFO block by the LFO block counter
	static constexpr int ROW[5] = {0x00, 0x10, 0x20, 0x30, 0x40};      // phase cell row by block (80 .. C0)

	int16_t cell[0x80];                         // cells (16 bits)
	int16_t ram[4][1024];                       // delay lines
	int32_t A, B, D, L, R;                      // adder register, delay offset, tap delay register, output sums
	int32_t P, MD, G, Q, WD;                    // product, multiplicand register, tremolo gain, A in 16 bits, RAM write data
	int inv;                                    // bit 25 of the word before (~B at the F tap address)
	int32_t OL, OR;                             // output latches
	int bc, lb;                                 // block counter, LFO block counter
	int32_t ti, tf;                             // latched tap address: whole samples (negative = delay), fraction
	uint32_t n;                                 // frame counter
	uint8_t sel = 0, hi = 0;

	static int32_t F(int32_t c, int32_t y) { return (int16_t)(((int64_t)c * y) >> 11); }
	static int32_t sat(int32_t v) { return std::clamp(v, -32768, 32767); }
	static int32_t wrap(int32_t v) { return (int16_t)v; }
	static int32_t sg(int32_t v) { v &= 0xfff; return v & 0x800 ? v - 4096 : v; }
	static int32_t tri(int32_t p) { return ((p >> 15 ^ p >> 14) & 1) ? p ^ 0x7FFF : p; }    // ones' complement, XOR gates
	static int32_t uni(int32_t p) { return p ^ (p >> 15); }
	static int blockidx(int b) { return (b >> 4) - 8; }                   // 80 .. C0 -> 0 .. 4

	void word(int a, int xu, int xl) {
		const uint32_t w = ctrl[a];
		const int n7 = w >> 28, n5 = w >> 20 & 15, c = w & 31, f = fet[a];
		if ((w >> 10 & 3) == 3) bc = 0;                                  // bits 11 and 10 (word 00): block counter reset
		const int base = BASE[bc], lfo = LFOBLK[lb];
		// coefficient fetch: f >> 1 = 0x30 + k: Dk, 0x20 + k: register k of the block, 0x10 + k: rate k of the LFO block
		const int i = f >> 1;
		const int fr = !f ? -1 : i >= 0x30 ? (0xD0 | (i & 15)) : i >= 0x20 ? (base | (i & 15)) : (lfo | (i & 3));
		// cell address: row code (bits 3-1) 110 row 6, 111 row 7, 010 the block's phase row, 001 the LFO block's
		const int rc = c >> 1 & 7;
		int ca = rc == 6 ? 0x60 : rc == 7 ? 0x70 : rc == 2 ? ROW[blockidx(base)] : rc == 1 ? ROW[blockidx(lfo)] : -1;
		if (ca >= 0) ca += 2 * (c & 1) + xb[a];
		const int32_t A0 = A, P0 = P;
		int cop = (n5 == 0b1001 || n5 == 0b1010) ? 1 : 0, rop = 0, raddr = 0, rdata = 0;   // cell access: 1 read, 2 write, 3 both; RAM: 1 read, 2 write
		const int32_t q = (w >> 13 & 1) ? sat(A0) : wrap(A0);           // Q: A as the word finds it, limited or wrapped
		const int32_t fv = fr >= 0 ? reg[fr] : 0;
		const int32_t cv = ca >= 0 ? cell[ca] : 0;                       // cell as the adder sees it (before this word's write)
		// adder: the product of the word before
		switch (n5) {
		case 0b1111: case 0b1000: A = P; break;
		case 0b0001: A = A + P; break;
		case 0b1100: A = L + P; break;
		case 0b1011: A = R + P; break;
		case 0b1001: A = P + cv; break;
		case 0b1110: B = P; break;                                      // delay offset: first LFO product
		case 0b0110: B = B + P; break;                                  // + second
		case 0b0010: D = fv; break;                                     // delay register to the adder's input
		case 0b0101: A = sg(D) * 256 + (inv ? ~B : B); break;           // tap address, ~B for the F tap
		case 0b1010: A = cv + (fv & 0xfff); break;                       // LFO step: phase + rate
		}
		// stores
		if ((w >> 16 & 15) == 1) L = A0;
		if (w >> 15 & 1) R = A0;
		if (w >> 14 & 1) G = ~P0 & 0x7FF;                               // tremolo gain from the depth product
		if (c >> 4) { cell[ca] = (int16_t)Q; cop |= 2; }                // cell write: Q of the word before
		const int line = (w >> 9 & 1) | (w >> 5 & 1) << 1;
		if ((w >> 6 & 1) && (w >> 8 & 1)) {                             // RAM write: the write data latch
			raddr = n & 1023; ram[line][raddr] = (int16_t)WD; rop = 2; rdata = WD;
		}
		// product
		int pk = 0; int32_t coef = 0, mc = 0; bool hc = false, hm = false;
		switch (n7) {
		case 0b1110: mc = xl; hm = true; break;
		case 0b1100: mc = xu; hm = true; break;
		case 0b1010: mc = cell[ca]; hm = true; cop |= 1; break;
		case 0b1011: mc = cell[ca]; hm = true; cop |= 1; coef = U; hc = true; break;
		case 0b0010:
			if (w >> 6 & 1) {                                           // RAM read word of a tap
				const int first = w >> 11 & 1;
				raddr = (int)((n + ti + (first ? 0 : 1)) & 1023);
				mc = ram[line][raddr]; hm = true; rop = 1; rdata = mc;
				coef = ((tf ^ (first ? 255 : 0)) << 3) | ((w >> 26 & 1) ? 7 : 0); hc = true;
			}
			break;
		case 0b0111: mc = q; hm = true; coef = G; hc = true; break;
		case 0b1000: MD = P0; mc = MD; hm = true; break;
		case 0b0110: MD = q; mc = MD; hm = true; break;
		case 0b0000: if (w >> 26 & 1) { mc = MD; hm = true; } break;
		}
		if (n7 == 0b0100) {                                             // LFO product: depth x triangle / unipolar of the phase
			const int32_t p = cell[ca], d = sg(fv);
			cop |= 1; coef = d; mc = p;
			if (f & 1) { P = d * uni(p) >> 15; pk = 3; } else { P = d * tri(p) >> 9; pk = 2; }
		} else {
			if (!hc && fr >= 0 && hm) { coef = sg(fv); hc = true; }
			if (hc && hm) { P = F(coef, mc); pk = 1; }
		}
		if ((w >> 10 & 3) == 1) { ti = A0 >> 8; tf = A0 & 255; }         // bit 10: latch the tap address
		if (w >> 12 & 1) bc++;                                          // bit 12: next register block
		if (n7 == 0b0001) lb = (lb + 1) % 5;                            // code 0001 (word 60): next LFO block
		WD = Q; Q = q; inv = w >> 25 & 1;
		// frame counter / board timing
		if (a == 0x21) doe[0] = OL;
		if (a == 0x61) doe[1] = OR;
		if (a == 0x7F) { OL = L; OR = R; }
		if (dump && n >= dump_from && n < dump_to) {
			const int cd = cop ? cell[ca] : 0;
			fprintf(dump, "%08X %02X %06X %06X %03X %X %03X %04X %05X %06X %06X %04X %04X %03X %X %02X %04X %X %04X %04X %04X %04X\n",
				n, a, A & 0xffffff, B & 0xffffff, D & 0xfff, pk, pk ? coef & 0xfff : 0, pk ? mc & 0xffff : 0, P & 0xfffff,
				L & 0xffffff, R & 0xffffff, Q & 0xffff, WD & 0xffff, G & 0xfff,
				cop, cop ? ca : 0, cop ? cd & 0xffff : 0, rop, rop ? (line << 10 | raddr) : 0, rop ? rdata & 0xffff : 0,
				OL & 0xffff, OR & 0xffff);
		}
	}
};
