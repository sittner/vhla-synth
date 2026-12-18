#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The A/B calibration take above 12 kHz (hdl/audio_out/README.md 4.2).

  python3 ab_top.py [TAKE] [-o OUT.json]

TAKE (default: the capture set 2026-12-07/ab-cal, take1, the base name of .wav) is the A/B calibration
take (one SAW partial, dry, the same signal on all four inputs: D-550 L / R, clone L / R; C2 ... C6,
three rounds).  The notes are found as the A/B comparison's calibration finds them (the same segment 0.4 - 1.8 s
behind each onset, the same Hann window and FFT length, the same peak search of +-30 bins around each harmonic), but
the harmonics run to 16 kHz instead of 15.5 kHz.  Printed per note and 250 Hz bin from 11 to 16 kHz: the harmonics'
level under the fundamental, their margin above the note's own floor (the median between the harmonics) and above
the idle floor (the take's first 1.4 s, before the first note), all four channels, and clone less D-550 with each
note's gain below 2 kHz removed (the mean of both sides).

OUT.json: the bins above the last one of ab_treble_2026-12-07.json (15 375 Hz), from the notes whose harmonics are at
least GUARD dB above both floors on all four channels (C3 and higher: C2's are not), in the JSON's form (hz, L, R, sd
of the mean of both sides over the harmonics, n).  Nothing here judges pass or fail."""
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import fwbench  # noqa: E402
import need  # noqa: E402  the inputs' places (docs/checks.md)

GUARD = 15.0            # dB above the note's floor and the idle floor, every channel (the A/B comparison's guard)
FROM, LAST = 15500, 16000   # the bins written: above the JSON's last (15 375 Hz) to 16 kHz
N = 1 << 20


def db(v):
    return 20 * np.log10(np.maximum(v, 1e-15))


def notes(base):
    rate, x = fwbench.channels(base + '.wav')
    n0 = int(0.2 * rate)
    x = x - x[:n0].mean(0)
    e = np.sqrt(np.convolve((x ** 2).sum(1), np.ones(480) / 480, 'same'))
    on = np.flatnonzero(e > 30 * np.median(e[:n0]))
    br = np.flatnonzero(np.diff(on) > rate // 4)
    starts = np.r_[on[0], on[br + 1]]

    def spec(seg):
        win = np.hanning(len(seg))
        return np.abs(np.fft.rfft(seg * win[:, None], N, axis=0)) / win.sum() * 2

    idle = spec(x[int(0.05 * rate):min(starts[0] - int(0.05 * rate), int(1.45 * rate))])
    out = []
    for a in starts:
        sp = spec(x[a + int(0.4 * rate):a + int(1.8 * rate)])
        lo, hi = int(50 * N / rate), int(1200 * N / rate)
        k = lo + int(np.argmax(sp[lo:hi, 0]))
        m = max(1, int(5000 * N / rate / k))
        c = k * m
        w = max(20, m * 8)
        f0b = (c - w + int(np.argmax(sp[c - w:c + w, 0]))) / m
        pk = lambda h: db(sp[int(round(f0b * h)) - 30:int(round(f0b * h)) + 31].max(0))
        H = np.array([pk(h) for h in range(1, int(LAST * N / rate / f0b) + 1)])
        fl = np.array([db(np.median(sp[int(round(f0b * (h + 0.25))):int(round(f0b * (h + 0.75)))], 0))
                       for h in range(1, len(H) + 1)])
        fi = np.array([db(np.median(idle[int(round(f0b * (h + 0.25))):int(round(f0b * (h + 0.75)))], 0))
                       for h in range(1, len(H) + 1)])
        out.append((a / rate, f0b * rate / N, H, fl, fi))
    return out


def main(argv):
    base = next((a for a in argv[1:] if not a.startswith('-') and a != (argv[argv.index('-o') + 1] if '-o' in argv else None)),
                os.path.join(ROOT, need.path('captures', '2026-12-07/ab-cal/take1')))
    out = argv[argv.index('-o') + 1] if '-o' in argv else None
    rows = notes(base)
    by = {}
    for t, f0, H, fl, fi in rows:
        by.setdefault(int(round(f0)), []).append((f0, H, fl, fi))
    top = {}
    for key, ns in sorted(by.items()):
        print(f'== note f0 {ns[0][0]:.2f} Hz, {len(ns)} rounds; fundamental dBFS (D-L D-R C-L C-R) '
              f'{np.round(ns[0][1][0], 1)}')
        for b0 in range(11000, LAST, 250):
            rel, mf, mi, d = [], [], [], []
            for f0, H, fl, fi in ns:
                hz = np.arange(1, len(H) + 1) * f0
                s2 = hz < 2000
                gl = (H[s2, 2] - H[s2, 0]).mean(); gr = (H[s2, 3] - H[s2, 1]).mean()
                for i in np.flatnonzero((hz >= b0) & (hz < b0 + 250)):
                    rel.append(H[i] - H[0]); mf.append(H[i] - fl[i]); mi.append(H[i] - fi[i])
                    d.append((H[i, 2] - H[i, 0] - gl, H[i, 3] - H[i, 1] - gr))
                    if b0 >= FROM and min((H[i] - fl[i]).min(), (H[i] - fi[i]).min()) >= GUARD:
                        top.setdefault(b0 + 125, []).append(d[-1])
            if not rel:
                continue
            rel, mf, mi, d = map(np.array, (rel, mf, mi, d))
            dm = d.mean(1)
            print(f'  {b0 + 125:6d} Hz  under the fundamental {np.round(rel.mean(0), 1)}  above the note floor (min) '
                  f'{np.round(mf.min(0), 1)}  above the idle floor (min) {np.round(mi.min(0), 1)}  clone less D-550 '
                  f'{dm.mean():+.2f} dB (L {d[:, 0].mean():+.2f}, R {d[:, 1].mean():+.2f}; sd {dm.std():.2f}, n {len(dm)})')
    pts = []
    for hz, v in sorted(top.items()):
        v = np.array(v)
        pts.append(dict(hz=hz, L=round(float(v[:, 0].mean()), 3), R=round(float(v[:, 1].mean()), 3),
                        sd=round(float(v.mean(1).std()), 3), n=len(v)))
        print(f'top bin {hz} Hz: L {pts[-1]["L"]:+.3f} R {pts[-1]["R"]:+.3f} sd {pts[-1]["sd"]:.3f} n {len(v)} '
              f'(harmonics >= {GUARD} dB above both floors on all four channels)')
    if out:
        json.dump(dict(source=os.path.relpath(base, ROOT) + ' (model/tools/audio_out/ab_top.py)',
                       note=f'clone less D-550 in dB, each note\'s gain below 2 kHz removed, harmonics in 250 Hz bins '
                            f'above 15 375 Hz (the last bin of ab_treble_2026-12-07.json), only harmonics >= {GUARD} dB '
                            f'above the note floor and the idle floor on all four channels',
                       points=pts), open(out, 'w'), indent=1)
        print(f'wrote {out}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
