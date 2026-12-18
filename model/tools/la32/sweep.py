# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""LA32 bench sweep (docs/la32_registers.md, "Bench through the monitor"): each case sets up to two partials, partial 16 on
out0-A (bus slot 47, 'lower1') and partial 17 on out2-B (slot 15, 'lower2', pan 0), both with their own reset (slots with
bit 3 clear). Sequence per case: all partials silent (both ramps to 0), the case's partials held (PITCH FFFF), their
registers written (ramps at speed 127, so they sit exactly on their targets before the capture), then released (PITCH last).
The capture is compared with the model by an exact phase search per word (exp.phasefit).

  sweep.py run CASES...      capture (bench) and compare;  sweep.py check CASES...  compare stored captures again
  sweep.py list"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import exp
import la32bench as B


def part(p, out, pan, pitch, f0, f2, wave, ctrl_hi=0x01, mode=1, pcm=0, ring=0):
    """registers of one partial: f0 / f2 = ramp targets of files 0 / 2 (speed 127), wave = file 1, ctrl = b15-8 | pcm b7 |
    mode b6 | ring b5 | out b4-3 | pan b2-0; returns (setup writes, release write)"""
    ctrl = ctrl_hi << 8 | pcm << 7 | mode << 6 | ring << 5 | out << 3 | pan
    return [(B.reg(0, p), f0 << 8 | 0x7F), (B.reg(2, p), f2 << 8 | 0x7F), (B.reg(1, p), wave), (B.reg(4, p), ctrl)], \
           (B.reg(3, p), pitch)


def syn(p, word, pitch=0x9134, cut=0xFF, amp=0xFF, res=0, pw=0, saw=1, ctrl_hi=0x01, ring=0):
    out, pan = (0, 7) if word == 'lower1' else (2, 0)
    return part(p, out, pan, pitch, cut, amp, res << 8 | pw, ctrl_hi, saw, 0, ring)


CASES = {}


def case(name, a=None, b=None):
    """a: kwargs of partial 16 (word lower1), b: of partial 17 (word lower2)"""
    CASES[name] = dict(a=a, b=b)


# synth: sawtooth / square, filter open, then cutoff, resonance, pulse width, level, pitch, the CTRL high byte
case('s_open', dict(), dict(saw=0))
case('s_cut', dict(cut=0x40), dict(cut=0xA0))
case('s_cut2', dict(cut=0x10), dict(cut=0x70))
case('s_res', dict(cut=0x60, res=0x80), dict(cut=0x90, res=0xC0))
case('s_res2', dict(cut=0x40, res=0xFF), dict(cut=0xC0, res=0x40))
case('s_pw', dict(saw=0, pw=0x40), dict(saw=0, pw=0x80))
case('s_pw2', dict(saw=0, pw=0xC0, cut=0x80), dict(saw=0, pw=0xFF))
case('s_amp', dict(amp=0x80), dict(amp=0x30))
case('s_amp2', dict(amp=0xC0, cut=0x50, res=0x60), dict(amp=0x10))
case('s_pitch', dict(pitch=0x6000), dict(pitch=0xB000))
case('s_pitch2', dict(pitch=0xD123, cut=0xE0), dict(pitch=0x7A55, saw=0, pw=0x30))
case('s_hi', dict(ctrl_hi=0x00), dict(ctrl_hi=0x08))
case('s_hi2', dict(ctrl_hi=0x0F, cut=0x80), dict(ctrl_hi=0x1F, saw=0, cut=0x80))


def setup_of(c):
    regs, rel = [], []
    for p, k in ((16, 'a'), (17, 'b')):
        if c[k] is not None:
            r, x = syn(p, 'lower1' if k == 'a' else 'lower2', **c[k])
            regs += r
            rel.append(x)
    return regs, rel


SILENT = [x for p in range(32) for x in ((B.reg(0, p), 0x00FF), (B.reg(2, p), 0x00FF))]


def run_case(name, hw, scope=None):
    c = CASES[name]
    regs, rel = setup_of(c)
    if hw:
        B.write(SILENT + [(B.reg(3, p), 0xFFFF) for p in (16, 17)] + exp.SMOOTH + regs + rel)
        d = scope.capture('lo', name)
    else:
        d = B.load(name)
    res = {}
    for p, k, w, acc in ((16, 'a', 'lower1', 0), (17, 'b', 'lower2', 6)):
        if c[k] is None:
            continue
        h = d[w]
        hits, bp, bk = exp.phasefit(regs + rel, h, p, acc, tol=0, n=len(h))
        res[w] = dict(exact=bk, n=len(h), phases=[x[0] for x in hits][:4], peak=int(np.abs(h).max()))
        if not hits:   # the best within a tolerance, for the report
            for tol in (1, 2, 4, 8, 16, 64):
                ht, bp2, bk2 = exp.phasefit(regs + rel, h, p, acc, tol=tol, n=40)
                if ht:
                    res[w]['tol'] = tol
                    res[w]['phase_tol'] = ht[0][0]
                    break
        print(f'{name} {w} p{p} {c[k]}: exact {bk} / {len(h)}' + (f', within {res[w].get("tol")}' if not hits else '')
              + f', peak {res[w]["peak"]}', flush=True)
    return res


if __name__ == '__main__':
    cmd = sys.argv[1]
    names = sys.argv[2:] or list(CASES)
    if cmd == 'list':
        for n, c in CASES.items():
            print(n, c)
        sys.exit()
    scope = B.Scope() if cmd == 'run' else None
    out = os.path.join(B.OUT, 'sweep.json')
    allres = json.load(open(out)) if os.path.exists(out) else {}
    for n in names:
        allres[n] = dict(case=CASES[n], result=run_case(n, cmd == 'run', scope))
        json.dump(allres, open(out, 'w'), indent=1)
