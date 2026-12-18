#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Delayed copies (taps) of short clicks in a stereo capture: used to measure the chorus (MB87137).

Record a train of clicks through the chorus (see docs/mb87137.md, "Click measurement"). For each click,
the dry copy in (L+R)/2 serves as the template, and a matched filter over 3..WIN ms after it finds the
delayed copies in each channel: delay (ms, sub-sample) and gain (relative to the dry copy in that
channel, signed).

  clicktaps.py CAP.wav [--json taps.json] [--thr 0.08] [--n 8] [--win 45]
  clicktaps.py CAP.wav --fit 5:23 [--rates R1,R2] [--ch L]

--fit LO:HI tracks the strongest tap in LO..HI ms and fits delay(t) = c + a1 tri(f1) + a2 tri(f2)
(two triangle LFOs). --rates gives the starting frequencies as chorus rate register values
(0.097656 Hz per unit). Copies closer than about 1 ms to each other, or to the dry copy, are not resolved.
"""
import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hwcap import read_wav  # noqa: E402

HZ_PER_RATE = 32000 / (5 * 65536)        # 0.097656 (docs/mb87137.md)


def find_clicks(m, rate, rel=0.25, gap_ms=50):
    env = np.abs(m)
    out, last = [], -10 ** 9
    for k in np.flatnonzero(env > env.max() * rel):
        if k - last > gap_ms * rate / 1000:
            p = k + int(env[k:k + int(3 * rate / 1000)].argmax())
            out.append(p)
            last = p
    return out


def extract(path, thr=0.08, nmax=8, win=45.0):
    x, rate = read_wav(path)
    x = x - x.mean(0)
    L, R = x[:, 0], x[:, 1]
    m = (L + R) / 2
    ms = rate / 1000.0
    pre, post = int(1.0 * ms), int(2.0 * ms)
    res = []
    for p in find_clicks(m, rate):
        if p - pre < 0 or p + int((win + 5) * ms) >= len(m):
            continue
        T = m[p - pre:p + post]
        TT = T @ T
        lo, hi = p - pre + int(3 * ms), p - pre + int(win * ms)
        o = {'t': p / rate}
        for name, c in (('L', L), ('R', R)):
            g0 = (c[p - pre:p + post] @ T) / TT
            cc = np.correlate(c[lo:hi + len(T)], T, 'valid') / TT / g0
            a = np.abs(cc)
            pk = [j for j in range(1, len(a) - 1) if a[j] >= a[j - 1] and a[j] > a[j + 1] and a[j] > thr]
            chosen = []
            for j in sorted(pk, key=lambda j: -a[j]):
                if all(abs(j - q) > ms for q in chosen):
                    chosen.append(j)
                if len(chosen) >= nmax:
                    break
            taps = []
            for j in sorted(chosen):
                y0, y1, y2 = cc[j - 1], cc[j], cc[j + 1]
                den = y0 - 2 * y1 + y2
                d = 0.5 * (y0 - y2) / den if den else 0.0
                taps.append([round((lo + j + d - (p - pre)) / ms, 4), round(float(y1 - 0.25 * (y0 - y2) * d), 4)])
            o[name] = taps
            o['g0' + name] = round(float(g0), 4)
        res.append(o)
    return res


def tri(x):
    return 4 * np.abs(np.mod(x / (2 * np.pi), 1.0) - 0.5) - 1


def tri_fit(t, d, f1, f2, nph=48):
    best = None
    one = np.ones_like(t)
    phs = np.linspace(0, 2 * np.pi, nph, endpoint=False)
    for p1 in phs:
        x1 = tri(2 * np.pi * f1 * t + p1)
        for p2 in phs:
            A = np.c_[x1, tri(2 * np.pi * f2 * t + p2), one]
            c, *_ = np.linalg.lstsq(A, d, rcond=None)
            e = np.sqrt(np.mean((A @ c - d) ** 2))
            if best is None or e < best[0]:
                best = (e, p1, p2, c)
    return best


def fit_track(res, ch, lo, hi, f1, f2):
    """Track one tap with two triangle LFOs, re-selecting per click the candidate nearest the model."""
    cand = [(o['t'], [(dl, g) for dl, g in o[ch] if abs(g) > .1 and lo < dl < hi]) for o in res]
    cand = [(t, c) for t, c in cand if c]
    t = np.array([tt for tt, _ in cand])
    d = np.array([max(c, key=lambda v: abs(v[1]))[0] for _, c in cand])
    g = np.array([max(c, key=lambda v: abs(v[1]))[1] for _, c in cand])
    for it in range(4):
        best = None
        for df1 in (-0.004, -0.002, 0, 0.002, 0.004):
            for df2 in (-0.004, -0.002, 0, 0.002, 0.004):
                e = tri_fit(t, d, f1 + df1, f2 + df2, 24 if it < 3 else 48)
                if best is None or e[0] < best[0][0]:
                    best = (e, f1 + df1, f2 + df2)
        (e, p1, p2, c), f1, f2 = best
        T, D, G = [], [], []
        for tt, cs in cand:
            pr = c[0] * tri(2 * np.pi * f1 * tt + p1) + c[1] * tri(2 * np.pi * f2 * tt + p2) + c[2]
            dl, gg = min(cs, key=lambda v: abs(v[0] - pr))
            if abs(dl - pr) < max(0.3, 3 * e):
                T.append(tt); D.append(dl); G.append(gg)
        t, d, g = np.array(T), np.array(D), np.array(G)
    e, p1, p2, c = tri_fit(t, d, f1, f2)
    return dict(n=len(t), rms=e, f1=f1, f2=f2, a1=abs(c[0]), a2=abs(c[1]), centre=c[2], gain=float(np.median(g)))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('wav')
    ap.add_argument('--json')
    ap.add_argument('--thr', type=float, default=0.08, help='minimum |gain| of a tap')
    ap.add_argument('--n', type=int, default=8, help='taps per click and channel')
    ap.add_argument('--win', type=float, default=45.0, help='search window after the dry copy, ms')
    ap.add_argument('--fit', help='LO:HI ms, fit two triangle LFOs to the tap in this range')
    ap.add_argument('--rates', help='R1,R2: rate register values for the start frequencies')
    ap.add_argument('--ch', default='LR')
    a = ap.parse_args()
    res = extract(a.wav, a.thr, a.n, a.win)
    if a.json:
        json.dump(res, open(a.json, 'w'))
    print(f'{a.wav}: {len(res)} clicks')
    if not a.fit:
        for o in res[:8]:
            print(f"{o['t']:7.3f}  L " + ' '.join(f'{d:6.2f}/{g:+.2f}' for d, g in o['L']) +
                  '   R ' + ' '.join(f'{d:6.2f}/{g:+.2f}' for d, g in o['R']))
        return
    lo, hi = map(float, a.fit.split(':'))
    if not a.rates:
        sys.exit('--fit needs --rates')
    f1, f2 = (float(v) * HZ_PER_RATE for v in a.rates.split(','))
    for ch in a.ch:
        o = fit_track(res, ch, lo, hi, f1, f2)
        print(f"{ch} {lo:g}-{hi:g} ms: n={o['n']} rms {o['rms']:.3f} ms  centre {o['centre']:.3f} ms  "
              f"f {o['f1']:.3f} / {o['f2']:.3f} Hz  amp {o['a1']:.3f} / {o['a2']:.3f} ms  gain {o['gain']:+.3f}")


if __name__ == '__main__':
    main()
