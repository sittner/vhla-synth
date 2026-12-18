# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Smoothing slew (docs/la32_registers.md, "Smoothing slew"): the loaded routine fw/remon/prog/la32tog.asm toggles one file-5
target between two values (every ~48 ms with SLEW_DELAY = 70) while a partial of that group sounds, so the slew can be
captured although it settles faster than a write over MIDI can be followed by a capture. Fit: one switch at frame s (before
or inside the capture) from the settled old target, and the partial's phase, exact over all frames (phase candidates from the
frames around the first rising edge). The toggle period must be longer than the slew (~450 frames), so that at most one
switch reaches a capture.

  slew.py run NAME ENTRY V1 V0 [N]     N captures (default 6), one call of the routine each; ENTRY = file-5 entry
                                       (16 = group 2 pulse width / w186, 17 = w187, 18 = w188), V1 / V0 the targets (hex)
  slew.py check NAME ENTRY V1 V0 [N]   fit stored captures again"""
import os
import subprocess
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import exp
import la32bench as B
import sweep2
from sweep2 import syn, writes

PROG = os.path.join(B.ROOT, 'build', 'remon', 'la32tog.bin')
PART = (16, syn(0, 7, saw=0, pw=0x40, cut=0xC0, res=0x40))       # the sounding partial (group 2), word lower1
DELAY = int(os.environ.get('SLEW_DELAY', 70))                      # 0.69 ms per outer loop (emulator): 70 = ~48 ms per toggle


def setup(entry, v):
    regs, rel = sweep2.setup_of(dict(parts=[PART], ctl=[(B.reg(5, entry), v)]))
    return regs, rel


def start(entry, v1, v0, pairs=255):
    off = B.reg(5, entry)
    ev, od = B.cpu_addr(off), B.cpu_addr(off | 1)
    par = [ev & 255, ev >> 8, od & 255, od >> 8, v1 & 255, v1 >> 8, v0 & 255, v0 >> 8, pairs, DELAY]
    B.remon('write 0xC0C0 ' + ' '.join(f'{b:02X}' for b in par))
    return subprocess.Popen(['ssh', '-o', 'BatchMode=yes', B.HOST, B.REMON + '--timeout 300 call 0xC000'],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


INC = 4315          # phase increment of PART's pitch 9134 (calc_pow)


def edge_phases(h, entry, v1, v0):
    """phase candidates (before frame 0): every phase that reproduces the frames around each rising edge (the edge at the phase
    wrap, which the pulse width does not move), intersected over all rising edges of the capture, for either settled target.
    The first 50 matches around the first edge only (la32sim's phasefit cap) can miss the true phase: slew2_pw_1 and _7
    fit 496 / 500 that way and 500 / 500 with the whole set (docs/la32_registers.md)."""
    n = len(h)
    up = [i for i in range(1, n) if h[i] - h[i - 1] > 3000 and i + 4 <= n]
    est = ((1 << 19) - up[0] * INC) % (1 << 19)
    cand = set()
    for v in (v0, v1):
        sv = setup(entry, v); cv = None
        for u in up:
            a, b = max(0, u - 3), u + 4
            hits, _, _ = exp.phasefit(sv[0] + sv[1], h[a:b], PART[0], 0, tol=0, n=b - a,
                                      start=(est + a * INC - 2 * INC) & 0x3ffffff, count=4 * INC, maxhits=0)
            c = {(x[0] - a * INC) & 0x3ffffff for x in hits}
            cv = c if cv is None else cv & c
        cand |= cv or set()
    return sorted(cand)


def fit(h, entry, v1, v0, lo=-700):
    """one switch at frame s (lo <= s < len(h); negative = before the capture) from a settled old target:
    (old target, s, phase, mismatching frames, first mismatch); s = None: no switch (settled throughout)"""
    n = len(h)
    cand = edge_phases(h, entry, v1, v0)
    best = (None, None, None, n + 1, 0)
    for old, new in ((v1, v0), (v0, v1)):
        so = setup(entry, old)
        sc = exp.INIT + B.script_writes(exp.SMOOTH) + B.script_writes(exp.RESET) + 'run 4000\n' + B.script_writes(so[0] + so[1])
        sc += 'run 10000\nsave\n'
        w = f'w {B.reg(5, entry):X} {new:X}\n'
        jobs = [None] + list(range(lo, n))
        for sw in jobs:
            for ph in cand:
                sc += 'restore\n'
                if sw is None:
                    sc += f'ram 2 {PART[0]} {ph:X}\ncmp 0 {n} ' + ' '.join(map(str, h)) + '\ncmp 0 0\n'
                elif sw < 0:
                    sc += w + f'run {-sw}\nram 2 {PART[0]} {ph:X}\ncmp 0 {n} ' + ' '.join(map(str, h)) + '\ncmp 0 0\n'
                else:
                    sc += f'ram 2 {PART[0]} {ph:X}\ncmp 0 {sw} ' + ' '.join(map(str, h[:sw])) + '\n' + w
                    sc += f'cmp 0 {n - sw} ' + ' '.join(map(str, h[sw:])) + '\n'
        out = [l.split() for l in sweep2._sim(sc).split('\n') if l.startswith('cmp')]
        j = 0
        for sw in jobs:
            for ph in cand:
                a, b = out[j], out[j + 1]
                j += 2
                bad = int(a[1]) + int(b[1])
                first = int(a[2]) if int(a[1]) else (int(a[2]) if sw is None or sw < 0 else sw + int(b[2]))
                if bad < best[3]:
                    best = (old, sw, ph, bad, first)
    return best


if __name__ == '__main__':
    cmd, name, entry, v1, v0 = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4], 16), int(sys.argv[5], 16)
    n = int(sys.argv[6]) if len(sys.argv) > 6 else 6
    if cmd == 'run':
        B.remon('write 0xC000 ' + ' '.join(f'{b:02X}' for b in open(PROG, 'rb').read()))
        regs, rel = setup(entry, v0)
        B.write(sweep2.SILENT + [(B.reg(3, PART[0]), 0xFFFF)] + exp.SMOOTH + regs + rel)
        s = B.Scope()
        s.arm('lo')
    for i in range(n):
        nm = f'{name}_{i}'
        if cmd == 'run':
            p = start(entry, v1, v0)
            time.sleep(1.0)
            d = s.capture('lo', nm)
            out, err = p.communicate(timeout=300)
        else:
            d = B.load(nm)
        h = d['lower1']
        old, sw, ph, bad, first = fit(h, entry, v1, v0)
        print(f'{nm}: switch from {old and hex(old)} at frame {sw}: {len(h) - bad} / {len(h)} frames exact', flush=True)
