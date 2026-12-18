# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Chorus internal sums with hard clipping (the DAC-bus captures of 2026-11-14, set O2: EQ gain 16 and partial coefficients x 4, the
chorus inputs are clipped at +-32767 most of the time).  Variants of the per-sample model: S1 limited to 16 bits or not.
python3 chovf2.py [capture]"""
import sys
import numpy as np
import chdacint as C
import mb87137int as M
P, N = 0x7FF, 0x800
EQ = {r: 0xFF0 for r in (0x8E, 0x8F, 0x9E, 0x9F, 0xAE, 0xAF, 0xBE, 0xBF)}
ALL = {0xD4: 0, 0xD5: N, 0xDE: N, 0xDF: N}
LG = (0x88, 0x89, 0x98, 0x99, 0xA8, 0xA9, 0xB8, 0xB9)
pat = lambda pl, pr, **kw: {**EQ, **ALL, **{r: (P if j in pl else N) for j, r in enumerate(LG)}, **{r + 2: (P if j in pr else N) for j, r in enumerate(LG)}, **kw}
VB = {0xD4: N, 0xD5: 0, 0xDE: N, 0xAC: P, 0x98: 0x400, 0x9B: 0x400}
SETS = [({0x98: 0x400, 0x9B: 0x400}, 'plain tap, clipped input'),
        ({0x9C: P, 0x9D: P, 0xDF: P, 0xB8: 0x400, 0xBB: 0x400}, 'line 2 = -x + S1, S1 = 2 t'),
        ({0x9C: N, 0x9D: N, 0xDF: N, 0xB8: 0x400, 0xBB: 0x400}, 'line 2 = x + S1, S1 = -2 t'),
        ({0x9C: P, 0x9D: P, 0xDF: 0, 0xB8: 0x400, 0xBB: 0x400}, 'line 2 = S1 = 2 t'),
        *[({**VB, 0xD6: a, 0xD7: b, 0xDB: c}, f'v = D6 x + D7 x lower + DB S2 lower, {a:03X} / {b:03X} / {c:03X}')
          for a, b, c in ((P, P, N), (P, N, P), (N, P, P), (N, N, P), (P, N, N), (N, P, N))],
        ({0xD1: N, 0xD2: N}, 'dry -1'), ({0xD1: N, 0xD2: P, 0x98: N, 0x9B: P}, 'dry -1 / +1 with a tap'),
        (pat((0, 1, 2, 3), (4, 5, 6, 7)), 'output sums, 8 equal taps'), (pat((0, 2, 4, 6), (1, 3, 5, 7)), 'output sums, 8 equal taps'),
        (pat((0, 1, 2, 3), (4, 5, 6, 7), **{'r': 0}), 'x'), ]
SETS = SETS[:-1] + [({**pat((0, 1, 2, 3), (4, 5, 6, 7)), 0xD1: P, 0xD2: N}, 'output sums, 8 equal taps + dry'),
                    ({**pat((4, 5, 6, 7), (0, 1, 2, 3)), 0xD1: P, 0xD2: N}, 'output sums, 8 equal taps + dry')]


def run(regs, a, skip=80, **opt):
    ch = M.Chorus()
    for k, v in opt.items(): setattr(ch, k, v)
    for q, v in {**C.BASE, **regs}.items(): ch.reg[q] = v
    xl = C.sh(a[:, 0], -1)
    o = np.array([ch.sample(int(a[i, 1]), int(xl[i])) for i in range(len(a))])
    return int(np.sum((C.dac(o[:, 0]) == a[:, 2])[skip:-1])) + int(np.sum((C.dac(o[:, 1]) == a[:, 3])[skip:-1])), 2 * (len(a) - skip - 1)


def main(variants=(dict(s1sat=False), dict(s1sat=True))):
    tot = [0] * len(variants); n = 0
    for (regs, wins), (_, what) in zip(C.load('O2'), SETS):
        sc = [sum(run(regs, a, **v)[0] for a in wins) for v in variants]
        m = sum(2 * (len(a) - 81) for a in wins); n += m
        tot = [t + s for t, s in zip(tot, sc)]
        print(f'{what}: {sc} / {m}   input min / max {min(int(a[:, :2].min()) for a in wins)} / {max(int(a[:, :2].max()) for a in wins)}')
    print('total', tot, '/', n, [str(v) for v in variants])
    return max(tot) == n


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'capture':
        import chdac
        chdac.reverb({0x33: 0x37FF, 0x7C: 0x37FF, 0x70: 0x21FC, 0x50: 0x21FC, 0x30: 0x21FC, 0x10: 0x21FC})
        chdac.run(chdac.scope(), 'O2', [s for s, _ in SETS], n=3)
    sys.exit(0 if main() else 1)
