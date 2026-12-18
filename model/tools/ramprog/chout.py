# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Chorus output tremolo (registers C0 / C1 = rates, C4 / C5 = depths, L / R) against DAC-bus captures with running LFOs
(chdac.py; docs/mb87137.md, "Output tremolo").  out = F(g, sat(sum)), g = (0x7FF - floor(depth x V / 32768)) mod 2048, V from a
16-bit phase accumulator advanced by the rate every 5 samples, as the tap tremolos (chlfo.py).  python3 chout.py"""
import sys
import numpy as np
import chdacint as C
import chlfo
F, U, sg = C.F, C.U, C.sg


def outtrem(a, ch, delay, depth, rate, first=60):
    x = a[:, 1]; G = np.arange(2048)
    ok = np.zeros((len(x), 2048), bool)
    for k in range(first, len(x) - 2):
        ok[k] = C.dac(F(G, F(0x400, F(U, F(U, x[k - delay]))))) == a[k, ch]
    return chlfo.phases(ok, first, rate, (2047 - ((depth * chlfo.V) >> 15)) & 2047)


def main(names=('Y',)):
    n = k = 0
    for name in names:
        for regs, wins in C.load(name):
            row = []
            for a in wins:
                for ch, d in ((2, 20), (3, 35)):
                    p = outtrem(a, ch, d, sg(regs.get(0xC2 + ch, 0)), regs.get(0xBE + ch, 0))
                    n += 1; k += len(p) > 0
                    row.append(f'{p.min():04X}-{p.max():04X}' if len(p) else 'none')
            print({f'{q:02X}': f'{v:03X}' for q, v in regs.items() if q >= 0xC0}, ' '.join(row))
    print(f'output tremolo: {k} / {n} windows with a consistent start phase')
    return k == n


if __name__ == '__main__':
    sys.exit(0 if main() else 1)
