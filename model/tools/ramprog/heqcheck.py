#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exact check of the per-tone EQ writes against full-precision DRAM captures (docs/mb87126.md, "Word width and overflow").

  heqcheck.py PATCH.syx 'CAPTURE_GLOB' [--fix14]

The program words come from the emulator (CORE_DUMP after loading PATCH.syx). Captures: full-word layout (bits 0-15 on IC3-IC6,
mso.dram_word), values below |32768|. --fix14 rebuilds bit 14 as a sign copy (the F_c4_* captures, bit-14 probe dead).
Prints, per write step, the share of exactly predicted values with the core's rule: products rounded one by one (floor, +1 if
negative), e = 1..3: m x 4^e / 8192, e = 0: m / 2^21, and the fine coefficients of the high EQ (26/27, 24/25, 28/29, 2A/2B, 2C/2E)
and of the low EQ (14/15, 17/18, 1A/1B, 1C/1E; lower 5C/59, 62/5D, 63/64, 65/66).
Example (the capture set 2026-11-13/fp as CAP): heqcheck.py CAP/fp_q5.syx 'CAP/G_q5_[0-9]*.pkl'
"""
import argparse, glob, os, pickle, re, subprocess, sys, tempfile
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import mso, hwcap

# write step: [(coefficient step or None = plain add, source access step)]; main and fine coefficient on the same source
F = {0x1A: [(0x14, 0x11), (0x15, 0x11), (None, 0x12), (0x17, 0x14), (0x18, 0x14)],
     0x20: [(0x1A, 0x14), (0x1B, 0x14), (0x1C, 0x16), (0x1E, 0x16), (None, 0x1A)],
     0x64: [(0x5C, 0x55), (0x59, 0x55), (None, 0x58), (0x62, 0x5B), (0x5D, 0x5B)],
     0x68: [(0x63, 0x55), (0x64, 0x55), (0x65, 0x61), (0x66, 0x61), (None, 0x64)],
0x25: [(0x23, 0x12), (0x22, 0x20)],
     0x35: [(0x33, 0x25), (0x32, 0x30)],
     0x30: [(0x26, 0x25), (0x27, 0x25), (0x24, 0x1E), (0x25, 0x1E), (0x28, 0x21), (0x29, 0x21), (0x2A, 0x22), (0x2B, 0x22),
            (0x2C, 0x24), (0x2E, 0x24)],
     0x6B: [(0x68, 0x58), (0x69, 0x68)],
     0x7E: [(0x7C, 0x6B), (0x7B, 0x7A)],
     0x7A: [(0x6D, 0x6B), (0x6C, 0x6B), (0x6B, 0x65), (0x6A, 0x65), (0x67, 0x62), (0x6E, 0x62), (0x6F, 0x67), (0x72, 0x67),
            (0x73, 0x6A), (0x78, 0x6A)]}


def core_words(patch):
    with tempfile.TemporaryDirectory() as d:
        sc = os.path.join(d, 's.txt')
        open(sc, 'w').write(f'1.500000 {hwcap.RESET.hex(" ")}\n2.000000 @{os.path.abspath(patch)} 50\n')
        r = subprocess.run([hwcap.EMU, '--irom', hwcap.IROM, '--eprom', hwcap.EPROM, '--seconds', '3', '--midi-in', sc,
                            '--wav', os.path.join(d, 'w.wav')], cwd=hwcap.ROOT, capture_output=True, text=True,
                           env=dict(os.environ, CORE_DUMP='1'))
    return {int(m[1], 16): int(m[3], 16) for m in re.finditer(r'([0-9A-F]{2}):([0-9A-F]{4})/([0-9A-F]{4})', r.stdout + r.stderr)}


def prod(w, x):
    e, m = w >> 12 & 3, w & 0xfff
    m = m - 4096 if m & 0x800 else m
    q = x * m * (4 ** e if e else 1)
    return (q >> (13 if e else 21)) + (q < 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('patch'); ap.add_argument('captures'); ap.add_argument('--fix14', action='store_true')
    a = ap.parse_args()
    cw = core_words(a.patch)
    def val(w):
        if a.fix14: w |= (w >> 1) & 0x4000
        return w - 65536 if w & 0x8000 else w
    caps = [mso.dram_data_sf(*pickle.load(open(f, 'rb'))) for f in sorted(glob.glob(a.captures))]
    print(f'{len(caps)} captures; high-EQ words 26 27 24 25 28 29 2A 2B 2C 2E:',
          ' '.join(f'{cw[s]:04X}' for s in (0x26, 0x27, 0x24, 0x25, 0x28, 0x29, 0x2A, 0x2B, 0x2C, 0x2E)))
    for w, terms in F.items():
        ok = n = 0
        for d in caps:
            for k in range(63):
                if (k, w) in d and all((k, r) in d for _, r in terms):
                    p = sum(val(mso.dram_word(d[(k, r)])) if c is None else prod(cw[c], val(mso.dram_word(d[(k, r)])))
                            for c, r in terms)
                    n += 1; ok += p == val(mso.dram_word(d[(k, w)]))
        print(f'  W{w:02X}: {ok} / {n} exact')


if __name__ == '__main__':
    main()
