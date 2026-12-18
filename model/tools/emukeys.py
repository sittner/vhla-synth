#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The emulator's key matrix has the board's five scan lines (hdl/d550/README.md 1.4 item 3; make check-gabench).

  emukeys.py [EMULATOR]

One run of build/d550emu (power-on to 3 s) with a key script holding S0 R2 (PATCH BANK 3) and S5 R0 (a place of the
firmware's matrix that the board does not have: IC28's S5-S7 end at their pull-ups) from 0.1 s. Required, from
--bus-log: the script's line on S5 is reported on stderr and places no key (no K line for it); every read of F93F
behind a write that selects S5-S7 (DFH, BFH, 7FH) reads FFH, behind FEH (S0) FBH, behind any other pattern FFH; at
least one read of each kind. The emulator before this check (eight scan lines) fails it: the reads behind DFH give FEH.
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import need                                             # noqa: E402  the inputs' places (docs/checks.md)
IROM = need.path('ic25')
EPROM = need.path('eprom')


def main():
    emu = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'build', 'd550emu')
    bad = []
    with tempfile.TemporaryDirectory(dir=os.path.join(ROOT, 'build')) as td:
        keys, log = os.path.join(td, 'k.keys'), os.path.join(td, 'bus.txt')
        open(keys, 'w').write('0.10 0 2 2.9\n0.10 5 0 2.9\n')
        r = subprocess.run([emu, '--irom', IROM, '--eprom', EPROM, '--seconds', '3', '--keys', keys, '--bus-log', log],
                           cwd=ROOT, capture_output=True, text=True)
        if r.returncode:
            sys.exit('emukeys: the emulator failed\n' + r.stderr[-2000:])
        if 'scan lines 5-7' not in r.stderr:
            bad.append('the key on scan line 5 is not reported on stderr')
        klines = [l.split() for l in open(log) if l[0] == 'K']
        if [(int(k[3]), int(k[4])) for k in klines] != [(0, 2)]:
            bad.append(f'K lines {klines}: only S0 R2 is wanted')
        scan, n = None, {'off': 0, 's0': 0, 'other': 0}
        for l in open(log):
            if l[0] != 'A':
                continue
            f = l.split()
            if f[3] != 'F93F':
                continue
            t, v = int(f[1]), int(f[4], 16)
            if f[2] == 'W':
                scan = v
                continue
            if t < 0.1 * 12e6 or scan is None:
                continue
            if scan in (0xdf, 0xbf, 0x7f):
                kind, want = 'off', 0xff
            elif scan == 0xfe:
                kind, want = 's0', 0xfb
            else:
                kind, want = 'other', 0xff
            n[kind] += 1
            if v != want:
                bad.append(f'crystal cycle {t}: F93F read {v:02X} behind the pattern {scan:02X}, {want:02X} wanted')
        for k, c in n.items():
            if not c:
                bad.append(f'no read of the kind {k}')
    print(f'emukeys: reads behind S5-S7 {n["off"]}, behind S0 {n["s0"]}, behind S1-S4 {n["other"]}; '
          + ('pass: five scan lines, the key on S5 placed nowhere' if not bad else f'FAIL ({len(bad)}): ' + '; '.join(bad[:5])))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
