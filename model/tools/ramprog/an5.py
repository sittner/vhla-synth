#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Round 5 analysis (docs/mb87126.md, "Custom programs in RAM"): type 1 with one coefficient zeroed per RAM type 17-32.

  RAMPROG_DIR=<the capture set 2026-11-11/ramprog> python3 an5.py [--ir]

--ir first computes the responses (reverbir.py on r5_17..32.wav against r5dry.wav, resampled to the chip grid -> r5_all.npy).
Then every measured response is scored against the model (mb87126.py) with one coefficient zeroed in each candidate role
(allpass feedback/direct, cut of the comb path, comb g / a / 1-a / end / mid gain), and the early-tap spectra of 03 = 0 are
compared with |1 + 0.5 z^-1| (the first section in the early-tap path).
"""
import copy, json, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rx import D, ROOT, ir
sys.path.insert(0, ROOT + '/model/tools')
import reverbprog as rp, mb87126 as mb
import need                                     # the inputs' places (docs/checks.md)

WET = 2.598 * 0.5
N = int(0.9 * 32000)


def wet(q, n):
    """mb87126.wet_ir with the extra switches of the scan: q['cut'] (no signal into the diffusion), comb 'oma' (1 - a)"""
    out = np.zeros((n, 2)); mem = np.zeros(16384); sec = np.zeros(16384); s = [0.0] * 6
    r0, w0, fb0, d0 = q['ap'][0]; M = (w0 - r0) % 16384; dp = (mb.W_IN - q['pre']) % 16384
    oma = [cb.get('oma', 1 - cb['a']) for cb in q['combs']]
    for i in range(n):
        w = q['c02'] * (1.0 if i == 0 else 0.0) + fb0 * sec[(i - M) & 16383]; sec[i & 16383] = w
        mem[(mb.W_IN + i) & 16383] = q['c09'] * w
        for adr, k, side in q['er']:
            out[i, side] += k * mem[(adr + i) & 16383]
        u = 0.0 if q.get('cut') else q['c05'] * (d0 * sec[(i - dp) & 16383] + sec[(i - dp - M) & 16383])
        for r, ww, f, d in q['ap'][1:]:
            wd = mem[(r + i) & 16383]; x = u + f * wd; mem[(ww + i) & 16383] = x; u = d * x + wd
        for k, cb in enumerate(q['combs']):
            r = mem[(cb['r'] + i) & 16383]; m = mem[(cb['m'] + i) & 16383]
            s[k] = oma[k] * r + cb['a'] * s[k]
            mem[(cb['w'] + i) & 16383] = u - cb['g'] * s[k]
            out[i, k & 1] += q['out'] * (cb['ge'] * r + cb['gm'] * m)
    return mb.like_reverbir(out * mb.K_HALL * WET)


def variant(Q, kind, i):
    q = copy.deepcopy(Q)
    if kind in ('fb', 'd'):
        r, w, fb, d = q['ap'][i]
        q['ap'][i] = (r, w, 0.0 if kind == 'fb' else fb, 0.0 if kind == 'd' else d)
    elif kind == 'cut':
        q['cut'] = True
    elif kind != 'none':
        q['combs'][i][{'1-a': 'oma'}.get(kind, kind)] = 0.0
    return q


def score(m, y, a=300, b=None):
    o = []
    for c in (0, 1):
        x, yy = m[a:b, c], y[a:b, c]
        k = np.dot(x, yy) / np.dot(x, x)
        o.append(np.sum((yy - k * x) ** 2) / np.sum(yy ** 2))
    return float(np.mean(o))


def main():
    if '--ir' in sys.argv:
        H = []
        for t in range(17, 33):
            ir(f'r5_{t}', dry='r5dry', interval=1.0, length=0.95)
            H.append(mb.measured(f'{D}/r5_{t}.npy', N, ratio=1.00022))
        np.save(D + '/r5_all.npy', np.array(H))
    H = np.load(D + '/r5_all.npy')
    J = json.load(open(D + '/round5.json'))
    Q = mb.params(rp.program(rp.records(ROOT + '/' + need.path('eprom'))[0]))
    specs = [('none', 0), ('cut', 0)] + [(k, i) for k in ('fb', 'd') for i in range(1, 5)] + \
            [(k, i) for k in ('g', 'a', '1-a', 'ge', 'gm') for i in range(6)]
    M = {s: wet(variant(Q, *s), N) for s in specs}
    print('per type: residual of the unchanged model, then the 4 best variants (role, residual)')
    for t in range(17, 33):
        y = H[t - 17]
        sc = sorted((score(M[s], y), s) for s in specs)
        print(f"{t} {J['slots'][t - 17]:11s} none {score(M[('none', 0)], y):.3f} | " +
              '  '.join(f'{k}{i}:{x:.3f}' for x, (k, i) in sc[:4] if (k, i) != ('none', 0)))
    # 03 = 0 against type 1: early-tap spectral ratio
    taps = [((mb.W_IN - a) % 16384, s) for a, k, s in Q['er'] if abs(k) > 0.05]
    f = np.fft.rfftfreq(64, 1 / 32000); w = np.hanning(64)
    R = np.array([np.fft.rfft(H[J['slots'].index('03=0')][d - 32:d + 32, s] * w) / np.fft.rfft(H[0][d - 32:d + 32, s] * w)
                  for d, s in taps])
    med = np.median(np.abs(R), axis=0); pred = np.abs(1 + 0.5 * np.exp(-2j * np.pi * f / 32000))
    print('03=0 / type 1 at the early taps (measured / |1 + 0.5 z^-1|):',
          '  '.join(f'{f[i] / 1000:.1f}k {med[i]:.2f}/{pred[i]:.2f}' for i in range(0, 31, 6)))


if __name__ == '__main__':
    main()
