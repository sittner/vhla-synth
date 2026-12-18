#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""make check-chorus: the emulator's integer chorus (model/emu/mb87137_int.h, via build/chint_check) against the Python reference
(mb87137int.py, which is checked against the hardware captures by chdacint.py): random register sets incl. LFOs, output tremolo, feedback,
cross feeds and overload, register changes while running.  The same script runs the ROM interpreter (model/emu/mb87137_rom.h, build/chint_check
rom mb87137_rom.txt), which must equal both: mb87137_int.h sample for sample and the Python reference."""
import os, random, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mb87137int as M
BIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'build', 'chint_check')
ROMTXT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'mb87137_rom.txt')
rnd = random.Random(1)
fails = romfails = 0
for case in range(40):
    ch = M.Chorus()
    script = []; want = []
    amp = rnd.choice((300, 3000, 20000, 32767))
    for seg in range(3):
        for a in list(range(0x80, 0xE0)):
            o = a & 15
            if a >= 0xD0: v = rnd.choice((0, 0, 0x800, 0x7FF, 0x400, rnd.randrange(4096)))
            elif o < 4: v = rnd.choice((0, 1, rnd.randrange(64), rnd.randrange(4096)))
            elif o < 6: v = rnd.choice((0, 0, rnd.randrange(4096)))
            elif o < 8: v = rnd.choice((0, 0, rnd.randrange(256), rnd.randrange(4096)))
            elif o < 14: v = rnd.choice((0, 0x400, 0xC00, rnd.randrange(4096)))
            else: v = rnd.choice((0xFF0, 0xE10, 0xFFF, 0, rnd.randrange(4096)))
            if case % 4 == 0 and a >= 0xD0 and a not in (0xD4, 0xD6, 0xDC, 0xDD): v = v if rnd.random() < 0.3 else 0      # tame loops
            ch.reg[a] = v; script.append(f'r {a} {v}')
        ph = rnd.random()
        for i in range(700):
            xu = int(amp * (rnd.random() * 2 - 1)) if i % 50 else rnd.choice((-32768, 32767))
            xl = int(amp * (rnd.random() * 2 - 1))
            script.append(f'x {xu} {xl}'); want.append(ch.sample(xu, xl))
    run = lambda *a: [tuple(map(int, l.split())) for l in subprocess.run([BIN, *a], input='\n'.join(script) + '\n', capture_output=True,
                                                                         text=True, check=True).stdout.split('\n') if l]
    got = run(); rom = run('rom', ROMTXT)
    if rom != got:
        romfails += 1
        i = next((i for i in range(min(len(got), len(rom))) if got[i] != rom[i]), min(len(got), len(rom)))
        print(f'case {case}: ROM interpreter differs from mb87137_int.h at sample {i}: {rom[i:i + 1]} / {got[i:i + 1]}')
    # the Python model returns L 4 and R 3 samples late (DAC bus view)
    ok = all(got[i][0] == want[i + 4][0] and got[i][1] == want[i + 3][1] for i in range(len(got) - 4))
    fails += not ok
    if not ok:
        i = next(i for i in range(len(got) - 4) if got[i][0] != want[i + 4][0] or got[i][1] != want[i + 3][1])
        print(f'case {case}: first difference at sample {i}: C++ {got[i]}, Python ({want[i + 4][0]}, {want[i + 3][1]})')
print('all passed (40 cases x 2100 samples)' if not fails else f'{fails} FAILED')
print('ROM interpreter = mb87137_int.h: all 40 cases' if not romfails else f'ROM interpreter: {romfails} cases FAILED')
sys.exit(1 if fails or romfails else 0)
