#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The emulator's string instructions against the chip where a request leaves them (cpu.md 3.2.2, "A string
instruction is not suspended"; docs/emu-clone-differences.md C1).

The captures in which the chip leaves a string for a pending request and starts it again behind the RETI:
  q27 21, 22   IRQ during MOVBK [DE+],[HL+], C = 40H (the timer's request, md = 40H / 45H)
  q59 40, 41   TM0 during MOVM [DE+],A, C = 40H (md = 20H / 23H)
  q59 42, 43   TM0 during CMPME [DE+],A, C = 40H (md = 20H / 23H)
(q59 is this repository's set, fw/itest-rom: it calls the D-550's mask ROM; q27 is the CPU repository's.)
each run in the emulator's cycle mode and compared cycle by cycle with the capture by the bus comparison of
`check-cycle-bus` (hdl/upd78312/tools/cmp_bus.py: the state each cycle starts in, its kind, address and data, the
clock phase of the counter / timer units tried 0 - 5).

  emustrexit.py check        every capture agrees in every cycle (exit 1 otherwise)
  emustrexit.py plant BIN    the planted fault (BIN: the emulator built with EMU_PLANT_STRING_TO_COMPLETION, the
                             strings run to their end, the emulator's earlier rule): every capture must differ, and the first
                             difference must lie where the chip leaves the string (exit 1 when one agrees)
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import cpuroot  # noqa: E402  the CPU tree's place
sys.path.insert(0, cpuroot.cpu('hdl', 'upd78312', 'tools'))
import cmp_bus  # noqa: E402

CASES = {'q27': (21, 22), 'q59': (40, 41, 42, 43)}
STRINGS = ('MOVBK', 'MOVM', 'CMPME')
# the chip's captures: build/itest of the main checkout (a worktree has an empty one; make passes CHIP_ITEST)
CHIP = os.environ.get('CHIP_ITEST', 'build/itest')
for _s in CASES:                     # (at import: the comparison's worker processes import this module again)
    cmp_bus.SETS.setdefault(_s, (f'{CHIP}/bq/{_s}_trace', f'{CHIP}/bq/{_s}'))


def jobs():
    import json
    out = []
    for s, tests in CASES.items():
        base, tdir = cmp_bus.SETS[s]
        names = json.load(open(base + '.json'))['tests']
        batches = {st: img for st, nt, img in json.load(open(base + '_b.json'))['batches']}
        for t in tests:
            if not os.path.exists(f'{tdir}/test_{t}.txt'):
                sys.exit(f'emustrexit: no capture {tdir}/test_{t}.txt (the main checkout\'s build/itest)')
            out.append((s, t, names[t]['mn'], batches[t], cmp_bus.PHASES, []))
    return out


def compare(job):
    """cmp_bus.compare with the window cut to the capture: these captures (bench sets q27, q59) begin about 1 000
    states before the marker, long after the batch's call where cmp_bus's window starts. Returns cmp_bus.compare's
    tuple."""
    import bisect
    import tempfile
    s, start, name, img, phases, extra = job
    base, tdir = cmp_bus.SETS[s]
    chip = cmp_bus.chip_cycles(f'{tdir}/test_{start}.txt')
    if not chip:
        return s, start, name, 'no capture with a marker', 0, 0, [], None
    best = None
    with tempfile.TemporaryDirectory() as d:
        for ph in phases:
            cmp_bus.run_emu(bytes.fromhex(img), ph, d + '/bus.txt', extra)
            emu = cmp_bus.emu_cycles(d + '/bus.txt', chip[2])
            if emu is None:
                return s, start, name, 'emulator: no marker write in the trace', 0, 0, [], None
            el, ei, t0 = emu
            ins = cmp_bus.insn_times(d + '/bus.txt.tr', t0)
            call = next((t for t, pc, _ in ins if pc == 0xc000), el[ei][0])
            lo = max(call, chip[0][0][0]) + 8
            # ... to the return into the monitor; the entry's way through the monitor's vector stubs (2003H - 2038H,
            # fw/remon/remon.asm) and the handler behind the RETI belong to the window
            hi = next((t for t, pc, _ in ins if t > 0 and not 0xc000 <= pc < 0xd000 and not pc < 0x2000 and not 0xfe00 <= pc
                       and not 0x2003 <= pc < 0x2039), 10 ** 9) - 8
            cw = [c for c in chip[0] if lo <= c[0] <= hi]
            ew = [e for e in el if lo - 40 <= e[0] <= min(hi, cw[-1][0]) + 40]
            cw = cw[:len(cw) - 4]
            agree, sites, first, walked = cmp_bus.align(cw, ew)
            if len(cw) - walked <= 6:
                cw = cw[:walked]
            ncmp = len(cw) - first
            if best is None or (len(sites), ncmp - agree) < (len(best[1]), best[4] - best[0]):
                best = (agree, sites, (cw, ew, ins), ph, ncmp)
            if not sites:
                break
    agree, sites, (cw, ew, ins), ph, ncmp = best
    times = [t for t, _, _ in ins]
    out = []
    for ci, ej, what in sites:
        if ej is None:
            ej = next((j for j, e in enumerate(ew) if ci is not None and e[0] >= cw[ci][0]), len(ew) - 1)
        k = bisect.bisect_right(times, ew[ej][0]) - 1
        out.append((ew[ej][0], ins[k - 1][2] if k >= 1 else '?', ins[k][2] if k >= 0 else '?', what))
    return s, start, name, None, agree, ncmp, out, ph


def run():
    os.chdir(ROOT)
    import multiprocessing
    with multiprocessing.Pool(2) as pool:
        return pool.map(compare, jobs(), chunksize=1)


def main():
    a = sys.argv[1:]
    if not a or a[0] not in ('check', 'plant') or (a[0] == 'plant') != (len(a) == 2):
        sys.exit(__doc__)
    if a[0] == 'plant':
        os.environ['SYS_EMU'] = os.path.abspath(a[1])
    bad = 0
    for s, t, name, err, agree, ncyc, sites, ph in run():
        print(f'{s} {t:3d} {name:48s} ' + (err if err else f'{agree:5d} / {ncyc:5d} cycles agree, {len(sites):3d} sites (clock phase {ph})'))
        for tm, prv, cur, what in sites[:3]:
            print(f'      {tm:6d}  {prv:26s}; {cur:26s} {what}')
        if a[0] == 'check':
            bad += bool(err or sites)
        else:
            # caught only where the old rule shows: a difference at or behind the string, none before it
            first = sites[0] if sites else None
            caught = not err and first is not None and any(x in first[1] + first[2] for x in STRINGS + ('RETI',))
            if not caught:
                print('      plant NOT caught here' + ('' if first is None else ' (the first difference is not at the string)'))
            bad += not caught
    n = sum(map(len, CASES.values()))
    if a[0] == 'check':
        print('check: all pass' if not bad else f'check: {bad} of {n} fail')
    else:
        print(f'plant: caught in all {n} captures' if not bad else f'plant: NOT caught in {bad} of {n} captures')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
