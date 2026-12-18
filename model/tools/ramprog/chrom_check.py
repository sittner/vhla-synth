#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""make check-chorus: the C++ ROM interpreter (model/emu/mb87137_rom.h, via build/chint_check rom) against chprog.py (Machine),
word for word: the per-word dumps (docs/mb87137.md, "ROM interpreter in C++") of both on the register sets of chprog.check.
  python3 chrom_check.py [sets] [frames]"""
import os, random, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import chprog
BIN = os.path.join(HERE, '..', '..', '..', 'build', 'chint_check')
ROMTXT = os.path.join(HERE, 'mb87137_rom.txt')


def regset(rnd):
    """one register set as chprog.check draws it (same order of random calls)"""
    reg = {}
    for a in range(0x80, 0xE0):
        v = rnd.randrange(4096)
        if a & 15 in (14, 15) and a < 0xC0: v = 4096 - rnd.choice((1, 2, 16, 100, 496, 1000, 1023))
        if a & 15 in (6, 7) and a < 0xC0: v = rnd.choice((0, 5, 0x40, 0xFC0))
        if a & 15 < 4: v = rnd.choice((0, 1, 0x1F, 0x300))
        reg[a] = v
    return reg


def main(sets=10, frames=600, seed=1):
    rnd = random.Random(seed); bad = 0; words = 0
    with tempfile.TemporaryDirectory() as td:
        for s in range(sets):
            reg = regset(rnd); amp = rnd.choice((300, 5000, 32767))
            xs = [(rnd.randint(-amp, amp), rnd.randint(-amp, amp)) for _ in range(frames)]
            m = chprog.Machine(); pd = os.path.join(td, 'py.txt'); cd = os.path.join(td, 'cpp.txt')
            for a, v in reg.items(): m.reg[a] = v
            with open(pd, 'w') as f:
                m.dump = f
                for xu, xl in xs: m.frame(xu, xl)
            script = ''.join(f'r {a} {v}\n' for a, v in reg.items()) + ''.join(f'x {xu} {xl}\n' for xu, xl in xs)
            subprocess.run([BIN, 'rom', ROMTXT, cd], input=script, capture_output=True, text=True, check=True)
            a = open(pd).read().split('\n'); b = open(cd).read().split('\n')
            diff = [i for i in range(max(len(a), len(b))) if i >= len(a) or i >= len(b) or a[i] != b[i]]
            words += len(a) - 1
            if diff:
                bad += 1; i = diff[0]
                print(f'set {s}: {len(diff)} lines differ, first:\n  chprog.py {a[i] if i < len(a) else "-"}\n  C++       {b[i] if i < len(b) else "-"}')
    print(f'C++ ROM interpreter = chprog.py word for word: {sets - bad} / {sets} register sets ({words} words)')
    return bad == 0


if __name__ == '__main__':
    sys.exit(0 if main(*[int(x) for x in sys.argv[1:]]) else 1)
