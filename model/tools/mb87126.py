#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Behavioural model of the D-550 reverb (MB87126), driven by the type programs (reverbprog.py), fitted to hardware
impulse responses (docs/mb87126.md, "Reverb signal flow").

  mb87126.py --eprom EPROM.bin [--dump bank.syx] --type N [--bal 50] [--cmp h.npy] [--npy out.npy]

Prints the class and parameters of the type; --cmp compares the model with a measured response (reverbir.py --npy, 96 kHz,
relative to the dry click), through like_reverbir() (approximate: the exact level check passes a synthesised capture through
reverbir.py, docs/mb87126.md): residual energy of the wet part after the best common gain, per channel.

Classes (from the program):
  hall   (types 1-10, 17-19, 28-32 in PN-D50-00): 1-sample recursion (01/05, coefficients 03/06) -> input line -> 9 early
         taps; its output at the step 02 line delay x c05 -> 4 allpasses -> 6 parallel combs with negative feedback and a one-pole damping in the loop;
         L = combs 1/3/5, R = combs 2/4/6 (end tap + mid tap, each with its own gain step), all on the shared 16 K memory.
  delay  (11-14, 20-24): R = input delayed by T1 (+ feedback c05 * L), L = c19 * R delayed by T2.
  gate   (15, 16, 25-27): the same program with g = 0; comb 1 writes the diffused input over the input line, which the
         early taps and the comb taps then read: a dense, flat response that ends with the last tap.
"""
import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reverbprog as rp

FS = 32000
W_IN = 2                     # the input line is written at address 2: a read at address a is delayed by (2 - a) mod 16384
# wet level per unit of step 34 (2.598 at balance 100), relative to the dry tap at full level; measured at balance 50 by passing
# the model through reverbir.py exactly like the hardware (levelcheck.py): gate types 0.955 x step 34 / step 36, delay types
# 0.335 x step 34. The hall types have the same level (rms ratio 0.97-1.08 per window, chip clock ratio 1.00022 like the gates);
# the former hall factor 0.885 came from a correlation gain fit on tails decorrelated by a wrong clock ratio (1.00018).
K_HALL, K_DELAY = 0.955 / 2.6504, 0.335
T1_EXTRA = 1
FB_ADV = 3                   # delay types: the feedback leaves the L line this many samples before the L output
# early reflections: (read step, coefficient step, side 0 = L / 1 = R, extra delay)
ER = [(0x36, 0x3A, 0, 0), (0x37, 0x38, 1, 0), (0x28, 0x2F, 0, 0), (0x26, 0x2D, 1, 0), (0x17, 0x1D, 0, 0), (0x0B, 0x0F, 1, 0),
      (0x07, 0x0C, 0, 0), (0x04, 0x0B, 1, 0), (0x78, 0x7D, 0, 1)]
COMB_READ = (0x3D, 0x41, 0x42, 0x44, 0x4B, 0x4E)
COMB_WRITE = (0x48, 0x4A, 0x51, 0x54, 0x59, 0x60)
COMB_MID = (0x52, 0x3A, 0x39, 0x3B, 0x38, 0x77)
COMB_G = (0x46, 0x48, 0x4F, 0x52, 0x57, 0x5E)      # -g
COMB_A = (0x43, 0x44, 0x4A, 0x4E, 0x53, 0x5B)      # damping: s = (1 - a) r + a s
# output gain of each comb's end and mid tap (hall: a pair of equal values near 1.0; gate: the tap gains)
COMB_GE = (0x40, 0x47, 0x4B, 0x4C, 0x55, 0x56)
COMB_GM = (0x58, 0x3D, 0x3C, 0x3E, 0x3B, 0x7A)
AP_READ, AP_WRITE = (0x03, 0x06, 0x0A, 0x0E), (0x09, 0x0C, 0x10, 0x15)
AP_FB, AP_D = (0x07, 0x08, 0x0E, 0x13), (0x0A, 0x0D, 0x12, 0x16)    # allpass feedback / direct coefficient (the round5.py bank, captured 2026-11-11)


def classify(p):
    c = lambda s: rp.coef(p[s][1])
    if c(0x02) == 0 and c(0x7A) == 1.0 and c(0x3F) == 1.0:
        return 'delay'
    return 'hall' if 0 < -c(0x46) < 1 else 'gate'


def params(p):
    a = lambda s: p[s][0]
    c = lambda s: rp.coef(p[s][1])
    kind = classify(p)
    q = dict(kind=kind)
    if kind in ('hall', 'gate'):
        # addresses, not delays: hall and gate run on the shared 16 K memory (in the gate types the combs have g = 0 and
        # comb 1 writes the diffused signal at -3, over the input line: the early taps and the comb taps read it there)
        q['er'] = [(a(r) - x, c(k), side) for r, k, side, x in ER]
        q["pre"] = a(0x02)
        # sections (read, write, feedback, direct): w = x + fb w[n-M], y = d w + w[n-M]. The first one (read 01, write 05,
        # coefficients 03 / 06) works on c02 x and feeds both paths: its state w (x c09) is the input line the early taps
        # read; its output y (x c05) feeds the comb path at the delay of the step 02 read (halls: y = w[n-1]). Hall types:
        # d = 0, M = 1 (a 1-sample recursion, gain 0.67 at DC and 2 at Nyquist, on the early taps too); gate types: an
        # allpass (M = 73 / 152). Then 4 allpasses with their own coefficient pairs (AP_FB, AP_D).
        q['ap'] = [(a(0x01), a(0x05), c(0x03), c(0x06))] + \
                  [(a(r), a(w), c(f), c(d)) for r, w, f, d in zip(AP_READ, AP_WRITE, AP_FB, AP_D)]
        q['combs'] = [dict(r=a(r), w=a(w), m=a(m), g=-c(gs), a=c(as_), ge=c(e), gm=c(mg))
                      for r, w, m, gs, as_, e, mg in zip(COMB_READ, COMB_WRITE, COMB_MID, COMB_G, COMB_A, COMB_GE, COMB_GM)]
        q['out'] = c(0x3F)
        q['c02'], q['c05'], q['c09'] = c(0x02), c(0x05), c(0x09)
    elif kind == 'delay':
        q['T1'] = a(0x15) - a(0x03) + T1_EXTRA
        q['T2'] = (-3 - a(0x37)) % 16384
        q['fb'] = c(0x05)
        q['gl'] = c(0x19)
    return q


def wet_ir(q, n, wet):
    """impulse response of the wet part, [n, 2]; wet = step 34's value (1.272 at balance 50)"""
    out = np.zeros((n, 2))
    if q['kind'] in ('hall', 'gate'):
        mem = np.zeros(16384)
        sec = np.zeros(16384)                         # first section state w (own memory: steps 01/05)
        s = [0.0] * 6
        r0, w0, fb0, d0 = q['ap'][0]
        M = (w0 - r0) % 16384
        dp = (W_IN - q['pre']) % 16384                # comb path: section output at the delay of the step 02 line read
        for i in range(n):
            at = lambda adr: (adr + i) & 16383        # address -> cell; the pointer advances by one per sample
            x = 1.0 if i == 0 else 0.0
            w = q['c02'] * x + fb0 * sec[(i - M) & 16383]
            sec[i & 16383] = w
            mem[at(W_IN)] = q['c09'] * w              # the input line (step 1B; c02 c09 x when c03 = 0)
            for adr, k, side in q['er']:
                out[i, side] += k * mem[at(adr)]
            u = q['c05'] * (d0 * sec[(i - dp) & 16383] + sec[(i - dp - M) & 16383])
            for r, w, fb, d in q['ap'][1:]:
                wd = mem[at(r)]
                ww = u + fb * wd
                mem[at(w)] = ww
                u = d * ww + wd
            for k, cb in enumerate(q['combs']):        # v = u - g LP(v[n-N]); taps v[n-N] (end) and v[n-Nm] (mid)
                r, m = mem[at(cb['r'])], mem[at(cb['m'])]
                s[k] = (1 - cb['a']) * r + cb['a'] * s[k]
                mem[at(cb['w'])] = u - cb['g'] * s[k]
                out[i, k & 1] += q['out'] * (cb['ge'] * r + cb['gm'] * m)
        return out * K_HALL * wet
    if q['kind'] == 'delay':
        T1, T2, fb, gl = q['T1'], q['T2'], q['fb'], q['gl']
        u = np.zeros(n)
        R = np.zeros(n)
        L = np.zeros(n)
        for i in range(n):
            R[i] = u[i - T1] if i >= T1 else 0.0
            L[i] = gl * R[i - T2] if i >= T2 else 0.0
            lf = gl * R[i - T2 + FB_ADV] if i >= T2 - FB_ADV else 0.0
            u[i] = (1.0 if i == 0 else 0.0) + fb * lf
        out[:, 0], out[:, 1] = L, R
        return out * K_DELAY * wet
    return out


def like_reverbir(h, bw=14000):
    """the band limit and normalisation reverbir.py applies (response band-limited to bw with a cosine taper from 0.9 bw,
    divided by the peak of the band-limited unit tap), so a full-band model can be compared with a measured response"""
    n = len(h)
    N = 1 << int(np.ceil(np.log2(2 * n)))
    f = np.fft.rfftfreq(N, 1 / FS)
    W = (f <= bw).astype(float)
    t = f > 0.9 * bw
    W[t] *= 0.5 * (1 + np.cos(np.pi * np.clip((f[t] - 0.9 * bw) / (0.1 * bw), 0, 1)))
    unit = np.fft.irfft(W, N)
    return np.fft.irfft(np.fft.rfft(h, N, axis=0) * W[:, None], N, axis=0)[:n] / np.abs(unit).max()


def measured(path, n, ratio=1.00022):
    """reverbir.py response (96 kHz interface clock) on the chip's 32 kHz grid (the chip clock runs ~200 ppm fast)"""
    h = np.load(path)
    L, U = len(h), 8
    H = np.fft.rfft(h, axis=0)
    hu = np.fft.irfft(np.concatenate([H, np.zeros((L * U // 2 + 1 - len(H), 2))]), L * U, axis=0) * U
    t = np.arange(n) * 3 / ratio * U
    i = np.floor(t).astype(int)
    ok = i + 1 < len(hu)
    i, fr = i[ok], (t - np.floor(t))[ok, None]
    return hu[i] * (1 - fr) + hu[i + 1] * fr


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--eprom', required=True)
    ap.add_argument('--dump')
    ap.add_argument('--type', type=int, required=True)
    ap.add_argument('--bal', type=int, default=50, help='reverb balance 0-100 (wet = step 34)')
    ap.add_argument('--len', type=float, default=1.0)
    ap.add_argument('--cmp')
    ap.add_argument('--npy')
    a = ap.parse_args()
    p = rp.program(rp.records(a.eprom, a.dump)[a.type - 1])
    q = params(p)
    print(f'type {a.type}: {q["kind"]}')
    for k, v in q.items():
        if k != 'kind':
            print(f'  {k}: {v}')
    wet = 2.598 * a.bal / 100        # step 34 (firmware: 0, 0.609, 1.272, 1.934, 2.598 at 0/25/50/75/100)
    n = int(a.len * FS)
    h = wet_ir(q, n, wet)
    if a.npy:
        np.save(a.npy, h)
    if a.cmp:
        m = measured(a.cmp, n)
        h = like_reverbir(h)
        n0 = 300                                  # after the dry click
        for c, name in enumerate('LR'):
            y, x = m[n0:, c], h[n0:len(m), c]
            k = np.dot(x, y) / np.dot(x, x) if np.dot(x, x) else 0
            r = np.sum((y - k * x) ** 2) / np.sum(y ** 2)
            print(f'  {name}: measured/model gain {k:.3f}, residual {r:.3f} (0 = exact)')


if __name__ == '__main__':
    main()
