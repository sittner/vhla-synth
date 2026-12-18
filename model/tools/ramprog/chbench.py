# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Chorus bench through the monitor EPROM (fw/remon): set chorus registers over MIDI (remon.py on the bench host) and capture
the chorus RAM in the combined probe layout (chcap.py)."""
import os
import subprocess
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import cpuroot  # noqa: E402  the CPU tree's place
sys.path.append(cpuroot.cpu('model', 'tools'))         # benchhost.py, the CPU side's
import benchhost
REMON = f'python3 remon.py --dev {benchhost.MIDI} '
CHIPS = f'python3 remonchips.py --dev {benchhost.MIDI} '     # the chip log replays (model/tools/remonchips.py)


def remon(args, tool=REMON):
    r = subprocess.run(benchhost.ssh() + [tool + args], capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise RuntimeError(r.stdout + r.stderr)
    return r.stdout.strip()


def setregs(regs):
    """regs: {register 0x80..0xDF: 12-bit value}; 20 registers per message"""
    items = list(regs.items())
    for i in range(0, len(items), 20):
        pokes = ' '.join(f'F007={r:02X} F000={(v >> 8) & 15:02X} F001={v & 255:02X}' for r, v in items[i:i + 20])
        out = remon('poke ' + pokes)
        if 'timeouts 0' not in out:
            raise RuntimeError(out)


BASE = {**{r: 0 for r in range(0x90, 0xA0)}, **{r: 0 for r in range(0xB0, 0xC0)}, **{r: 0 for r in range(0xD0, 0xE0)},
        0xD4: 0x800, 0xD6: 0x800, 0xDC: 0x800, 0xDD: 0x800,
        0x9E: 0xFF0, 0x9F: 0xFE0, 0xBE: 0xFF0, 0xBF: 0xFE0}
_state = {}


def upper(m, name, regs, n=4, settle=0.3):
    """set the upper tone's registers (BASE + regs; only changed ones are sent), then grab n captures; returns the frames
    as a list of dicts(e1, f1, e2, f2 = read pairs of lines 1 / 0, w1, w2 = writes, x6)"""
    import time, chcap
    want = {**BASE, **regs}
    setregs({r: v for r, v in want.items() if _state.get(r) != v})
    _state.update(want)
    time.sleep(settle)
    out = []
    for g in chcap.grab(m, name, n, quiet=True):
        for k in sorted(g):
            f = g[k]
            out.append(dict(e1=f['reads'][1][:2], f1=f['reads'][1][2:], e2=f['reads'][0][:2], f2=f['reads'][0][2:],
                            w1=f['writes'][1], w2=f['writes'][0], x6=f['x6'], k=k))
    return out
