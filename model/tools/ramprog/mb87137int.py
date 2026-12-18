# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Integer reference model of the chorus chip MB87137, per sample, from the bench sessions through the monitor EPROM
(docs/mb87137.md: "Bench through the monitor", "Output stage", "LFOs").  Checked against the captures by chdacint.py (feedback
settings) and equal to the vectorised formulas there.  Not covered by measurements: see the Open list in the doc.

  F(c, y) = floor(c y / 2048) as 16 bits (-1 x -32768 = -32768), c = 12-bit two's complement; U = 0x7FF
  lines: 1024 samples each, delays modulo 1024, all reads of a frame before its writes (delay 0 = 1024)
  per tone (upper: blocks 90 / B0, lower: 80 / A0) and sample n, taps computed once and used for feeds and outputs:
    tap     = F(g, F(~w, a) + F(w, b))        a, b = neighbouring samples of the line, w = interpolation weight (steps of 8),
                                              g = tremolo gain (+4 for the E tap, +5 for the F tap)
    S2      = sat(F(C2, tapE2) + F(D2, tapF2))                 block 2's sum, from line 2 (limited: it feeds a multiplier)
    v       = sat(F(in, x) + F(cross, x other) + F(fb, S2) + F(fb other, S2 other))
    line1   = sat(F(w1, v))
    S1      = F(U, F(C1, tapE1)) + F(D1, tapF1)                block 1's sum, from line 1 (not limited)
    line2   = sat(F(w2, v) + S1)
    L[n+4]  = F(gL, sat(sum over both tones and blocks of F(+8, tapE) + F(+9, tapF) + F(D1 / D0, x)))     (direct x: n+4 too)
    R[n+3]  = F(gR, sat(sum ...                              F(+A, tapE) + F(+B, tapF) + F(D2 / D3, x)))
  gL / gR = output tremolo gains: LFOs with the rates C0 / C1 and the depths C4 / C5, same law as the tap tremolos (U at depth 0)
  the chip pairs an upper input word (Y3b) with the lower word that follows it (the next frame's Y3a).
"""
U = 2047


def F(c, y):
    """product, 16 bits: -1 x -32768 wraps to -32768 (every multiplier input is a 16-bit value)"""
    return (((c * y) >> 11) + 32768 & 0xffff) - 32768


def sg(v):
    v &= 0xfff
    return v - 4096 if v & 0x800 else v


def sat(v):
    return max(-32768, min(32767, v))


# frame of the 5-frame cycle in which an LFO's step takes effect, relative to the output tremolos (chstep.py): per block the
# tremolo E (+0), tremolo F (+1), delay 1 (+2), delay 2 (+3)
LFO_FRAME = {0x80: (2, 2, 2, 2), 0x90: (3, 3, 2, 3), 0xA0: (4, 4, 3, 3), 0xB0: (4, 4, 4, 4)}


class Lfo:
    """16-bit phase accumulator, advanced by the rate every 5 samples"""
    def __init__(self, phase=0):
        self.p = phase & 0xffff

    def step(self, rate):
        self.p = (self.p + (rate & 0xfff)) & 0xffff

    def tri(self):                              # delay LFOs: -16384 .. 16383
        s = self.p - 65536 if self.p & 0x8000 else self.p
        return 32767 - s if s >= 16384 else -32769 - s if s < -16384 else s

    def uni(self):                              # tremolo: 0 .. 32767
        return self.p if self.p < 32768 else 65535 - self.p


class Block:
    def __init__(self, base, size=1024):        # 1024 samples per line (HM6264: 4 lines x 1024 x 16 bits)
        self.base, self.size = base, size
        self.line = [0] * size
        # tremolo E tap (+0), tremolo F tap (+1), delay 1 (+2), delay 2 (+3); start phases as in model/emu/mb87137_int.h (a choice)
        self.lfo = [Lfo(0x8000), Lfo(6881), Lfo(0x4000), Lfo(0x8000)]

    def taps(self, reg, n):
        """(tapE, tapF) at sample n, read before line[n] is written; delays count modulo the line length"""
        b = self.base
        off = (sg(reg[b + 6]) * self.lfo[2].tri() >> 9) + (sg(reg[b + 7]) * self.lfo[3].tri() >> 9)
        out = []
        for k, sign in ((14, -1), (15, 1)):
            tot = ((4096 - reg[b + k]) & 0xfff) * 256 + sign * off
            ip = -(-tot // 256) if sign < 0 else tot // 256      # E: delay = ip - w/256, F: delay = ip + w/256
            w = abs(ip * 256 - tot) * 8
            a = self.line[(n - ip) % self.size]; c = self.line[(n - ip - sign) % self.size]
            g = (U - (sg(reg[b + (4 if sign < 0 else 5)]) * self.lfo[0 if sign < 0 else 1].uni() >> 15)) & 2047
            out.append(F(g, F(U - w, a) + F(w, c)))
        return out

    def step_lfos(self, reg, n):
        for i in range(4):
            if n % 5 == LFO_FRAME[self.base][i]: self.lfo[i].step(reg[self.base + i])


class Chorus:
    TONES = ((0x90, 0xB0, 0xD6, 0xD7, 0xDA, 0xDB, 0xDD, 0xDF, 0xD1, 0xD2),      # upper
             (0x80, 0xA0, 0xD4, 0xD5, 0xD8, 0xD9, 0xDC, 0xDE, 0xD0, 0xD3))      # lower

    def __init__(self):
        self.reg = [0] * 256
        self.blk = [[Block(t[0]), Block(t[1])] for t in self.TONES]
        self.n = 0
        self.s1sat = False                      # variant under test
        self.trace = None                       # debugging: list of (n, tone, the four terms of v, block 2 taps)
        self.ql = [0] * 4; self.qr = [0] * 3
        self.olfo = [Lfo(0), Lfo(0)]            # output tremolo L (C0 / C4), R (C1 / C5); start phases are a choice

    def sample(self, xu, xl):
        """xu / xl = the upper input word of this frame (Y3b) and the lower word that follows it (the next frame's Y3a);
        returns (L, R) of this frame (16 bits)"""
        r, n = self.reg, self.n
        g = lambda a: sg(r[a])
        for t in self.blk:
            for b in t: b.step_lfos(r, n)
        if n % 5 == 0:
            for i in (0, 1): self.olfo[i].step(r[0xC0 + i])
        x = (xu, xl)
        t2 = [self.blk[i][1].taps(r, n) for i in (0, 1)]                 # block 2 taps read before this frame's writes
        s2 = [sat(F(g(t[1] + 12), t2[i][0]) + F(g(t[1] + 13), t2[i][1])) for i, t in enumerate(self.TONES)]
        L = R = 0
        for i, t in enumerate(self.TONES):
            b1, b2, cin, ccross, fb, fbo, w1, w2, dl, dr = t
            terms = (F(g(cin), x[i]), F(g(ccross), x[1 - i]), F(g(fb), s2[i]), F(g(fbo), s2[1 - i]))
            v = sat(sum(terms))
            if self.trace is not None: self.trace.append((n, i, terms, t2[i]))
            B1, B2 = self.blk[i]
            t1 = B1.taps(r, n)                  # all reads of a frame come before its writes (RAM bus): delay 0 = 1024
            B1.line[n % B1.size] = sat(F(g(w1), v))
            s1 = F(U, F(g(b1 + 12), t1[0])) + F(g(b1 + 13), t1[1])
            if self.s1sat: s1 = sat(s1)         # not what the chip does (chovf2.py)
            B2.line[n % B2.size] = sat(F(g(w2), v) + s1)
            for b, tp in ((b1, t1), (b2, t2[i])):
                L += F(g(b + 8), tp[0]) + F(g(b + 9), tp[1])
                R += F(g(b + 10), tp[0]) + F(g(b + 11), tp[1])
            L += F(g(dl), x[i]); R += F(g(dr), x[i])
        gl, gr = ((U - (g(0xC4 + i) * self.olfo[i].uni() >> 15)) & 2047 for i in (0, 1))
        self.ql.append(F(gl, sat(L))); self.qr.append(F(gr, sat(R)))
        self.n += 1
        return self.ql.pop(0), self.qr.pop(0)
