# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The program interpreter (chprog.Chip) directly against the DAC-bus captures of 2026-11-14, next to the per-sample model
(mb87137int.Chorus) on the same frames: the static output-stage sets of chdacint.py (A ... S16), its closed loops (W3), the lower
tone and cross paths (Z, chlower.py) and the clipped internal sums (O2, chovf2.py).  Not here: the LFO windows (chlfo.py: free
start phases, fitted), the frozen-LFO set T (one weight / gain per window, fitted) and any set with an LFO depth (W3 set 5).
  python3 chprogcap.py [set ...]"""
import sys
import numpy as np
import chdacint as C
import chprog
import mb87137int as M

SETS = ('A', 'B', 'C', 'D', 'E', 'V', 'S12', 'S16', 'W3', 'Z', 'O2')
LFO = {b + k for b in (0x80, 0x90, 0xA0, 0xB0) for k in (4, 5, 6, 7)} | {0xC4, 0xC5}     # depths: results depend on free phases
SKIP = 80                                       # frames at the start of a window whose line contents are not in the window


def run(cls, regs, a):
    ch = cls()
    for q, v in {**C.BASE, **regs}.items(): ch.reg[q] = v
    xl = C.sh(a[:, 0], -1)                      # the chip pairs the upper word with the next frame's lower word
    o = np.array([ch.sample(int(a[i, 1]), int(xl[i])) for i in range(len(a))])
    return int(np.sum((C.dac(o[:, 0]) == a[:, 2])[SKIP:-1]) + np.sum((C.dac(o[:, 1]) == a[:, 3])[SKIP:-1]))


def main(names=SETS):
    tot = [0, 0, 0]
    for name in names:
        k = [0, 0]; n = 0
        for regs, wins in C.load(name):
            if any(regs.get(q) for q in LFO): continue          # LFO running (W3 set 5): start phases unknown
            for a in wins:
                n += 2 * (len(a) - SKIP - 1)
                for i, cls in enumerate((chprog.Chip, M.Chorus)): k[i] += run(cls, regs, a)
        print(f'{name:4s} interpreter {k[0]} / {n}, model {k[1]} / {n}')
        tot = [tot[0] + k[0], tot[1] + k[1], tot[2] + n]
    print(f'total: interpreter {tot[0]} / {tot[2]}, model {tot[1]} / {tot[2]}')
    return tot[0] == tot[1]                     # the interpreter must match the hardware wherever the model does


if __name__ == '__main__':
    sys.exit(0 if main(sys.argv[1:] or SETS) else 1)
