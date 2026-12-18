# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The one inexact ring frame of the LA32 bench (docs/la32_registers.md, "Open points"): r_ss2 frame 466, bench -4076,
model -4077.  Runs the model with the fitted phases of r_ss2 and of the same setup captured again (r_sq1), prints per frame the
ring slot's multiplier operands (its pre-ring output and the partner's output of the previous frame, both pinned by the exact
words of the frames around) and checks whether the bench word is a function of the operands: it is not, the operand pair of
frame 466 occurs four times and the bench gives the model's value in the other three.  python3 ringframe.py"""
import collections
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import exp
import la32bench as B
import sweep2 as S

# phases (partial 16, partial 17) from sweep2.py's fits (r_ss2: p17 from the best run, 466 frames, = 500 with tol 1)
PHASES = {'r_ss2': (98935, 167406), 'r_sq1': (500230, 8242)}


def frames(case, n=500):
    """bench word, model word, pre-ring output of p17, ring operand (p16's output of the previous frame), p16 output, per frame"""
    regs, rel = S.setup_of(S.CASES[case])
    p16, p17 = PHASES[case]
    s = exp.INIT + B.script_writes(exp.SMOOTH) + B.script_writes(exp.RESET) + 'run 4000\n' + B.script_writes(regs + rel)
    s += f'run 10000\nram 2 16 {p16:X}\nram 2 17 {p17:X}\nsave\nout {n}\nrestore\nring {n} 17\nrestore\nslots {n} 16\n'
    a = [l for l in S._sim(s).split('\n') if l]
    out = np.array([[int(x) for x in l.split()] for l in a[:n]])[:, B.WORD_ACC['lower2']]
    ring = np.array([[int(x) for x in l.split()] for l in a[n:2 * n]])
    o16 = np.array([int(l) for l in a[2 * n:3 * n]])
    d = B.load(case)
    return d['lower2'], out, ring[:, 1], ring[:, 2], o16, d['lower1'], d['lower2_stable']


def main():
    seen = collections.defaultdict(list)
    for case in PHASES:
        h, m, pre, rs, o16, w16, st = frames(case)
        bad = [i for i in range(1, len(h)) if h[i] != m[i]]          # frame 0: the phase is set mid-frame (LA32SIM_SKIP)
        print(f'{case}: {len(h) - 1 - len(bad)} / {len(h) - 1} ring words exact; off: ' +
              ', '.join(f'frame {i} bench {h[i]} model {m[i]} (pre {pre[i]}, operand {rs[i]}, bus word stable {bool(st[i])})' for i in bad))
        for i in range(1, len(h)): seen[(int(pre[i]), int(rs[i]))].append((case, i, int(h[i])))
        # the operand of frame 466 is p16's output of frame 465; its own word (pan 7 = 127/128, rounded) fixes it
        if case == 'r_ss2':
            i = 465
            print(f'  partner p16 at frame {i}: model output {o16[i]}, bench word {w16[i]}; words for output v - 1, v, v + 1: '
                  + ', '.join(str((v * 127 >> 7) + (v * 127 >> 6 & 1)) for v in (o16[i] - 1, o16[i], o16[i] + 1)))
    amb = {k: v for k, v in seen.items() if len({x[2] for x in v}) > 1}
    for k, v in amb.items():
        print(f'operands pre {k[0]}, partner {k[1]}: ' + ', '.join(f'{c} frame {i} -> {w}' for c, i, w in v))
    print('the bench word is a function of the ring operands' if not amb else
          f'NOT a function of the operands in {len(amb)} pair(s): the odd frame is a one-off on the chip / bus, not a product rule')
    return amb


if __name__ == '__main__':
    main()
