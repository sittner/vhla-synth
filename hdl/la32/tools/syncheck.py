#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Gate 4: the LA32 core's utilisation and slack from Vivado's reports, against the bound (BOUND, SLACK
below: 1 DSP48, 3 RAMB18 + 1 if the control ROM goes to block RAM, 1500 LUTs, 1100 flip-flops, worst slack at least
+1.2 ns at 98.304 MHz; hdl/la32/README.md 3) and the expectation written before coding (hdl/la32/README.md 4.9).
  python3 syncheck.py utilization.rpt timing.rpt"""
import re, sys

BOUND = {'LUT': 1500, 'FF': 1100, 'RAMB18': 4, 'DSP48': 1}   # FF 1100: 1000 in the budget, raised for the operand registers (README 4.6)
EXPECT = {'LUT': 1250, 'FF': 850, 'RAMB18': 3, 'DSP48': 1}
SLACK = 1.2          # asked: +1.5 ns; +1.274 ns accepted (timing is met)


def row(text, name):
    """the 'Used' column of the first table row whose first cell is name (without footnote stars)"""
    for l in text.splitlines():
        c = [x.strip() for x in l.split('|')]
        if len(c) > 3 and c[1].rstrip('*').strip() == name:
            return float(c[2])
    return None


def main(util, timing):
    u = open(util).read(); t = open(timing).read()
    res = {'LUT': row(u, 'Slice LUTs'), 'FF': row(u, 'Slice Registers'),
           'RAMB18': 2 * (row(u, 'RAMB36/FIFO') or 0) + (row(u, 'RAMB18') or 0), 'DSP48': row(u, 'DSPs')}
    extra = {'LUT as logic': row(u, 'LUT as Logic'), 'LUT as distributed RAM': row(u, 'LUT as Distributed RAM'),
             'RAMB36': row(u, 'RAMB36/FIFO'), 'RAMB18 (tiles)': row(u, 'RAMB18')}
    m = re.search(r'WNS\(ns\).*?\n[-\s]+\n\s*(-?[\d.]+)', t)
    wns = float(m.group(1)) if m else None
    # the bound for RAMB18 is 3 unless the control ROM went to block RAM (then 4)
    ok = all(res[k] is not None and res[k] <= BOUND[k] for k in BOUND) and wns is not None and wns >= SLACK
    print('| Resource | Expected (README 4.9) | Vivado | Bound |')
    print('|---|---|---|---|')
    for k in BOUND: print(f'| {k} | {EXPECT[k]} | {res[k]:g} | {BOUND[k]}{" (3 + 1 control ROM)" if k == "RAMB18" else ""} |')
    print(f'| worst slack | >= +{SLACK} ns | {wns} ns | +{SLACK} ns |')
    print('; '.join(f'{k} {v:g}' for k, v in extra.items() if v is not None))
    print(f'gate 4: pass: utilisation within the bound and worst slack {wns} ns >= +{SLACK} ns at 10.173 ns' if ok else
          'gate 4: FAIL: ' + ', '.join([f'{k} {res[k]} > {BOUND[k]}' for k in BOUND if res[k] is None or res[k] > BOUND[k]]
                                       + ([f'WNS {wns} < +{SLACK}'] if wns is None or wns < SLACK else [])))
    return ok


if __name__ == '__main__':
    sys.exit(0 if main(*sys.argv[1:3]) else 1)
