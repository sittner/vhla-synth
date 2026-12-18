# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Chorus arithmetic from the DAC bus (docs/mb87137.md): chorus input = Y3b (upper tone), chorus output recovered exactly from the
DAC words (return = output x 256 + 255 at c21/c61 in the dry sums; needs the lower tone off and dry level 0).
The output is the value whose DAC word under the reverb chip's exact output rule (docs/mb87126.md "DAC output"; dacround.py)
equals the captured 20-bit word: W = P(c21, 256 out + 255), S = P(c76, W), DAC = (P(c01, S) >> 8) << 4 | (P(c79, S) >> 8) & 15
(L; R with c61 / c36 / c41 / c39).  The nearest integer of the linear inverse, which takes the nibble as part of one
product, is off by one in the frames where the second product's rounding moves the nibble (the Dimension
"misses", docs/mb87137.md "Open").  `python3 chorusexact.py` checks the inversion on the U_dimU captures."""
import json, sys, os, numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import reverbprog as rp, dacbus


def product(w, x):
    """the reverb chip's product (P of docs/mb87126.md: floor, +1 also for exact negative products) of coefficient word w and x"""
    w &= 0x3fff; e = w >> 12 & 3; m = w & 0xfff; m = m - 4096 if m & 0x800 else m
    q = np.asarray(x, dtype=np.int64) * m * (1 << (2 * e))
    return (q >> 13) + (q < 0)


def dac_word(T, out, side):
    """20-bit DAC word (signed) for chorus output(s) `out` on side 'L' (LOWER) or 'R' (UPPER), program words T"""
    c21, c76, cv, cn = (0x21, 0x76, 0x01, 0x79) if side == 'L' else (0x61, 0x36, 0x41, 0x39)
    S = product(T[c76], product(T[c21], 256 * np.asarray(out, dtype=np.int64) + 255))
    return ((product(T[cv], S) >> 8) << 4) | ((product(T[cn], S) >> 8) & 15)


def invert(T, d, side, lin):
    """chorus outputs whose DAC word is d: the exact one near the linear estimate lin (None where no value gives d)"""
    out = np.array(lin, dtype=np.int64); bad = np.ones(len(d), bool)
    for o in (0, -1, 1, -2, 2):
        hit = bad & (dac_word(T, lin + o, side) == d)
        out[hit] = lin[hit] + o; bad &= ~hit
    return out, bad


def chorus_out(prog, pattern, stats=None):
    """[(x, L, R)] per window; stats (dict, optional) gets the number of frames whose word no output explains and how many the
    linear inverse had wrong"""
    T = {int(k, 16): v[1] for k, v in json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), prog))).items()}
    c = lambda s: rp.coef(T[s] & 0x3fff)
    res = []
    for a in dacbus.load(pattern).values():
        Ll = np.round((a[:, 0] * 16 / (c(0x01) * c(0x76)) / c(0x21) - 255) / 256).astype(np.int64)
        Rl = np.round((a[:, 1] * 16 / (c(0x01) * c(0x36)) / c(0x61) - 255) / 256).astype(np.int64)
        L, bl = invert(T, a[:, 0].astype(np.int64), 'L', Ll)
        R, br = invert(T, a[:, 1].astype(np.int64), 'R', Rl)
        if stats is not None:
            stats['frames'] = stats.get('frames', 0) + 2 * len(L)
            stats['unexplained'] = stats.get('unexplained', 0) + int(bl.sum() + br.sum())
            stats['linear_wrong'] = stats.get('linear_wrong', 0) + int(np.sum((L != Ll) & ~bl) + np.sum((R != Rl) & ~br))
        res.append((a[:, 3].astype(np.int64), L, R))
    return res


RND = {
    'floor':      lambda q, s: q >> s,
    'trunc0':     lambda q, s: np.where(q < 0, -((-q) >> s), q >> s),
    'round':      lambda q, s: (q + (1 << (s - 1))) >> s,
    'floor+neg':  lambda q, s: (q >> s) + (q < 0),
}


if __name__ == '__main__':
    st = {}
    chorus_out('dac_dimU_program.json', 'U_dimU_*.pkl', st)
    print(f"U_dimU: {st['frames'] - st['unexplained']} / {st['frames']} output words explained by an integer chorus output; "
          f"the linear inverse had {st['linear_wrong']} of them wrong")
    sys.exit(1 if st['unexplained'] else 0)
