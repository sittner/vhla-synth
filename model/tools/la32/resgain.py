#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The LA32's resonance gain constants (CTRL b15-13) by audio: instrument against emulator over MIDI.

docs/la32_registers.md, "Resonance gain on the bench" (measured 2026-12-02).  The test's script and patch are made by
The capture set 2026-12-02/resonance (its mkres.py): per resonance value R (0-30) one note per key, silence between; the
firmware writes b15-13 = (R + 1) >> 2.

  resgain.py fit SCRIPT --hw TAKE.wav [TAKE2.wav ...] --emu EMU.wav [--pert NAME=RENDER.wav ...] [--json OUT.json]
                                  [--lift DB | --move DB] [--below DB]
      Every note is found by its onset (fwbench.notes; never by the script's times, the takes and the renders start
      at different offsets) and matched to the script's steps in order; a count that differs is an error.  Per note
      the harmonic levels (dB) of its middle (onset + 0.25 s ... end - 0.1 s).
      Normalisation: per take and key, the mean harmonic levels of the notes with R = 0-2 (b15-13 = 0, pinned, and
      no resonance in the sound) are the reference; each note is taken relative to its own take's reference, the
      renders relative to theirs.  This takes out the level offset and the analog frequency response.
      Lines: per step the harmonics within BELOW dB (default 45) of the note's strongest line that the resonance lifts
      by more than LIFT dB (default 3) over R = 0-2 in the model's render, against the median line's change
      (the firmware's level reduction moves all lines): the resonance peak.  With --move: the lines within BELOW dB
      that any --pert render moves by more than MOVE dB instead (for the low indices, whose peak lifts no line by 1 dB).
      Per step and candidate (the model, each --pert render with changed constants): err = the rms over the lines and
      takes of (instrument - candidate), both normalised; move = the rms of (candidate - model) on the same lines
      (what that change of a constant does); spread = the rms of take 1 - take 2 per take (the repeat); bias = the
      mean of instrument - model.  Then the same per b15-13 value, over its steps.  With three takes or more, a take
      whose lines on a note are more than 0.1 dB rms from the takes' median is left out of that note (a disturbance
      on the instrument's side; listed).
      Also per step: the level (rms) against R = 0-2 on the instrument and in the model (the firmware's level
      reduction of L:043C), and the frequency and lift of the line the resonance lifts most, instrument and model.
  resgain.py notes WAV            the notes found (onset, length, level), by the bench's note finder
"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import fwbench  # noqa: E402

FMAX = 12000.0          # harmonics up to here (the emulator renders at 32 kHz)
OUTLIER = 0.1           # dB rms: a take this far from the takes' median on a note's lines is disturbed there


def steps(script):
    """[(resonance, key)] of the script, in order"""
    out, r = [], None
    for line in open(script):
        w = line.split()
        if len(w) >= 9 and w[1:5] == ['F0', '41', '00', '14'] and w[5:9] == ['12', '00', '00', '0E']:
            r = int(w[9], 16)
        elif len(w) == 4 and w[1].upper() == '90' and int(w[3], 16) > 0:
            out.append((r, int(w[2], 16)))
    return out


def harmonics(rate, seg, key):
    """(f0, [level dB of harmonic 1 ... n]) of a steady piece, f0 near the key's equal-tempered pitch"""
    n = 1 << 19
    sp = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), n)) * 4 / len(seg)
    df = rate / n
    top = sp[int(25 / df):int(FMAX / df)].max()
    for octave in (0.5, 1, 2):          # the LA32's square sounds an octave below its sawtooth at the same pitch word
        fn = 440.0 * 2 ** ((key - 69) / 12) * octave
        lo, hi = int(fn * 0.97 / df), int(fn * 1.03 / df)
        f0 = (lo + int(np.argmax(sp[lo:hi]))) * df
        if sp[lo:hi].max() > top / 100:     # within 40 dB of the strongest line: the fundamental
            break
    else:
        sys.exit(f'key {key}: no fundamental found near the key\'s pitch, an octave below or above')
    lv = []
    for h in range(1, int(FMAX / f0) + 1):
        c = h * f0 / df
        a, b = int(c * 0.995), int(c * 1.005) + 2
        lv.append(20 * np.log10(sp[a:b].max() + 1e-30))
    return f0, np.array(lv)


def measure(path, st):
    """per note of the recording: dict(onset, rms dB, f0, harmonic levels)"""
    rate, x = fwbench.audio(path)
    found = fwbench.notes(path)
    if len(found) != len(st):
        sys.exit(f'{path}: {len(found)} notes found, the script has {len(st)}')
    out = []
    for (r, key), (t0, ln, _att, _lev) in zip(st, found):
        seg = x[int((t0 + 0.25) * rate):int((t0 + ln - 0.1) * rate)]
        seg = seg - seg.mean()
        f0, lv = harmonics(rate, seg, key)
        out.append(dict(res=r, key=key, onset=t0, rms=20 * np.log10(np.sqrt((seg ** 2).mean()) + 1e-30), f0=f0, h=lv))
    return out


def refs(st, take):
    """per key: (mean harmonic levels, mean rms) of the notes of resonance 0-2 (b15-13 = 0)"""
    out = {}
    for k in sorted({k for _, k in st}):
        idx = [i for i, (r, kk) in enumerate(st) if kk == k and r <= 2]
        m = min(len(take[i]['h']) for i in idx)
        out[k] = (np.mean([take[i]['h'][:m] for i in idx], axis=0), np.mean([take[i]['rms'] for i in idx]))
    return out


def lines(st, emu, eref, i, below=45.0, lift=3.0):
    """the harmonics of step i the test looks at: within BELOW dB of the note's strongest line and lifted by the
    resonance more than LIFT dB over the same key's resonance 0-2 (in the model's render), relative to the median
    line's change"""
    e, b = emu[i]['h'], eref[st[i][1]][0]
    m = min(len(e), len(b))
    strong = e[:m] > e.max() - below
    lift_h = e[:m] - b[:m]
    lift_h = lift_h - np.median(lift_h[strong])        # the level reduction of L:043C moves every line: taken off
    return np.flatnonzero(strong & (lift_h > lift))


def fit(a):
    """the per-step and per-index table; see the module's doc"""
    opt = {'--hw': [], '--emu': [], '--pert': [], '--json': [], '--lift': ['3'], '--below': ['45'], '--move': []}
    cur = None
    for w in a[1:]:
        if w in opt:
            cur = w
        elif cur is None:
            sys.exit(__doc__)
        else:
            opt[cur].append(w)
    st = steps(a[0])
    hws = [measure(f, st) for f in opt['--hw']]
    emu = measure(opt['--emu'][0], st)
    perts = [(n.split('=')[0], measure(n.split('=')[1], st)) for n in opt['--pert']]
    eref, hrefs = refs(st, emu), [refs(st, h) for h in hws]
    cands = [('model', emu)] + perts
    names = [n for n, _ in cands]
    rows, per_idx, dropped = [], {}, []
    for i, (r, k) in enumerate(st):
        if opt['--move']:              # the lines a changed constant moves by more than MOVE dB (any --pert render)
            e = emu[i]['h']
            m = min([len(e)] + [len(c[i]['h']) for _, c in perts])
            mv = np.max([np.abs(c[i]['h'][:m] - e[:m]) for _, c in perts], axis=0)
            sel = np.flatnonzero((e[:m] > e.max() - float(opt['--below'][-1])) & (mv > float(opt['--move'][-1])))
        else:
            sel = lines(st, emu, eref, i, float(opt['--below'][-1]), float(opt['--lift'][-1]))
        row = dict(res=r, key=k, idx=(r + 1) >> 2, n=int(len(sel)))
        row['hw_level'] = float(np.mean([h[i]['rms'] - hr[k][1] for h, hr in zip(hws, hrefs)]))
        row['emu_level'] = float(emu[i]['rms'] - eref[k][1])
        m = min([len(emu[i]['h']), len(eref[k][0])] + [len(h[i]['h']) for h in hws] + [len(hr[k][0]) for hr in hrefs])
        le = emu[i]['h'][:m] - eref[k][0][:m]
        lh = np.mean([h[i]['h'][:m] - hr[k][0][:m] for h, hr in zip(hws, hrefs)], axis=0)
        row['peak_emu'] = float((np.argmax(le) + 1) * emu[i]['f0'])
        row['peak_hw'] = float((np.argmax(lh) + 1) * hws[0][i]['f0'])
        row['lift_emu'], row['lift_hw'] = float(le.max()), float(lh.max())
        if len(sel):
            x = np.array([h[i]['h'][sel] - hr[k][0][sel] for h, hr in zip(hws, hrefs)])   # the takes, normalised
            keep = np.arange(len(hws))
            if len(hws) >= 3:          # a take that leaves the other takes' median on this note: disturbed, left out
                dev = np.sqrt(((x - np.median(x, axis=0)) ** 2).mean(axis=1))
                keep = np.flatnonzero(dev <= OUTLIER)
                row['dropped'] = [int(t) + 1 for t in np.flatnonzero(dev > OUTLIER)]
                if row['dropped']:
                    dropped.append((r, k, row['dropped'], [float(v) for v in dev]))
            x = x[keep]
            d = {}
            for name, c in cands:
                d[name] = x - (c[i]['h'][sel] - eref[k][0][sel])
                row['err_' + name] = float(np.sqrt((d[name] ** 2).mean()))
                row['move_' + name] = float(np.sqrt(((c[i]['h'][sel] - emu[i]['h'][sel]) ** 2).mean()))
            if len(x) > 1:             # the repeat: the takes' standard deviation per line
                row['spread'] = float(np.sqrt(((x - x.mean(axis=0)) ** 2).sum() / (x.size - x.shape[1])))
            row['bias'] = float(d['model'].mean())
            acc = per_idx.setdefault(row['idx'], dict(n=0, sq={}, mv={}, sp=0.0))
            acc['n'] += d['model'].size
            for name in names:
                acc['sq'][name] = acc['sq'].get(name, 0.0) + float((d[name] ** 2).sum())
                acc['mv'][name] = acc['mv'].get(name, 0.0) + row['move_' + name] ** 2 * d[name].size
            acc['sp'] += row.get('spread', 0.0) ** 2 * d['model'].size
        rows.append(row)
    print(f'{"R":>3} {"idx":>3} {"key":>3} {"lvl hw":>7} {"emu":>6}  {"peak hw":>7} {"emu":>6} {"lift hw":>7} {"emu":>5}'
          f' {"n":>3} {"spread":>6} {"bias":>6}' + ''.join(f' {"err " + n:>12}' for n in names))
    for row in rows:
        line = (f'{row["res"]:3d} {row["idx"]:3d} {row["key"]:3d} {row["hw_level"]:7.2f} {row["emu_level"]:6.2f}  '
                f'{row["peak_hw"]:7.0f} {row["peak_emu"]:6.0f} {row["lift_hw"]:7.1f} {row["lift_emu"]:5.1f} {row["n"]:3d}')
        if row['n']:
            line += (f' {row.get("spread", float("nan")):6.2f} {row["bias"]:6.2f}'
                     + ''.join(f' {row["err_" + n]:12.2f}' for n in names))
        print(line)
    for r, k, t, dev in dropped:
        print(f'R {r} key {k}: take {t} left out (rms from the takes\' median: ' + ' / '.join(f'{v:.2f}' for v in dev) + ' dB)')
    print()
    print('per b15-13 value (rms over its steps\' lines and the takes)')
    print(f'{"idx":>3} {"lines":>5} {"spread":>6}' + ''.join(f' {"err " + n:>12} {"move":>5}' for n in names))
    summary = {}
    for ix in sorted(per_idx):
        acc = per_idx[ix]
        summary[ix] = dict(n=acc['n'], spread=float(np.sqrt(acc['sp'] / acc['n'])),
                           err={n: float(np.sqrt(acc['sq'][n] / acc['n'])) for n in names},
                           move={n: float(np.sqrt(acc['mv'][n] / acc['n'])) for n in names})
        s = summary[ix]
        print(f'{ix:3d} {s["n"]:5d} {s["spread"]:6.3f}' + ''.join(f' {s["err"][n]:12.3f} {s["move"][n]:5.3f}' for n in names))
    if opt['--json']:
        json.dump(dict(rows=rows, per_idx=summary), open(opt['--json'][0], 'w'), indent=1)


def main():
    a = sys.argv[1:]
    if len(a) >= 4 and a[0] == 'fit':
        return fit(a[1:])
    if len(a) == 2 and a[0] == 'notes':
        for t0, ln, _att, lev in fwbench.notes(a[1]):
            print(f'{t0:9.3f} s  length {ln:6.3f} s  level {lev:6.1f} dB')
        return
    sys.exit(__doc__)


if __name__ == '__main__':
    main()
