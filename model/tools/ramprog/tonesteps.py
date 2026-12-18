# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reverb chip steps 13 / 53 (docs/mb87126.md, "Steps 13 / 53: the second partial of each tone"), from the DRAM data sets of verify.py:
  W13 = P(c10, 256 s + 255)            lower partial 2 alone      W53 = P(c50, 256 s + 255)            upper partial 2 alone
  R2E[k] = W13[k - 1], R6E[k] = W53[k - 1]                          (read back one frame later)
  W33 = R2E + P(c30, 256 s + 255)      lower tone input           W73 = R6E + P(c70, 256 s + 255)      upper tone input
s = an integer LA32 sample; P = the chip's product rule."""
import numpy as np, arith, verify, warnings
warnings.filterwarnings('ignore')

if __name__ == '__main__':
    tot = {}
    def add(k, ok, n): tot.setdefault(k, [0, 0]); tot[k][0] += int(ok); tot[k][1] += int(n)
    for name, (tf, pat) in verify.SETS.items():
        T = verify.tab(tf)
        def t(x, cs): m, e = verify.cw(T, cs); return verify.rule(x * m * (1 << (2 * e)))
        def isprod(v, cs):                      # v == P(c, 256 s + 255) for an integer s
            m, e = verify.cw(T, cs); s0 = int(round((v * 8192 / (m * (1 << (2 * e))) - 255) / 256))
            return any(t(np.int64(256 * s + 255), cs) == v for s in (s0 - 1, s0, s0 + 1))
        for a in arith.load(pat).values():
            a = a.astype(np.int64)
            for ws, r, w, cs, cw_ in ((0x13, 0x2E, 0x33, 0x10, 0x30), (0x53, 0x6E, 0x73, 0x50, 0x70)):
                add(f'R{r:02X}[k] = W{ws:02X}[k-1]', np.sum(a[1:, r] == a[:-1, ws]), len(a) - 1)
                add(f'W{ws:02X} = P(c{cs:02X}, 256 s + 255)', sum(isprod(v, cs) for v in a[:, ws]), len(a))
                add(f'W{w:02X} - R{r:02X} = P(c{cw_:02X}, 256 s + 255)', sum(isprod(v, cw_) for v in a[:, w] - a[:, r]), len(a))
                k = np.flatnonzero(a[1:, ws] != a[:-1, ws]) + 1          # frames that tell the two pairings apart
                add(f'  where W{ws:02X} changed: W{w:02X} - R{r:02X} (previous frame) is one product', sum(isprod(a[i, w] - a[i, r], cw_) for i in k), len(k))
                add(f'  where W{ws:02X} changed: W{w:02X} - W{ws:02X} (same frame) is one product', sum(isprod(a[i, w] - a[i, ws], cw_) for i in k), len(k))
    for k, (ok, n) in tot.items(): print(f'{k:72s} {ok} / {n}')
