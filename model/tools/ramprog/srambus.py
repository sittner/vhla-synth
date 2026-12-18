# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Chorus SRAM data probing (IC7 HM6264; docs/mb87137.md): D0 /WE, D1 /OE, D2 /CS1, D3-D7 = A0-A4, D8-D15 = I/O1-I/O8.
Per memory cycle (a /OE or /WE low pulse): time after the sync edge, op, A0-A4, data byte (sampled just before the strobe rises)."""
import numpy as np, pickle, glob, os
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'assets', 'captures', '2026-11-12', 'sram')
def cycles(v, xi, xo, sync, back=1):
    """cycles delimited by /CS1 low pulses (/OE and /WE are held over bursts); op = W if /WE is low inside the pulse"""
    we, cs = v & 1, (v >> 2) & 1
    f = np.flatnonzero(np.diff(cs.astype(int)) == -1) + 1; r = np.flatnonzero(np.diff(cs.astype(int)) == 1) + 1
    out = []
    for i in f:
        e = r[r > i]
        if not len(e): break
        e = e[0]; j = max(i, e - back)
        t = i * xi + xo; k = np.searchsorted(sync, t) - 1
        if k < 0 or k >= len(sync) - 1: continue
        op = 'W' if we[i:e].min() == 0 else 'R'
        out.append((k, t - sync[k], op, int((v[j] >> 3) & 31), int((v[j] >> 8) & 255)))
    return out
def frames(v, xi, xo, sync, back=1):
    """{frame: list of (t_in_frame, op, a0_4, byte)} for complete frames (40 cycles)"""
    fr = {}
    for k, t, op, a, d in cycles(v, xi, xo, sync, back): fr.setdefault(k, []).append((t, op, a, d))
    return {k: c for k, c in fr.items() if len(c) == 40}
