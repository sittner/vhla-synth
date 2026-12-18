# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Rounding of the reverb chip's DAC output step (docs/mb87126.md, "DAC output rounding"), from the Dimension captures on the DAC
bus (U_dimU_*: lower tone off, dry level 0, reverb balance 0), where the chorus output is known exactly (chorusfb.py):
  W23 / W63 = P(c21 / c61, 256 out + 255)                   dry sum = the chorus return alone (known rule)
  S = P(c76 / c36, W)                                       the output sum (here one term)
  DAC (20 bits) = (P(c01 / c41, S) >> 8) << 4               the 16-bit DAC word: the volume product (c01 LOWER, c41 UPPER)
                  | ((P(c79 / c39, S) >> 8) & 15)           low nibble (IC11): bits 3-0 of a second product's bus word, c79 / c39
                                                             = 16 x the volume (no saturation on this path: the bus word is the
                                                             sign and the low bits); all products with the chip's rule.
                                                             Measured on the DAC bus 2026-11-15 (rvdac.py, docs/mb87126.md "DAC output").
Frames where the chorus output itself is off (chorusfb.py: 6 / 7 of 2616) are left out."""
import json, sys, os, itertools, numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import dacbus
from chorusfb import tap, P, post

T = {int(k, 16): v[1] & 0x3fff for k, v in json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'dac_dimU_program.json'))).items()}


def prod(s, x, rule='rule'):
    w = T[s]; e = w >> 12 & 3; m = w & 0xfff; m = m - 4096 if m & 0x800 else m
    q = x * m * (1 << (2 * e))
    return (q >> 13) + (q < 0) if rule == 'rule' else q >> 13 if rule == 'floor' else -((-q) >> 13)


def data(start=200):
    rows = []
    for a in dacbus.load('U_dimU_*.pkl').values():
        Ld, Ud, x = a[:, 0].astype(np.int64), a[:, 1].astype(np.int64), a[:, 3].astype(np.int64)
        w = np.zeros(len(x), np.int64)
        for i in range(len(x)): w[i] = x[i] + P(128, tap(w[i - 16] if i >= 16 else 0))
        k = np.arange(start, len(w) - 1); t = tap(w[k - 115])
        rows.append(np.stack([post((2032 * t) >> 11), Ud[k], post((-2033 * t) >> 11), Ld[k + 1]], 1))
    return np.concatenate(rows).T


if __name__ == '__main__':
    oR, Ud, oL, Ld = data()
    allok = True
    for nm, o, d, c21, c76, cn, cv in (('UPPER (R)', oR, Ud, 0x61, 0x36, 0x39, 0x41), ('LOWER (L)', oL, Ld, 0x21, 0x76, 0x79, 0x01)):
        W = prod(c21, 256 * o + 255)
        S = prod(c76, W)
        dac = ((prod(cv, S) >> 8) << 4) | ((prod(cn, S) >> 8) & 15)
        ok = np.abs(dac - d) < 8                                        # frames with the right chorus output (1 chorus LSB = 24.6 DAC LSB)
        r = (dac - d)[ok]
        print(f'{nm}: {ok.sum()} frames; word from c{cv:02X}, nibble from c{cn:02X}: {np.sum(r == 0)} / {ok.sum()}')
        allok &= bool(np.all(r == 0))
        for r2, r3 in itertools.product(('floor', 'rule', 'ceil'), repeat=2):
            S2 = prod(c76, W, r2)
            r = ((((prod(cv, S2, r3) >> 8) << 4) | ((prod(cn, S2, r3) >> 8) & 15)) - d)[ok]
            print(f'    c{c76:02X} product {r2:5s}, volume products {r3:5s}: {np.sum(r == 0)} / {ok.sum()}')
        r = ((prod(cn, S) >> 8) - d)[ok]
        print(f'    (one-product reading P(c{cn:02X}, S) >> 8, wrong on the bench: {np.sum(r == 0)} / {ok.sum()})')
    sys.exit(0 if allok else 1)
