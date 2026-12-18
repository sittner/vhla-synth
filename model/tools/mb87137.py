#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reference model of the MB87137 chorus as used by the D-550, built from hardware measurements (docs/mb87137.md).

The input is the chip's register state, taken from an emulator effect log (build/d550emu --fx-log). One tone (upper:
blocks 90/B0 and DA/DF; lower: blocks 80/A0 and D8/DE), mono in, stereo wet out. All coefficients are value/2048
(12-bit two's complement; 0x800 = -1). Per sample n, with the dry input x:

  w1[n] = x[n] + DA * e2[n]                       line 1 input (feedback from block 2's E tap)
  e1, f1 = w1[n - (E1 - m1)], w1[n - (F1 + m1)]   block 1 taps (m1 = block 1 delay LFO, in samples)
  w2[n] = C * e1 + D * f1 - DF * w1[n]            line 2 input
  e2, f2 = w2[n - (E2 - m2)], w2[n - (F2 + m2)]   block 2 taps
  L = a1 * GL1 * f1 + a2 * GL2 * f2               wet outputs; a = amplitude LFO factor (upper tone; the lower tone
                                                  takes the E taps for L and the F taps for R, measured)
  R = a1 * GR1 * e1 + a2 * GR2 * e2

E, F = -(+E/+F register) samples; m = tri(rate +2, depth +6) + tri(rate +3, depth +7), triangle amplitude depth/8
samples, rate 0.097656 Hz per unit (32 kHz / (5 * 2^16)). Amplitude LFOs (L: rate +0, depth +4; R: rate +1,
depth +5): gain 1 - (depth/2048) u, u a triangle in [0, 1] (measured); R lags L by 0.395 period on the unit (same rate, no reset). Fractional delays use linear interpolation (the interpolation type is not measured).
Output latency: 2 samples (upper), 1 (lower). The dry path is not part of this chip (reverb chip coefficient 1F/5F).

  mb87137.py FXLOG --ir [--tone upper|lower]       static impulse response (LFO depths ignored)
  mb87137.py FXLOG --wav in.wav out.wav              process a mono WAV (32 kHz) into a stereo wet signal
"""
import argparse
import sys
import wave

import numpy as np

FS = 32000
HZ_PER_RATE = FS / (5 * 65536)


def chorus_regs(fxlog):
    """Final chorus register values from a d550emu --fx-log (lines 'T chorus 7=AA', '0=HH', '1=LL')."""
    regs, cur, d = {}, None, {}
    for line in open(fxlog):
        p = line.split()
        if len(p) < 3 or p[1] != 'chorus':
            continue
        r, v = p[2].split('=')
        v = int(v, 16)
        if r == '7':
            cur, d = v, {}
        else:
            d[r] = v
            if cur is not None and '0' in d and '1' in d:
                regs[cur] = (d['0'] & 0x0f) << 8 | d['1']
    return regs


def coef(v):
    # every multiply acts as register x 1023/1024 (measured 2026-11-12 on the chorus SRAM + DAC bus; docs/mb87137.md)
    return (v - 4096 if v & 0x800 else v) / 2048.0 * (1023.0 / 1024.0)


def tri(phase):
    return 4 * np.abs(np.mod(phase, 1.0) - 0.5) - 1


class Block:
    def __init__(self, regs, base, gl, gr):
        g = lambda o: regs.get(base + o, 0)
        self.E, self.F = (4096 - g(14)) % 4096, (4096 - g(15)) % 4096
        self.C, self.D = coef(g(12)), coef(g(13))
        self.GL, self.GR = coef(g(gl)), coef(g(gr))
        self.rate = (g(2) * HZ_PER_RATE, g(3) * HZ_PER_RATE)
        self.depth = (g(6) / 8.0, g(7) / 8.0)
        self.am_rate, self.am_depth = (g(0) * HZ_PER_RATE, g(1) * HZ_PER_RATE), (g(4) / 2048.0, g(5) / 2048.0)


class Chorus:
    def __init__(self, regs, tone='upper'):
        if tone == 'upper':
            self.b1, self.b2 = Block(regs, 0x90, 9, 10), Block(regs, 0xB0, 9, 10)
            self.DA, self.DF, self.lat = coef(regs.get(0xDA, 0)), coef(regs.get(0xDF, 0)), 2
        else:
            self.b1, self.b2 = Block(regs, 0x80, 8, 11), Block(regs, 0xA0, 8, 11)
            self.DA, self.DF, self.lat = coef(regs.get(0xD8, 0)), coef(regs.get(0xDE, 0)), 1

    def mod(self, b, t):
        return b.depth[0] * tri(b.rate[0] * t) + b.depth[1] * tri(b.rate[1] * t + 0.25)

    def am(self, b, t, side=0):
        if b.am_depth[side] == 0:
            return np.ones_like(t)
        return 1 - b.am_depth[side] * 0.5 * (1 + tri(b.am_rate[side] * t + 0.605 * side))

    def process(self, x, static=False):
        N = len(x)
        n = np.arange(N)
        t = (n - n % 5) / FS                     # LFO update every 5 samples (logic analyser)
        b1, b2 = self.b1, self.b2
        m1 = np.zeros(N) if static else self.mod(b1, t)
        m2 = np.zeros(N) if static else self.mod(b2, t)
        a1, a2, a1r, a2r = [np.ones(N) if static else self.am(b, t, sd) for sd in (0, 1) for b in (b1, b2)]
        w1 = np.zeros(N); w2 = np.zeros(N)
        e1 = np.zeros(N); f1 = np.zeros(N); e2 = np.zeros(N); f2 = np.zeros(N)

        def rd(w, i, d):
            p = i - d
            k = int(np.floor(p)); fr = p - k
            if k < 0:
                return 0.0
            return w[k] * (1 - fr) + (w[k + 1] * fr if fr and k + 1 <= i else 0.0)

        for i in range(N):
            e2[i] = rd(w2, i, b2.E - m2[i]) if i else 0.0
            w1[i] = x[i] + self.DA * e2[i]
            e1[i] = rd(w1, i, b1.E - m1[i]); f1[i] = rd(w1, i, b1.F + m1[i])
            w2[i] = b1.C * e1[i] + b1.D * f1[i] - self.DF * w1[i]
            f2[i] = rd(w2, i, b2.F + m2[i])
        if self.lat == 1:                        # lower tone: E taps -> L, F taps -> R
            e1, f1, e2, f2 = f1, e1, f2, e2
        L = a1 * b1.GL * f1 + a2 * b2.GL * f2
        R = a1r * b1.GR * e1 + a2r * b2.GR * e2
        z = np.zeros(self.lat)
        return np.r_[z, L[:N - self.lat]], np.r_[z, R[:N - self.lat]]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('fxlog')
    ap.add_argument('--tone', default='upper', choices=['upper', 'lower'])
    ap.add_argument('--ir', action='store_true')
    ap.add_argument('--wav', nargs=2, metavar=('IN', 'OUT'))
    ap.add_argument('--len', type=int, default=2400, help='impulse response length in samples')
    a = ap.parse_args()
    regs = chorus_regs(a.fxlog)
    ch = Chorus(regs, a.tone)
    if a.ir:
        x = np.zeros(a.len); x[0] = 1
        L, R = ch.process(x, static=True)
        for name, y in (('L', L), ('R', R)):
            idx = np.flatnonzero(np.abs(y) >= 0.03)
            print(f'{name}: ' + '  '.join(f'{i}={y[i]:+.3f}' for i in idx[:24]))
    if a.wav:
        with wave.open(a.wav[0]) as w:
            if w.getframerate() != FS:
                sys.exit('input must be 32 kHz')
            raw = np.frombuffer(w.readframes(w.getnframes()), '<i2').astype(float)
            x = raw.reshape(-1, w.getnchannels()).mean(1) / 32768
        L, R = ch.process(x)
        y = np.clip(np.c_[L, R] * 32767, -32768, 32767).astype('<i2')
        with wave.open(a.wav[1], 'wb') as w:
            w.setnchannels(2); w.setsampwidth(2); w.setframerate(FS); w.writeframes(y.tobytes())


if __name__ == '__main__':
    main()
