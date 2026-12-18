# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Bench item K1 (SMOOTH entry 1, the cutoff modulation, above and below 8000H) against the LA32 model: make check-la32-k1.

  k1cmp.py            the comparison (make check-la32-k1)
  k1cmp.py plants     the two planted faults, each must be caught with its expected diagnostic (make check-la32-k1-plants)

The instrument's take is the capture set 2026-12-06/k1 (its README: factory patch 1-1 changed by DT1 to one resonant SAW
partial, upper 1, cutoff 50, resonance 30; C3 held; channel pressure 0, 16 ... 112, 127 for 2 s each with TVF aftertouch
range +7, then -7; entry 1 = 8000H, 8A00H ... BC00H, C600H, CF60H and 8000H, 7600H ... 3A00H, 30A0H).

1. The same MIDI script (the capture's k1.txt) runs in build/d550emu as the bench's emulator run took it for the capture, with
   --la32-log (build/k1/k1.la32) and --fx-log (the reverb chip's words: the two upper partials' coefficients 70H / 50H);
   the sent times must be the bench's (bench.json).
2. The log is replayed through build/la32sim --both (la32.cpp and the scheduled reference la32sched.h, every frame compared:
   the run fails on any difference). Between the windows the writes go in at their own times (logt); inside the 18 windows
   the capture was measured in (0.5-1.9 s after each pressure step) every byte goes in between the frames its time falls
   between, and the eight accumulators are printed per frame. The tone's signal is what the reverb chip's EQ input takes:
   B4 (upper partial 1, the resonant SAW) x coefficient 70H + A2 (upper partial 2, TVA level 0, about -42 dB under the
   first window's fundamental, with its LFO on the level) x coefficient 50H (model/emu/d550.cpp, mix).
3. Per window, that signal against the left channel of bench.wav (the analog output); levels in dB relative to the
   fundamental of the range's first window (8000H), each signal's own f0: the harmonic levels h1-h75, and the resonance,
   the peak of the harmonic levels with the sawtooth's 1/n taken out (20 log n added), as a harmonic number: the
   power-weighted mean of log n over the harmonics (from h2 on) within 6 dB of the highest (a peak that spans two or three
   harmonics is not decided by one of them). PASS needs, in every window: |level difference| <= 3 dB for every harmonic
   above -40 dB in either signal, and <= 0.5 dB for the fundamental (the measure of the closed filter below 8000H: about
   0.75 dB per step there); where the resonance stands out (at h8 or above, its highest harmonic above -40 dB, at least
   10 dB over the median of the corrected levels in the bench take) its centre within 0.03 octave (half a step of entry 1:
   256 = 1/16 octave). The instrument's analog path tilts the high harmonics by up to about +2.5 dB at 8 kHz against the
   LA32's words (seen in every window from B200H on, i.e. below C000H too), and a few low harmonics sit about 1.3 dB apart in
   every window (h9, h14: independent of the cutoff), hence 3 dB.

Planted faults (each must be caught with its own diagnostic):
  clamp   the entry-1 words of the log limited to C000H before the replay (a model whose cutoff modulation stops at C000H,
          the hypothesis of the capture's README): exactly the windows C600H and CF60H must fail, on the resonance centre
  shift   every entry-1 word one step (256) higher (a model whose offset is one step off): windows above 8000H must fail
          on the resonance centre and windows below 8000H (on the fundamental)
  k1cmp.py plants runs both and checks those diagnostics.
The emulator run (build/k1/) is reused while build/d550emu, the script and the patch file are older than its logs."""
import os
import subprocess
import sys
import wave

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import fwbench  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import need  # noqa: E402  the inputs' places (docs/checks.md)
CAP = os.path.join(ROOT, need.path('captures', '2026-12-06/k1'))
OUT = os.path.join(ROOT, 'build', 'k1')
SIM = os.path.join(ROOT, 'build', 'la32sim')
EMU = os.path.join(ROOT, 'build', 'd550emu')
SR = 32000
LEVEL_TOL, LEVEL_FLOOR = 3.0, -40.0
CENTRE_TOL, PROMINENT, MIN_H = 0.03, 10.0, 8
H1_TOL = 0.5
K = 75


def load_wav(p):
    w = wave.open(p)
    n, sr, ch, sw = w.getnframes(), w.getframerate(), w.getnchannels(), w.getsampwidth()
    b = w.readframes(n)
    if sw == 2:
        x = np.frombuffer(b, dtype='<i2').astype(float)
    else:
        r = np.frombuffer(b, dtype=np.uint8).reshape(-1, 3)
        x = (r[:, 0].astype(np.int32) | r[:, 1].astype(np.int32) << 8 | r[:, 2].astype(np.int8).astype(np.int32) << 16).astype(float)
    return x.reshape(-1, ch)[:, 0], sr


def harmonics(x, sr):
    """the amplitudes of h1..hK (each signal's own f0, from the fundamental's peak)"""
    sp = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    f = np.fft.rfftfreq(len(x), 1 / sr)
    i = np.searchsorted(f, 120) + int(np.argmax(sp[(f >= 120) & (f < 145)]))
    a, b, c = np.log(sp[i - 1:i + 2] + 1e-9)
    f0 = f[i] + 0.5 * (a - c) / (a - 2 * b + c) * (f[1] - f[0])
    h = []
    for k in range(1, K + 1):
        j = np.searchsorted(f, k * f0)
        h.append(sp[j - 2:j + 3].max())
    return np.array(h) + 1e-9


def resonance(lv):
    """(centre as a harmonic number, the level of its highest harmonic, its prominence) from the levels in dB: the
    sawtooth's 1/n taken out, the power-weighted mean of log n over the harmonics from h2 on within 6 dB of the highest"""
    corr = lv + 20 * np.log10(np.arange(1, K + 1))
    top = float(corr[1:].max())
    k = np.arange(2, K + 1)
    w = np.where(corr[1:] >= top - 6, 10 ** (corr[1:] / 10), 0)
    m = 1 + int(np.argmax(corr[1:]))
    return float(np.exp(np.sum(w * np.log(k)) / np.sum(w))), float(lv[m]), top - float(np.median(corr[1:]))


def run_emulator():
    os.makedirs(OUT, exist_ok=True)
    log, fx = os.path.join(OUT, 'k1.la32'), os.path.join(OUT, 'k1.fx')
    deps = [EMU, os.path.join(CAP, 'k1.txt'), os.path.join(ROOT, 'build', 'fw-cov', 'p0.syx')]
    if all(os.path.exists(x) and all(os.path.getmtime(d) < os.path.getmtime(x) for d in deps) for x in (log, fx)):
        return log, fx
    print('k1: the take\'s script in build/d550emu (about 40 s) ...', flush=True)
    fwbench.emu(os.path.join(CAP, 'k1.txt'), os.path.join(OUT, 'emu'), usb=True,
                extra=['--la32-log', log + '.tmp', '--fx-log', fx + '.tmp'])
    os.replace(log + '.tmp', log)
    os.replace(fx + '.tmp', fx)
    return log, fx


def coefficients(fx):
    """the last accepted words of the reverb chip's registers 70H / 50H (upper partials 1 / 2; odd parity = accepted)"""
    c = {}
    for line in open(fx):
        p = line.split()
        if len(p) == 7 and p[1] == 'reverb':
            r = [int(x, 16) for x in p[2:]]
            if sum(bin(x).count('1') for x in r) & 1 and r[0] & 0x7f in (0x70, 0x50):
                c[r[0] & 0x7f] = (r[4] << 8 | r[3]) & 0x7ff
    if set(c) != {0x70, 0x50}:
        sys.exit('k1: the coefficients 70H / 50H are not in the fx log')
    return c[0x70], c[0x50]


def log_offset_and_steps():
    """the log's time minus the bench's time, the 18 window starts (bench time) and the two note-on times (bench time)"""
    import json
    bench = json.load(open(os.path.join(CAP, 'bench.json')))['sent']
    emu = json.load(open(os.path.join(OUT, 'emu.json')))['sent']
    if [m for _, m in bench] != [m for _, m in emu] or max(abs(a[0] - b[0]) for a, b in zip(bench, emu)) > 0.002:
        sys.exit('k1: the emulator\'s script is not the bench\'s (bench.json / build/k1/emu.json)')
    first = float(open(os.path.join(OUT, 'emu.emu.txt')).readline().split()[0])
    off = first - emu[0][0]
    steps = [t for t, m in bench if m.startswith('d0')]
    # D0 00 before the note, D0 00 with the note (the first window), the other eight, D0 00 after the note off: per range
    on = [t for t, m in bench if m.startswith('9030')]
    wins = []
    for t_on in on:
        wins += [t for t in steps if t_on < t < t_on + 18.5][:9]
    if len(wins) != 18:
        sys.exit(f'k1: {len(wins)} pressure steps found in bench.json, 18 expected')
    return off, wins, on


def note_slots(ev, on_log):
    """per note the slot the firmware gave it: the entry of the first WAVE (file 1) word written after the note-on"""
    out = []
    for t_on in on_log:
        out.append(next(((a >> 1) & 31 for t, a, v in ev if t >= t_on and 0x40 <= a < 0x80 and a & 1), None))
        if out[-1] is None:
            sys.exit('k1: no WAVE write after a note-on in the log')
    return out


def read_log(log):
    ev = []
    for line in open(log):
        p = line.split()
        if len(p) != 3:
            continue
        t, a, v = float(p[0]) / 1e6, int(p[1], 16), int(p[2], 16)
        ev.append((t, a, v))
    return ev


def plant(ev, kind):
    """entry-1 words (file 5, entries 8g + 1) changed as the planted fault says; the log's byte pairs rewritten"""
    out, lo = [], {}
    for t, a, v in ev:
        if (a & 0x1c0) != 0x1c0 and a >> 6 == 5 and ((a >> 1) & 7) == 1:
            if a & 1 == 0:
                lo[a] = (t, v)
                continue
            w = v << 8 | lo[a - 1][1]
            w = min(w, 0xC000) if kind == 'clamp' else min(w + 0x100, 0xFFFF)
            out.append((lo[a - 1][0], a - 1, w & 255))
            out.append((t, a, w >> 8))
            continue
        out.append((t, a, v))
    return out


def replay(ev, wins_log, n):
    """la32sim --both over the log; per window the eight accumulators of its n frames (an array n x 8)"""
    path = os.path.join(OUT, 'replay.la32')
    with open(path, 'w') as f:
        for t, a, v in ev:
            f.write(f'{t * 1e6:14.1f} {a:03X} {v:02X}\n')
    cmd, prev, j = [], 0.0, 0
    for s in wins_log:
        cmd.append(f'logt {path} {prev:.6f} {s:.6f}')
        while j < len(ev) and ev[j][0] < s:
            j += 1
        done = 0
        while j < len(ev) and ev[j][0] < s + n / SR:
            t, a, v = ev[j]
            k = min(n, int((t - s) * SR))
            if k > done:
                cmd.append(f'out {k - done}')
                done = k
            cmd.append(f'b {a:X} {v:X}')
            j += 1
        if n > done:
            cmd.append(f'out {n - done}')
        prev = s + n / SR
    r = subprocess.run([SIM, '--both'], input='\n'.join(cmd) + '\n', capture_output=True, text=True)
    lines = r.stdout.split('\n')
    both = [l for l in lines if l.startswith('both:')]
    rows = []
    for l in lines:
        p = l.split()
        if len(p) == 8 and all(x.lstrip('-').isdigit() for x in p):
            rows.append([int(x) for x in p])
    if len(rows) != n * len(wins_log):
        sys.exit(f'k1: la32sim gave {len(rows)} frames, {n * len(wins_log)} expected\n{r.stderr[-2000:]}')
    acc = np.array(rows, float)
    return [acc[i * n:(i + 1) * n] for i in range(len(wins_log))], r.returncode, (both[-1] if both else '')


def judge(kind):
    """the 18 windows through the model (with the planted fault KIND, or None); [(word, [reasons])] of the failing ones"""
    log, fx = run_emulator()
    c70, c50 = coefficients(fx)
    off, wins, on = log_offset_and_steps()
    n = int(1.4 * SR)
    wins_log = [t + 0.5 + off for t in wins]
    ev = read_log(log)
    nslot = note_slots(ev, [t + off for t in on])
    slots = [nslot[i // 9] for i in range(18)]
    print(f'k1: partial 1 of the notes in slots {nslot[0]} and {nslot[1]}; coefficients 70H / 50H = {c70} / {c50}')
    words, lo, cur, j = {}, {}, {}, 0                  # the entry-1 target of the slot's group at each window's start
    for t, a2, v in ev:
        while j < len(wins_log) and t >= wins_log[j]:
            words[wins_log[j]] = cur.get(0x142 + (slots[j] & 24) * 2)
            j += 1
        if (a2 & 0x1c0) == 0x140 and (a2 >> 1) & 7 == 1:
            if a2 & 1:
                cur[a2 - 1] = v << 8 | lo.get(a2 - 1, 0)
            else:
                lo[a2] = v
    if kind:
        ev = plant(ev, kind)
    accs, rc, both = replay(ev, wins_log, n)
    model = [np.clip(a[:, 4], -32768, 32767) * c70 + np.clip(a[:, 2], -32768, 32767) * c50 for a in accs]
    xb, srb = load_wav(os.path.join(CAP, 'bench.wav'))
    hm = [harmonics(x, SR) for x in model]
    hb = [harmonics(xb[int((t + 0.5) * srb):int((t + 0.5) * srb) + int(1.4 * srb)], srb) for t in wins]
    fails = []
    print('k1: per window the entry-1 word; the resonance as a harmonic number, model / bench (difference in octaves); the '
          'fundamental; the largest level difference of the harmonics above %.0f dB (levels re the fundamental of the '
          'range\'s first window)' % LEVEL_FLOOR + (f'; planted fault: {kind}' if kind else ''))
    for i, w in enumerate(wins_log):
        r = i - i % 9
        lm = 20 * np.log10(hm[i] / hm[r][0])
        lb = 20 * np.log10(hb[i] / hb[r][0])
        use = np.maximum(lm, lb) > LEVEL_FLOOR
        dl = np.where(use, lm - lb, 0)
        kmax = int(np.argmax(np.abs(dl)))
        cm, _, _ = resonance(lm)
        cb, lvb, pb = resonance(lb)
        judged = pb >= PROMINENT and lvb > LEVEL_FLOOR and cb >= MIN_H
        doct = float(np.log2(cm / cb))
        why = []
        if abs(dl[kmax]) > LEVEL_TOL:
            why.append('level')
        if use[0] and abs(dl[0]) > H1_TOL:
            why.append('h1')
        if judged and abs(doct) > CENTRE_TOL:
            why.append('centre')
        wd = words.get(w)
        print(f'  {"+7" if i < 9 else "-7"} {wd:04X}  resonance h{cm:5.2f} / h{cb:5.2f} ({doct:+.3f} oct'
              f'{"" if judged else ", not judged"})  h1 {lm[0]:6.1f} / {lb[0]:6.1f} dB  level h{kmax + 1} {dl[kmax]:+.1f} dB  '
              f'{"FAIL " + "+".join(why) if why else "ok"}')
        if why:
            fails.append((wd, why))
    print(f'k1: la32sim --both: {both}')
    if rc:
        fails.append(('both', ['the scheduled reference differs from la32.cpp']))
    print(f'k1: {18 - sum(1 for w, _ in fails if w != "both")} / 18 windows pass')
    if fails:
        print('k1: failing ' + ', '.join(f'{w if isinstance(w, str) else "%04X" % w} ({"+".join(y)})' for w, y in fails))
    return fails


def main():
    a = sys.argv[1:]
    for p in (SIM, EMU):
        if not os.access(p, os.X_OK):
            sys.exit(f'k1: {p} missing (make {os.path.relpath(p, ROOT)})')
    if a == ['plants']:
        ok = True
        f = judge('clamp')
        exp = {0xC600, 0xCF60}
        good = {w for w, y in f} == exp and all('centre' in y for w, y in f)
        print(f'k1 plant clamp: {"caught as expected" if good else "NOT as expected"} (expected: exactly C600 and CF60 on '
              f'the centre)')
        ok &= good
        f = judge('shift')
        good = (any(w != 'both' and w > 0x8000 and 'centre' in y for w, y in f) and
                any(w != 'both' and w < 0x8000 and 'h1' in y for w, y in f) and 'both' not in [w for w, _ in f])
        print(f'k1 plant shift: {"caught as expected" if good else "NOT as expected"} (expected: windows above 8000H on '
              f'the centre and windows below 8000H on the fundamental)')
        ok &= good
        print('k1 plants: ' + ('PASS 2 / 2' if ok else 'FAIL'))
        sys.exit(0 if ok else 1)
    if a:
        sys.exit(__doc__)
    if judge(None):
        print('k1: FAIL')
        sys.exit(1)
    print('k1: PASS')


if __name__ == '__main__':
    main()
