# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Chorus output stage bench (docs/mb87137.md, "Output stage"): all 16 logic probes on the DAC bus (IC10, D0-D15 = DC0-DC15), the
D-550 under the monitor EPROM (chsetup.sh). The reverb chip's output coefficients are set so that the DAC words are the chorus
outputs themselves: dry levels 1F / 20 / 5F / 60 = 0, wet 34 / 35 / 74 / 75 = 0, return 21 / 61 = 1, balance 36 / 76 = 1,
volume 01 = 1  ->  DAC (20 bits) = (256 out + 255 [+ 2 if out < 0]) >> 4, i.e. the 16-bit DAC word = out (+ 1 if negative) and
the low nibble is 15 (out >= 0) or 0 (out < 0).  Per frame: chorus inputs (Y3a lower, Y3b upper) and outputs (L, R), exact."""
import os, sys, pickle, time
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import mso, dacbus, chbench
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..')
OUT = os.path.join(ROOT, 'assets', 'captures', '2026-11-14', 'chorus')
FX = os.path.join(ROOT, os.environ.get('CHDIR', 'build/chbench'), 'chord_fx.txt')     # the program chsetup.sh replayed (CHDIR)
ONE = 0x2200                                    # e = 2, m = 0x200: exactly 1


def word(step, a1, a2, c14):
    """coefficient word: bit 14 set, bit 15 = odd parity over the step number and both words"""
    w = 0x4000 | (c14 & 0x3fff)
    return w | (0 if sum(bin(x).count('1') for x in (step, a1, a2, w)) & 1 else 0x8000)


def reverb(steps):
    """steps: {step: 14-bit coefficient}; the address word of each step is taken from the replayed fx log"""
    adr = {}
    for l in open(FX):
        p = l.split()
        if len(p) == 7 and p[1] == 'reverb':
            adr[int(p[2], 16)] = (int(p[3], 16), int(p[4], 16))
    pk = []
    for s, c in steps.items():
        w = word(s, *adr[s], c)
        pk.append(f'F800={s:02X} F801={adr[s][0]:02X} F802={adr[s][1]:02X} F803={w & 255:02X} F804={w >> 8:02X}')
    out = chbench.remon('poke ' + ' '.join(pk))
    if 'timeouts 0, reverb resend requests 0' not in out:
        raise RuntimeError(out)


FOUR = 0x3200                                   # e = 3, m = 0x200


def direct(fine=False):
    """fine: balance and volume = 4 each, so the DAC's 20 bits are the low 20 bits of the 24-bit return (8 fraction bits)"""
    g = FOUR if fine else ONE
    reverb({0x1f: 0, 0x20: 0, 0x5f: 0, 0x60: 0, 0x34: 0, 0x35: 0, 0x74: 0, 0x75: 0,
            0x21: ONE, 0x61: ONE, 0x36: g, 0x76: g, 0x01: g, 0x41: g})


def scope(ms=5):
    m = mso.MSO()
    m.setup(scale=ms * 1e-4, pos=ms * 4.9e-4)
    m.w(':ACQuire:MODE RTIMe')
    return m


def decode(c):
    """rows (xl, xu, L, R, nibL, nibR) per frame"""
    rows = []
    for w in dacbus.words(*c):
        s = dacbus.signed16
        rows.append((s(w['y3a']), s(w['y3b']), s(w['L16']), s(w['U16']), w['nibL'] & 15, w['nibU'] & 15))
    return np.array(rows, np.int64)


def grab(m, name, n=1):
    res = []
    for i in range(n):
        c = m.capture()
        pickle.dump(c, open(os.path.join(OUT, f'{name}_{i:02d}.pkl'), 'wb'))
        res.append(decode(c))
    return res


ZERO = {**chbench.BASE, **{r: 0 for r in range(0xC0, 0xD0)}, **{r: 0 for r in range(0x80, 0x90)}, **{r: 0 for r in range(0xA0, 0xB0)},
        0x8E: 0xFF0, 0x8F: 0xFE0, 0xAE: 0xFF0, 0xAF: 0xFE0}
_state = {}


def run(m, name, settings, n=2, settle=0.3):
    """settings: list of {register: value} on top of ZERO; stores <name>.json = [{regs, rows}] (rows = decode() of n windows,
    separated by a row of None)"""
    import json
    if os.path.exists(os.path.join(OUT, name + '.json')) and name != 'tmp' and not os.environ.get('CHDAC_OVERWRITE'):
        raise RuntimeError(f'capture set {name} exists (CHDAC_OVERWRITE=1 to replace it)')
    res = []
    for i, regs in enumerate(settings):
        want = {**ZERO, **regs}
        chbench.setregs({r: v for r, v in want.items() if _state.get(r) != v})
        _state.update(want)
        time.sleep(settle)
        res.append(dict(regs={f'{r:02X}': v for r, v in regs.items()}, win=[a.tolist() for a in grab(m, f'{name}_{i:02d}', n)]))
    json.dump(res, open(os.path.join(OUT, name + '.json'), 'w'))
    return res


if __name__ == '__main__':
    m = scope()
    if len(sys.argv) > 2 and sys.argv[2] == 'direct':
        direct()
    for a in grab(m, sys.argv[1]):
        print(len(a), 'frames')
        print(a[:40])
