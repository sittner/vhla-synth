# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Chorus bench captures in the combined probe layout (combo.py): 1 ms windows at 8 ns from the MSO, stored as pickles
(v, xi, xo, sync) under the capture set <date>/chorus (the stored captures).   python3 chcap.py NAME [count]"""
import os, sys, pickle, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import mso, combo
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import need  # noqa: E402  the inputs' places (docs/checks.md)
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', need.path('captures', '2026-11-13/chorus'))


def grab(m, name, n=1, quiet=False):
    res = []
    for i in range(n):
        c = m.capture()
        f = os.path.join(OUT, f'{name}_{i:02d}.pkl')
        pickle.dump(c, open(f, 'wb'))
        fr = combo.frames(*c)
        res.append(fr)
        if not quiet:
            print(f'{os.path.basename(f)}: {len(c[0])} samples at {c[1] * 1e9:.1f} ns, {len(fr)} frames decoded')
    return res


def scope():
    m = mso.MSO()
    m.setup(scale=100e-6, pos=490e-6)
    m.w(':ACQuire:MODE RTIMe')
    return m


if __name__ == '__main__':
    m = scope()
    fr = grab(m, sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1)
    for k in sorted(fr[-1])[:6]:
        f = fr[-1][k]
        print(k, 'reads', f['reads'], 'writes', f['writes'], 'x6', f['x6'])
