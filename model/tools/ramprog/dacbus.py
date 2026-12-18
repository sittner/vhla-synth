# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""DAC bus (IC10 PCM54 inputs, D0-D15 = DC0-DC15; docs/mb87126.md "DAC bus"): per frame the six bus words at fixed offsets after the
32 kHz sync (pass A timing, measured 2026-11-12): LOWER = 16-bit word in the Y1 window + low nibble latched at Y0a, UPPER likewise (Y2, Y0b),
and the two Y3 words. 20-bit outputs as (word << 4 | nibble), offset binary converted to signed. The nibble slots carry whole
16-bit words (a second product of the output sum, 16 x the volume: docs/mb87126.md "DAC output"); IC11 takes their bits 3-0."""
import numpy as np, pickle, glob, os
SLOTS = {'nibL': 0.81e-6, 'L16': 8.7e-6, 'y3a': 14.95e-6, 'nibU': 16.44e-6, 'U16': 24.4e-6, 'y3b': 30.6e-6}
DRIFT = 0.26e-9
BOUNDS = {'nibL': (0.0, 1.25e-6), 'L16': (1.25e-6, 14.5e-6), 'y3a': (14.5e-6, 15.5e-6), 'nibU': (15.5e-6, 16.75e-6),
          'U16': (16.75e-6, 30.0e-6), 'y3b': (30.0e-6, 31.25e-6)}
def words_robust(v, xi, xo, sync, margin=0.2e-6):
    """for coarse sampling (long windows): per frame and slot the most frequent value inside the slot, margin from its edges"""
    out = []
    for k in range(len(sync) - 1):
        w = {}
        for name, (a, b) in BOUNDS.items():
            i0 = int(np.ceil((sync[k] + k * DRIFT + a + margin - xo) / xi)); i1 = int(np.floor((sync[k] + k * DRIFT + b - margin - xo) / xi))
            if i0 < 0 or i1 >= len(v) or i1 < i0: break
            vals, cnt = np.unique(v[i0:i1 + 1], return_counts=True)
            w[name] = int(vals[np.argmax(cnt)])
        else:
            out.append(w)
    return out
def words(v, xi, xo, sync):
    if xi > 50e-9:
        return words_robust(v, xi, xo, sync)
    out = []
    for k in range(len(sync) - 1):
        w = {}
        for name, off in SLOTS.items():
            i = int(round((sync[k] + k * DRIFT + off - xo) / xi))
            if not 0 <= i < len(v): break
            w[name] = int(v[i])
        else:
            out.append(w)
    return out
def signed16(x): return x - 0x8000          # offset binary
def outputs(w):
    """(LOWER, UPPER) as signed 20-bit values, (Y3a, Y3b) as signed 16-bit"""
    L = (signed16(w['L16']) << 4) | (w['nibL'] & 15)
    U = (signed16(w['U16']) << 4) | (w['nibU'] & 15)
    return L, U, signed16(w['y3a']), signed16(w['y3b'])
def load(pattern, d=os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'assets', 'captures', '2026-11-12', 'dac')):
    res = {}
    for f in sorted(glob.glob(os.path.join(d, pattern))):
        res[os.path.basename(f)[:-4]] = np.array([outputs(w) for w in words(*pickle.load(open(f, 'rb')))])
    return res
