#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""chorusregs.py PATCH.syx: the MB87137 chorus register state the firmware writes for a patch (d550emu --fx-log), as 16-value
rows per block (90/B0 upper, 80/A0 lower) and D8-DF. Used to look up the registers of a hardware capture's patch (docs/mb87137.md)."""
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import need                                             # noqa: E402  the inputs' places (docs/checks.md)


def chorus_regs(syx):
    with tempfile.TemporaryDirectory() as d:
        txt, log = os.path.join(d, 'fx.txt'), os.path.join(d, 'fx.log')
        open(txt, 'w').write(f'10.0 @{os.path.abspath(syx)} 50\n')
        subprocess.run([f'{ROOT}/build/d550emu', '--irom', f'{ROOT}/{need.path("ic25")}', '--eprom',
                        f'{ROOT}/{need.path("eprom")}', '--seconds', '11.5', '--midi-in', txt, '--fx-log', log],
                       capture_output=True, cwd=ROOT, check=True)
        reg, sel, hi = {}, 0, 0
        for line in open(log):
            m = re.match(r'\s*\d+ chorus (\d)=([0-9A-F]{2})', line)
            if not m:
                continue
            a, v = int(m.group(1)), int(m.group(2), 16)
            if a == 7:
                sel = v
            elif a == 0:
                hi = v & 15
            elif a == 1:
                reg[sel] = hi << 8 | v
    return reg


if __name__ == '__main__':
    r = chorus_regs(sys.argv[1])
    for base in (0x90, 0xB0, 0x80, 0xA0):
        print(f'{base:02X}:', ' '.join(f'{r.get(base + i, 0):03X}' for i in range(16)))
    print('D8-DF:', ' '.join(f'{r.get(0xD8 + i, 0):03X}' for i in range(8)))
