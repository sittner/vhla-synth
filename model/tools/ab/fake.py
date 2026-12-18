#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""A fake A/B take from the emulator, in the file format `fwbench.py play --ab` leaves: the proof of the analysis
before the bench.  The emulator stands in for both units.

  fake.py render SCRIPT OUT [--pad S]
        SCRIPT in build/d550emu (fast mode), OUT.emu.wav (32 kHz, 2 channels, sample 0 = `play`'s time 0) and
        OUT.emu.json (the sent events).  --pad: the script starts S seconds later in the emulator's time (another
        phase against everything that runs free there: timers, LFOs, the effect chips), the files stay aligned.
        Every byte of every DT1 of the script must have been written to its cell of the temporary area (a memory
        watch on C400-C5BF): a byte the firmware skipped is printed and the exit code is 1.
        Then, with --labels FILE: every gesture's peak level in dBFS; those below -60 dBFS are listed
  fake.py take OUT.emu TAKE [--clone-emu OTHER.emu] [--gain L R] [--ppm P] [--clone-ppm P] [--noise A B C D]
               [--seed N] [--line GESTURE HZ DB] ... [--pitch GESTURE CENTS] ...
        TAKE.wav (48 kHz, 24 bit, 4 channels) and TAKE.json:
          channels 0, 1   the emulator's left / right
          channels 2, 3   the same, times the gain (default -2.4 / -3.7 dB); with --clone-emu the render OTHER.emu
                          of the same script instead (rendered with another --pad): two units that run free
                          against each other, as the D-550 and the clone do.  This is the test of the stimulus:
                          what does not repeat between two renders shows as a difference between the "units"
          all four        resampled so that the recording runs P ppm (default 230) against the sent times, as the
                          interface's clock did against the bench host's
          --clone-ppm     channels 2, 3 resampled by P ppm more (two crystals: a constant pitch offset)
          --noise         white noise per channel, dBFS rms (default -92.5 -93.2 -85.8 -87.0: the floors measured on the bench)
          --line          planted: in gesture GESTURE (its index) the clone's spectrum within 4 Hz of HZ is scaled by
                          DB (one line DB lower / higher)
          --pitch         planted: the clone's gesture GESTURE is CENTS sharp (negative: flat)
        TAKE.json has "sent" (the emulator's sent list), "frames" and "fake" (what was planted).  No .dbg
  fake.py plant TAKE OUT [--line GESTURE HZ DB] ... [--pitch GESTURE CENTS] ...
        the finished fake take TAKE with differences planted into its clone channels, as OUT.wav / OUT.json
"""
import json
import os
import sys
import wave

import numpy as np

import abgen
import abcmp
import fwbench

RATE = 48000


def render(script, out, pad=0.0, labels=None):
    ev = fwbench.flatten(script)
    skip = max(ev[0][0] - 0.5, 0)
    d = fwbench.emu(script, out + '.emu', boot=8.0 - skip + pad, fast=True, audio=True,
                    extra=['--watch', 'C400-C5BF:w'])
    os.unlink(out + '.emu.emu.txt')
    wr = [(int(w.split()[1][2:], 16), int(w.split()[2], 16)) for _, w in d['watch'] if w.startswith('W R:C')]
    i, bad, n = 0, [], 0
    for t, h in d['sent']:
        b = bytes.fromhex(h)
        if b[:1] != b'\xf0' or b[4] != 0x12:
            continue
        a = 0xC400 + (b[6] << 7 | b[7])
        for k, v in enumerate(b[8:-2]):
            n += 1
            try:
                i = wr.index((a + k, v), i) + 1
            except ValueError:
                bad.append((t, a + k, v))
    print(f'{out}.emu: {len(d["sent"])} events, {n} DT1 data bytes, {len(bad)} not written to the temporary area')
    for t, a, v in bad[:20]:
        print(f'   {t:8.3f} s  {a:04X} <- {v:02X}: skipped by the firmware')
    if labels:
        rate, x = fwbench.channels(out + '.emu.wav')
        G = abcmp.gestures(d['sent'])
        lab = json.load(open(labels))
        if len(lab) != len(G):
            sys.exit(f'{labels}: {len(lab)} labels, {len(G)} gestures')
        quiet = []
        for (t0, t1, keys), l in zip(G, lab):
            seg = x[int(t0 * rate):int((t1 + 0.3) * rate)]
            pk = 20 * np.log10(np.abs(seg).max() + 1e-12)
            if pk < -60:
                quiet.append((l, pk))
        print(f'{len(G)} gestures, {len(quiet)} with a peak below -60 dBFS')
        for l, pk in quiet:
            print(f'   {l["group"]}, {l["name"]}: ' + ('silent' if pk < -200 else f'{pk:.1f} dBFS'))
    return 1 if bad else 0


def resample(x, m):
    """x at len(x) samples as m samples over the same time (band-limited, periodic: the ends must be quiet)"""
    X = np.fft.rfft(x)
    Y = np.zeros(m // 2 + 1, complex)
    k = min(len(X), len(Y))
    Y[:k] = X[:k]
    return np.fft.irfft(Y, m) * (m / len(x))


def fade(n):
    return 0.5 - 0.5 * np.cos(np.pi * np.arange(n) / n)


def take(emu, out, gain=(-2.4, -3.7), ppm=230.0, clone_ppm=0.0, noise=(-92.5, -93.2, -85.8, -87.0), seed=1,
         lines=(), pitches=(), clone_emu=None):
    d = json.load(open(emu + '.json'))
    rate, x = fwbench.channels(emu + '.wav')
    x2 = None
    if clone_emu:
        if [h for _, h in json.load(open(clone_emu + '.json'))['sent']] != [h for _, h in d['sent']]:
            sys.exit(f'{clone_emu}: not a render of the same script')
        x2 = fwbench.channels(clone_emu + '.wav')[1]
        k = min(len(x), len(x2))
        x, x2 = x[:k], x2[:k]
    m = int(round(len(x) * RATE / rate * (1 + ppm * 1e-6)))
    y = np.zeros((m, 4))
    for ch in (0, 1):
        y[:, ch] = resample(x[:, ch], m)
        c = (y[:, ch] if x2 is None else resample(x2[:, ch], m)) * 10 ** (gain[ch] / 20)
        if clone_ppm:
            c = resample(c, int(round(m * (1 - clone_ppm * 1e-6))))     # played faster: fewer samples for the same
            c = np.r_[c, np.zeros(m)][:m]
        y[:, ch + 2] = c
    del x, x2
    plant(y, d['sent'], ppm, lines, pitches)
    rng = np.random.default_rng(seed)
    for ch in range(4):
        y[:, ch] += rng.standard_normal(m) * 10 ** (noise[ch] / 20)
    write(out, y, dict(sent=d['sent'], recv=[], frames=m,
                       fake=dict(emu=emu, clone_emu=clone_emu, gain_db=list(gain), ppm=ppm, clone_ppm=clone_ppm,
                                 noise_dbfs=list(noise), lines=[list(l) for l in lines], pitches=[list(p) for p in pitches])))
    print(f'{out}.wav: {m} frames ({m / RATE:.1f} s), gain {gain[0]:+.2f} / {gain[1]:+.2f} dB, {ppm:+.0f} ppm'
          + (f', clone {clone_ppm:+.0f} ppm' if clone_ppm else '') + (f', clone = {clone_emu}' if clone_emu else '') + planted(lines, pitches))


def planted(lines, pitches):
    return (''.join(f'; planted line: gesture {g} {hz:.1f} Hz {v:+.1f} dB' for g, hz, v in lines)
            + ''.join(f'; planted pitch: gesture {g} {c:+.1f} cent' for g, c in pitches))


def plant(y, sent, ppm, lines, pitches):
    """the planted differences, into the clone's channels of y [frames, 4]"""
    G = abcmp.gestures(sent)
    k = 1 + ppm * 1e-6
    e = RATE // 100
    for g, cents in pitches:
        a, b = int((G[g][0] * k - 0.05) * RATE), int((G[g][1] * k + 0.5) * RATE)
        for ch in (2, 3):
            seg = y[a:b, ch].copy()
            s = resample(seg, int(round(len(seg) * 2 ** (-cents / 1200))))
            s = np.r_[s, np.zeros(len(seg))][:len(seg)]
            s[:e] = seg[:e] * (1 - fade(e)) + s[:e] * fade(e)
            s[-e:] = s[-e:] * (1 - fade(e)) + seg[-e:] * fade(e)
            y[a:b, ch] = s
    for g, hz, dbv in lines:
        a, b = int((G[g][0] * k - 0.05) * RATE), int((G[g][1] * k + 0.5) * RATE)
        for ch in (2, 3):
            S = np.fft.rfft(y[a:b, ch])
            f = np.fft.rfftfreq(b - a, 1 / RATE)
            S[np.abs(f - hz) <= 4.0] *= 10 ** (dbv / 20)
            y[a:b, ch] = np.fft.irfft(S, b - a)


def write(out, y, j):
    with wave.open(out + '.wav', 'wb') as w:
        w.setnchannels(4); w.setsampwidth(3); w.setframerate(RATE)
        for i in range(0, len(y), RATE * 10):
            q = np.clip(np.round(y[i:i + RATE * 10].astype(np.float64) * 2 ** 23), -2 ** 23, 2 ** 23 - 1).astype('<i4')
            w.writeframes(np.ascontiguousarray(q).view(np.uint8).reshape(-1, 4)[:, :3].tobytes())
    json.dump(j, open(out + '.json', 'w'))


def replant(take_base, out, lines, pitches):
    """a finished fake take with differences planted into it"""
    j = json.load(open(take_base + '.json'))
    rate, y = abcmp.load(take_base + '.wav')
    y = y.astype(np.float64)
    plant(y, j['sent'], j['fake']['ppm'], lines, pitches)
    j['fake'] = dict(j['fake'], lines=[list(l) for l in lines], pitches=[list(p) for p in pitches], planted_into=take_base)
    write(out, y, j)
    print(f'{out}.wav: {take_base}' + planted(lines, pitches))


def main():
    a = sys.argv[1:]

    def opt(name, n=1, default=None, conv=float):
        if name in a:
            i = a.index(name)
            v = [conv(x) for x in a[i + 1:i + 1 + n]]
            del a[i:i + 1 + n]
            return v[0] if n == 1 else v
        return default

    def multi(name, n):
        out = []
        while name in a:
            out.append(opt(name, n))
        return out
    if len(a) >= 3 and a[0] == 'render':
        return render(a[1], a[2], opt('--pad', default=0.0), opt('--labels', conv=str))
    if len(a) >= 3 and a[0] == 'take':
        kw = dict(gain=opt('--gain', 2, (-2.4, -3.7)), ppm=opt('--ppm', default=230.0),
                  clone_ppm=opt('--clone-ppm', default=0.0), noise=opt('--noise', 4, (-92.5, -93.2, -85.8, -87.0)),
                  seed=opt('--seed', default=1, conv=int), clone_emu=opt('--clone-emu', conv=str),
                  lines=[(int(g), hz, v) for g, hz, v in multi('--line', 3)],
                  pitches=[(int(g), c) for g, c in multi('--pitch', 2)])
        return take(a[1], a[2], **kw)
    if len(a) >= 3 and a[0] == 'plant':
        return replant(a[1], a[2], [(int(g), hz, v) for g, hz, v in multi('--line', 3)],
                       [(int(g), c) for g, c in multi('--pitch', 2)])
    sys.exit(__doc__)


if __name__ == '__main__':
    sys.exit(main())
