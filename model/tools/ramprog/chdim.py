#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The factory Dimension patch through the firmware on the DAC bus (U_dimU_*, captured 2026-11-12: lower tone off, dry level 0, so the
chorus input Y3b and both outputs are exact on the bus; docs/mb87137.md "Output gains, Dimension" and "Open").  Runs the chip
models (mb87137int.Chorus, or chprog.Chip = the ROM interpreter) on the captured input with the register state the firmware
writes for dimU.syx and compares L and R from frame SKIP on (the line contents before the window are unknown).
  python3 chdim.py [--int | --rom] [--skip N]      score (mb87137int, chprog.py and mb87137_rom.h by default, from frame 200), every missed sample listed
Result: 5244 / 5244 for all three (4044 / 4044 from frame 300).  A linear inverse of the DAC word in place of
chorusexact.py's exact output recovery misses four samples: the recovery's error, not the chip's or the capture's."""
import os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, '..'))
import chorusexact, chorusregs, mb87137int as MI, chprog
PATCH = os.path.join(HERE, '..', '..', '..', 'assets', 'captures', '2026-11-12', 'dac', 'dimU.syx')
_REG = None


def regs():
    global _REG
    if _REG is None: _REG = chorusregs.chorus_regs(PATCH)
    return _REG


def windows():
    """[(x upper input, L, R)] per capture window (chorusexact: the output from the return word, the input = Y3b)"""
    return chorusexact.chorus_out('dac_dimU_program.json', 'U_dimU_*.pkl')


def run(x, rom=False):
    """model outputs aligned to the capture frames: (L, R) arrays; the lower input is 0 (lower tone off; Y3a = 0 in all frames).
    rom: False = mb87137int, True = chprog.Chip, 'cpp' = the C++ ROM interpreter (build/chint_check rom; its step() has no output
    latency, the model's L 4 / R 3 frames are added here)"""
    if rom == 'cpp':
        import subprocess
        script = ''.join(f'r {a} {v}\n' for a, v in regs().items()) + ''.join(f'x {int(v)} 0\n' for v in x)
        o = subprocess.run([os.path.join(HERE, '..', '..', '..', 'build', 'chint_check'), 'rom', os.path.join(HERE, 'mb87137_rom.txt')],
                           input=script, capture_output=True, text=True, check=True).stdout.split()
        o = np.array(o, dtype=np.int64).reshape(-1, 2)
        return np.r_[[0] * 4, o[:-4, 0]], np.r_[[0] * 3, o[:-3, 1]]
    m = chprog.Chip() if rom else MI.Chorus()
    for a, v in regs().items(): m.reg[a] = v
    out = np.array([m.sample(int(v), 0) for v in x])
    return out[:, 0], out[:, 1]


def main():
    models = [True] if '--rom' in sys.argv else [False] if '--int' in sys.argv else [False, True, 'cpp']
    skip = int(sys.argv[sys.argv.index('--skip') + 1]) if '--skip' in sys.argv else 200
    allok = True
    for rom in models:
        tot = ok = 0; miss = []
        for wi, (x, L, R) in enumerate(windows()):
            ml, mr = run(x, rom)
            for k in range(skip, len(x)):
                for side, cap, mod in (('L', L, ml), ('R', R, mr)):
                    tot += 1; ok += cap[k] == mod[k]
                    if cap[k] != mod[k]: miss.append((wi, k, side, int(cap[k]), int(mod[k])))
        print(f'{"C++ ROM interpreter (mb87137_rom.h)" if rom == "cpp" else "ROM interpreter (chprog.py)" if rom else "mb87137int"}: {ok} / {tot} output samples exact (6 windows, frames {skip}..)')
        for wi, k, side, c, m in miss:
            print(f'  window {wi + 1} frame {k} {side}: capture {c} model {m} (diff {c - m:+d}, bits {(c ^ m) & 0xffff:016b})')
        allok &= not miss
    return allok


if __name__ == '__main__':
    sys.exit(0 if main() else 1)
