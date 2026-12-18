# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Integer arithmetic of the chorus chip (MB87137), checked against the bench captures made through the monitor EPROM
(chbench.py / chcap.py; data: the capture set 2026-11-13/chorus, *.json, docs/mb87137.md "Bench through the monitor").
Every product is F(c, y) = floor(c * y / 2048) with a 12-bit two's-complement coefficient; "unity" is 0x7FF."""
import collections, json, os
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'assets', 'captures', '2026-11-13', 'chorus')
F = lambda c, y: (c * y) >> 11
sg = lambda v: v - 4096 if v & 0x800 else v


def tap(near, far, w=0, g=2047):
    """a delay tap: two truncated products with the weights ~w and w (11 bits, w in steps of 8), then the tremolo gain g
    (0x7FF at depth 0). E tap: near = first read word, F tap: near = second read word."""
    return F(g, F(2047 - w, near) + F(w, far))


def block1(C, D, e1, f1, wE=0, wF=0, gE=2047, gF=2047):
    """S1 = block 1's feed into line 2; the C product passes one more unity stage"""
    return F(2047, F(C, tap(e1[0], e1[1], wE, gE))) + F(D, tap(f1[1], f1[0], wF, gF))


def block2(C, D, e2, f2):
    return F(C, tap(e2[0], e2[1])) + F(D, tap(f2[1], f2[0]))


def captures(fr):
    out, cur = [], []
    for f in fr:
        if cur and f['k'] <= cur[-1]['k']:
            out.append(cur); cur = []
        cur.append(f)
    return out + [cur]


def best(fr, pred, rng):
    sc = lambda p: sum(pred(f, p) for f in fr)
    p = max(rng, key=sc)
    return p, sc(p)


def main():
    L = lambda n: json.load(open(os.path.join(DATA, n + '.json')))
    B = L('B'); n = ok = 0
    for k, fr in B.items():
        c = sg(int(k[1:], 16))
        for f in fr:
            n += 1; ok += f['w2'] == (block1(c, 0, f['e1'], f['f1']) if k[0] == 'C' else block1(0, c, f['e1'], f['f1']))
    print(f'block feed, C or D alone, 18 values each (line 2 = S1):                 {ok}/{n}')
    J = L('J'); n = ok = 0; ws = []
    for k, fr in J.items():
        w, s = best(fr, lambda f, w: f['w2'] == block1(0, -2048, f['e1'], f['f1'], wF=w), range(0, 2048, 8))
        n += len(fr); ok += s; ws.append(w)
    print(f'F tap interpolation, 18 depths at a frozen LFO phase (one weight each):  {ok}/{n}   weights {ws}')
    K = L('K'); n = ok = 0; gs = {}
    for k, d in K.items():
        fr = d['frames']
        if k.startswith('E_'): p, s = best(fr, lambda f, w: f['w2'] == block1(-2048, 0, f['e1'], f['f1'], wE=w), range(0, 2048, 8))
        elif k.startswith('T_95_') or k.startswith('T_94D'): p, s = best(fr, lambda f, g: f['w2'] == block1(0, -2048, f['e1'], f['f1'], gF=g), range(2048))
        else: p, s = best(fr, lambda f, g: f['w2'] == block1(-2048, 0, f['e1'], f['f1'], gE=g), range(2048))
        n += len(fr); ok += s; gs[k] = p
    print(f'E tap interpolation and tremolo gains (one weight / gain per setting):   {ok}/{n}')
    print('   ', ' '.join(f'{k}:{v}' for k, v in gs.items()))
    Lq = L('L'); n = ok = 0
    for k, d in Lq.items():
        if k.startswith('c_DF'):
            c = sg(d['regs']['DF'])
            for f in d['frames']: n += 1; ok += f['w2'] == F(c, -f['w1'])
    print(f'DF path, 9 values (line 2 = F(DF, v\'), v\' = -line 1):                    {ok}/{n}')
    N = L('N'); n = ok = 0
    for k, d in N.items():
        da, bd, bc = sg(d['regs']['DA']), sg(d['regs'].get('BD', 0)), sg(d['regs'].get('BC', 0))
        for c in captures(d['frames']):
            for p, f in zip(c, c[1:]):
                n += 1; ok += (f['w1'] - (-F(da, block2(bc, bd, f['e2'], f['f2']))) - p['x6']) % 64 == 0
    print(f'feedback, 21 settings (line 1 = x - F(DA, S2), input known modulo 64):   {ok}/{n}')


if __name__ == '__main__':
    main()
