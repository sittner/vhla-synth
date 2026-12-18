# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Combined probing (docs/mb87137.md): D0-D7 = chorus SRAM I/O1-8, D8 = /CS1, D9 = /WE, D10-D15 = DAC bus DC0-DC5. Per frame:
the 40 SRAM cycles (16-bit words, big-endian, line/byte from the fixed cycle order) and the low 6 bits of the chorus input (Y3b slot)."""
import numpy as np, pickle, glob, os
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'assets', 'captures', '2026-11-12', 'combo')
READ_LINES = [3] * 8 + [1] * 8 + [2] * 8 + [0] * 8          # read cycles 0-31: lines 3, 1, 2, 0, each 4 words (hi, lo)
WRITE_LINES = [2, 2, 3, 3, 0, 0, 1, 1]                       # write cycles 32-39
DRIFT = 0.26e-9
def frames(v, xi, xo, sync, back=2):
    cs, we = (v >> 8) & 1, (v >> 9) & 1
    f = np.flatnonzero(np.diff(cs.astype(int)) == -1) + 1; r = np.flatnonzero(np.diff(cs.astype(int)) == 1) + 1
    cyc = {}
    for i in f:
        e = r[r > i]
        if not len(e): break
        e = e[0]; t = i * xi + xo; k = np.searchsorted(sync, t) - 1
        if k < 0 or k >= len(sync) - 1: continue
        cyc.setdefault(k, []).append(('W' if we[i:e].min() == 0 else 'R', int(v[max(i, e - back)] & 255)))
    out = {}
    for k, c in cyc.items():
        if len(c) != 40 or [op for op, _ in c] != ['R'] * 32 + ['W'] * 8: continue
        b = [d for _, d in c]
        w16 = lambda h, l: ((h << 8 | l) ^ 0x8000) - 0x8000
        reads = {ln: [w16(b[8 * j + 2 * q], b[8 * j + 2 * q + 1]) for q in range(4)] for j, ln in enumerate([3, 1, 2, 0])}
        writes = {ln: w16(b[32 + 2 * j], b[33 + 2 * j]) for j, ln in enumerate([2, 3, 0, 1])}
        # chorus input low 6 bits: Y3b slot (30.0-31.25 us), majority inside
        i0 = int(np.ceil((sync[k] + k * DRIFT + 30.2e-6 - xo) / xi)); i1 = int(np.floor((sync[k] + k * DRIFT + 31.05e-6 - xo) / xi))
        if i0 < 0 or i1 >= len(v): continue
        vals, cnt = np.unique((v[i0:i1 + 1] >> 10) & 63, return_counts=True)
        out[k] = dict(reads=reads, writes=writes, x6=int(vals[np.argmax(cnt)]))
    return out
def load(pattern):
    return {os.path.basename(f)[:-4]: frames(*pickle.load(open(f, 'rb'))) for f in sorted(glob.glob(os.path.join(DATA, pattern)))}
