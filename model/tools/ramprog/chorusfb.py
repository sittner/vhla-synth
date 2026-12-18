# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Chorus line-input arithmetic, exact, from the combined SRAM + input probing (docs/mb87137.md, "Exact feedback product").
Data: the capture set 2026-11-12/combo (K_dim_* Dimension, K_fl2_* Flanger 1, K_fl3_* Flanger 2; decoder combo.py).

  tap(x) = x + 2 * ~(x >> 11)                       x - x/1024 from an inverted copy of x with its low 11 bits dropped
  P(c, t) = ceil(c * t / 2048)                      the product rounds up
  w1 = input + P(DA, tap(e2))                       feedback (line 1 input), 1830 / 1830 frames
  w2 = 2 * floor(e1 / 2) + 2 * ~(e1 >> 11) + ~(e1 >> 12) - P(DF, w1)      Flanger 2 (C = D = 0x400, e1 = f1, DF = 0xC00), 600 / 600;
                                                    only the sum of the C and D products is known (see the doc)
  out = p + ~(p >> 11), p = floor(G * tap(t) / 2048)                      output gains (Dimension, exact input / output from the
                                                    DAC bus, chorusexact.py): R 2612 / 2616, L 2612 / 2616 frames
                                                    (with the exact output recovery; the integer model mb87137int has all, chdim.py)
"""
import numpy as np, combo

SETS = {'Dimension': ('K_dim_*.pkl', 128), 'Flanger 1': ('K_fl2_*.pkl', 1024), 'Flanger 2': ('K_fl3_*.pkl', 768)}
COLS = 'cap k e2 e2n f2o f2 w1 x6 Y e1 e1n f1o f1 W0 W2 W3'.split()


def tap(x):
    return x + 2 * (~(x >> 11))


def P(c, t):
    return -((-c * t) >> 11)


def load(name):
    """rows (COLS): per frame the line-0 reads (block 2: E tap s[D], s[D-1]; F tap s[D+1], s[D]), the line-1 write w1, the low 6
    bits of the chorus input of the frame before, Y = w1 - input (the feedback product; the input is known modulo 64, Y is
    taken as the value nearest to the ideal product), the line-1 reads (block 1) and the other line writes"""
    pat, DA = SETS[name]
    rows = []
    for ci, F in enumerate(combo.load(pat).values()):
        for k in sorted(F):
            if k - 1 not in F:
                continue
            r0, w1, x6 = F[k]['reads'][0], F[k]['writes'][1], F[k - 1]['x6']
            base = (DA * 1023 * r0[0]) >> 21
            d = ((w1 - base) - x6) % 64
            d = d - 64 if d > 32 else d
            rows.append((ci, k, *r0, w1, x6, base + d, *F[k]['reads'][1], *(F[k]['writes'][l] for l in (0, 2, 3))))
    return DA, np.array(rows, dtype=np.int64)


def post(p):
    return p + (~(p >> 11))


def dimension_outputs(start=200):
    """Dimension on the DAC bus (U_dimU_*: lower tone off, dry level 0): the line w1 = input + P(128, tap(w1[n - 16])) simulated
    from the exact input, outputs R (gain register 0x7F0 = 2032, E tap) and L (0x80F = -2033, F tap, one frame later) from
    w1[n - 112]; the first frames are skipped (unknown line contents). Returns (R exact, L exact, frames)."""
    import chorusexact
    nr = nl = n = 0
    for x, L, R in chorusexact.chorus_out('dac_dimU_program.json', 'U_dimU_*.pkl'):
        w = np.zeros(len(x), np.int64)
        for i in range(len(x)):
            w[i] = x[i] + P(128, tap(w[i - 16] if i >= 16 else 0))
        k = np.arange(start, len(w) - 1)
        t = tap(w[k - 115])
        nr += np.sum(post((2032 * t) >> 11) == R[k]); nl += np.sum(post((-2033 * t) >> 11) == L[k + 1]); n += len(k)
    return nr, nl, n


if __name__ == '__main__':
    for name in SETS:
        DA, A = load(name)
        e2, Y = A[:, 2], A[:, 8]
        cands = {'ceil(c tap / 2048)': P(DA, tap(e2)), 'floor(c 1023 x / 2^21)': (DA * 1023 * e2) >> 21,
                 'floor(c tap / 2048)': (DA * tap(e2)) >> 11, 'ceil(c x / 2048), no tap term': P(DA, e2)}
        print(f'{name} (feedback register {DA}, {len(Y)} frames, taps {e2.min()}..{e2.max()})')
        for k, v in cands.items():
            print(f'    {k:32s} {np.sum(v == Y):4d} / {len(Y)}')
    DA, A = load('Flanger 2')
    e1, w1, W0 = A[:, 9], A[:, 6], A[:, 13]
    pred = 2 * (e1 >> 1) + 2 * (~(e1 >> 11)) + (~(e1 >> 12)) - P(-1024, w1)
    print(f'Flanger 2 line-2 input: {np.sum(pred == W0)} / {len(W0)}')
    for name in ('Dimension', 'Flanger 1'):
        DA, A = load(name)
        print(f'{name}: line-2 input = line-1 input in {np.sum(A[:, 13] == A[:, 6])} / {len(A)} frames')
    q = (1024 * tap(e1)) >> 11
    print(f'    the same as floor(C tap / 2048) + post(floor(D tap / 2048)) - P(DF, w1): {np.sum(q + post(q) - P(-1024, w1) == W0)} / {len(W0)}')
    nr, nl, n = dimension_outputs()
    print(f'Dimension outputs (DAC bus): R {nr} / {n}, L {nl} / {n}')
