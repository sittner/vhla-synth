# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Chorus output stage, integer model against the DAC-bus bench captures of 2026-11-14 (chdac.py; docs/mb87137.md, "Output stage").
   tap    = F(g, F(~w, a) + F(w, b))                 as in chorusint.py (w = 0, g = 0x7FF: two unity stages)
   out L  = U(F(+8, tapE1) + F(+9, tapF1) + F(+8', tapE2) + F(+9', tapF2) + F(D1, x upper) + F(D0, x lower))    both tones summed
   out R  = U(F(+A, tapE1) + F(+B, tapF1) + ...                           + F(D2, x upper) + F(D3, x lower))
   F(c, y) = floor(c y / 2048), U = F(0x7FF, .): one unity stage after the sum of all terms of both tones (the output tremolo
   C0 / C1 / C4 / C5 at depth 0: chout.py; og = its gains).
   The output sums and the line inputs saturate at 16 bits (-32768 / 32767) before U resp. the write.
Every tone has all four gains (E / F tap to L / R); the firmware uses +9 / +A for the upper and +8 / +B for the lower tone.
The DAC word shows out + 1 for negative values (the reverb chip's product rule on the way to the DAC).  python3 chdacint.py"""
import json, os, sys
import numpy as np
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'assets', 'captures', '2026-11-14', 'chorus')
U = 2047
F = lambda c, y: (c * y) >> 11
sg = lambda v: v - 4096 if v & 0x800 else v
BASE = {0xD4: 0x800, 0xD6: 0x800, 0xDC: 0x800, 0xDD: 0x800, 0x9E: 0xFF0, 0x9F: 0xFE0, 0xBE: 0xFF0, 0xBF: 0xFE0,
        0x8E: 0xFF0, 0x8F: 0xFE0, 0xAE: 0xFF0, 0xAF: 0xFE0}
K0 = 50                                         # frames at the start of a window whose line contents are not in the window


def sh(v, d):
    o = np.zeros_like(v)
    if d >= 0: o[d:] = v[:len(v) - d]
    else: o[:d] = v[-d:]
    return o


def tap(line, delay, w=0, g=U, far=1):
    """delay in frames to the output; far = +1 / -1: the neighbour sample that gets the weight w"""
    return F(g, F(U - w, sh(line, delay)) + F(w, sh(line, delay + far)))


def sat(v):
    return np.clip(v, -32768, 32767)


def model(regs, xl, xu, mod=None, feed=0, og=(U, U)):
    """(L, R) per frame for the settings used on the bench (no feedback, DA / D8 = 0: closed loops are checked with the per-sample model mb87137int.py).
    mod: {(block base, 'E' / 'F'): dict(w=, g=, far=)} for the frozen-LFO experiments; feed = extra delay of the block-feed taps"""
    r = {**BASE, **regs}
    g = lambda a: sg(r.get(a, 0))
    mod = mod or {}
    L = R = 0
    for b1, b2, v, d1, d2, dA, dB, lat in ((0x90, 0xB0, F(g(0xD6), xu) + F(g(0xD7), sh(xl, -1)), 0xDD, 0xDF, 0xD1, 0xD2, 0),
                                          (0x80, 0xA0, F(g(0xD4), sh(xl, -1)) + F(g(0xD5), xu), 0xDC, 0xDE, 0xD0, 0xD3, -1)):
        v = sat(v)
        line1 = sat(F(g(d1), v))
        s1 = F(U, F(g(b1 + 12), tap(line1, 4096 - r[b1 + 14] + feed))) + F(g(b1 + 13), tap(line1, 4096 - r[b1 + 15] + feed))
        line2 = sat(F(g(d2), v) + s1)
        for b, line in ((b1, line1), (b2, line2)):
            tE = tap(line, 4096 - r[b + 14] + 3, **mod.get((b, 'E'), {}))
            tF = tap(line, 4096 - r[b + 15] + 3, **mod.get((b, 'F'), {}))
            L = L + F(g(b + 8), tE) + F(g(b + 9), tF)
            R = R + F(g(b + 10), tE) + F(g(b + 11), tF)
        x = xu if lat == 0 else sh(xl, -1)
        L = L + F(g(dA), sh(x, 3))
        R = R + F(g(dB), sh(x, 3))
    return sh(F(og[0], sat(L)), 1), F(og[1], sat(R))


def dac(o):
    return o + (o < 0)


def load(name):
    return [({int(k, 16): v for k, v in s['regs'].items()}, [np.array(w, np.int64) for w in s['win']])
            for s in json.load(open(os.path.join(OUT, name + '.json')))]


def score(regs, a, mod=None):
    L, R = model(regs, a[:, 0], a[:, 1], mod)
    return int(np.sum((dac(L) == a[:, 2])[K0:-1])), int(np.sum((dac(R) == a[:, 3])[K0:-1])), len(a) - K0 - 1


def main():
    tot = ok = 0
    for name, what in (('A', 'block 1 gains +8..+B'), ('B', 'block 2 gains'), ('C', 'sums of two blocks'), ('D', 'D0-D3'),
                       ('E', 'lower tone (fed from the upper input through D5)'), ('V', 'both tones at once'),
                       ('S12', 'saturation, input x 7.6'), ('S16', 'saturation, input x 10')):
        n = k = 0
        for regs, wins in load(name):
            for a in wins:
                l, r, m = score(regs, a)
                k += l + r; n += 2 * m
                if l + r != 2 * m: print('   ', {f'{q:02X}': f'{v:03X}' for q, v in regs.items()}, l, r, m)
        print(f'{what}: {k} / {n}')
        tot += n; ok += k
    # frozen LFOs: one gain (tremolo) or one weight (delay LFO) per setting and tap, fitted
    n = k = 0
    for regs, wins in load('T'):
        if 0x94 in regs or 0x95 in regs:
            ty, cands = ('E' if 0x94 in regs else 'F'), [dict(g=g) for g in range(0, 2048)]
        else:
            ty, cands = None, [dict(w=w, far=f) for w in range(0, 2048, 8) for f in (1, -1)]
        best = {}
        for c in cands:
            mod = {(0x90, t): c for t in ((ty,) if ty else ('E', 'F'))}
            if not ty: mod[(0x90, 'F')] = dict(w=c['w'], far=-c['far'])
            sc = sum(sum(score(regs, a, mod)[:2]) for a in wins)
            if sc > best.get('sc', -1): best = dict(sc=sc, c=c)
        m = sum(2 * score(regs, a)[2] for a in wins)
        print('   ', {f'{q:02X}': f'{v:03X}' for q, v in regs.items()}, best['c'], f"{best['sc']} / {m}")
        k += best['sc']; n += m
    print(f'frozen tremolo / delay LFO: {k} / {n}')
    tot += n; ok += k
    # closed loops (feedback, block feeds, delays 1-7 so that the unknown line contents decay inside the window): per-sample model
    import mb87137int as M
    n = k = 0
    for regs, wins in load('W3')[:5]:
        for a in wins:
            ch = M.Chorus()
            for q, v in {**BASE, **regs}.items(): ch.reg[q] = v
            xl = sh(a[:, 0], -1)
            o = np.array([ch.sample(int(a[i, 1]), int(xl[i])) for i in range(len(a))])
            k += int(np.sum((dac(o[:, 0]) == a[:, 2])[80:-1])) + int(np.sum((dac(o[:, 1]) == a[:, 3])[80:-1])); n += 2 * (len(a) - 81)
    print(f'closed loops (feedback DA, block feeds C / D, DF), per-sample model: {k} / {n}')
    tot += n; ok += k
    print(f'total {ok} / {tot}')
    return tot - ok <= 2


if __name__ == '__main__':
    sys.exit(0 if main() else 1)
