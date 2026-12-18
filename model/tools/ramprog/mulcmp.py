# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Chorus multiplier candidates against exact products from the combined SRAM + input probing (docs/mb87137.md)."""
import numpy as np, combo
def dataset(pattern, DA):
    E=[];Y=[]
    for F in combo.load(pattern).values():
        for k in F:
            if k-1 not in F: continue
            e2=F[k]['reads'][0][0]; w1=F[k]['writes'][1]; x6=F[k-1]['x6']
            a=(DA*e2)>>11; d=((w1-a)-x6)%64; d=d-64 if d>32 else d
            E.append(e2); Y.append(a+d)
    return np.array(E,np.int64), np.array(Y,np.int64)
def sbits(c, n=12):
    return [(c >> i) & 1 for i in range(n)]          # two's complement bits, bit 11 = sign (weight -2048)
# candidates: f(c, x) -> product in units of the data LSB (coefficient scale 1/2048)
def exact_floor(c, x): return (c * x) >> 11
def exact_trunc0(c, x): return np.where(c * x < 0, -((-(c * x)) >> 11), (c * x) >> 11)
def lsb_first(c, x, onesc=False):
    """shift-and-add, coefficient LSB first: acc = (acc + b_i x) >> 1 for i = 0..10, then the sign bit subtracts x"""
    acc = np.zeros_like(x)
    for i, b in enumerate(sbits(c)[:11]):
        acc = (acc + (x if b else 0)) >> 1
    if (c >> 11) & 1:
        acc = acc + (~x if onesc else -x)
    return acc
def msb_first(c, x, onesc=False):
    """data shifted right per coefficient bit, each partial product truncated: sum floor(x / 2^(11 - i))"""
    acc = np.zeros_like(x)
    for i, b in enumerate(sbits(c)[:11]):
        if b: acc = acc + (x >> (11 - i))
    if (c >> 11) & 1:
        acc = acc + (~x if onesc else -x)
    return acc
def onesc_data(f):
    """negative data handled as one's complement magnitude: |x| = ~x, result negated by inversion"""
    def g(c, x):
        mag = np.where(x < 0, ~x, x); r = f(c, mag)
        return np.where(x < 0, ~r, r)
    return g
def booth4(c, x, onesc=True):
    """radix-4 Booth on the coefficient, partial products x * {0, +-1, +-2} << 2j, negatives by inversion (no +1), then >> 11"""
    cc = c - 4096 if c & 0x800 else c
    bits = [0] + [(cc >> i) & 1 for i in range(12)]
    acc = np.zeros_like(x)
    for j in range(6):
        b0, b1, b2 = bits[2 * j], bits[2 * j + 1], bits[2 * j + 2]
        d = b0 + b1 - 2 * b2
        if d == 0: continue
        pp = x * abs(d)
        pp = (~pp if onesc else -pp) if d < 0 else pp
        acc = acc + (pp << (2 * j))
    return acc >> 11
CANDS = {
    'exact floor': exact_floor, 'exact toward zero': exact_trunc0,
    'LSB-first shift-add': lsb_first, 'LSB-first, one\'s-compl. sign': lambda c, x: lsb_first(c, x, True),
    'MSB-first shift-add': msb_first, 'MSB-first, one\'s-compl. sign': lambda c, x: msb_first(c, x, True),
    'one\'s-compl. data + LSB-first': onesc_data(lsb_first), 'one\'s-compl. data + MSB-first': onesc_data(msb_first),
    'one\'s-compl. data + floor': onesc_data(exact_floor),
    'Booth-4, one\'s-compl. pp': booth4, 'Booth-4, two\'s-compl. pp': lambda c, x: booth4(c, x, False),
}
if __name__ == '__main__':
    sets = {'Dimension fb 128': ('K_dim_*.pkl', 128), 'Flanger 1 fb 1024': ('K_fl2_*.pkl', 1024), 'Flanger 2 fb 768': ('K_fl3_*.pkl', 768)}
    D = {k: (c, *dataset(p, c)) for k, (p, c) in sets.items()}
    print(f'{"candidate":34s}' + ''.join(f'{k:>20s}' for k in D))
    for name, f in CANDS.items():
        row = []
        for k, (c, x, y) in D.items():
            p = f(c, x); off = np.bincount((y - p - y.min() + p.max() + 10).astype(int)).argmax() - (-y.min() + p.max() + 10)
            row.append(f'{np.mean(p == y):6.3f} ({np.mean(p + off == y):.3f}{off:+d})')
        print(f'{name:34s}' + ''.join(f'{r:>20s}' for r in row))
