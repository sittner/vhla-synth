#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""clickir.py DRY.wav CAP.wav [--bw 12000] [--lam 1e-3] [--win 60]: impulse response of a static chorus setting.
Clicks are aligned (sub-sample, on the dry click) and averaged; then H = Y X* / (|X|^2 + lam max|X|^2), band
limited to --bw. Prints taps (delay ms / samples at 32 kHz, gain) per channel; --npy saves h."""
import sys, argparse
import numpy as np
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hwcap import read_wav

ap = argparse.ArgumentParser()
ap.add_argument('dry'); ap.add_argument('cap')
ap.add_argument('--bw', type=float, default=12000)
ap.add_argument('--lam', type=float, default=1e-3)
ap.add_argument('--win', type=float, default=60)
ap.add_argument('--thr', type=float, default=0.03)
ap.add_argument('--npy')
ap.add_argument('--clean', action='store_true', help='CLEAN: remove the side lobes of the analysis by subtracting shifted copies of the self-deconvolved dry response')
ap.add_argument('--first', action='store_true', help='detect clicks by first arrival after a quiet gap (types with early or strong wet taps)')
a = ap.parse_args()

def clicks_first(m, r, rel=0.35):
    """first arrival after a quiet gap; levels relative to the median per-70-ms peak (robust to rare spikes)"""
    env = np.abs(m); ms = r / 1000; w = int(70 * ms)
    peaks = [env[i:i + w].max() for i in range(0, len(env) - w, w)]
    mx = np.median(peaks)
    out, last = [], -10**9
    for k in np.flatnonzero(env > mx * rel):
        if k - last < 50 * ms: continue
        if k < 12 * ms or env[k - int(12 * ms):k - int(0.3 * ms)].max() > 0.12 * mx: continue
        p = k + int(env[k:k + int(0.4 * ms)].argmax()); out.append(p); last = p
    return out

def clicks_max(m, r, rel=0.25):
    """largest peak within 3 ms after crossing rel*max, clicks >= 50 ms apart"""
    env = np.abs(m); out, last = [], -10**9
    for k in np.flatnonzero(env > env.max() * rel):
        if k - last > 50 * r / 1000:
            p = k + int(env[k:k + int(3 * r / 1000)].argmax()); out.append(p); last = p
    return out


def clicks(m, r):
    return clicks_first(m, r) if a.first else clicks_max(m, r)


def average(path, ref=None, align_ms=0.8):
    x, r = read_wav(path); x -= x.mean(0)
    ms = r / 1000; pre = int(5 * ms); L = int(a.win * ms)
    m = x.mean(1)
    ps = clicks(np.abs(x).max(1), r)
    segs = []
    for p in ps:
        if p - pre < 0 or p + L >= len(m): continue
        segs.append(x[p - pre:p + L])
    segs = np.array(segs)                      # clicks x samples x 2
    if ref is None:
        ref = np.median(segs.mean(2), 0)
    # sub-sample alignment on the first align_ms around the dry peak via phase slope of the cross spectrum
    w = slice(pre - int(0.5 * ms), pre + int(align_ms * ms))
    N = segs.shape[1]; f = np.fft.rfftfreq(N)
    out = []
    for s in segs:
        sm = s.mean(1); lags = np.arange(-8, 9)
        c = np.array([sm[w.start + l:w.stop + l] @ ref[w] for l in lags]); k = int(np.clip(c.argmax(), 1, len(c) - 2))
        y0, y1, y2 = c[k - 1], c[k], c[k + 1]; d = 0.5 * (y0 - y2) / (y0 - 2 * y1 + y2)
        lag = lags[k] + d
        S = np.fft.rfft(s, axis=0) * np.exp(2j * np.pi * f * lag)[:, None]
        out.append(np.fft.irfft(S, N, axis=0))
    return np.mean(out, 0), ref, r, pre, len(out)

yd, ref, r, pre, nd = average(a.dry)
Xd = yd.mean(1)
y, _, r2, _, ny = average(a.cap, ref)
N = len(Xd)
X = np.fft.rfft(Xd); f = np.fft.rfftfreq(N, 1 / r)
band = f < a.bw
H = []
for c in (0, 1):
    Y = np.fft.rfft(y[:, c])
    Hc = Y * np.conj(X) / (np.abs(X) ** 2 + a.lam * np.max(np.abs(X) ** 2))
    Hc[~band] = 0
    # gentle taper at the band edge
    edge = (f > 0.8 * a.bw) & band
    Hc[edge] *= 0.5 * (1 + np.cos(np.pi * (f[edge] - 0.8 * a.bw) / (0.2 * a.bw)))
    H.append(np.fft.irfft(Hc, N))
H = np.array(H)                    # 2 x N, time 0 at index 0 (circular)
h = np.roll(H, int(2 * r / 1000), axis=1)   # put t=0 at 2 ms
t0 = int(2 * r / 1000); ms = r / 1000
if a.npy: np.save(a.npy, h)
# absolute scale: peak of the dry capture deconvolved by itself
Hs = np.fft.irfft(np.where(band, X * np.conj(X) / (np.abs(X) ** 2 + a.lam * np.max(np.abs(X) ** 2)), 0) *
                  np.where((f > 0.8 * a.bw) & band, 0.5 * (1 + np.cos(np.pi * (f - 0.8 * a.bw) / (0.2 * a.bw))), 1), N)
p0 = Hs.max()
if a.clean:
    hs = np.roll(Hs, t0) / p0                      # instrument response, peak 1 at index t0
    print(f'{a.cap}: {ny} clicks averaged (dry {nd}); CLEAN taps, gains relative to the dry capture click')
    for c, name in enumerate('LR'):
        x = h[c] / p0
        taps = []
        for it in range(400):
            k = int(np.argmax(np.abs(x)))
            if abs(x[k]) < a.thr: break
            g = x[k]
            x = x - g * np.roll(hs, k - t0)
            taps.append((k, g))
        merged = {}
        for k, g in taps: merged[k] = merged.get(k, 0) + g
        out = sorted((k, g) for k, g in merged.items() if abs(g) >= a.thr and (k - t0) / ms > -0.3)
        print(f'  {name}: ' + '  '.join(f'{(k - t0) / ms:.3f}ms({(k - t0) / ms * 32:.1f})={g:+.3f}' for k, g in out[:30]))
    sys.exit(0)

print(f'{a.cap}: {ny} clicks averaged (dry {nd}); gains relative to the dry capture click')
for c, name in enumerate('LR'):
    x = h[c] / p0
    ax = np.abs(x)
    pk = [j for j in range(1, len(x) - 1) if ax[j] >= ax[j - 1] and ax[j] > ax[j + 1] and ax[j] > a.thr]
    # suppress side lobes: keep a peak only if it is the largest within +-0.2 ms
    w = int(0.2 * ms)
    pk = [j for j in pk if ax[j] >= ax[max(0, j - w):j + w + 1].max()]
    taps = []
    for j in pk:
        y0, y1, y2 = x[j - 1], x[j], x[j + 1]
        den = y0 - 2 * y1 + y2; d = 0.5 * (y0 - y2) / den if den else 0
        dl = (j + d - t0) / ms
        if dl < -0.3: continue
        taps.append((dl, y1 - 0.25 * (y0 - y2) * d))
    print(f'  {name}: ' + '  '.join(f'{dl:.3f}ms({dl*32:.1f})={g:+.3f}' for dl, g in taps[:20]))
