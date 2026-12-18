# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Interpreter of the chorus chip's program words (mb87137_rom.txt; docs/mb87137.md, "Read port and program ROM").
It runs the 128 words of the frame: LFO steps and LFO products, delay offset, tremolo gains, tap addresses and interpolation, feed /
output products, cells, input sums, line writes, output sums and output tremolo.  Everything is decided by the word's bits.
Check: the words read at /DOE (Chip: with the delays behind the pins) equal mb87137int.Chorus for random register sets.   python3 chprog.py [sets] [frames]

Word format as far as used here (bit 31 = first bit of the 32-bit control word; f = 7-bit fetch field):
  product of a word = coefficient x multiplicand, 16 bits, F() of the model
    coefficient:   the fetched register (f; chrom.fetch), or by bits 31-28: 0111 the tremolo gain register, 1011 the constant
                   0x7FF, 0010 (RAM read word) the interpolation weight; bit 26 (other words) = the fetched register
                   goes to the multiplier (clear where the fetch goes to the adder: words +3, +5 of a block)
    multiplicand:  bits 31-28 = 1110 lower input word, 1100 upper input word, 1010 / 1011 a cell, 0010 the RAM word read,
                   0111 the adder register (limited to 16 bits), 1000 load the multiplicand register with the last product
                   (the tap), 0110 load it with the adder register limited to 16 bits (v), 0000 keep it (if bit 26)
  adder, bits 23-20 of the NEXT word (it uses the product of the word before): 1111 / 1000 / 0101 A = P (P keeps its value through words without a product); 0001 A = A + P;
    1100 A = L + P; 1011 A = R + P; 1001 A = P + cell.  A is wider than 16 bits.
  stores: bits 19-16 = 0001: L = A;  bit 15: R = A (both take A as left by the word before);
    latch Q: every word loads Q with A as the word finds it, through the 16-bit limiter if bit 13 is set, else its 16 low bits.
      Q is what takes A in 16 bits: the multiplicand (0110, 0111) in the same word, the cell write in the next word (the
      cell write data is Q of the word before), the RAM write data latch WD (Q of the word before, one word later again).
    cell write (bits 4-0 = 111xx): the cell gets Q of the word before;  RAM write word (bits 8 and 6): the cell gets WD.
    cells are 16-bit two's complement words (also the LFO phases).
  LFO side: bits 31-28 = 0100: product of the fetched depth with the triangle of the phase cell, as (d x T) >> 9 (delay), or
    (d x V) >> 15 if bit 0 of the fetch field is set (tremolo); adder code 1110: B = P, 0110: B = B + P (the delay offset, in
    its own register: A must keep the output sum through these words); bit 14: G = ~P & 0x7FF, the tremolo gain.
    T and V are the phase with a ones' complement (XOR gates, no subtractor): T = p ^ 0x7FFF where bits 15 and 14 differ,
    V = p ^ 0xFFFF where bit 15 is set.
  LFO step: adder code 1010 (word +5 of each block): A = phase cell + fetched rate (rate 2, 3, 0, 1 of the frame's LFO block);
    the cell write of word +7 stores it like every cell write (Q of the word before, i.e. A as left by word +5).  Four LFOs per frame, 20 in 5 frames.
  Tap address: adder code 0010 (words +3 / +7): the fetched E / F delay register goes to the adder's input register D;
    code 0101 (the word after): A = D x 256 + B (1/256 samples, negative = delay), with ~B for the F tap (here: bit 25 of
    the word before, latched for one word; any signal that tells the block's second 0101 from its first does the same);
    bit 10: latch whole samples A >> 8 and fraction A & 255 (A as the word finds it).  RAM read words: address = frame
    position + whole samples, + 1 for the tap's second word; weight = (fraction, complemented in the tap's first word
    (bit 11)) << 3, low 3 bits = bit 26.  This gives the E tap the weights (~w, w) at (delay, delay - 1) and the F tap
    (w, ~w) at (delay + 1, delay).
  bits 9 / 5 = tone / line 2 for the RAM word cycles (bit 6).
  cell address: bit 4 = write, bits 3-1 = row code (110 row 6, 111 row 7, 010 the current block's row, 001 the LFO block's
    row), bit 0 = upper column bit, bit 7 of the word's last byte = lower column bit.
  Sequencing (nothing is taken from the word's address): bits 11 and 10 together (word 00) reset the block counter; bit 12
    (words 18, 30, 47, 60) advances it: register blocks 80, 90, A0, B0, then C0 for the tail; code 0001 in bits 31-28
    (word 60) advances the LFO block counter (C0, 80, 90, A0, B0) for the next frame.  These three are readings that fit
    (right number and place); other placements between the uses would fit too.
  Output (timing from the frame counter / the board, not from the word bits): the outputs are L and R after words 77 / 7C,
    but the next frame stores L again at word 10 and R at word 11 (word 04 stores the unchanged R once more), before the
    /DOE reads at 21 / 61.  So two output latches take L and R after word 7C and before word 10 (the check passes for a
    load anywhere in 7C .. 0F and fails outside); here at 7F, the falling edge of SOUT (= LRS, measured).  /DOE (addresses
    21, 61) reads the latch that LRS selects: low (7F .. 3F) L, high (3F .. 7F) R.  The pins carry the word as dr(v) (two's
    complement, top bit inverted).  So the pins give a frame's outputs in the next frame."""
import random, sys
import chrom
import mb87137int as MI
from mb87137int import F, U, sg, sat

ROM = chrom.load()
W = [ROM[a] >> 7 for a in range(128)]
wrap = lambda v: ((v + 32768) & 0xffff) - 32768
dr = lambda v: (v & 0xffff) ^ 0x8000                # output word on DR8-23: two's complement with the top bit inverted
LATCH = 0x7F                                        # output latches load (SOUT falls)
DOE = (0x21, 0x61)                                  # /DOE reads (board decoder IC17b)
lrs = lambda a: 0 if a >= 0x7F or a < 0x3F else 1   # SOUT = LRS: low 7F .. 3F (L), high 3F .. 7F (R)


# cells: row 6 = S1 terms (60 lower E, 61 lower F, 62 upper E, 63 upper F); row 7 = S2 (70 lower, 71 upper); rows 0-4 = LFO phases
BASE = (0x80, 0x90, 0xA0, 0xB0, 0xC0)             # register block by the block counter: the four blocks, then the tail
LFOBLK = (0xC0, 0x80, 0x90, 0xA0, 0xB0)            # the block whose four LFOs are stepped in frame n: LFOBLK[n % 5]
ROW = {0x80: 0x00, 0x90: 0x10, 0xA0: 0x20, 0xB0: 0x30, 0xC0: 0x40}      # phase cells: ROW[block] + rate register number


def tri(p):                                         # delay LFOs: -16384 .. 16383 from a 16-bit phase (signed)
    return p ^ 0x7FFF if (p >> 15 ^ p >> 14) & 1 else p


def uni(p):                                         # tremolo: 0 .. 32767
    return p ^ (p >> 15)                            # p ^ 0xFFFF for negative p


class Machine:
    def __init__(self):
        self.reg = [0] * 256
        self.ram = [[0] * 1024 for _ in range(4)]          # delay lines by block (program order)
        self.M = {a: 0 for a in (0x60, 0x61, 0x62, 0x63, 0x70, 0x71)}
        for b, row in ROW.items():                         # LFO phases; start values as in mb87137int.py (a choice)
            for k, p in enumerate((0x8000, 6881, 0x4000, 0x8000) if b != 0xC0 else (0, 0, 0, 0)): self.M[row + k] = wrap(p)
        self.A = self.L = self.R = self.MD = self.P = self.G = self.B = 0
        self.Q = self.WD = 0                               # limited A (bit 13), RAM write data latch
        self.inv = 0                                       # bit 25 of the word before (~B at the tap address)
        self.OL = self.OR = 0                              # output latches
        self.D = 0                                         # the delay register fetched for the tap address
        self.bc = self.lb = 0                              # block counter (bit 12), LFO block counter (code 0001)
        self.tap = (0, 0)                                  # latched: whole samples (negative), fraction (8 bits)
        self.n = 0
        self.dump = None                                   # per-word dump (file): the line format of model/emu/mb87137_rom.h

    def frame(self, xu, xl):
        """one sample frame; returns the words read at the two /DOE pulses (L, R; computed in the frame before), signed"""
        n = self.n; M = self.M; out = []; reg = self.reg
        for a in range(128):
            w = W[a]; n7 = w >> 28; n5 = w >> 20 & 15; c = w & 31; f = ROM[a] & 0x7F
            if w >> 10 & 3 == 3: self.bc = 0                           # bits 11 and 10 together (word 00): block counter reset
            base = BASE[self.bc]; lfo = LFOBLK[self.lb]
            # coefficient fetch (f >> 1): 0x30 + k -> Dk, 0x20 + k -> register k of the current block, 0x10 + k -> rate k of the
            # frame's LFO block
            i = f >> 1
            fr = None if not f else 0xD0 | i & 15 if i >= 0x30 else base | i & 15 if i >= 0x20 else lfo | i & 3
            # cell address: row code (bits 3-1) 110 -> row 6, 111 -> row 7, 010 -> the current block's row, 001 -> the LFO block's
            rc = c >> 1 & 7
            ca = (0x60 if rc == 6 else 0x70 if rc == 7 else ROW[base] if rc == 2 else ROW[lfo] if rc == 1 else None)
            if ca is not None: ca += 2 * (c & 1) + chrom.XBIT[a]
            A0 = self.A; P0 = self.P
            cop = 1 if n5 in (0b1001, 0b1010) else 0; rop = raddr = rdata = 0       # dump: cell / RAM access
            q = sat(A0) if w >> 13 & 1 else wrap(A0)                   # Q: A as the word finds it, limited (bit 13) or wrapped
            # adder: the product of the word before
            if n5 in (0b1111, 0b1000): self.A = self.P
            elif n5 == 0b0001: self.A = self.A + self.P
            elif n5 == 0b1100: self.A = self.L + self.P
            elif n5 == 0b1011: self.A = self.R + self.P
            elif n5 == 0b1001: self.A = self.P + M[ca]
            elif n5 == 0b1110: self.B = self.P                         # delay offset: first LFO product
            elif n5 == 0b0110: self.B = self.B + self.P                # + second
            elif n5 == 0b0010: self.D = reg[fr]                        # the fetched delay register to the adder's input
            elif n5 == 0b0101:                                         # tap address: delay register (1/256 samples) + offset,
                self.A = sg(self.D) * 256 + (~self.B if self.inv else self.B)    # the F tap with its ones' complement
            elif n5 == 0b1010: self.A = M[ca] + (reg[fr] & 0xfff)      # LFO step: phase cell + rate
            # stores
            if w >> 16 & 15 == 1: self.L = A0
            if w >> 15 & 1: self.R = A0
            if w >> 14 & 1: self.G = ~P0 & 0x7FF                       # tremolo gain from the depth product of the word before
            if c >> 4: M[ca] = self.Q; cop |= 2                        # cell write: Q of the word before
            line = (w >> 9 & 1) | (w >> 5 & 1) << 1                    # block index in program order
            if w >> 6 & 1 and w >> 8 & 1:                              # RAM write: the write data latch
                raddr = n % 1024; self.ram[line][raddr] = self.WD; rop = 2; rdata = self.WD
            # product
            coef = mc = None
            if n7 == 0b1110: mc = xl
            elif n7 == 0b1100: mc = xu
            elif n7 == 0b1010: mc = M[ca]; cop |= 1
            elif n7 == 0b1011: mc = M[ca]; coef = U; cop |= 1
            elif n7 == 0b0010 and w >> 6 & 1:                          # RAM read word of a tap
                first = w >> 11 & 1                                    # bit 11: the tap's first word
                ti, tf = self.tap
                raddr = (n + ti + (0 if first else 1)) % 1024
                mc = self.ram[line][raddr]; rop = 1; rdata = mc
                coef = ((tf ^ (255 if first else 0)) << 3) | (7 if w >> 26 & 1 else 0)
            elif n7 == 0b0111: mc = q; coef = self.G
            elif n7 == 0b1000: self.MD = self.P; mc = self.MD
            elif n7 == 0b0110: self.MD = q; mc = self.MD
            elif n7 == 0b0000 and w >> 26 & 1: mc = self.MD            # bit 26: the fetched register to the multiplier
            pk = 0
            if n7 == 0b0100:                                           # product with an LFO value: depth x triangle of the phase
                p = M[ca]; d = sg(reg[fr])
                self.P = d * uni(p) >> 15 if f & 1 else d * tri(p) >> 9      # bit 0 of the fetch field: tremolo form
                pk = 3 if f & 1 else 2; coef, mc = d, p; cop |= 1
            else:
                if coef is None and fr is not None and mc is not None: coef = sg(reg[fr])
                if coef is not None and mc is not None: self.P = F(coef, mc); pk = 1  # no product: P keeps its value
            if w >> 10 & 3 == 1: self.tap = (A0 >> 8, A0 & 255)       # bit 10: latch the tap address (whole samples, fraction)
            if w >> 12 & 1: self.bc += 1                               # bit 12: next block (80, 90, A0, B0, then C0 for the tail)
            if n7 == 0b0001: self.lb = (self.lb + 1) % 5               # code 0001 (word 60): next LFO block for the next frame
            self.WD = self.Q; self.Q = q; self.inv = w >> 25 & 1       # pipeline latches
            # frame counter / board timing
            if a in DOE: out.append(self.OR if lrs(a) else self.OL)
            if a == LATCH: self.OL, self.OR = self.L, self.R
            if self.dump:
                h = lambda v, b: v & (1 << b) - 1
                self.dump.write(f'{n:08X} {a:02X} {h(self.A, 24):06X} {h(self.B, 24):06X} {h(self.D, 12):03X} {pk:X} '
                                f'{h(coef, 12) if pk else 0:03X} {h(mc, 16) if pk else 0:04X} {h(self.P, 20):05X} '
                                f'{h(self.L, 24):06X} {h(self.R, 24):06X} {h(self.Q, 16):04X} {h(self.WD, 16):04X} {h(self.G, 12):03X} '
                                f'{cop:X} {ca if cop else 0:02X} {h(M[ca], 16) if cop else 0:04X} {rop:X} '
                                f'{line << 10 | raddr if rop else 0:04X} {h(rdata, 16) if rop else 0:04X} {h(self.OL, 16):04X} {h(self.OR, 16):04X}\n')
        self.n += 1
        return tuple(out)


class Chip:
    """the interpreter with the interface of mb87137int.Chorus: sample(xu, xl) -> (L, R) at the model's timing.  The model's
    outputs are 4 (L) / 3 (R) frames behind in the frame count of the DAC-bus captures; one of them is the output latch (the
    pins give a frame's outputs in the next frame), the other L 3 / R 2 frames lie behind the chip's pins and are added here:
    the Machine's frame n is bus frame n + 1 (the upper input word is latched at 7C, after its use at 64-77), the reverb chip's
    output sums take the previous frame's dry sums (+1), and LOWER (L) leaves one bus frame later (+1); docs/mb87137.md, "Answered"."""
    def __init__(self):
        self.m = Machine(); self.reg = self.m.reg
        self.ql = [0] * 3; self.qr = [0] * 2

    def sample(self, xu, xl):
        l, r = self.m.frame(xu, xl)
        self.ql.append(l); self.qr.append(r)
        return self.ql.pop(0), self.qr.pop(0)


def check(sets=20, frames=1500, seed=1):
    rnd = random.Random(seed); bad = tot = 0
    for s in range(sets):
        m = Chip(); ref = MI.Chorus()
        for a in range(0x80, 0xE0):
            v = rnd.randrange(4096)
            if a & 15 in (14, 15) and a < 0xC0: v = 4096 - rnd.choice((1, 2, 16, 100, 496, 1000, 1023))     # tap delays
            if a & 15 in (6, 7) and a < 0xC0: v = rnd.choice((0, 5, 0x40, 0xFC0))                          # delay depths
            if a & 15 < 4: v = rnd.choice((0, 1, 0x1F, 0x300))                                             # rates
            m.reg[a] = ref.reg[a] = v
        amp = rnd.choice((300, 5000, 32767))
        for n in range(frames):
            xu, xl = rnd.randint(-amp, amp), rnd.randint(-amp, amp)
            tot += 1; bad += m.sample(xu, xl) != ref.sample(xu, xl)
    print(f'{tot - bad} / {tot} frames equal to mb87137int.Chorus ({sets} register sets)')
    return bad == 0


if __name__ == '__main__':
    a = [int(x) for x in sys.argv[1:]]
    sys.exit(0 if check(*a) else 1)
