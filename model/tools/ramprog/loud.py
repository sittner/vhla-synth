# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The probe layout of the loud DRAM captures: D0-D3 = IC2 (bits 16-19), D4-D7 = IC4 (8-11), D8 = IC1 DQ4 (sign, offset binary),
D9-D11 = IC5 DQ2-DQ4 (5-7), D12-D15 = IC3 (12-15). Values are signed, bits 4..0 unknown (reported as 0)."""
import numpy as np, glob, os, pickle, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import mso
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'assets', 'captures', '2026-11-12', 'dram')
def value(x):
    b19_16 = x & 15; b11_8 = (x >> 4) & 15; sign = (x >> 8) & 1; b7_5 = (x >> 9) & 7; b15_12 = (x >> 12) & 15
    u = (b19_16 << 16) | (b15_12 << 12) | (b11_8 << 8) | (b7_5 << 5)
    return u if sign else u - (1 << 20)
def value24(x):
    """high-bits layout (the captures of 2026-11-13): as above, but D9-D11 = IC1 DQ1-DQ3 = bits 20-22; 24-bit two's complement, bit 23 = NOT D8;
    bits 7..0 unknown (reported as 0)"""
    u = (x & 15) << 16 | ((x >> 12) & 15) << 12 | ((x >> 4) & 15) << 8 | ((x >> 9) & 7) << 20 | (((x >> 8) & 1) ^ 1) << 23
    return u - (1 << 24) if u & (1 << 23) else u
def load(pattern):
    out = {}
    for f in sorted(glob.glob(os.path.join(DATA, pattern))):
        d = mso.dram_data_sf(*pickle.load(open(f, 'rb')))
        a = np.full((64, 128), np.nan)
        for (k, s), x in d.items(): a[k, s] = value(x)
        out[os.path.basename(f)[:-4]] = a[:63]
    return out
