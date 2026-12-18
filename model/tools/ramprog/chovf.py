# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Chorus: width of the internal sums (the DAC-bus captures of 2026-11-14, set OV; docs/mb87137.md, "Internal sums").  Inputs driven to
full scale (reverb EQ gain steps 33 / 7C = 16), all four lines fed from the upper input (D4 = 0, D5 = -1), all taps at delay 16,
so every tap carries the same value t up to +-32767; sign patterns whose partial sums exceed 16, 17 and 18 bits in any order of
accumulation while the total is small.  The per-sample model (wide sums, saturation only at v, the line writes and the output
sums) must match.  python3 chovf.py [capture]"""
import sys
import itertools
import numpy as np
import chdacint as C
import chlower as CL
P, N = 0x7FF, 0x800
BASEO = {0xD4: 0, 0xD5: N, 0xDE: N, 0xDF: N}
LG = (0x88, 0x89, 0x98, 0x99, 0xA8, 0xA9, 0xB8, 0xB9)          # tap -> L gains of the four blocks (E, F)
SETS, WHAT = [], []
pats = [c for c in itertools.combinations(range(8), 4)]
for i in range(0, len(pats), 6):                                # 12 of the 70 patterns: + for the chosen four taps, - for the others
    pl, pr = pats[i], pats[(i + 35) % 70]
    SETS.append({**BASEO, **{r: (P if j in pl else N) for j, r in enumerate(LG)}, **{r + 2: (P if j in pr else N) for j, r in enumerate(LG)}})
    WHAT.append(f'output sums, + on taps {pl} (L) / {pr} (R)')
SETS.append({**BASEO, **{r: P for r in LG}, **{r + 2: N for r in LG}}); WHAT.append('output sums, all + (L) / all - (R)')
# block sums: S2 lower = 2 t into the upper tone's v through DB = 0.5 (D6 = 0); S1 = +t -t beside F(DF, v)
SETS.append({**BASEO, 0xD6: 0, 0xDB: 0x400, 0xAC: P, 0xAD: P, 0x98: 0x400, 0x9B: 0x400}); WHAT.append('S2 = 2 t, x 0.5 into v')
SETS.append({**BASEO, 0xD6: 0, 0xDB: 0xC00, 0xAC: N, 0xAD: N, 0x98: 0x400, 0x9B: 0x400}); WHAT.append('S2 = -2 t, x -0.5 into v')
for c, d in ((P, N), (N, P), (P, P)):
    SETS.append({**BASEO, 0x9C: c, 0x9D: d, 0xB8: 0x400, 0xBB: 0x400}); WHAT.append(f'line 2 = x + S1, C / D = {c:03X} / {d:03X}')
for d6, d7, db in ((P, P, N), (P, N, P), (N, P, P), (P, P, P)):
    SETS.append({0xD4: N, 0xD5: 0, 0xDE: N, 0xDF: N, 0xD6: d6, 0xD7: d7, 0xDB: db, 0xAC: P, 0x98: 0x400, 0x9B: 0x400})
    WHAT.append(f'v = D6 x + D7 x lower + DB S2 lower, {d6:03X} / {d7:03X} / {db:03X}')


def main():
    n = k = 0
    for (regs, wins), what in zip(C.load('OV'), WHAT):
        sc = [CL.persample(regs, a) for a in wins]
        k += sum(s[0] + s[1] for s in sc); n += sum(2 * s[2] for s in sc)
        print(what, sc, 'input max', [int(np.abs(a[:, :2]).max()) for a in wins], 'output max', [int(np.abs(a[:, 2:4]).max()) for a in wins])
    print(f'internal sums: {k} / {n}')
    return k == n


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'capture':
        import chdac
        chdac.reverb({0x33: 0x37FF, 0x7C: 0x37FF})
        chdac.run(chdac.scope(), 'OV', SETS, n=2)
    sys.exit(0 if main() else 1)
