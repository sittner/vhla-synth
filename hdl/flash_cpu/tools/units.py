#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""units.py [--plants]: the unit benches of the block flash_cpu (hdl/flash_cpu/README.md 7.1) in GHDL (mcode):
  tb_fcpu_gate  fcpu_spi (the address gate around boot_spi) at its pins      "GATE PASS"
  tb_fcpu_io    fcpu_io (the channel from both sides, the counters, the timer, the card / settings / main CPU outputs,
                the mark, the power-fail filter at its real 1 ms)            "IO PASS"
  fcpu_chan     ghdl --synth: the page buffer inferred as four RAMs of 64 x 8 (the pre-check for Vivado's LUT RAM)
--plants: each planted fault (the benches' generics) must make its bench fail. Exit 0 = PASS. Work in
build/hdl/flash_cpu/units/ (one library, every file analysed on its own: a GHDL error then names its file).
"""
import os, subprocess, sys, time

R = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
FC = os.path.join(R, 'hdl', 'flash_cpu')
W = os.path.join(R, 'build', 'hdl', 'flash_cpu', 'units')
SRC = [os.path.join(R, 'hdl', 'boot', 'rtl', 'boot_spi.vhd')] + \
      [os.path.join(FC, 'rtl', f + '.vhd') for f in ('fcpu_spi', 'fcpu_crc', 'fcpu_chan', 'fcpu_hr', 'fcpu_io')] + \
      [os.path.join(FC, 'tb', f + '.vhd') for f in ('tb_fcpu_gate', 'tb_fcpu_io')]
OPT = ['--std=08', '--workdir=' + W]
RUNS = [('tb_fcpu_gate', [], 'GATE PASS')]
RUNS += [('tb_fcpu_io', [], 'IO PASS')]
PLANTS = [('tb_fcpu_gate', ['-gFAULT=%d' % k], 'GATE FAIL') for k in (1, 2, 3)] + \
         [('tb_fcpu_io', ['-gCFAULT=%d' % k], 'IO FAIL') for k in (1, 2, 3)] + \
         [('tb_fcpu_io', ['-gIFAULT=%d' % k], 'IO FAIL') for k in (1, 2)]


def main():
    os.makedirs(W, exist_ok=True)
    for f in SRC:
        r = subprocess.run(['ghdl', '-a'] + OPT + [f], capture_output=True, text=True)
        if r.returncode:
            print(r.stdout + r.stderr)
            print('units FAIL (analysis of %s)' % os.path.basename(f))
            return 1
    for e in ('tb_fcpu_gate', 'tb_fcpu_io'):
        subprocess.run(['ghdl', '-e'] + OPT + [e], check=True)
    runs = PLANTS if '--plants' in sys.argv else RUNS
    bad = 0
    if '--plants' not in sys.argv:
        # the page buffer must stay a memory (the block's first Vivado run built it in flip-flops): ghdl --synth of
        # fcpu_chan reports each inferred RAM; four lanes of 64 x 8 expected
        r = subprocess.run(['ghdl', '--synth'] + OPT + ['fcpu_chan'], cwd=W, capture_output=True, text=True)
        n = sum('found RAM' in ln and 'width: 8 bits, depth: 64' in ln for ln in r.stderr.splitlines())
        ok = r.returncode == 0 and n == 4
        bad += not ok
        print('%-13s %-10s %s' % ('fcpu_chan', '--synth', ('ok: ' if ok else 'WRONG: ') +
                                  '%d RAMs of 64 x 8 inferred (4 expected)' % n))
    for tb, g, want in runs:
        t0 = time.time()
        r = subprocess.run(['ghdl', '-r'] + OPT + [tb] + g + ['--ieee-asserts=disable'], cwd=W, capture_output=True,
                           text=True, timeout=600)
        out = r.stdout + r.stderr
        ok = want in out
        bad += not ok
        print('%-13s %-10s %s (%.0f s)' % (tb, ' '.join(g) or '-', 'ok: ' + want if ok else 'WRONG: ' +
                                          (out.strip().splitlines() or ['no output'])[-1], time.time() - t0))
    print('units%s %s' % (' --plants' if '--plants' in sys.argv else '', 'PASS' if not bad else 'FAIL (%d)' % bad))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
