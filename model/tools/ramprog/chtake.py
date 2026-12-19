#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""make check-emu-chorus-take: the emulator's take of a CPU write into the chorus chip (model/emu/mb87137_rom.h take_word, the
rule d550emu applies to every commit: docs/firmware.md, "Emulator") against the chip's write timing captures of 2026-11-14
(the capture set 2026-11-14/chorus, W_*.json: 63 registers, about 445 commits each; docs/mb87137.md, "Write timing against the
CPU's write strobe").

Each event of a capture (model/tools/ramprog/chwr.py analyse) is a commit and the first chip sample that uses the new value:
u = (commit - step 0 of that sample) in steps of 244 ns, step 0 = the program's word 08 (the first RAM read). In the
emulator's frame (word 00 first) the commit lies at c = u + 8 words after word 00 of the using frame, so
  0 <= c < 128: it must act in its own frame: take_word(24 c) <= the word that fetches the register;
  c < 0: it lies in the frame before (at c + 128) and must act only in the next one: take_word(24 (c + 128)) > that word.
The fetch word of each register is the program ROM's (chrom.py runs, the decode checked 63 / 63 against the same captures).

The captures fix each register's deadline to about 0.3 step (docs/mb87137.md) and its absolute place to about +-1 step (the
step 0 reference and the strobe edge, the same for every register); the emulator takes the clone's rule (taken in the first
word without a fetch, deadline one clock of 98.304 MHz before the run start). Pass: every event outside +-1.5 steps of its
register's run start agrees (the window's documented outliers, events more than 128 steps from the window: chwr.edge, are
counted apart). The plant (build/chint_check-plant-take, CHORUS_PLANT_TAKE_AT_ONCE: a write taken at once, the emulator's
earlier rule inside a frame) must fail.

  chtake.py [CHINT_CHECK]"""
import glob
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
ROMTXT = os.path.join(HERE, 'mb87137_rom.txt')
BAND = 1.5          # steps around the run start where the captures cannot decide (their absolute +-1 step, the 0.3 resolution)


def takes(tool, clks):
    r = subprocess.run([tool, 'take', ROMTXT], input='\n'.join(str(c) for c in clks) + '\n', capture_output=True,
                       text=True, check=True)
    return [int(x) for x in r.stdout.split()]


def main(tool):
    import io, contextlib
    import numpy as np
    import chrom
    import chwr
    import chdacint as C
    files = sorted(glob.glob(os.path.join(C.OUT, 'W_*.json')))
    if not files:
        print(f'no captures in {C.OUT}: the stored captures are not here (docs/checks.md, Inputs outside the public tree)')
        return False
    runs = chrom.runs(chrom.load())
    ev = []                                      # (register, c, run start, fetch word)
    outl = 0
    for f in files:
        nm = os.path.basename(f)[2:-5]
        with contextlib.redirect_stdout(io.StringIO()):
            us = chwr.analyse(nm, quiet=True)
        r = int(nm, 16)
        if us is None or r not in runs:
            continue
        start, at = runs[r]
        srt = np.sort(us)                        # the 128-step window with the most events (chwr.edge's)
        cnt = [np.searchsorted(srt, x + 128, 'right') - i for i, x in enumerate(srt)]
        i = int(np.argmax(cnt))
        w0, w1 = srt[i], srt[i + cnt[i] - 1]
        for u in us:
            if not (w0 <= u <= w1):
                outl += 1                        # chwr.edge's outliers (decoding errors of the capture, docs/mb87137.md)
                continue
            ev.append((nm, u + 8, start, at))
    clks = [int(24 * (c if c >= 0 else c + 128)) for _, c, _, _ in ev]
    tw = takes(tool, clks)
    bad = band = 0
    worst = {}
    for (nm, c, start, at), w in zip(ev, tw):
        want_this = c >= 0
        got_this = w <= at
        if want_this == got_this:
            continue
        d = (c if c >= 0 else c + 128) - start
        d = (d + 64) % 128 - 64
        if abs(d) <= BAND:
            band += 1
            continue
        bad += 1
        worst[nm] = worst.get(nm, 0) + 1
    ok = bad == 0 and len(ev) > 20000
    print(f'{os.path.basename(tool)}: {len(files)} registers, {len(ev)} commits ({outl} outliers of the captures apart): '
          f'{len(ev) - bad - band} act in the measured frame, {band} differ within {BAND} steps of the run start, '
          f'{bad} differ outside it' + (f' ({", ".join(f"{k} {v}" for k, v in sorted(worst.items())[:12])})' if bad else ''))
    return ok


if __name__ == '__main__':
    tool = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'build', 'chint_check')
    sys.exit(0 if main(tool) else 1)
