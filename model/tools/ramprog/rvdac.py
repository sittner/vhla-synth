# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reverb output stage on the DAC bus (docs/mb87126.md, "Machine", output stage): all 16 logic pods on IC10 (D0-D15 = DC0-DC15,
pass B wiring), the 32 kHz sync on CH2 (MSO_TRIG), the D-550 under the monitor in the chsetup.sh state (CHDIR selects the program).
Coefficients are set through the monitor on top of the replayed program, the DAC bus captured, the program restored.
  rvdac.py capture NAME [N] [SS=CCCC ...]   set steps SS (hex) to 14-bit coefficients CCCC (hex), capture N windows (default 2),
                                            restore; stores NAME_ii.pkl and NAME.json (rows L20, U20, Y3a, Y3b per frame)
  rvdac.py show NAME                        the stored rows and the offsets between the outputs and the Y3 words
Coefficient words: 0x2200 = 1.0, 0x3200 = 4.0, 0x2400 = 2.0 (e = bits 13-12, m = bits 11-0 signed: m * 4^e / 8192)."""
import json, os, pickle, sys, time
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import mso, dacbus, chdac
import rvprobe
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..')
OUT = os.path.join(ROOT, 'assets', 'captures', '2026-11-15', 'reverb', 'dac')
ONE, TWO, FOUR = 0x2200, 0x2400, 0x3200
# isolate the dry paths: dry R = 1.0 x upper EQ output (5F), dry L = 1.0 x lower EQ output (20), no chorus return (21 / 61),
# no wet terms, balance 1.0 and volume 4.0: UPPER20 = (4 x dry R) >> 8, LOWER20 = (4 x dry L) >> 8
ISO = {0x1F: 0, 0x20: ONE, 0x21: 0, 0x5F: ONE, 0x60: 0, 0x61: 0, 0x34: 0, 0x35: 0, 0x74: 0, 0x75: 0,
       0x36: ONE, 0x76: ONE, 0x39: FOUR, 0x79: FOUR}


def scope():
    m = mso.MSO()
    m.setup(scale=5e-4, pos=2.45e-3)              # 5 ms at 40 ns per sample: about 159 frames
    m.w(':ACQuire:MODE RTIMe')
    return m


def rows(c):
    return np.array([dacbus.outputs(w) for w in dacbus.words(*c)], np.int64)


def capture(name, n, steps):
    os.makedirs(OUT, exist_ok=True)
    if os.path.exists(os.path.join(OUT, name + '.json')) and not os.environ.get('RVDAC_OVERWRITE'):
        raise RuntimeError(f'{name} exists (RVDAC_OVERWRITE=1 to replace it)')
    prog = {s: rvprobe.program().get(s, (0, 0))[1] for s in range(128)}
    m = scope()
    try:
        if steps: chdac.reverb(steps); time.sleep(0.3)
        win = []
        for i in range(n):
            c = m.capture()
            pickle.dump(c, open(os.path.join(OUT, f'{name}_{i:02d}.pkl'), 'wb'))
            win.append(rows(c).tolist())
    finally:
        if steps: chdac.reverb({s: prog[s] for s in steps})
    json.dump(dict(steps={f'{s:02X}': f'{c:04X}' for s, c in steps.items()}, chdir=os.environ.get('CHDIR', 'build/chbench'),
                   windows=win), open(os.path.join(OUT, name + '.json'), 'w'))
    return [np.array(w) for w in win]


def offsets(a, shift=1, rng=range(-3, 4)):
    """for each output (L20, U20) and Y3 word: frame offsets d with (out[k] >> shift) == y3[k + d] in every frame"""
    res = {}
    for oi, on in ((0, 'L20'), (1, 'U20')):
        for yi, yn in ((2, 'Y3a'), (3, 'Y3b')):
            for d in rng:
                k = np.arange(max(0, -d), len(a) - max(0, d))
                o, y = a[k, oi] >> shift, a[k + d, yi]
                ok = int((o == y).sum())
                if ok > 0.2 * len(o): res[(on, yn, d)] = (ok, len(o))
    return res


def show(name, shift=1):
    j = json.load(open(os.path.join(OUT, name + '.json')))
    print(name, j['steps'])
    for i, w in enumerate(j['windows']):
        a = np.array(w)
        print(f' window {i}: {len(a)} frames, rms L20 {a[:, 0].std():.0f} U20 {a[:, 1].std():.0f} Y3a {a[:, 2].std():.0f} Y3b {a[:, 3].std():.0f}')
        for (on, yn, d), (ok, n) in offsets(a, shift).items():
            print(f'   ({on}[k] >> {shift}) == {yn}[k{d:+d}]: {ok} / {n}')


if __name__ == '__main__':
    cmd = sys.argv[1]
    if cmd == 'capture':
        name = sys.argv[2]; rest = sys.argv[3:]
        n = int(rest.pop(0)) if rest and '=' not in rest[0] else 2
        steps = {}
        for a in rest:
            if a == 'iso': steps.update(ISO); continue
            s, c = a.split('='); steps[int(s, 16)] = int(c, 16)
        capture(name, n, steps); show(name)
    elif cmd == 'show':
        show(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 1)
