#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""reverbir.py DRY.wav CAP.wav [--npy OUT.npy] [--start 0.5 --interval 4.0]: reverb impulse response from single clicks.

The clicks follow a fixed schedule (hwsession: every --interval s from --start). Each click is found near its scheduled
time (first arrival = the dry path), aligned to the dry reference click with sub-sample precision, and averaged. The
average is divided by the spectrum of the averaged dry reference click (regularised, band limited to --bw), so h is the
response relative to the dry capture: h(0) = dry level at this balance, then the reverb.

Prints the dry gain, the early taps (local maxima of |h| above --thr, first --early ms), and the decay (T60 per octave
band from the backward-integrated energy, -5 to -25 dB). --npy saves h as [n, 2] at the capture rate (96 kHz).
"""
import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hwcap import read_wav


def find_clicks(x, fs, start, interval, pre=0.002):
    """onset (first sample above 30 % of the click's peak) near each scheduled time; returns sample positions"""
    m = np.abs(x).max(axis=1)
    out = []
    t = start
    while (t + interval) * fs <= len(m) + 0.2 * fs:
        a, b = int((t - 0.02) * fs), int((t + 0.08) * fs)      # MIDI + converter latency is a few ms
        seg = m[a:b]
        if len(seg) and seg.max() > 0:
            k = np.flatnonzero(seg > 0.3 * seg.max())[0]
            out.append(a + k - int(pre * fs))
        t += interval
    return out


def frac_align(seg, ref, n, maxlag=10):
    """sub-sample shift and polarity of seg relative to ref (cross-correlation over +-maxlag samples, parabolic peak);
    the onsets are already accurate to a few samples, a wider search would lock onto the partial's leak tone"""
    lags = np.arange(-maxlag, maxlag + 1)
    c = np.array([np.dot(seg[maxlag + l:maxlag + l + n], ref[maxlag:maxlag + n]) for l in lags])
    k = int(np.argmax(np.abs(c)))
    sgn = np.sign(c[k])
    d = 0.0
    if 0 < k < len(c) - 1:
        y0, y1, y2 = sgn * c[k - 1], sgn * c[k], sgn * c[k + 1]
        d = 0.5 * (y0 - y2) / (y0 - 2 * y1 + y2)
    return lags[k] + d, sgn


def shift(x, d):
    """delay x (rows = time) by d samples (fractional, via FFT)"""
    n = len(x)
    f = np.fft.rfftfreq(n)
    return np.fft.irfft(np.fft.rfft(x, axis=0) * np.exp(-2j * np.pi * f * d)[:, None], n, axis=0)


def averaged(x, fs, pos, length, ref=None):
    segs = [x[p:p + length] for p in pos if p + length <= len(x)]
    if ref is None:
        ref = segs[0][:, 0]
    n = int(0.003 * fs)
    out = []
    for s in segs:
        d, sgn = frac_align(s[:, 0], ref, n)
        out.append(sgn * shift(s, -d))
    return np.mean(out, axis=0), len(out)


def octave_t60(h, fs, centres=(250, 500, 1000, 2000, 4000, 8000)):
    res = []
    H = np.fft.rfft(h, 2 * len(h))
    f = np.fft.rfftfreq(2 * len(h), 1 / fs)
    for fc in centres:
        band = (f >= fc / np.sqrt(2)) & (f < fc * np.sqrt(2))
        y = np.fft.irfft(H * band, 2 * len(h))[:len(h)]
        e = np.cumsum((y ** 2)[::-1])[::-1]
        e = 10 * np.log10(e / e[0] + 1e-30)
        i5, i25 = np.argmax(e < -5), np.argmax(e < -25)
        res.append((fc, 3 * (i25 - i5) / fs if i25 > i5 > 0 else float('nan')))
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('dry')
    ap.add_argument('cap')
    ap.add_argument('--start', type=float, default=0.5)
    ap.add_argument('--interval', type=float, default=4.0)
    ap.add_argument('--len', type=float, default=3.8, help='response length in s')
    ap.add_argument('--bw', type=float, default=14000)
    ap.add_argument('--lam', type=float, default=1e-3)
    ap.add_argument('--thr', type=float, default=0.02)
    ap.add_argument('--early', type=float, default=200, help='ms for the tap list')
    ap.add_argument('--ref', type=float, default=80, help='ms of the dry reference used (click + leak of the 30 ms note)')
    ap.add_argument('--npy')
    a = ap.parse_args()

    xd, fs = read_wav(a.dry)
    xc, fs2 = read_wav(a.cap)
    assert fs == fs2
    L = int(a.len * fs)
    pd = find_clicks(xd, fs, a.start, a.interval)
    pc = find_clicks(xc, fs, a.start, a.interval)
    d, nd = averaged(xd, fs, pd, L)
    c, nc = averaged(xc, fs, pc, L, ref=d[:, 0])
    N = 1 << int(np.ceil(np.log2(2 * L)))
    f = np.fft.rfftfreq(N, 1 / fs)
    W = (f <= a.bw).astype(float)
    W[f > a.bw * 0.9] *= 0.5 * (1 + np.cos(np.pi * np.clip((f[f > a.bw * 0.9] - 0.9 * a.bw) / (0.1 * a.bw), 0, 1)))
    k, r = int(a.ref * fs / 1000), int(0.001 * fs)
    h = np.zeros((L, c.shape[1]))
    for ch in range(c.shape[1]):
        # each channel relative to its own dry reference: the click plus the partial's leak while the note sounds (--ref ms)
        xclick = d[:, ch].copy()
        xclick[k:] = 0
        xclick[k - r:k] *= np.hanning(2 * r)[r:]
        X = np.fft.rfft(xclick, N)
        # regularised relative to the mean in-band power: the peak is the leak tone, relative to it most of the band would
        # be attenuated (and the peak normalisation below would inflate the wet part, 1.6x on known emulator responses)
        G = np.conj(X) / (np.abs(X) ** 2 + a.lam * np.mean(np.abs(X[W > 0]) ** 2)) * W
        hs = np.fft.irfft(np.fft.rfft(d[:, ch], N) * G, N)[:int(0.002 * fs)]   # band-limited unit tap
        h[:, ch] = np.fft.irfft(np.fft.rfft(c[:, ch], N) * G, N)[:L] / np.abs(hs).max()
    # the alignment puts the dry click at its own position in the reference: h(0) is at index 0
    print(f'{a.cap}: {nc} clicks averaged (dry reference {nd})')
    for ch, name in enumerate('LR'[:h.shape[1]]):
        y = h[:, ch]
        i0 = int(np.argmax(np.abs(y[:int(0.002 * fs)])))
        hp = y - np.convolve(y, np.ones(int(2 * fs / 1000)) / int(2 * fs / 1000), 'same')   # remove the slow offset
        env = np.abs(hp)
        ms = fs / 1000
        lo, hi = int(1 * ms), int(a.early * ms)
        pk = [i for i in range(lo + 1, hi) if env[i] >= a.thr and env[i] >= env[i - 1] and env[i] > env[i + 1]
              and env[i] == env[max(0, i - int(0.3 * ms)):i + int(0.3 * ms)].max()]
        print(f'  {name}: dry {y[i0]:+.3f} at {i0 / ms:.3f} ms; early taps: ' +
              '  '.join(f'{(i - i0) / ms:.2f}ms({(i - i0) / ms * 32:.0f})={y[i]:+.3f}' for i in pk[:30]))
        print(f'     T60: ' + '  '.join(f'{fc}:{t:.2f}s' for fc, t in octave_t60(y[i0 + int(1 * ms):], fs)))
    if a.npy:
        np.save(a.npy, h)


if __name__ == '__main__':
    main()
