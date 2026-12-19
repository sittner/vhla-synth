#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The emulator meets the board's hang (the firmware waited for an LA32 report whose /INT pulse was too
short for the CPU to see): the LA32's /INT step and the CPU's noise remover on INTE0
(docs/la32_registers.md "/INT step"; docs/upd78312/cpu.md 6.9; model/emu/extint.h).

    emuint.py s5int [--emu EXE]     the program hdl/vhla_synth/tb/s5int.asm (the firmware's interrupt pattern: 32 ramps
                                    arrived at once, a no-write wait until a handler shaped like la32_int has answered
                                    32 reports, a time-out per round) in build/d550emu; its result port D000H - D002H
                                    read from the emulator's --watch log
    emuint.py plants                the case with the planted fault (build/d550emu-plant-int: la32.cpp compiled with
                                    LA32_PLANT_INT_AT_TEST, /INT falls at the test, the emulator's earlier rule); it
                                    must fail by its expected diagnostic, written here before any run:
                                      s5int: the first failing check is "every round answered"

The verdict of s5int, each a check: (1) the program ran every round (8 results and the end marker AAH at D002H); (2)
every round answered (D001H = 01H, not 02H: the time-out).
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
EMU = os.path.join(ROOT, 'build', 'd550emu')
EMU_PLANT = os.path.join(ROOT, 'build', 'd550emu-plant-int')
IROM = os.path.join(ROOT, 'roms', 'firmware', 'upd78312-irom.bin')
S5INT = os.path.join(ROOT, 'build', 'hdl', 'vhla_synth', 's5int.bin')
ROUNDS = 8
DIAG = {'s5int': 'every round answered'}


def s5int(emu):
    """[(check, ok, text)]"""
    with tempfile.TemporaryDirectory() as td:
        w = os.path.join(td, 'w')
        r = subprocess.run([emu, '--irom', IROM, '--eprom', S5INT, '--seconds', '0.3', '--watch', 'D000-D002:w',
                            '--watch-log', w], capture_output=True, text=True)
        log = [l.split() for l in open(w)] if os.path.exists(w) else []
    res, end = {}, False
    k = None
    for p in log:
        a, v = p[2], int(p[3], 16)
        if a.endswith('D000'):
            k = v
        elif a.endswith('D001') and k is not None:
            res[k] = v
        elif a.endswith('D002') and v == 0xAA:
            end = True
    m = re.search(r'LA32 interrupts: (\d+)', r.stderr)
    info = f'{m.group(1) if m else "?"} falls of /INT'
    out = [('every round ran', len(res) == ROUNDS and end, f'{len(res)} of {ROUNDS} results, end marker {"yes" if end else "no"}')]
    hung = [k for k, v in sorted(res.items()) if v != 1]
    out.append(('every round answered', len(res) == ROUNDS and not hung,
                f'{ROUNDS - len(hung)} of {ROUNDS} answered' + (f', hung: rounds {" ".join(map(str, hung))}' if hung else '') + f'; {info}'))
    return out


def report(name, out):
    first = next((c for c, ok, _ in out if not ok), None)
    for c, ok, t in out:
        print(f'  {name}: {c}: {"pass" if ok else "FAIL"} ({t})')
    return first


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('case', choices=('s5int', 'plants'))
    ap.add_argument('--emu', default=EMU)
    ap.add_argument('--only', choices=('s5int',), help='plants: one case')
    a = ap.parse_args()
    run = {'s5int': s5int}
    if a.case != 'plants':
        first = report(a.case, run[a.case](a.emu))
        print(f'emuint {a.case}: ' + ('PASS' if first is None else f'FAIL (first failing check: {first})'))
        return 0 if first is None else 1
    bad = 0
    for name in ([a.only] if a.only else ['s5int']):
        first = report(name + ' (plant)', run[name](EMU_PLANT))
        ok = first == DIAG[name]
        print(f'emuint plant {name}: ' + (f'caught by its expected diagnostic ({first})' if ok else
              f'NOT CAUGHT by its expected diagnostic (first failing check: {first}; expected: {DIAG[name]})'))
        bad += not ok
    print('emuint plants: ' + ('PASS' if not bad else f'FAIL ({bad})'))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
