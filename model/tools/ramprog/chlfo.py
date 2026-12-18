# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Chorus LFOs against the DAC-bus bench captures of 2026-11-14 with running LFOs (chdac.py; docs/mb87137.md, "LFOs").
Every LFO is a 16-bit phase accumulator P, advanced by its rate register (12 bits, unsigned) every 5 samples.
  delay LFO:  T = P as signed 16 bits if bits 15 and 14 are equal, else ~P with bit 15 flipped   (triangle, -16384 .. 16383)
              offset = floor(depth x T / 512) in 1/256 samples (depth signed 12 bits; LFO 1 and LFO 2 floored separately, added)
              E tap: delay - offset, F tap: delay + offset; integer part = whole samples, fraction x 8 = interpolation weight
  tremolo:    V = P if P < 32768 else 65535 - P        (0 .. 32767)
              gain = (0x7FF - floor(depth x V / 32768)) mod 2048
Check: for every 10 ms window one start phase must reproduce all 5-sample groups exactly.  python3 chlfo.py"""
import sys
import numpy as np
import chdacint as C
F, U, sg = C.F, C.U, C.sg
P = np.arange(65536)
S = P - 65536 * (P >= 32768)
T = np.where(S >= 16384, 32767 - S, np.where(S < -16384, -32769 - S, S))
V = np.where(P < 32768, P, 65535 - P)


def phases(ok, first, rate, index):
    """ok[frame, candidate]; index[phase] = candidate; returns the start phases consistent with all 5-frame groups"""
    n = len(ok); best = np.array([], int)
    for al in range(5):
        good = np.ones(65536, bool)
        for j, k in enumerate(range(first + (al - first) % 5, n - 7, 5)):
            good &= ok[k:k + 5].all(0)[index[(P + j * rate) & 0xffff]]
        if good.sum() > len(best): best = np.flatnonzero(good)
    return best


def delay_lfo(a, depth, rate, base=96, first=170):
    x, y = a[:, 1], a[:, 2]                                    # E tap -> L (register +8 = 0x400)
    lim = (abs(depth) * 16384 >> 9) + 2
    O = np.arange(-lim, lim + 1)
    tot = base * 256 - O
    ip = -(-tot // 256); w = (ip * 256 - tot) * 8
    ok = np.zeros((len(x), len(O)), bool)
    for k in range(first, len(x) - 2):
        ok[k] = C.dac(F(U, F(0x400, F(U, F(U - w, x[k - ip - 4]) + F(w, x[k - ip - 3]))))) == y[k]
    return phases(ok, first, rate, ((depth * T) >> 9) + lim)


def tremolo(a, ch, delay, depth, rate, first=60):
    x = a[:, 1]; G = np.arange(2048)
    ok = np.zeros((len(x), 2048), bool)
    for k in range(first, len(x) - 2):
        ok[k] = C.dac(F(U, F(0x400, F(G, F(U, x[k - delay]))))) == a[k, ch]
    return phases(ok, first, rate, (2047 - ((depth * V) >> 15)) & 2047)


def main():
    n = k = 0
    for name in ('N', 'O'):
        for regs, wins in C.load(name):
            for a in wins:
                p = delay_lfo(a, sg(regs[0x96]), regs[0x92])
                n += 1; k += len(p) > 0
    print(f'delay LFO: {k} / {n} windows with a consistent start phase')
    n2 = k2 = 0
    for regs, wins in C.load('Q'):
        for a in wins:
            for ch, d, dr in ((2, 20, 0x94), (3, 35, 0x95)):
                p = tremolo(a, ch, d, sg(regs[dr]), regs[0x90])
                n2 += 1; k2 += len(p) > 0
    print(f'tremolo LFO: {k2} / {n2} windows with a consistent start phase')
    return k == n and k2 == n2


if __name__ == '__main__':
    sys.exit(0 if main() else 1)
