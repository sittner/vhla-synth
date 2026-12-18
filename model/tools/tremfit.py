#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""tremfit.py DRY.wav CAP.wav [--lag 18] [--interval 0.07]: amplitude LFO (tremolo) of the chorus from a click train.

Each click of CAP is fitted as a*dry(n) + b*dry(n - lag) per channel, with the averaged, aligned dry click of DRY as template
(lag in samples at 32 kHz: tap + output latency, 18 for the Tremolo type). Clicks with a residual above 3 % are dropped (the
sawtooth edge varies). Then b/a(t) is fitted with a triangle and a sine of free rate and phase, sign-constrained (gain =
G (1 - D/2048 u)), and L against R gives the phase offset of the two LFOs. Results: docs/mb87137.md ("Amplitude LFO").
"""
import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hwcap import read_wav           # noqa: E402
import reverbir as rv                # noqa: E402


def onsets(x, fs, start=0.5, interval=0.07):
    m = np.abs(x).max(axis=1)
    out, t = [], start
    while (t + interval) * fs < len(m):
        a, b = int((t - 0.01) * fs), int((t + 0.05) * fs)
        seg = m[a:b]
        out.append(a + np.flatnonzero(seg > 0.3 * seg.max())[0])
        t += interval
    return np.array(out)


def shift(x, d):
    f = np.fft.rfftfreq(len(x))
    return np.fft.irfft(np.fft.rfft(x) * np.exp(-2j * np.pi * f * d), len(x))


def fit_click(seg, r, lag, srch):
    c0 = [np.dot(np.roll(r, l), seg) for l in range(-srch, srch + 1)]
    l0 = np.argmax(np.abs(c0)) - srch
    best = None
    for d in l0 + np.linspace(-1.5, 1.5, 31):
        A = np.stack([shift(r, d), shift(r, d + lag)], 1)
        c, *_ = np.linalg.lstsq(A, seg, rcond=None)
        e = np.sum((seg - A @ c) ** 2)
        if best is None or e < best[0]:
            best = (e, c)
    return best[1], best[0] / np.sum(seg ** 2)


def tri(ph):
    return 1 - 4 * np.abs(((ph + 0.25) % 1) - 0.5)       # +1 at phase 0


def fit_lfo(t, g, wave, f0=2.98, f1=3.08):
    best = None
    for fr in np.linspace(f0, f1, 201):
        for ph in np.linspace(0, 1, 64, endpoint=False):
            A = np.stack([np.ones_like(t), wave(fr * t + ph)], 1)
            c, *_ = np.linalg.lstsq(A, g, rcond=None)
            e = np.sum((g - A @ c) ** 2)
            if best is None or e < best[0]:
                best = (e, fr, ph, c)
    e, fr, ph, c = best
    if c[1] > 0:                                           # minimum of the gain at ph
        ph = (ph + 0.5) % 1
    return np.sqrt(e / len(g)), fr, ph, c


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('dry'); ap.add_argument('cap')
    ap.add_argument('--lag', type=float, default=18, help='tap delay incl. latency, samples at 32 kHz')
    ap.add_argument('--interval', type=float, default=0.07)
    a = ap.parse_args()
    xd, fs = read_wav(a.dry)
    x, _ = read_wav(a.cap)
    k = fs / 32000
    pre, L = int(16 * k), int(134 * k)
    ref, _ = rv.averaged(xd, fs, onsets(xd, fs, interval=a.interval) - pre, L)
    p = onsets(x, fs, interval=a.interval)
    rows = []
    for q in p:
        s = x[q - pre:q - pre + L]
        if len(s) < L:
            continue
        row = [q / fs]
        for ch in (0, 1):
            c, res = fit_click(s[:, ch], ref[:, ch], a.lag * k, int(20 * k))
            row += [c[1] / c[0], res]
        rows.append(row)
    o = np.array(rows)
    t = o[:, 0]
    lfo = {}
    for ch, name in ((0, 'L'), (1, 'R')):
        m = o[:, 2 + 2 * ch] < 0.03
        g = o[m, 1 + 2 * ch]
        g = g * np.sign(np.median(g))
        rt, fr, ph, c = fit_lfo(t[m], g, tri)
        if name == 'R':                                    # phase at L's rate (the rates are equal)
            _, _, ph, _ = fit_lfo(t[m], g, tri, lfo['L'][0], lfo['L'][0])
        rs, frs, _, _ = fit_lfo(t[m], g, lambda p: np.cos(2 * np.pi * p))
        lfo[name] = (fr, ph)
        print(f'{name}: {m.sum()} clicks; triangle rms {rt:.4f} (sine {rs:.4f}), f {fr:.4f} Hz, '
              f'gain {c[0] + abs(c[1]):.3f} .. {c[0] - abs(c[1]):.3f} (min/max {(c[0] - abs(c[1])) / (c[0] + abs(c[1])):.3f})')
    print(f'R lags L by {(lfo["L"][1] - lfo["R"][1]) % 1:.3f} period (R fitted at L\'s rate)')


if __name__ == '__main__':
    main()
