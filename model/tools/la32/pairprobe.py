# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Which slots take their reset (PITCH Fxxx hold) from partial 16, for a given control register 1C1 (and 1C0)
(docs/la32_registers.md, "Reset pairs"). Partial 16 is held, each candidate q runs at its own pitch on out2-B (slot 15):
silent = q follows 16. 50-frame captures."""
import sys, os
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import la32bench as B
import exp
from sweep2 import syn, writes, SILENT

CPU_1C0, CPU_1C1 = 0xE700, 0xE701


def ctl(c0, c1):
    B.remon(f'poke {CPU_1C0:04X}={c0:02X} {CPU_1C1:04X}={c1:02X}')


def probe(c0, c1, qs=(17, 18, 20, 24, 25), s=None):
    s = s or B.Scope()
    ctl(c0, c1)
    out = {}
    for q in qs:
        r, x = writes(q, syn(2, 0, pitch=0x8A00))
        B.write(SILENT + [(B.reg(3, 16), 0xFFFF)] + r + [x])
        d = s.capture('lo', None, 50)
        out[q] = int(np.abs(d['lower2']).max())
        B.write([(B.reg(0, q), 0x00FF), (B.reg(2, q), 0x00FF)])
    return out


if __name__ == '__main__':
    s = B.Scope()
    c0 = int(sys.argv[1], 16)
    for c1 in sys.argv[2:]:
        r = probe(c0, int(c1, 16), s=s)
        print(f'1C0={c0:02X} 1C1={c1}: ' + ' '.join(f'p{q}:{"follows" if v == 0 else "runs"}({v})' for q, v in r.items()), flush=True)
    ctl(0x55, 0xE1)
